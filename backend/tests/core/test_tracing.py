"""Traces say where the time went, never what a requirement says (ADR-61, NFR-08, NFR-14)."""

import json
import logging
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from celery import Celery
from celery.app.trace import build_tracer
from celery.signals import before_task_publish
from fastapi import APIRouter, HTTPException
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from sqlalchemy import create_engine, text

import app.core.celery_app  # noqa: F401 — connects the signals
from app.classification import llm_client
from app.core import tracing
from app.core.config import get_settings
from app.core.logging import JsonFormatter, RequestIdFilter
from app.main import create_app

SECRET = "The vault code is 4711"  # noqa: S105 — stands for requirement text


class Recorded:
    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()

    def all(self) -> list[ReadableSpan]:
        return list(self.exporter.get_finished_spans())

    def named(self, name: str) -> ReadableSpan:
        (found,) = [span for span in self.all() if span.name == name]
        return found


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> Recorded:
    recorded = Recorded()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(recorded.exporter))
    monkeypatch.setattr(tracing, "_tracer", provider.get_tracer("app"))
    # Also what a library finds that traces by itself, as FastAPI does.
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    return recorded


@pytest.fixture
def traced_api(monkeypatch: pytest.MonkeyPatch, spans: Recorded) -> Iterator[TestClient]:
    monkeypatch.setattr("app.main.configure_tracing", lambda settings, service: True)
    api = create_app()
    engine = create_engine("sqlite://")
    tracing.trace_queries(engine)
    router = APIRouter()

    @router.get("/things/{thing_id}")
    def read(thing_id: str, q: str = "") -> dict[str, str]:
        with engine.connect() as conn:
            conn.execute(text("SELECT :word AS word").bindparams(word=q))
        if thing_id == "broken":
            raise RuntimeError(SECRET)
        if thing_id == "missing":
            raise HTTPException(404)
        return {"id": thing_id}

    api.include_router(router)
    with TestClient(api, raise_server_exceptions=False) as client:
        yield client


def test_nothing_is_sent_unless_a_collector_is_named() -> None:
    assert get_settings().otel_exporter_otlp_endpoint == ""
    assert tracing.configure_tracing(get_settings(), service="api") is False
    names = [getattr(m.cls, "__name__", "") for m in create_app().user_middleware]
    assert "TracingMiddleware" not in names


def test_a_request_and_its_query_are_one_trace(traced_api: TestClient, spans: Recorded) -> None:
    traced_api.get(f"/things/17?q={SECRET}", headers={"X-Request-ID": "req-12345678"})
    request, query = spans.named("GET /things/{thing_id}"), spans.named("SQL SELECT")
    assert request.attributes == {
        "http.request.method": "GET",
        "http.route": "/things/{thing_id}",
        "http.response.status_code": 200,
        "app.request_id": "req-12345678",
    }
    assert query.parent is not None and request.context is not None
    assert query.parent.span_id == request.context.span_id
    assert (query.attributes or {})["db.query.text"] == "SELECT ? AS word"


def test_no_content_and_no_ids_leave(traced_api: TestClient, spans: Recorded) -> None:
    traced_api.get(f"/things/broken?q={SECRET}", headers={"Authorization": f"Bearer {SECRET}"})
    traced_api.get("/wp-admin-4711")
    sent = "".join(span.to_json() for span in spans.all())
    assert "4711" not in sent and "broken" not in sent
    assert all(not span.events for span in spans.all())  # an exception's message is an event


def test_only_our_own_errors_count_as_failed(traced_api: TestClient, spans: Recorded) -> None:
    traced_api.get("/things/missing")
    traced_api.get("/things/broken")
    missing, broken = [s for s in spans.all() if s.name.startswith("GET")]
    assert missing.status.status_code is StatusCode.UNSET
    assert broken.status.status_code is StatusCode.ERROR


def test_a_client_cannot_choose_its_trace_and_probes_leave_none(
    traced_api: TestClient, spans: Recorded
) -> None:
    theirs = "4bf92f3577b34da6a3ce929d0e0e4736"
    traced_api.get("/things/1", headers={"traceparent": f"00-{theirs}-00f067aa0ba902b7-01"})
    traced_api.get("/health")
    request = spans.named("GET /things/{thing_id}")
    assert request.parent is None
    assert request.context is not None and f"{request.context.trace_id:032x}" != theirs
    assert len(spans.all()) == 2  # that request and its query


def test_a_failed_query_ends_its_span(spans: Recorded) -> None:
    engine = create_engine("sqlite://")
    tracing.trace_queries(engine)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        assert spans.all() == []  # nothing is being traced
        with tracing.span("step"), pytest.raises(Exception, match="no such table"):
            conn.execute(text(f"SELECT * FROM nowhere WHERE a = '{1}'"))
    assert spans.named("SQL SELECT").status.status_code is StatusCode.ERROR


def test_a_task_goes_on_with_the_trace_that_caused_it(spans: Recorded) -> None:
    """Through a Celery message, as in the worker, which is another process."""
    app = Celery("tracing", broker="memory://", set_as_current=False)

    @app.task(name="tests.step")
    def step(fail: bool) -> None:
        with tracing.span("inside"):
            if fail:
                raise ValueError(SECRET)

    message: dict[str, object] = {}

    def keep(headers: dict[str, object] | None = None, **_: object) -> None:
        message.update(headers or {})

    before_task_publish.connect(keep)
    try:
        with tracing.span("request"):
            app.send_task("tests.step")
    finally:
        before_task_publish.disconnect(keep)

    run = build_tracer("tests.step", step, app=app)
    run("id-1", [False], {}, message)
    request, task, inside = (spans.named(n) for n in ("request", "task tests.step", "inside"))
    assert request.context is not None and task.context is not None
    assert task.parent is not None and task.parent.span_id == request.context.span_id
    assert inside.parent is not None and inside.parent.span_id == task.context.span_id

    spans.exporter.clear()
    run("id-2", [True], {}, {})
    failed = spans.named("task tests.step")
    assert failed.parent is None and failed.status.status_code is StatusCode.ERROR
    assert SECRET not in "".join(span.to_json() for span in spans.all())


def test_the_provider_call_has_a_span_without_the_prompt(
    spans: Recorded, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="{}"))],
        usage=None,
    )
    transport = llm_client.GroqTransport(api_key="gsk-none", model="some-model")
    completions = SimpleNamespace(create=lambda **_: answer)
    chat = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(transport, "_client", chat)
    assert transport.send(SECRET, SECRET) == "{}"
    call = spans.named("ai groq")
    assert call.attributes == {"gen_ai.request.model": "some-model"}


def test_log_lines_name_their_trace_and_their_numbers(spans: Recorded) -> None:
    record = logging.LogRecord("app.access", logging.INFO, __file__, 1, "GET /x", (), None)
    record.fields = {"status": 200, "duration_ms": 12.5, "level": "not ours to change"}
    with tracing.span("request") as current:
        RequestIdFilter().filter(record)
    line = json.loads(JsonFormatter().format(record))
    assert line["trace_id"] == f"{current.get_span_context().trace_id:032x}"
    assert (line["status"], line["duration_ms"], line["level"]) == (200, 12.5, "INFO")

    plain = logging.LogRecord("app", logging.INFO, __file__, 1, "hello", (), None)
    RequestIdFilter().filter(plain)
    assert "trace_id" not in json.loads(JsonFormatter().format(plain))
