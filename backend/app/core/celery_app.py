"""Celery application (Role 5 — async orchestration, US-03).

Start a worker with::

    celery -A app.core.celery_app worker --loglevel=INFO

Each pipeline role adds its tasks in a ``tasks.py`` inside its own package
(``app/ingestion/tasks.py``, ``app/embeddings/tasks.py`` ...); they are discovered
automatically, so nothing here needs editing when a role ships its first task.
"""

import time
from typing import Any

from celery import Celery
from celery.schedules import crontab
from celery.signals import (
    before_task_publish,
    heartbeat_sent,
    setup_logging,
    task_postrun,
    task_prerun,
    worker_process_init,
    worker_ready,
    worker_shutdown,
)

from app.core import tracing
from app.core.config import get_settings
from app.core.error_reporting import configure_error_reporting
from app.core.logging import configure_logging, request_id_var
from app.core.tracing import configure_tracing

settings = get_settings()

celery_app = Celery("rcd", broker=settings.redis_url, backend=settings.redis_url)

celery_app.conf.update(
    # Serialisation: JSON only — never pickle (arbitrary code execution if Redis is reachable).
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    # Reliability: a task is acknowledged after it finishes, and re-queued if the worker dies.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # long LLM/embedding tasks: don't hoard queued work
    # Guard rails so a stuck LLM call can't wedge a worker forever.
    task_soft_time_limit=15 * 60,
    task_time_limit=20 * 60,
    result_expires=24 * 60 * 60,
    task_track_started=True,  # exposes the STARTED state for progress polling (US-03)
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
    # Queues (US-03): document extraction and LLM/embedding analysis never wait behind each
    # other, and can be scaled separately (`celery worker -Q analysis`). Anything not routed
    # goes to the default "celery" queue (ping, beat jobs).
    task_routes={
        "documents.*": {"queue": "documents"},
        "embeddings.*": {"queue": "analysis"},
        "classification.*": {"queue": "analysis"},
        "analysis.*": {"queue": "analysis"},
        "consequence.*": {"queue": "analysis"},  # US-34: change-request checks call the LLM
        # US-45, NFR-36: suggestions never delay findings, the map or the result card.
        "suggestions.*": {"queue": "suggestions"},
    },
    # Among waiting jobs, the quick ones first (ADR-73).
    broker_transport_options={"queue_order_strategy": "app.core.queue_order:QuickFirst"},
    # Periodic jobs, run by `celery -A app.core.celery_app beat`. Tasks are named by string so this
    # module never imports their code.
    beat_schedule={
        "expire-join-codes": {"task": "join_codes.expire", "schedule": 15 * 60},  # US-25
        # US-31, NFR-28: runs parked for budget resume when the project has calls left again.
        # ADR-39: background jobs that were not delivered, or that a worker never finished.
        "deliver-background-jobs": {"task": "jobs.deliver", "schedule": 30},
        # ADR-42: files past their project's retention period. Hourly, in batches.
        "expire-files": {"task": "documents.expire_files", "schedule": 60 * 60},
        "recover-analysis-work": {"task": "analysis.recover", "schedule": 60},
        # ADR-53: alerts to other apps. A round nobody started within its interval is not needed.
        "deliver-webhooks": {
            "task": "webhooks.deliver",
            "schedule": 10,
            "options": {"expires": 10},
        },
        "forget-old-webhook-deliveries": {"task": "webhooks.forget_old", "schedule": 60 * 60},
        "forget-old-sessions": {"task": "sessions.forget_old", "schedule": 6 * 60 * 60},  # ADR-56
        # ADR-70. The check has fixed times: a release starts an interval again from zero.
        "seal-audit-trail": {"task": "audit.seal", "schedule": 60 * 60},
        "check-audit-trail": {
            "task": "audit.check",
            "schedule": crontab(minute="20", hour="*/6"),
        },
        "resume-waiting-runs": {"task": "analysis.resume_waiting", "schedule": 10 * 60},
    },
)

