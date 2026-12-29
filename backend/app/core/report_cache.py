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

    def delete(self, name: str) -> object: ...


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
        try:
            report = self._kept(key, model)
            if report is not None:
                return report
            if not self._store.set(lock, b"1", ex=BUILD_LOCK_SECONDS, nx=True):
                report = self._wait(key, lock, model)
                if report is not None:
                    return report
        except redis.RedisError:
            logger.warning("Redis unavailable: a report is built for one request")
            return build()
        try:
            report = build()
            with contextlib.suppress(redis.RedisError):
                self._store.set(key, report.model_dump_json().encode(), ex=KEEP_SECONDS)
            return report
        finally:
            with contextlib.suppress(redis.RedisError):
                self._store.delete(lock)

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
    return ReportCache(client)  # type: ignore[arg-type]  # redis-py types ``get`` as sync or async


Reports = Annotated[ReportCache, Depends(get_report_cache)]
