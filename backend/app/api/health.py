"""Liveness and readiness probes (Role 5).

* ``/health``        — the process is up. Used by orchestrator *liveness* checks; touches nothing.
* ``/health/ready``  — dependencies (PostgreSQL, Redis) answer. Used by deploy/readiness checks
                       and the docker-compose smoke test. Returns 503 when degraded.
* ``/health/ready?require=worker,embeddings`` — also a running worker and a usable embedding model
                       (ADR-40). A release waits for these (``scripts/deploy/release.sh``); the
                       plain probe does not, because the API is still useful without them.
"""

import logging
from typing import Annotated

import redis
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_engine
from app.core.errors import BadRequestError
from app.services.system_status import Component, State, snapshot

logger = logging.getLogger(__name__)

REQUIRABLE = {"worker": Component.EXTRACTION, "embeddings": Component.EMBEDDINGS}

router = APIRouter(tags=["health"])


@router.get("/health")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


def _check_database() -> bool:
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.exception("Readiness: database check failed")
        return False


def _check_redis() -> bool:
    client = redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2
    )
    try:
        return bool(client.ping())
    except Exception:
        logger.exception("Readiness: redis check failed")
        return False
    finally:
        client.close()


@router.get("/health/ready")
def readiness(
    require: Annotated[
        str, Query(max_length=100, description="Also check `worker` and/or `embeddings`")
    ] = "",
) -> JSONResponse:
    results = {"database": _check_database(), "redis": _check_redis()}
    wanted = [name.strip() for name in require.split(",") if name.strip()]
    if unknown := [name for name in wanted if name not in REQUIRABLE]:
        raise BadRequestError(f"Cannot require {unknown[0]!r}; use worker or embeddings")
    if wanted:
        states = {part.component: part.state for part in snapshot(database_ok=results["database"])}
        for name in wanted:
            results[name] = states[REQUIRABLE[name]] is State.OPERATIONAL
    checks = {name: "ok" if fine else "error" for name, fine in results.items()}
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "degraded", "checks": checks},
    )