celery_app.autodiscover_tasks(
    [
        "app.core",
        "app.ingestion",
        "app.embeddings",
        "app.classification",
        "app.clarification",
        "app.consequences",
        "app.suggestions",
        "app.webhooks",
        "app.srs",  # US-61: suggestions.srs_* tasks, on the suggestions queue
    ]
)


@setup_logging.connect
def _configure_worker_logging(**_: object) -> None:
    # Connecting to this signal stops Celery installing its own logging config.
    configure_logging(get_settings())


@worker_process_init.connect
def _configure_worker_error_reporting(**_: object) -> None:
    configure_error_reporting(get_settings(), service="worker")
    configure_tracing(get_settings(), service="worker")


# ── One request ID from the click to the last task it caused (ADR-45) ────────
REQUEST_ID = "request_id"
TRACE = "traceparent"  # W3C Trace Context, how a trace goes on in the worker (ADR-61)


@before_task_publish.connect
def _send_request_id(headers: dict[str, Any] | None = None, **_: object) -> None:
    """The ID of the API request, or of the task that starts another one, travels with it."""
    request_id = request_id_var.get()
    if headers is not None and request_id is not None:
        headers[REQUEST_ID] = request_id
    if headers is not None:
        tracing.send_trace(headers)


@task_prerun.connect
def _take_request_id(task: Any = None, task_id: str | None = None, **_: object) -> None:
    """Every log line of the task carries it. A task nobody's request caused uses its own ID."""
    sent = getattr(getattr(task, "request", None), "headers", None) or {}
    direct = getattr(getattr(task, "request", None), REQUEST_ID, None)
    request_id_var.set(sent.get(REQUEST_ID) or direct or task_id)
    if task is not None:
        parent = sent.get(TRACE) or getattr(getattr(task, "request", None), TRACE, None)
        tracing.task_started(task, {TRACE: parent})


@task_postrun.connect
def _drop_request_id(task: Any = None, state: str | None = None, **_: object) -> None:
    if task is not None:
        tracing.task_finished(task, state)
    request_id_var.set(None)


# ── Worker status (ADR-40) ───────────────────────────────────────────────────
_last_beat = float("-inf")


@worker_ready.connect
def _worker_started(sender: Any = None, **_: object) -> None:
    """Say at once whether this worker can embed: the model's files are there, or they are not."""
    from app.embeddings.artifacts import is_present
    from app.embeddings.model import MODEL_NAME, MODEL_VERSION
    from app.services.system_status import Component, State, report

    if is_present(MODEL_NAME):
        report(Component.EMBEDDINGS, State.OPERATIONAL, MODEL_VERSION)
    elif settings.models_offline:
        report(Component.EMBEDDINGS, State.UNAVAILABLE, "The model is not installed.")
    else:  # also replaces what an earlier release reported
        report(Component.EMBEDDINGS, State.UNKNOWN, "The model is downloaded on first use.")
    _beat(sender)


@heartbeat_sent.connect
def _worker_heartbeat(sender: Any = None, **_: object) -> None:
    """Celery sends this every two seconds from the worker's main process, also while every child
    is busy with a long analysis, so a busy worker is never taken for a dead one."""
    from app.services.system_status import WORKER_BEAT

    global _last_beat
    now = time.monotonic()
    if now - _last_beat >= WORKER_BEAT:
        _last_beat = now
        _beat(getattr(sender, "eventer", None))


@worker_shutdown.connect
def _worker_stopped(sender: Any = None, **_: object) -> None:
    from app.services.system_status import forget_worker

    forget_worker(_hostname(sender))


def _hostname(sender: Any) -> str:
    return str(getattr(sender, "hostname", None) or "worker")


def _beat(sender: Any) -> None:
    from app.services.system_status import heartbeat

    heartbeat(_hostname(sender), sorted(celery_app.amqp.queues.consume_from))
