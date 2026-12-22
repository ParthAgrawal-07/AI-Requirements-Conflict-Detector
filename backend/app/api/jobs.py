"""Background job routes (Parth — US-03, ADR-39): what is waiting or gave up, and starting it again.

For the people who run a project (``project.manage``). ``GET …/jobs?status=failed`` is the
failed-job queue.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, requires
from app.core.errors import NotFoundError
from app.models import JobStatus
from app.schemas.common import ErrorResponse, Page
from app.schemas.jobs import JobRead
from app.services import jobs as job_service
from app.services import projects as project_service
from app.services.access import AccessContext

router = APIRouter(tags=["jobs"])


@router.get(
    "/projects/{project_id}/jobs",
    response_model=Page[JobRead],
    summary="The project's background jobs, latest change first (filter by status)",
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_jobs(
    project_id: uuid.UUID,
    ctx: Annotated[AccessContext, requires("project.manage")],
    db: DbSession,
    status: Annotated[JobStatus | None, Query(description="Filter by status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[JobRead]:
    rows, total = job_service.list_jobs(db, project_id, status=status, limit=limit, offset=offset)
    return Page[JobRead](
        items=[JobRead.from_model(job) for job in rows], total=total, limit=limit, offset=offset
    )


@router.post(
    "/projects/{project_id}/jobs/{job_id}/retry",
    status_code=202,
    response_model=JobRead,
    summary="Start a failed background job again",
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse, "description": "The job has not failed (`job_not_failed`)"},
    },
)
def retry_job(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    ctx: Annotated[AccessContext, requires("project.manage")],
    db: DbSession,
) -> JobRead:
    project = project_service.get_project(db, project_id)
    if project is None:  # cannot happen after the access check; defensive
        raise NotFoundError("Project not found")
    job = job_service.retry_failed(db, project=project, job_id=job_id, actor=ctx.user)
    return JobRead.from_model(job)
