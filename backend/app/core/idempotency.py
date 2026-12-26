"""A repeated request creates its thing once (Parth — NFR-28, ADR-59).

A person presses *Send*, the connection drops, and nobody knows whether the server got it. With an
``Idempotency-Key`` header the client can simply ask again: the first answer is given back, and
nothing is created twice. Routes that create something opt in with ``dependencies=[OncePerKey]``.

* The key belongs to one person and one route. It stands for one hour, longer than anybody retries.
* The same key with another body is a mistake in the client: 422 ``idempotency_key_reused``.
* The same key while the first request still runs: 409 ``request_in_progress``.
* Only a success is remembered. After an error nothing was created, so the same key may try again.
* The answer is replayed only to somebody who still belongs to the workspace.

:class:`OncePerKey` runs after the person is known and claims the key; :class:`IdempotencyMiddleware`
sees the answer and stores it. The claims are in Redis. Without Redis the request runs as if it had
no key: creating twice is better than creating nothing. A server that dies between saving and
answering leaves a claim behind, so the retry is told to wait and not carried out blindly.
"""

import base64
import hashlib
import json
import logging
import re
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Protocol

import redis
from fastapi import Depends, FastAPI, Header, Request, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.auth import CurrentUser
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError, BadRequestError, ConflictError
from app.models import User
from app.services.access import build_access_context, resolve_scope

logger = logging.getLogger(__name__)

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
KEEP_SECONDS = 60 * 60
# Longer than any of these routes takes, so a claim never ends while its request still runs.
RUNNING_SECONDS = 5 * 60
MAX_STORED_BYTES = 256 * 1024
_VALID_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
_REPLAYED_HEADERS = ("content-type", "location")
_STATE = "idempotency"
_NO_BODY = "-"


class KeyReusedError(AppError):
    status_code = 422
    code = "idempotency_key_reused"

    def __init__(self) -> None:
        super().__init__("This Idempotency-Key was already used for a different request")


class Replay(Exception):
    """The request was already carried out: answer with what was answered then."""

    def __init__(self, response: Response) -> None:
        super().__init__("replayed")
        self.response = response


class ClaimStore(Protocol):
    def claim(self, name: str, value: str) -> str | None:
        """``None`` when the name was free and is now ``value``; otherwise what it holds."""
        ...

    def keep(self, name: str, value: str) -> None: ...

    def release(self, name: str) -> None: ...


class RedisClaimStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def claim(self, name: str, value: str) -> str | None:
        # The second try is for a claim that ended between the two commands.
        for _ in range(2):
            if self._client.set(name, value, nx=True, ex=RUNNING_SECONDS):
                return None
            held = self._client.get(name)
            if held is not None:
                return held.decode() if isinstance(held, bytes) else str(held)
        return None

    def keep(self, name: str, value: str) -> None:
        self._client.set(name, value, ex=KEEP_SECONDS)

    def release(self, name: str) -> None:
        self._client.delete(name)


@lru_cache
def _redis_store() -> RedisClaimStore:
    return RedisClaimStore(
        redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2)
    )


def get_claim_store() -> ClaimStore:
    """FastAPI dependency (tests override it)."""
    return _redis_store()


@dataclass(frozen=True)
class Claim:
    store: ClaimStore
    name: str
    body: str  # what identifies the request's body

    def keep(self, status: int, headers: dict[str, str], content: bytes) -> None:
        answer = {
            "status": status,
            "headers": headers,
            "content": base64.b64encode(content).decode(),
        }
        self._try(lambda: self.store.keep(self.name, json.dumps({"body": self.body, **answer})))

    def release(self) -> None:
        self._try(lambda: self.store.release(self.name))

    def _try(self, step: Callable[[], None]) -> None:
        try:
            step()
        except redis.RedisError:
            logger.warning("Redis unavailable: an idempotency key was not updated")


def _name(user: User, request: Request, key: str) -> str:
    parts = (str(user.id), request.method, request.url.path, key)
    return "idempotency:" + hashlib.sha256("\n".join(parts).encode()).hexdigest()


