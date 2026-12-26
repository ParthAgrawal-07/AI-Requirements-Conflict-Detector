"""Database engine and session management (Role 5).

* ``get_db``        — FastAPI dependency: one session per request.
* ``session_scope`` — context manager for Celery tasks, the CLI and scripts.

Queries slower than ``SLOW_QUERY_MS`` are logged with the request id, so a slow request in the
access log can be traced to the statement that made it slow. Only the SQL text is logged: values
are bound parameters and never appear in it (no requirement text, no e-mail addresses).

Transaction policy: **services commit, the dependency never does.** A request that fails
half-way therefore can't leave partial writes behind.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any
from weakref import WeakKeyDictionary

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.tracing import trace_queries

logger = logging.getLogger("app.db.slow")

SLOW_QUERY_MS = 500
# Per process. PostgreSQL allows 100 connections by default, shared with the worker and backups.
POOL_SIZE = 10
POOL_OVERFLOW = 10
# Requests that may hold a session at once. The rest of the pool stays free for work that opens a
# session of its own while a request runs (usage log, sockets, health, metrics).
REQUEST_SLOTS = POOL_SIZE + POOL_OVERFLOW - 4
_STATEMENT_PREVIEW_CHARS = 300


_statement_timeout_seconds = 0  # none, unless this process answers requests
CONNECT_TIMEOUT_SECONDS = 5


def limit_statements(seconds: int) -> None:
    """Give every statement of this process a time limit (ADR-59). The API calls it before its first
    query; a worker never does, because its statements may take long."""
    global _statement_timeout_seconds
    _statement_timeout_seconds = seconds


def connect_args() -> dict[str, Any]:
    args: dict[str, Any] = {"connect_timeout": CONNECT_TIMEOUT_SECONDS}
    if _statement_timeout_seconds > 0:
        args["options"] = f"-c statement_timeout={_statement_timeout_seconds * 1000}"
    return args


@lru_cache
def get_engine() -> Engine:
    engine = create_engine(
        get_settings().database_url,
        connect_args=connect_args(),
        pool_pre_ping=True,  # transparently replace connections dropped by the DB / proxy
        pool_recycle=1800,
        pool_size=POOL_SIZE,
        max_overflow=POOL_OVERFLOW,
    )
    watch_slow_queries(engine)
    if get_settings().otel_exporter_otlp_endpoint:
        trace_queries(engine)
    return engine


def watch_slow_queries(engine: Engine, threshold_ms: float = SLOW_QUERY_MS) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def _started(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: ExecutionContext | None,
        executemany: bool,
    ) -> None:
        conn.info.setdefault("query_started", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _finished(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: ExecutionContext | None,
        executemany: bool,
    ) -> None:
        started = conn.info.get("query_started")
        if not started:
            return
        elapsed_ms = (time.perf_counter() - started.pop()) * 1000
        if elapsed_ms >= threshold_ms:
            logger.warning(
                "Slow query (%.0f ms): %s",
                elapsed_ms,
                " ".join(statement.split())[:_STATEMENT_PREVIEW_CHARS],
                extra={"fields": {"duration_ms": round(elapsed_ms, 1)}},
            )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


_slots: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def _request_slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if loop not in _slots:
        _slots[loop] = asyncio.Semaphore(REQUEST_SLOTS)
    return _slots[loop]


async def get_db() -> AsyncGenerator[Session, None]:
    """FastAPI dependency yielding a request-scoped session.

    A request waits here, on the event loop, until a connection is free for it. Waiting inside the
    pool instead blocks one of the 40 threads the handlers run on: with enough requests, every
    thread waited for a connection whose owner needed a thread to finish, and the API answered
    nothing for 30 seconds at a time (load/reports/large_project.md, NFR-02).
    """
    async with _request_slots():
        session = get_sessionmaker()()
        try:
            yield session
        finally:
            await run_in_threadpool(session.close)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for non-request code: commit on success, roll back on error."""
    with get_sessionmaker()() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
