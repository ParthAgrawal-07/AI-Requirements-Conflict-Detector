"""What needs the signed-in person first in a project (US-13, ADR-48).

Each entry is work somebody can do now, most urgent first, and is left out when there is none:

==================  =======================================================================
``conflicts``       High-severity conflicts nobody has decided
``overdue``         findings past the day they should be decided by (everybody's)
``my_findings``     undecided findings assigned to me
``my_reviews``      open change requests that wait for my review of their current proposal
``my_issues``       open issues assigned to me
``failed_jobs``     background work that gave up; only for people who can retry it
==================  =======================================================================

``analysis`` says whether the numbers are complete: an analysis still runs, or the last one failed.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.models import (
    AnalysisRun,
    BackgroundJob,
    ChangeRequest,
    Finding,
    FindingCategory,
    FindingStatus,
    Issue,
    Severity,
)
from app.models.analysis import AnalysisRunStatus
from app.models.change_request import NEEDS_UPDATE, OPEN
from app.models.change_review import Review, ReviewRequest
from app.models.issue import OPEN as ISSUE_OPEN
from app.models.issue import IssueAssignee
from app.services.access import AccessContext

SHOWN = 3
RUNNING = (
    AnalysisRunStatus.QUEUED,
    AnalysisRunStatus.WAITING_BUDGET,
    AnalysisRunStatus.RUNNING,
)


@dataclass(frozen=True)
class Item:
    id: uuid.UUID
    key: str


@dataclass(frozen=True)
class Entry:
    key: str
    count: int
    items: list[Item] = field(default_factory=list)  # the first few, when there is no list to open


def for_person(db: Session, ctx: AccessContext, project_id: uuid.UUID) -> list[Entry]:
    me = ctx.user.id
    undecided = (
        Finding.project_id == project_id,
        ~Finding.is_stale,
        Finding.status == FindingStatus.FLAGGED,
    )
    today = datetime.now(UTC).date()
    conflicts, overdue, mine = db.execute(
        select(
            func.count(Finding.id).filter(
                Finding.category == FindingCategory.CONFLICTING, Finding.severity == Severity.HIGH
            ),
            func.count(Finding.id).filter(Finding.review_due_on < today),
            func.count(Finding.id).filter(Finding.reviewer_id == me),
        ).where(*undecided)
    ).one()
    entries = [
        Entry("conflicts", conflicts),
        Entry("overdue", overdue),
        Entry("my_findings", mine),
        _listed(db, "my_reviews", "RCR", ChangeRequest, _waiting_for(project_id, me)),
        _listed(db, "my_issues", "ISS", Issue, _assigned_to(project_id, me)),
    ]
    if ctx.can("project.manage"):
        failed = db.scalar(
            select(func.count(BackgroundJob.id)).where(
                BackgroundJob.project_id == project_id, BackgroundJob.status == "failed"
            )
        )
        entries.append(Entry("failed_jobs", failed or 0))
    return [entry for entry in entries if entry.count]


def analysis_state(db: Session, project_id: uuid.UUID) -> str:
    """``running``, ``failed`` (the latest one) or ``complete``."""
    statuses = db.scalars(
        select(AnalysisRun.status)
        .where(AnalysisRun.project_id == project_id)
        .order_by(AnalysisRun.created_at.desc())
        .limit(20)
    ).all()
    if any(status in RUNNING for status in statuses):
        return "running"
    return "failed" if statuses and statuses[0] is AnalysisRunStatus.FAILED else "complete"


def _waiting_for(project_id: uuid.UUID, person: uuid.UUID) -> Any:
    """Reviews asked of this person that they have not given on the current proposal."""
    answered = exists().where(
        Review.change_request_id == ChangeRequest.id,
        Review.reviewer_id == person,
        Review.proposal_revision == ChangeRequest.proposal_revision,
        Review.decision != "comment",
    )
    asked = exists().where(
        ReviewRequest.change_request_id == ChangeRequest.id, ReviewRequest.reviewer_id == person
    )
    return (
        (ChangeRequest.project_id == project_id)
        & ChangeRequest.status.in_((OPEN, NEEDS_UPDATE))
        & asked
        & ~answered
    )


def _assigned_to(project_id: uuid.UUID, person: uuid.UUID) -> Any:
    assigned = exists().where(IssueAssignee.issue_id == Issue.id, IssueAssignee.user_id == person)
    return (Issue.project_id == project_id) & (Issue.status == ISSUE_OPEN) & assigned


def _listed(db: Session, key: str, prefix: str, model: Any, condition: Any) -> Entry:
    total = db.scalar(select(func.count(model.id)).where(condition)) or 0
    query: Select[Any] = (
        select(model.id, model.number).where(condition).order_by(model.number).limit(SHOWN)
    )
    rows = db.execute(query).all() if total else []
    return Entry(key, total, [Item(id_, f"{prefix}-{number}") for id_, number in rows])
