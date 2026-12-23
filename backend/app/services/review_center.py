"""The Review Center (US-10, ADR-46): progress, who reviews what by when, and dismissing several
false alarms with one reason.

A batch is a loop over :func:`app.services.review_state.review`: every finding keeps its own
permission check, protected-requirement guard, decision-owner rule, ``finding_reviews`` row, audit
entry and map update. What the caller may not dismiss is skipped and named, never forced.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.models import AuditAction, AuditLog, Finding, FindingStatus, Project, User
from app.notifications import hooks
from app.services import review_state
from app.services.access import AccessContext, Scope, build_access_context


@dataclass(frozen=True)
class Progress:
    total: int
    waiting: int
    waiting_for_me: int
    overdue: int


@dataclass(frozen=True)
class Skipped:
    finding_id: uuid.UUID
    code: str
    message: str


def progress(db: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> Progress:
    """Current findings and how many nobody has decided yet. Superseded ones do not count."""
    waiting = Finding.status == FindingStatus.FLAGGED
    today = datetime.now(UTC).date()
    row = db.execute(
        select(
            func.count(Finding.id),
            func.count(Finding.id).filter(waiting),
            func.count(Finding.id).filter(waiting, Finding.reviewer_id == user_id),
            func.count(Finding.id).filter(waiting, Finding.review_due_on < today),
        ).where(Finding.project_id == project_id, ~Finding.is_stale)
    ).one()
    return Progress(*row)


def assign(
    db: Session,
    ctx: AccessContext,
    finding_id: uuid.UUID,
    reviewer_id: uuid.UUID | None,
    due_on: date | None,
) -> None:
    """Name the reviewer and the day. The reviewer must be allowed to decide this finding, or the
    assignment would be a dead end; they hear about it once."""
    finding = db.scalar(
        select(Finding)
        .join(Project, Project.id == Finding.project_id)
        .where(Finding.id == finding_id, Project.workspace_id == ctx.workspace_id)
        .with_for_update(of=Finding)
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    requirements = review_state.involved_requirements(db, finding)
    protected = any(r.is_protected for r in requirements)
    if not review_state.may_review(ctx, protected=protected):
        raise ForbiddenError("You do not have permission to review this finding")
    if finding.is_stale or finding.status not in review_state.LIVE:
        raise ConflictError("This finding is already closed", code="finding_closed")
    is_new = reviewer_id is not None and reviewer_id != finding.reviewer_id
    if is_new and not _can_decide(db, ctx, finding, reviewer_id, protected=protected):
        raise BadRequestError(
            "This person may not decide this finding", code="reviewer_not_allowed"
        )
    finding.reviewer_id = reviewer_id
    finding.review_due_on = due_on
    db.add(
        AuditLog(
            workspace_id=ctx.workspace_id,
            actor_id=ctx.user.id,
            finding_id=finding.id,
            action=AuditAction.REVIEWER_ASSIGNED,
            details={
                "reviewer_id": str(reviewer_id) if reviewer_id else None,
                "due_on": due_on.isoformat() if due_on else None,
            },
        )
    )
    db.commit()
    if is_new:
        labels = sorted(r.source_req_id for r in requirements if r.source_req_id)
        hooks.review_requested(db, finding, labels, reviewer_id, actor_id=ctx.user.id)


def _can_decide(
    db: Session,
    ctx: AccessContext,
    finding: Finding,
    reviewer_id: uuid.UUID | None,
    *,
    protected: bool,
) -> bool:
    person = db.get(User, reviewer_id) if reviewer_id else None
    if person is None:
        return False
    try:
        theirs = build_access_context(db, person, Scope(ctx.workspace_id, finding.project_id))
    except AppError:  # not a member
        return False
    return review_state.may_review(theirs, protected=protected)


def dismiss(
    db: Session, ctx: AccessContext, finding_ids: list[uuid.UUID], reason: str
) -> tuple[list[uuid.UUID], list[Skipped]]:
    """Dismiss each open finding with the same reason; the others are left as they are."""
    done: list[uuid.UUID] = []
    skipped: list[Skipped] = []
    for finding_id in dict.fromkeys(finding_ids):
        try:
            # Decided since the page was loaded: a batch never overrules somebody.
            review_state.review(db, ctx, finding_id, "dismiss", reason=reason, only_undecided=True)
        except AppError as error:
            db.rollback()
            skipped.append(Skipped(finding_id, error.code, error.message))
        else:
            done.append(finding_id)
    if not done and {s.code for s in skipped} == {ForbiddenError.code}:
        raise ForbiddenError(skipped[0].message)  # nothing here was theirs to decide
    return done, skipped
