"""``GET /metrics`` for Prometheus (Parth — NFR-08, ADR-45). Off unless ``METRICS_ENABLED`` is set.

It has no sign-in because Prometheus reads it inside the Docker network; the web server does not
pass the path on. A request that did come through a proxy is refused here too, so a new proxy rule
cannot publish it by accident."""

import os

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.multiprocess import MultiProcessCollector

from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.metrics import REGISTRY
from app.services.monitoring import WorkCollector

router = APIRouter()
WORK = WorkCollector()
REGISTRY.register(WORK)


def _all_processes() -> CollectorRegistry:
    """What every API process counted, when they share a folder; else this process's registry."""
    if not os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        return REGISTRY
    registry = CollectorRegistry()
    MultiProcessCollector(registry)
    registry.register(WORK)
    return registry


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    if not get_settings().metrics_enabled or "x-forwarded-for" in request.headers:
        raise NotFoundError("Not Found")
    return Response(generate_latest(_all_processes()), media_type=CONTENT_TYPE_LATEST)
