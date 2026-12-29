"""What works right now, component by component (Parth — NFR-08, ADR-40).

The API can be up while the AI behind it is not. Each part reports for itself: workers send a
heartbeat, and the code that uses the embedding model or an LLM provider reports how the last use
went. Reports live in Redis with an expiry, so a part that dies stops being reported as fine.

Only states and exception *types* are stored: never prompts, requirement text or provider messages.
"""

import json
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import lru_cache
from typing import Any

import redis
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)

PREFIX = "status:"
WORKER_TTL = 90  # seconds without a heartbeat before a worker counts as gone
WORKER_BEAT = 20
# A provider that refused is asked again by the next analysis; if nobody asks, forget the failure.
AI_FAILURE_TTL = 15 * 60
REPORT_TTL = 24 * 60 * 60
REPEAT_AFTER = 60.0  # the same state is written at most this often per process


class Component(StrEnum):
    API = "api"
    DATABASE = "database"
    QUEUE = "queue"
    EXTRACTION = "document_extraction"
    EMBEDDINGS = "embeddings"
    AI = "ai_classification"
    RULES = "rule_based_analysis"
    BACKUPS = "backups"
    AUDIT_TRAIL = "audit_trail"


class State(StrEnum):
    OPERATIONAL = "operational"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"  # a choice (no LLM key: rules only), not a fault
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ComponentStatus:
    component: Component
    state: State
    detail: str | None = None
    reported_at: datetime | None = None


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
    )


# ── reporting ────────────────────────────────────────────────────────────────
_last: dict[Component, tuple[State, float]] = {}
_lock = threading.Lock()


def report(component: Component, state: State, detail: str | None = None) -> None:
    """Record how a component did. Cheap and best effort: it never fails the work it describes."""
    now = time.monotonic()
    with _lock:
        previous = _last.get(component)
        if previous is not None and previous[0] is state and now - previous[1] < REPEAT_AFTER:
            return
        _last[component] = (state, now)
    failed_ai = component is Component.AI and state is not State.OPERATIONAL
    body = {"state": state.value, "detail": detail, "at": datetime.now(UTC).isoformat()}
    _write(component.value, body, AI_FAILURE_TTL if failed_ai else REPORT_TTL)


def heartbeat(hostname: str, queues: list[str]) -> None:
    """A worker is alive and listens to ``queues``."""
    body = {"queues": queues, "at": datetime.now(UTC).isoformat()}
    _write(f"worker:{hostname}", body, WORKER_TTL)


def forget_worker(hostname: str) -> None:
    """The worker stopped in an orderly way: do not count it for another minute and a half."""
    try:
        _client().delete(f"{PREFIX}worker:{hostname}")
    except redis.RedisError:
        logger.debug("Worker %s not removed: Redis is unreachable", hostname)


def _write(name: str, body: Mapping[str, Any], ttl: int) -> None:
    try:
        _client().set(PREFIX + name, json.dumps(body), ex=ttl)
    except redis.RedisError:
        logger.debug("Status of %s not recorded: Redis is unreachable", name)


# ── reading ──────────────────────────────────────────────────────────────────
def _read_all() -> dict[str, dict[str, Any]] | None:
    """Every report by name, or ``None`` when Redis cannot be reached."""
    client = _client()
    try:
        keys = list(client.scan_iter(match=f"{PREFIX}*", count=200))
        values: list[Any] = list(client.mget(keys)) if keys else []
    except redis.RedisError:
        return None
    return {
        str(key).removeprefix(PREFIX): json.loads(value)
        for key, value in zip(keys, values, strict=True)
        if value is not None  # expired between the two calls
    }


def snapshot(*, database_ok: bool) -> list[ComponentStatus]:
    """The state of every component, in the order people care about."""
    reports = _read_all()
    core = [
        ComponentStatus(Component.API, State.OPERATIONAL),
        _core(Component.DATABASE, database_ok),
        _core(Component.QUEUE, reports is not None),
    ]
    if reports is None:  # nothing can be processed, and nobody can report
        waiting = "The job queue is down; uploads are kept and processed when it is back."
        background = (Component.EXTRACTION, Component.EMBEDDINGS, Component.AI, Component.RULES)
        return core + [ComponentStatus(part, State.UNAVAILABLE, waiting) for part in background]
    workers = [body for name, body in reports.items() if name.startswith("worker:")]
    return [
        *core,
        _worker(Component.EXTRACTION, "documents", workers),
        _reported(Component.EMBEDDINGS, reports),
        _ai(reports),
        _worker(Component.RULES, "analysis", workers),
    ]


def backup_status(db: Session) -> ComponentStatus:
    """Whether the database ships its changes to the backup repository (ADR-41). How old the last
    backup is and how the last restore test went is the health of the ``backup`` container."""
    row = db.execute(
        text(
            "SELECT current_setting('archive_mode'), last_archived_time, last_failed_time "
            "FROM pg_stat_archiver"
        )
    ).one()
    mode, archived, failed = row
    if mode == "off":
        return ComponentStatus(
            Component.BACKUPS, State.NOT_CONFIGURED, "This database is not backed up continuously."
        )
    if failed is not None and (archived is None or failed > archived):
        detail = "The latest changes could not be copied to the backup storage."
        return ComponentStatus(Component.BACKUPS, State.UNAVAILABLE, detail, failed)
    if archived is None:
        return ComponentStatus(Component.BACKUPS, State.UNKNOWN, "Nothing was copied yet.")
    return ComponentStatus(Component.BACKUPS, State.OPERATIONAL, reported_at=archived)


def audit_status() -> ComponentStatus:
    """Whether the audit trail still fits its seals (ADR-70), as the last check found it."""
    reports = _read_all() or {}
    if Component.AUDIT_TRAIL.value not in reports:
        return ComponentStatus(Component.AUDIT_TRAIL, State.UNKNOWN, "Checked every six hours.")
    return _reported(Component.AUDIT_TRAIL, reports)


def _core(component: Component, ok: bool) -> ComponentStatus:
    return ComponentStatus(component, State.OPERATIONAL if ok else State.UNAVAILABLE)


def _worker(component: Component, queue: str, workers: list[dict[str, Any]]) -> ComponentStatus:
    seen = [datetime.fromisoformat(body["at"]) for body in workers if queue in body["queues"]]
    if not seen:
        return ComponentStatus(component, State.UNAVAILABLE, "No worker is running.")
    return ComponentStatus(component, State.OPERATIONAL, reported_at=max(seen))


def _reported(component: Component, reports: Mapping[str, dict[str, Any]]) -> ComponentStatus:
    body = reports.get(component.value)
    if body is None:
        return ComponentStatus(component, State.UNKNOWN, "Not used yet.")
    at = datetime.fromisoformat(body["at"])
    return ComponentStatus(component, State(body["state"]), body["detail"], at)


def _ai(reports: Mapping[str, dict[str, Any]]) -> ComponentStatus:
    # Every person brings their own key (ADR-57), so there is nothing to set up here: this says
    # whether Groq answers. What is wrong with one key stands on its owner's account page.
    return _reported(Component.AI, reports)
