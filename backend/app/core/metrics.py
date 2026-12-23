"""What this API process counts about itself (Parth — NFR-08, ADR-45).

Only what no table knows: request times, open live connections. Everything about the work (jobs,
analyses, AI calls) is read from the database when Prometheus asks, see
``app.services.monitoring``: workers are many processes and need no metrics port of their own.

Labels are route templates, methods and status codes. Never a path, an ID, a name or any text a
person wrote: those would put customer content into telemetry and make one series per requirement.

With several API processes (``WEB_CONCURRENCY``) Prometheus reaches one of them at random. When
``PROMETHEUS_MULTIPROC_DIR`` is set, as docker-compose.monitoring.yml does, they count into shared
files there and :func:`app.api.metrics.metrics` adds them up.
"""

import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REGISTRY = CollectorRegistry(auto_describe=True)

REQUESTS = Histogram(
    "rcd_http_request_duration_seconds",
    "Time to answer an API request, by route template.",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2, 5, 10, 30),
    registry=REGISTRY,
)
LIVE_CONNECTIONS = Gauge(
    "rcd_live_connections",
    "Open WebSocket connections of signed-in people.",
    registry=REGISTRY,
    multiprocess_mode="livesum",
)
LIVE_CONNECTIONS_OPENED = Counter(
    "rcd_live_connections_opened",
    "WebSocket connections opened; far more than people means they keep reconnecting.",
    registry=REGISTRY,
)

_QUIET = ("/health", "/metrics")
UNMATCHED = "unmatched"


class MetricsMiddleware:
    """Times every HTTP request (pure ASGI, so a streamed answer is timed to its last byte)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(_QUIET):
            await self.app(scope, receive, send)
            return
        status = 500  # nothing was sent: the server failed
        started = time.perf_counter()

        async def watch(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, watch)
        finally:
            # The router puts the matched route into the scope. A path nobody serves is one label,
            # or a scanner trying addresses would fill the memory with series.
            route = getattr(scope.get("route"), "path", UNMATCHED)
            method = scope["method"] if route != UNMATCHED else "any"
            REQUESTS.labels(method, route, str(status)).observe(time.perf_counter() - started)
