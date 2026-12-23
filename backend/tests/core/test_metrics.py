"""Request metrics and the request ID that travels with background tasks (NFR-08, ADR-45)."""

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from celery import Celery
from celery.app.trace import build_tracer
from celery.signals import before_task_publish
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core import celery_app as celery_module
from app.core.logging import request_id_var
from app.core.metrics import REQUESTS, UNMATCHED, MetricsMiddleware


@pytest.fixture
def requests() -> Iterator[TestClient]:
    app = FastAPI()
    app.add_middleware(MetricsMiddleware)

    @app.get("/things/{thing_id}")
    def thing(thing_id: str) -> str:
        if thing_id == "broken":
            raise RuntimeError("boom")
        if thing_id == "gone":
            raise HTTPException(404)
        return thing_id

    @app.get("/health")
    def health() -> str:
        return "ok"

    REQUESTS.clear()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    REQUESTS.clear()


def _counts() -> dict[tuple[str, ...], float]:
    (family,) = REQUESTS.collect()
    return {
        (s.labels["method"], s.labels["route"], s.labels["status"]): s.value
        for s in family.samples
        if s.name.endswith("_count")
    }


def test_requests_are_counted_by_route_template_never_by_path(requests: TestClient) -> None:
    for path in ("/things/REQ-014", "/things/REQ-015", "/things/gone", "/things/broken"):
        requests.get(path)

    route = "/things/{thing_id}"
    assert _counts() == {
        ("GET", route, "200"): 2,
        ("GET", route, "404"): 1,
        ("GET", route, "500"): 1,
    }


def test_unknown_paths_are_one_series_and_probes_are_none(requests: TestClient) -> None:
    for path in ("/wp-admin", "/.env", "/health"):
        requests.get(path)
    assert _counts() == {("any", UNMATCHED, "404"): 2}


def test_a_task_logs_under_the_request_that_caused_it() -> None:
    headers: dict[str, object] = {}
    token = request_id_var.set("req-12345678")
    try:
        celery_module._send_request_id(headers=headers)
    finally:
        request_id_var.reset(token)
    assert headers == {"request_id": "req-12345678"}

    task = SimpleNamespace(request=SimpleNamespace(headers=None, request_id="req-12345678"))
    celery_module._take_request_id(task=task, task_id="t1")
    assert request_id_var.get() == "req-12345678"
    celery_module._drop_request_id()
    assert request_id_var.get() is None

    alone = SimpleNamespace(request=SimpleNamespace(headers=None))  # sent by the clock
    celery_module._take_request_id(task=alone, task_id="t2")
    assert request_id_var.get() == "t2"
    celery_module._drop_request_id()


def test_the_request_id_really_reaches_a_task() -> None:
    """Through a Celery message, not only through our two functions."""
    seen: list[str | None] = []
    app = Celery("request-id", broker="memory://", set_as_current=False)

    @app.task(name="tests.see_request_id")
    def see() -> None:
        seen.append(request_id_var.get())

    message: dict[str, object] = {}

    def keep(headers: dict[str, object] | None = None, **_: object) -> None:
        message.update(headers or {})

    before_task_publish.connect(keep)
    token = request_id_var.set("req-abcdefgh")
    try:
        app.send_task("tests.see_request_id")
    finally:
        request_id_var.reset(token)
        before_task_publish.disconnect(keep)

    build_tracer("tests.see_request_id", see, app=app)("id-1", [], {}, message)
    assert seen == ["req-abcdefgh"]
    assert request_id_var.get() is None
