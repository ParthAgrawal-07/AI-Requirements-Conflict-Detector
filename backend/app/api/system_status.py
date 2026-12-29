"""System status route (Parth — NFR-08, ADR-40): which parts of the service work right now.

For the people who run a project (``project.manage``), next to its failed jobs. Monitoring uses
``/health/ready?require=worker,embeddings`` instead.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter

from app.api.deps import DbSession, requires
from app.schemas.common import ErrorResponse
from app.schemas.system_status import ComponentRead, SystemStatusRead
from app.services.access import AccessContext
from app.services.system_status import audit_status, backup_status, snapshot

router = APIRouter(tags=["system status"])


@router.get(
    "/projects/{project_id}/system-status",
    response_model=SystemStatusRead,
    summary="What works right now: API, database, queue, extraction, embeddings, AI and rules",
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def system_status(
    project_id: uuid.UUID,
    ctx: Annotated[AccessContext, requires("project.manage")],
    db: DbSession,
) -> SystemStatusRead:
    # The access check just read the database, so it answers.
    return SystemStatusRead(
        checked_at=datetime.now(UTC),
        components=[
            ComponentRead(
                component=part.component,
                state=part.state,
                detail=part.detail,
                reported_at=part.reported_at,
            )
            for part in [*snapshot(database_ok=True), backup_status(db), audit_status()]
        ],
    )
