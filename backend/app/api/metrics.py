"""``GET /metrics`` for Prometheus (Parth — NFR-08, ADR-45). Off unless ``METRICS_ENABLED`` is set.

It has no sign-in because Prometheus reads it inside the Docker network; the web server does not
pass the path on. A request that did come through a proxy is refused here too, so a new proxy rule
cannot publish it by accident."""

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.metrics import REGISTRY
from app.services.monitoring import WorkCollector

router = APIRouter()
REGISTRY.register(WorkCollector())


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    if not get_settings().metrics_enabled or "x-forwarded-for" in request.headers:
        raise NotFoundError("Not Found")
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
