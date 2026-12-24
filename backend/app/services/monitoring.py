"""The state of the work, for Prometheus (Parth — NFR-08, ADR-45).

Read from PostgreSQL and Redis when a scrape asks, at most every :data:`CACHE_SECONDS`, so any
number of scrapes costs the same and the workers need nothing. Windows ("in the last 15 minutes")
are computed here because the tables are the record; a restart loses nothing.

Counts, ages, durations and names of our own states only. The one identifier is the workspace ID
of the heaviest AI users (their cost, NFR-28), never its name. No document, requirement or prompt
text, no e-mail address, no error message.
"""

import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import redis
from prometheus_client.core import GaugeMetricFamily, Metric
from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.core.database import get_engine
from app.models.enums import AnalysisRunStatus, DocumentStatus, JobStatus
from app.services import system_status

logger = logging.getLogger(__name__)

CACHE_SECONDS = 20
STATEMENT_TIMEOUT_MS = 5000
TOP_WORKSPACES = 20
QUEUES = ("documents", "analysis", "suggestions", "celery")

Rows = list[tuple[Any, ...]]


def _gauge(
    name: str, text_: str, labels: tuple[str, ...], rows: Iterable[tuple[Any, ...]]
) -> Metric:
    """``rows`` are ``(label values…, value)``; a missing value is left out, never shown as zero."""
    family = GaugeMetricFamily(name, text_, labels=labels)
    for *values, value in rows:
        if value is not None:
            family.add_metric([str(v) for v in values], float(value))
    return family


def _filled(states: Iterable[str], rows: Rows) -> Iterator[tuple[str, float]]:
    """Every state, zero when no row has it: an alert needs a series to compare with."""
    counts = {str(state): count for state, count in rows}
    for state in states:
        yield state, counts.get(state, 0)


def _jobs(db: Connection) -> Iterator[Metric]:
    rows = db.execute(text("SELECT status, count(*) FROM background_jobs GROUP BY 1")).all()
    yield _gauge(
        "rcd_background_jobs",
        "Background jobs by status.",
        ("status",),
        _filled(JobStatus, _t(rows)),
    )
    oldest = db.scalar(
        text(
            "SELECT coalesce(extract(epoch FROM now() - min(requested_at)), 0)"
            " FROM background_jobs WHERE status IN ('pending', 'sent')"
        )
    )
    yield _gauge(
        "rcd_oldest_waiting_job_seconds",
        "Age of the oldest job no worker has started.",
        (),
        [(oldest,)],
    )


def _documents(db: Connection) -> Iterator[Metric]:
    rows = db.execute(
        text(
            "SELECT status, count(*) FROM documents"
            " WHERE uploaded_at > now() - interval '24 hours' GROUP BY 1"
        )
    ).all()
    yield _gauge(
        "rcd_documents_uploaded_last_day",
        "Documents uploaded in the last 24 hours, by how far they got.",
        ("status",),
        _filled(DocumentStatus, _t(rows)),
    )


def _analyses(db: Connection) -> Iterator[Metric]:
    rows = db.execute(
        text(
            "SELECT status, count(*) FROM analysis_runs WHERE finished_at IS NULL"
            " OR finished_at > now() - interval '24 hours' GROUP BY 1"
        )
    ).all()
    yield _gauge(
        "rcd_analysis_runs",
        "Analyses that are open or finished in the last 24 hours, by status.",
        ("status",),
        _filled(AnalysisRunStatus, _t(rows)),
    )
    half, most = db.execute(
        text(
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY took),"
            " percentile_cont(0.95) WITHIN GROUP (ORDER BY took) FROM ("
            "  SELECT extract(epoch FROM finished_at - created_at) AS took FROM analysis_runs"
            "  WHERE status = 'done' AND finished_at > now() - interval '1 hour') AS finished"
        )
    ).one()
    yield _gauge(
        "rcd_analysis_duration_seconds",
        "Time from asking for an analysis to its result, over the last hour.",
        ("quantile",),
        [("0.5", half), ("0.95", most)],
    )


def _ai_calls(db: Connection) -> Iterator[Metric]:
    rows = _t(
        db.execute(
            text(
                "SELECT model, status, count(*),"
                " percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) / 1000.0"
                " FROM llm_usage_log WHERE at > now() - interval '15 minutes' GROUP BY 1, 2"
            )
        ).all()
    )
    yield _gauge(
        "rcd_ai_calls_last_15m",
        "Calls to AI providers: ok, failed, or blocked by the monthly allowance.",
        ("model", "status"),
        [(model, status, count) for model, status, count, _ in rows],
    )
    yield _gauge(
        "rcd_ai_call_p95_seconds",
        "95th percentile of the answer time of AI providers, last 15 minutes.",
        ("model", "status"),
        [(model, status, seconds) for model, status, _, seconds in rows],
    )
    heaviest = db.execute(
        text(
            "SELECT p.workspace_id, sum(u.input_tokens), sum(u.output_tokens)"
            " FROM llm_usage_log u JOIN projects p ON p.id = u.project_id"
            " WHERE u.at > now() - interval '24 hours' GROUP BY 1"
            " ORDER BY sum(u.input_tokens + u.output_tokens) DESC LIMIT :top"
        ),
        {"top": TOP_WORKSPACES},
    ).all()
    yield _gauge(
        "rcd_ai_tokens_last_day",
        "Estimated tokens in 24 hours of the workspaces that use most.",
        ("workspace_id", "direction"),
        [
            (workspace, direction, tokens)
            for workspace, sent, received in _t(heaviest)
            for direction, tokens in (("input", sent), ("output", received))
        ],
    )


