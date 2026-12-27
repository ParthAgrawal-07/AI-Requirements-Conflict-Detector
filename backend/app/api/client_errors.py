"""Crashes of the web app (Parth — NFR-08, NFR-14, ADR-68).

``POST /client-errors`` is public: signing in can crash too. It writes one line to the log and, with
``SENTRY_DSN``, an event to Sentry. Nothing is stored. The patterns in ``app/schemas/client_errors.py``
keep out everything but where in our code it happened.
"""

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.core.auth import public_route
from app.core.error_reporting import report_browser_error
from app.core.rate_limit import RateLimiter, client_ip, enforce, get_rate_limiter
from app.schemas.client_errors import ClientErrorReport

logger = logging.getLogger(__name__)

REPORTS_PER_MINUTE = 30
_ID = re.compile(r"(?<=/)(?:\d+|[0-9a-f]{8}-[0-9a-f-]{27})(?=/|\Z)", re.IGNORECASE)

router = APIRouter(prefix="/client-errors", tags=["client errors"])


@router.post(
    "",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(public_route)],
    summary="The web app reports that it crashed",
)
def report_client_error(
    body: ClientErrorReport,
    request: Request,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> None:
    enforce(limiter, f"client-error:ip:{client_ip(request)}", limit=REPORTS_PER_MINUTE)
    page = _ID.sub(":id", body.page)
    stack = " < ".join(
        f"{frame.function or '?'} {frame.file.removeprefix('/assets/')}:{frame.line}:{frame.column}"
        for frame in body.frames
    )
    logger.error("Web app: %s (%s) on %s at %s", body.type, body.kind, page, stack or "unknown")
    report_browser_error(
        body.type,
        page,
        [
            {
                "filename": frame.file,
                "function": frame.function or "?",
                "lineno": frame.line,
                "colno": frame.column,
                "in_app": True,
            }
            for frame in body.frames
        ],
    )
