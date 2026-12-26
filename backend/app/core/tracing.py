"""Where the time of one request went (Parth — NFR-08, NFR-14, ADR-61), when
``OTEL_EXPORTER_OTLP_ENDPOINT`` is set.

A trace starts with an API request and holds a span for the request, each SQL statement, each call
to the AI provider, and each background task it caused, also in another process. They go to any
OpenTelemetry collector; ``docker-compose.monitoring.yml`` runs Grafana Tempo.

**No content.** These are our own spans and not the ready-made instrumentations, because those
record addresses with their search words, Redis keys and exception messages. Attributes are route
templates, status codes, SQL with placeholders, task and model names, and the request ID.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import context, propagate, trace
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from sqlalchemy import Engine, event
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.logging import request_id_var

logger = logging.getLogger(__name__)

_tracer = trace.get_tracer("app")
_QUIET = ("/health", "/metrics")
_STATEMENT_CHARS = 1000
_SPAN = "trace_span"
_TOKEN = "trace_token"  # noqa: S105 — the name of an attribute


def configure_tracing(settings: Settings, *, service: str) -> bool:
    """Start tracing for this process; ``False`` when it is not switched on. A worker calls it in
    each child: the thread that sends the spans does not survive a fork."""
    if not settings.otel_exporter_otlp_endpoint:
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBasedTraceIdRatio

    provider = TracerProvider(
        sampler=ParentBasedTraceIdRatio(settings.trace_sample_ratio),
        resource=Resource.create(
            {
                "service.name": f"coherespace-{service}",
                "service.version": settings.release or "unknown",
                "deployment.environment.name": settings.environment.value,
            }
        ),
    )
    endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces"
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint, timeout=5)))
    trace.set_tracer_provider(provider)
    logger.info("Traces are sent to the collector (%s)", service)
    return True


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL, **attributes: str | int) -> Iterator[Span]:
    """One step. An exception marks it as failed by its type; its message is never recorded."""
    with _tracer.start_as_current_span(
        name,
        kind=kind,
        attributes={key.replace("__", "."): value for key, value in attributes.items()},
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        try:
            yield current
        except BaseException as error:
            _failed(current, type(error).__name__)
            raise


def _failed(current: Span, why: str) -> None:
    current.set_attribute("error.type", why)
    current.set_status(Status(StatusCode.ERROR))


# ── API requests ─────────────────────────────────────────────────────────────
class TracingMiddleware:
    """A span per HTTP request (pure ASGI). A ``traceparent`` a client sends is ignored: a browser
    must not decide what we record, or join its requests to somebody else's trace."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(_QUIET):
            await self.app(scope, receive, send)
            return
        method = scope["method"]
        with span(method, SpanKind.SERVER, http__request__method=method) as current:

            async def watch(message: Message) -> None:
                if message["type"] == "http.response.start":
                    status = message["status"]
                    current.set_attribute("http.response.status_code", status)
                    if status >= 500:
                        _failed(current, str(status))
                await send(message)

            try:
                await self.app(scope, receive, watch)
            finally:
                # Known once the router has run. A path nobody serves is not recorded.
                route = getattr(scope.get("route"), "path", None)
                if route is not None:
                    current.update_name(f"{method} {route}")
                    current.set_attribute("http.route", route)
                request_id = scope.get("state", {}).get("request_id")
                if request_id:
                    current.set_attribute("app.request_id", request_id)


# ── SQL ──────────────────────────────────────────────────────────────────────
def trace_queries(engine: Engine) -> None:
    """A span per statement of a request or task that is being traced. Values are bound parameters:
    the text holds placeholders only."""

    @event.listens_for(engine, "before_cursor_execute")
    def _started(
        conn: Any, cursor: Any, statement: str, parameters: Any, execution: Any, many: bool
    ) -> None:
        if not trace.get_current_span().is_recording():
            return
        words = statement.split(None, 1)
        execution._trace_span = _tracer.start_span(
            f"SQL {words[0].upper() if words else '?'}",
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "postgresql",
                "db.query.text": " ".join(statement.split())[:_STATEMENT_CHARS],
            },
        )

    @event.listens_for(engine, "after_cursor_execute")
    def _finished(
        conn: Any, cursor: Any, statement: str, parameters: Any, execution: Any, many: bool
    ) -> None:
        current = getattr(execution, "_trace_span", None)
        if current is not None:
            current.end()

    @event.listens_for(engine, "handle_error")
    def _broke(error: Any) -> None:
        current = getattr(error.execution_context, "_trace_span", None)
        if current is not None:
            _failed(current, type(error.original_exception).__name__)
            current.end()


# ── Background tasks ─────────────────────────────────────────────────────────
def send_trace(headers: dict[str, Any]) -> None:
    """The task that is being queued belongs to the running request or task."""
    propagate.inject(headers)


def task_started(task: Any, headers: dict[str, Any]) -> None:
    parent = propagate.extract({k: v for k, v in headers.items() if isinstance(v, str)})
    current = _tracer.start_span(
        f"task {getattr(task, 'name', '?')}",
        context=parent,
        kind=SpanKind.CONSUMER,
        attributes={"app.request_id": request_id_var.get() or "-"},
    )
    setattr(task.request, _SPAN, current)
    setattr(task.request, _TOKEN, context.attach(trace.set_span_in_context(current)))


def task_finished(task: Any, state: str | None) -> None:
    current: Span | None = getattr(task.request, _SPAN, None)
    if current is None:
        return
    if state == "FAILURE":
        _failed(current, "task_failed")
    elif state:
        current.set_attribute("app.task_state", state)
    current.end()
    context.detach(getattr(task.request, _TOKEN))
    delattr(task.request, _SPAN)