async def _fingerprint(request: Request) -> str:
    """A form is not compared: a browser writes the same upload differently each time."""
    if not request.headers.get("content-type", "").startswith("application/json"):
        return _NO_BODY
    return hashlib.sha256(await request.body()).hexdigest()  # already read, FastAPI keeps it


def _still_allowed(db: Session, user: User, request: Request) -> None:
    """Raises 404 for somebody who has left the workspace since."""
    build_access_context(db, user, resolve_scope(db, request.path_params))


async def _once_per_key(
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    store: Annotated[ClaimStore, Depends(get_claim_store)],
    key: Annotated[
        str | None,
        Header(
            alias=IDEMPOTENCY_HEADER,
            description="Send the same key again to repeat a request without creating twice",
        ),
    ] = None,
) -> None:
    if key is None:
        return
    if not _VALID_KEY.fullmatch(key):
        raise BadRequestError(
            f"{IDEMPOTENCY_HEADER} must be 16 to 128 letters, digits, - or _",
            code="invalid_idempotency_key",
        )
    claim = Claim(store, _name(user, request, key), await _fingerprint(request))
    try:
        held = await run_in_threadpool(store.claim, claim.name, json.dumps({"body": claim.body}))
    except redis.RedisError:
        logger.warning("Redis unavailable: a request runs without its idempotency key")
        return
    if held is None:
        setattr(request.state, _STATE, claim)
        return
    earlier = json.loads(held)
    if earlier["body"] != claim.body:
        raise KeyReusedError()
    if "status" not in earlier:
        raise ConflictError(
            "The same request is still being carried out. Try again in a moment.",
            code="request_in_progress",
        )
    await run_in_threadpool(_still_allowed, db, user, request)
    raise Replay(
        Response(
            content=base64.b64decode(earlier["content"]),
            status_code=earlier["status"],
            headers={**earlier["headers"], REPLAYED_HEADER: "true"},
        )
    )


OncePerKey = Depends(_once_per_key)


class IdempotencyMiddleware:
    """Stores the answer of a request that claimed a key, before the client can see it (pure ASGI).

    These answers are small JSON documents; they are held back until they are complete, so a client
    that got an answer can rely on getting the same one again.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        state: MutableMapping[str, Any] = scope.setdefault("state", {})
        start: Message | None = None
        content = bytearray()
        settled = False

        async def hold(message: Message) -> None:
            nonlocal start, settled
            claim: Claim | None = state.get(_STATE)
            if claim is None or settled:
                await send(message)
                return
            if message["type"] == "http.response.start":
                start = message
                return
            content.extend(message.get("body", b""))
            if message.get("more_body", False):
                return
            settled = True
            assert start is not None  # noqa: S101 — ASGI: the start always comes first
            await run_in_threadpool(_settle, claim, start, bytes(content))
            await send(start)
            await send({"type": "http.response.body", "body": bytes(content)})

        try:
            await self.app(scope, receive, hold)
        except Exception:
            claim: Claim | None = state.get(_STATE)
            if claim is not None and not settled:
                await run_in_threadpool(claim.release)
            raise


def _settle(claim: Claim, start: Message, content: bytes) -> None:
    status = int(start["status"])
    if not 200 <= status < 300 or len(content) > MAX_STORED_BYTES:
        claim.release()
        return
    sent = {name.decode().lower(): value.decode() for name, value in start.get("headers", [])}
    claim.keep(status, {n: sent[n] for n in _REPLAYED_HEADERS if n in sent}, content)


def install_replay_handler(app: FastAPI) -> None:
    @app.exception_handler(Replay)
    async def handle_replay(_: Request, replay: Replay) -> Response:
        return replay.response


__all__ = [
    "IDEMPOTENCY_HEADER",
    "REPLAYED_HEADER",
    "IdempotencyMiddleware",
    "OncePerKey",
    "get_claim_store",
    "install_replay_handler",
]
