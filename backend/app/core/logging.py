"""Logging setup with request-id correlation (Role 5).

* Development: human-readable console lines.
* Staging/production: one JSON object per line, ready for Railway/Render/Loki/CloudWatch.

Every record carries the current ``request_id`` (set by the request middleware) so a single
user action can be traced across API logs and error responses, and the ``trace_id`` when traces are
on (ADR-61). Numbers somebody will filter by go into ``extra={"fields": {...}}`` and become fields
of their own in JSON; the message stays a sentence for people.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from app.core.config import Settings

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_CONSOLE_FORMAT = "%(asctime)s %(levelname)-8s [%(request_id)s] %(name)s: %(message)s"


def current_trace_id() -> str | None:
    running = trace.get_current_span().get_span_context()
    return trace.format_trace_id(running.trace_id) if running.is_valid else None


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = getattr(record, "request_id", None) or request_id_var.get() or "-"
        record.trace_id = getattr(record, "trace_id", None) or current_trace_id()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        if getattr(record, "trace_id", None):
            payload["trace_id"] = record.trace_id  # type: ignore[attr-defined]
        # What a log store filters and sums up: ``extra={"fields": {"status": 200}}``. The names
        # above win, so a field can never pose as the level or the request ID.
        for name, value in getattr(record, "fields", {}).items():
            payload.setdefault(name, value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(settings: Settings) -> None:
    """Configure the root logger. Safe to call more than once (idempotent)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(
        JsonFormatter() if settings.use_json_logs else logging.Formatter(_CONSOLE_FORMAT)
    )

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)

    # Route uvicorn's own loggers through our handler; our middleware writes the access log.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False