def _reviews(db: Connection) -> Iterator[Metric]:
    rows = db.execute(
        text(
            "SELECT source, category, status, count(*) FROM findings"
            " WHERE reviewed_at > now() - interval '7 days'"
            " AND status IN ('confirmed', 'dismissed') GROUP BY 1, 2, 3"
        )
    ).all()
    yield _gauge(
        "rcd_findings_decided_last_week",
        "Findings people accepted or dismissed in seven days, by who found them.",
        ("source", "category", "decision"),
        _t(rows),
    )


def _connections(db: Connection) -> Iterator[Metric]:
    used, allowed = db.execute(
        text(
            "SELECT (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()),"
            " current_setting('max_connections')::int"
        )
    ).one()
    yield _gauge(
        "rcd_database_connections",
        "Connections to our database, and what the server allows.",
        ("kind",),
        [("used", used), ("allowed", allowed)],
    )


def _pool(engine: Engine) -> Iterator[Metric]:
    pool = engine.pool
    if isinstance(pool, QueuePool):
        yield _gauge(
            "rcd_database_pool",
            "The connection pool of the API process that answered.",
            ("kind",),
            [("in_use", pool.checkedout()), ("size", pool.size())],
        )


def _queues() -> Iterator[Metric]:
    client = redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2
    )
    try:
        depths = [(name, client.llen(name)) for name in QUEUES]
    except redis.RedisError:
        depths = []  # rcd_component_up{component="queue"} says that it is down
    finally:
        client.close()
    yield _gauge("rcd_queue_depth", "Tasks waiting in Redis, by queue.", ("queue",), depths)


def _components(engine: Engine, *, database_ok: bool) -> Iterator[Metric]:
    parts = system_status.snapshot(database_ok=database_ok)
    if database_ok:
        with Session(engine) as db:
            parts.append(system_status.backup_status(db))
    choice = (system_status.State.NOT_CONFIGURED, system_status.State.UNKNOWN)
    yield _gauge(
        "rcd_component_up",
        "1 when a part works, 0 when it does not; missing when it is not set up or not yet used.",
        ("component",),
        [
            (part.component.value, int(part.state is system_status.State.OPERATIONAL))
            for part in parts
            if part.state not in choice
        ],
    )


def _t(rows: Iterable[Any]) -> Rows:
    return [tuple(row) for row in rows]


_FROM_DATABASE: tuple[Callable[[Connection], Iterator[Metric]], ...] = (
    _jobs,
    _documents,
    _analyses,
    _ai_calls,
    _reviews,
    _connections,
)


def collect(engine: Engine | None = None) -> list[Metric]:
    """Everything, read now. A part that fails is left out and logged; the rest is still served."""
    engine = engine or get_engine()
    metrics: list[Metric] = []
    database_ok = True
    for read in _FROM_DATABASE:
        try:
            with engine.connect() as db:
                db.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
                metrics.extend(read(db))
        except Exception:
            logger.warning("Metrics: %s could not be read", read.__name__, exc_info=True)
            database_ok = _answers(engine)
            if not database_ok:
                break  # do not wait for a dead database once per query
    metrics.extend(_pool(engine))
    metrics.extend(_queues())
    metrics.extend(_components(engine, database_ok=database_ok))
    return metrics


def _answers(engine: Engine) -> bool:
    try:
        with engine.connect() as db:
            db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 — any failure to answer is the finding
        return False
    return True


class WorkCollector:
    """The Prometheus side of :func:`collect`, with its result kept for a few seconds."""

    def __init__(self, read: Callable[[], list[Metric]] = collect) -> None:
        self._read = read
        self._lock = threading.Lock()
        self._metrics: list[Metric] = []
        self._at = float("-inf")

    def collect(self) -> Iterator[Metric]:
        with self._lock:  # two scrapes at once ask the database once
            if time.monotonic() - self._at >= CACHE_SECONDS:
                self._metrics, self._at = self._read(), time.monotonic()
            metrics = self._metrics
        yield from metrics

    def describe(self) -> list[Metric]:
        return []  # nothing is read at registration
