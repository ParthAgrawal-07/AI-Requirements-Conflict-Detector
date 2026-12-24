"""Request metrics and the request ID that travels with background tasks (NFR-08, ADR-45)."""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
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


def test_several_api_processes_are_added_up(tmp_path: Path) -> None:
    """Prometheus reaches one process at random, so each must answer for all (ADR-47)."""
    count = (
        "from app.core.metrics import REQUESTS, LIVE_CONNECTIONS as live\n"
        "REQUESTS.labels('GET', '/x', '200').observe(0.1); live.inc()\n"
    )
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    read = (
        "from prometheus_client import generate_latest\n"
        "from app.api.metrics import WORK, _all_processes\n"
        "WORK.collect = lambda: []\n"
        "print(generate_latest(_all_processes()).decode())"
    )
    both = [subprocess.Popen([sys.executable, "-c", f"{count}input()"], env=env,  # noqa: S603
                             stdin=subprocess.PIPE) for _ in range(2)]  # fmt: skip
    for process in both:
        process.communicate(b"\n", timeout=60)
    text = subprocess.run(  # noqa: S603
        [sys.executable, "-c", read], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert (
        'rcd_http_request_duration_seconds_count{method="GET",route="/x",status="200"} 2.0' in text
    )
