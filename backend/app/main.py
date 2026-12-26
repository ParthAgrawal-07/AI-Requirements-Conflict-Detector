"""FastAPI application entrypoint (Role 5 — Backend API & Orchestration)."""

import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api import auth, health, metrics
from app.api.router import api_router
from app.core.config import Environment, get_settings
from app.core.database import get_engine, limit_statements
from app.core.error_reporting import configure_error_reporting
from app.core.errors import install_exception_handlers
from app.core.idempotency import (
    IDEMPOTENCY_HEADER,
    REPLAYED_HEADER,
    IdempotencyMiddleware,
    install_replay_handler,
)
from app.core.logging import configure_logging
from app.core.metrics import MetricsMiddleware
from app.core.middleware import (
    REQUEST_ID_HEADER,
    BodyLimit,
    MaxBodySizeMiddleware,
    RequestContextMiddleware,
)
from app.core.tracing import TracingMiddleware, configure_tracing
from app.realtime import gateway
from app.services.documents import too_large_message

logger = logging.getLogger(__name__)

# multipart framing (boundaries, part headers) on top of the file itself
MULTIPART_OVERHEAD_BYTES = 64 * 1024
# Uploads go to /api/v1/projects/{project_id}/documents (US-01).
UPLOAD_PATH = ("POST", re.compile(r"/api/v1/projects/[^/]+/documents"))
# Every other body is JSON or a small form. The largest legitimate one (an SRS section, a long
# requirement with its criteria) is a few hundred KiB; this only stops memory exhaustion.
MAX_JSON_BODY_BYTES = 2 * 1024 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info("API starting (environment=%s)", settings.environment.value)
    yield
    get_engine().dispose()
    logger.info("API stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    configure_error_reporting(settings, service="api")
    limit_statements(settings.api_statement_timeout_seconds)

    app = FastAPI(
        title="CohereSpace API",
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs are handy in development but are attack surface in production.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
        # FastAPI traces requests by itself as soon as a collector is set up, with the search words
        # of the address and with exception messages. Ours leave those out (app/core/tracing.py).
        telemetry={"tracing": False, "metrics": False, "logs": False},
    )

    app.add_middleware(IdempotencyMiddleware)  # innermost: it keeps the answer uncompressed
    # Middleware order: the last one added is outermost. The body-size guard is added first so
    # it sits *inside* CORS — its 413 responses still carry CORS headers and stay readable by
    # the browser — and request-id/logging (added last) wraps everything.
    # JSON compresses ~10x: the 500-node map snapshot goes from ~640 KiB to ~50 KiB on the wire.
    # Small answers (tokens, errors) stay uncompressed; a route that already compressed its body
    # (the cached map snapshot) is passed through untouched.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(
        MaxBodySizeMiddleware,
        limits={
            UPLOAD_PATH: BodyLimit(
                max_bytes=settings.max_upload_size_bytes + MULTIPART_OVERHEAD_BYTES,
                message=too_large_message(settings.max_upload_size_mb),
            )
        },
        default=BodyLimit(max_bytes=MAX_JSON_BODY_BYTES, message="The request body is too large."),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            REQUEST_ID_HEADER,
            auth.CSRF_HEADER,
            IDEMPOTENCY_HEADER,
        ],
        expose_headers=[REQUEST_ID_HEADER, "Retry-After", REPLAYED_HEADER],
        # Only for the refresh cookie (US-19): it is HttpOnly and scoped to /api/v1/auth, and every
        # other route authenticates with the bearer header. Origins are always explicit here (`*`
        # is refused outside development), which credentialed CORS requires.
        allow_credentials=True,
    )
    app.add_middleware(
        RequestContextMiddleware,
        hsts=settings.environment in (Environment.STAGING, Environment.PRODUCTION),
    )
    app.add_middleware(MetricsMiddleware)  # outside the others: the time a client waits for
    if configure_tracing(settings, service="api"):
        app.add_middleware(TracingMiddleware)

    install_exception_handlers(app)
    install_replay_handler(app)
    app.include_router(health.router)
    app.include_router(metrics.router)
    app.include_router(api_router)
    app.include_router(gateway.router)  # /ws — authenticates in its first frame
    return app


app = create_app()
