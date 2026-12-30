"""Slow reports, kept in Redis for a moment (Parth — NFR-02, ADR-63).

The AI feedback report and the threshold preview read every finding, or compare every pair, of a
project: a third of a second on a large one, again for each person and each move of the slider.

An answer is kept under the project's ``graph_revision``, which every visible change raises, so a
decision or an edit is in the next answer. What does not raise it (an opinion about a suggestion, a
text embedded in the background) shows after :data:`KEEP_SECONDS` at the latest. Numbers people
check against a list, like the dashboard's, are not kept here: those must always agree.

When nothing is kept, the first request builds the report under a short lock and the others wait for
its answer (ADR-72). Otherwise everybody who has the page open builds the same report at the same
moment. A builder that takes too long, or fails, holds nobody up: the others then build their own.

The caller checks permissions first; an answer is the same for everybody who may see it. Without
Redis the report is built each time.
"""

import contextlib
import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Protocol, TypeVar

import redis
from fastapi import Depends
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.models import Project

logger = logging.getLogger(__name__)

KEEP_SECONDS = 60
BUILD_LOCK_SECONDS = 30
WAIT_SECONDS = 5.0
POLL_SECONDS = 0.05

Report = TypeVar("Report", bound=BaseModel)


class Store(Protocol):
    def get(self, name: str) -> bytes | None: ...

    def set(self, name: str, value: bytes, *, ex: int, nx: bool = False) -> object: ...

    def keep_if_owner(self, name: str, lock: str, token: bytes, value: bytes) -> None: ...

    def release_lock(self, name: str, token: bytes) -> None: ...


# The ownership comparison and write/delete must be one atomic Redis operation. A GET followed
# by SET/DEL can touch a newer builder's lock if the lease expires between the two commands.
_KEEP_SCRIPT = """
if redis.call("get", KEYS[2]) == ARGV[1] then
    return redis.call("set", KEYS[1], ARGV[2], "EX", ARGV[3])
end
return 0
"""
_RELEASE_SCRIPT = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""


class RedisReportStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def get(self, name: str) -> bytes | None:
        value = self._client.get(name)
        return value if isinstance(value, bytes) else None

    def set(self, name: str, value: bytes, *, ex: int, nx: bool = False) -> object:
        return self._client.set(name, value, ex=ex, nx=nx)

    def keep_if_owner(self, name: str, lock: str, token: bytes, value: bytes) -> None:
        self._client.eval(_KEEP_SCRIPT, 2, name, lock, token, value, KEEP_SECONDS)

    def release_lock(self, name: str, token: bytes) -> None:
        self._client.eval(_RELEASE_SCRIPT, 1, name, token)


class ReportCache:
    def __init__(self, store: Store) -> None:
        self._store = store

    def get_or_build(
        self, project: Project, model: type[Report], build: Callable[[], Report], *asked: object
    ) -> Report:
        """The project's ``model`` report for the parameters ``asked``."""
        about = hashlib.sha256(repr(asked).encode()).hexdigest()[:16]
        key = f"report:{project.id}:{project.graph_revision}:{model.__name__}:{about}"
        lock = f"{key}:building"
        token = uuid.uuid4().hex.encode("ascii")
        try:
            report = self._kept(key, model)
            if report is not None:
                return report
            acquired = self._store.set(lock, token, ex=BUILD_LOCK_SECONDS, nx=True)
            if not acquired:
                report = self._wait(key, lock, model)
                if report is not None:
                    return report
        except redis.RedisError:
            logger.warning("Redis unavailable: a report is built for one request")
            return build()

        if not acquired:
            # A timed-out waiter may answer its own request, but does not own the shared cache.
            return build()

        try:
            # The last builder may have finished between our initial read and lock acquisition.
            with contextlib.suppress(redis.RedisError):
                report = self._kept(key, model)
                if report is not None:
                    return report
            report = build()
            with contextlib.suppress(redis.RedisError):
                self._store.keep_if_owner(key, lock, token, report.model_dump_json().encode())
            return report
        finally:
            with contextlib.suppress(redis.RedisError):
                self._store.release_lock(lock, token)

    def _kept(self, key: str, model: type[Report]) -> Report | None:
        kept = self._store.get(key)
        if kept is None:
            return None
        try:
            return model.model_validate_json(kept)
        except ValidationError:  # kept by a release whose report looked different
            return None

    def _wait(self, key: str, lock: str, model: type[Report]) -> Report | None:
        """The report somebody else is building, or ``None``: build it yourself."""
        until = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < until:
            time.sleep(POLL_SECONDS)
            building = self._store.get(lock) is not None
            report = self._kept(key, model)
            if report is not None or not building:
                return report
        return None


@lru_cache
def get_report_cache() -> ReportCache:
    """FastAPI dependency (tests override it with an in-memory store)."""
    client = redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2
    )
    return ReportCache(RedisReportStore(client))


Reports = Annotated[ReportCache, Depends(get_report_cache)]
