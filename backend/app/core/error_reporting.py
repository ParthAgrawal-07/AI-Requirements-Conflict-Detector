"""Unexpected errors to Sentry, when ``SENTRY_DSN`` is set (Parth — NFR-08, NFR-14, ADR-45).

An event says what kind of error happened, where in our code, in which route or task, and the
request ID to find the log lines with. It never carries what the error was about: messages of
exceptions, local variables, request bodies, headers, cookies, addresses and breadcrumbs can all
hold requirement text or personal data, so they are not collected, and :func:`scrub` removes what a
library adds anyway.
"""

import logging
from typing import Any

from app.core.config import Settings, get_settings
from app.core.logging import request_id_var

logger = logging.getLogger(__name__)

REMOVED = "[removed]"
_KEEP = frozenset(
    {"event_id", "timestamp", "level", "platform", "environment", "release", "transaction"}
    | {"exception", "sdk", "tags", "logger"}
)


def scrub(event: Any, _hint: Any = None) -> Any:
    """Keep a short list of fields, and of an exception its type and stack, not its message. An
    error that was only logged has nothing else to say, so it stays in the logs."""
    if not event.get("exception"):
        return None
    kept = {name: value for name, value in event.items() if name in _KEEP}
    for error in kept["exception"].get("values") or []:
        error["value"] = REMOVED
        error.pop("mechanism", None)
        for frame in (error.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    kept["tags"] = {"request_id": request_id_var.get() or "-"}
    return kept


def report_browser_error(kind: str, page: str, frames: list[dict[str, Any]]) -> None:
    """A crash of the web app (ADR-68), ``frames`` innermost first; nothing without ``SENTRY_DSN``."""
    if not get_settings().sentry_dsn:
        return
    import sentry_sdk

    error = {"type": kind, "value": REMOVED, "stacktrace": {"frames": frames[::-1]}}
    event: Any = {  # the SDK's own type knows "python" only
        "level": "error",
        "platform": "javascript",
        "transaction": page,
        "exception": {"values": [error]},
    }
    sentry_sdk.capture_event(event)


def _nothing(_item: Any, _hint: Any = None) -> None:
    """Drop it: only unexpected errors are reported."""


def configure_error_reporting(settings: Settings, *, service: str) -> bool:
    """Start reporting for this process; ``False`` when it is not switched on."""
    if not settings.sentry_dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.types import DataCollectionUserOptions

    collected: DataCollectionUserOptions = {
        "user_info": False,
        "cookies": {"mode": "off"},
        "http_headers": {"request": {"mode": "off"}},
        "http_bodies": [],
        "url_query_params": {"mode": "off"},
        "database_query_data": False,
        "queues": False,
        "stack_frame_variables": False,
    }
    # Most of our errors are caught and written with ``logger.exception``; those count too.
    logged = LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None)
    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.environment.value,
        release=settings.release or None,
        server_name=service,
        before_send=scrub,
        before_send_log=_nothing,
        before_send_metric=_nothing,
        before_send_span=_nothing,
        data_collection=collected,
        integrations=[logged],
        auto_session_tracking=False,
        trace_propagation_targets=[],  # no Sentry headers on calls to the AI providers
        max_request_body_size="never",
        max_breadcrumbs=0,
        traces_sample_rate=None,
    )
    logger.info("Unexpected errors are reported to Sentry (%s)", service)
    return True
