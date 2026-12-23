"""Review Center routes (US-10, ADR-46): progress, assignment and dismissing several at once."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbSession, requires
from app.schemas.common import ErrorResponse
from app.schemas.findings import FindingRead
from app.services import findings as finding_service
from app.services import review_center
from app.services.access import AccessContext
from app.services.review_state import MIN_REASON

router = APIRouter(tags=["findings"])
MAX_BATCH = 50


class ReviewProgress(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total: int
    waiting: int
    waiting_for_me: int
    overdue: int


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_id: uuid.UUID | None
    due_on: date | None


class DismissSeveral(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    finding_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BATCH)
    reason: str = Field(min_length=MIN_REASON, max_length=2000)


class SkippedRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    finding_id: uuid.UUID
    code: str
    message: str


class DismissedSeveral(BaseModel):
    dismissed: list[uuid.UUID]
    skipped: list[SkippedRead]


@router.get(
    "/projects/{project_id}/findings/review-progress",
    response_model=ReviewProgress,
    summary="How many findings wait for a decision, for me, or past their day",
    responses={404: {"model": ErrorResponse}},
)
def get_progress(
    project_id: uuid.UUID, ctx: Annotated[AccessContext, requires("view")], db: DbSession
) -> ReviewProgress:
    return ReviewProgress.model_validate(review_center.progress(db, project_id, ctx.user.id))


@router.put(
    "/findings/{finding_id}/assignment",
    response_model=FindingRead,
    summary="Name who reviews a finding, and by when",
    responses={
        400: {"model": ErrorResponse, "description": "This person may not decide it"},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse, "description": "Already closed"},
    },
)
def set_assignment(
    finding_id: uuid.UUID,
    body: Assignment,
    ctx: Annotated[AccessContext, requires("finding.review", allow_protected_only=True)],
    db: DbSession,
) -> FindingRead:
    review_center.assign(db, ctx, finding_id, body.reviewer_id, body.due_on)
    return FindingRead.from_view(
        finding_service.get_finding(db, finding_id, ctx.user, ctx.workspace_id)
    )


@router.post(
    "/projects/{project_id}/findings/dismiss",
    response_model=DismissedSeveral,
    summary="Dismiss several open findings with one reason; what you may not dismiss is skipped",
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def dismiss_several(
    project_id: uuid.UUID,
    body: DismissSeveral,
    ctx: Annotated[AccessContext, requires("finding.review", allow_protected_only=True)],
    db: DbSession,
) -> DismissedSeveral:
    dismissed, skipped = review_center.dismiss(db, ctx, body.finding_ids, body.reason)
    return DismissedSeveral(
        dismissed=dismissed, skipped=[SkippedRead.model_validate(s) for s in skipped]
    )
