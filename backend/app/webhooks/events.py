"""What can be announced to other apps (FR-69, ADR-53): one function per kind of subject.

A producer calls it **before its commit**: the message is part of the same transaction. A project
without a webhook for the event costs one indexed read. Titles name people, printed keys and
counts, never requirement or message text (CR-04), and a protected requirement is not even named
by its ID: the message leaves CohereSpace, and nobody here controls who reads it there.
"""

import logging
import uuid
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    AnalysisRun,
    AnalysisScope,
    Baseline,
    ChangeRequest,
    Document,
    Finding,
    Issue,
    IssueRequirement,
    Project,
    Requirement,
    Severity,
    SrsDocument,
    User,
)
from app.models.change_request import WITHDRAWN
from app.models.webhook import Webhook, WebhookDelivery
from app.notifications import subjects
from app.notifications.service import Subject

logger = logging.getLogger(__name__)

FINDING_CONFIRMED = "finding.confirmed"
FINDING_DISMISSED = "finding.dismissed"
FINDING_ESCALATED = "finding.escalated"
FINDING_REOPENED = "finding.reopened"
ISSUE_OPENED = "issue.opened"
ISSUE_CLOSED = "issue.closed"
ISSUE_REOPENED = "issue.reopened"
CHANGE_REQUEST_OPENED = "change_request.opened"
CHANGE_REQUEST_REVIEWED = "change_request.reviewed"
CHANGE_REQUEST_MERGED = "change_request.merged"
CHANGE_REQUEST_CLOSED = "change_request.closed"
ANALYSIS_FINISHED = "analysis.finished"
DOCUMENT_FAILED = "document.failed"
BASELINE_FROZEN = "baseline.frozen"
SRS_PUBLISHED = "srs.published"

EVENTS = (
    FINDING_CONFIRMED,
    FINDING_DISMISSED,
    FINDING_ESCALATED,
    FINDING_REOPENED,
    ISSUE_OPENED,
    ISSUE_CLOSED,
    ISSUE_REOPENED,
    CHANGE_REQUEST_OPENED,
    CHANGE_REQUEST_REVIEWED,
    CHANGE_REQUEST_MERGED,
    CHANGE_REQUEST_CLOSED,
    ANALYSIS_FINISHED,
    DOCUMENT_FAILED,
    BASELINE_FROZEN,
    SRS_PUBLISHED,
)
TEST = "test"  # sent by hand from the settings page; nobody subscribes to it

_FINDING_EVENTS = {
    "confirm": (FINDING_CONFIRMED, "confirmed"),
    "dismiss": (FINDING_DISMISSED, "dismissed"),
    "escalate": (FINDING_ESCALATED, "escalated"),
    "reopen": (FINDING_REOPENED, "reopened"),
}
_REVIEW_WORDS = {"approve": "approved", "request_changes": "asked for changes to"}
_PROTECTED = "a protected requirement"
_NOBODY = "CohereSpace"  # rules and the analysis act too

Build = Callable[[Project], tuple[Subject, dict[str, Any]]]


def message(
    project: Project,
    event: str,
    event_id: uuid.UUID,
    subject: Subject,
    actor: User | None,
    data: dict[str, Any],
) -> dict[str, Any]:
    """The JSON a receiver gets. Slack, Teams and Discord get its title and link."""
    return {
        "id": str(event_id),
        "type": event,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "title": subject.title,
        "url": get_settings().app_base_url.rstrip("/") + subject.url,
        "project": {"id": str(project.id), "name": project.name},
        "actor": {"id": str(actor.id), "name": actor.full_name} if actor else None,
        "subject": {"type": subject.type, "id": str(subject.id), "key": subject.key},
        "data": data,
    }


def _record(
    db: Session,
    project_id: uuid.UUID,
    event: str,
    actor: User | None,
    build: Build,
    *,
    event_id: uuid.UUID | None = None,
) -> None:
    """Write one delivery per webhook that asked for ``event``. No commit: the caller's.

    ``event_id`` is given when the producer may announce the same thing twice."""
    webhook_ids = db.scalars(
        select(Webhook.id).where(
            Webhook.project_id == project_id, Webhook.active, Webhook.events.contains([event])
        )
    ).all()
    if not webhook_ids:
        return
    try:
        with db.begin_nested():  # an alert that cannot be written never undoes the work itself
            project = db.get(Project, project_id)
            if project is None:  # pragma: no cover
                return
            subject, data = build(project)
            identity = event_id or uuid.uuid4()
            body = message(project, event, identity, subject, actor, data)
            db.execute(
                insert(WebhookDelivery)
                .values(
                    [
                        {
                            "webhook_id": webhook_id,
                            "event_id": identity,
                            "event": event,
                            "body": body,
                            # Two events of one transaction keep their order.
                            "created_at": func.clock_timestamp(),
                        }
                        for webhook_id in webhook_ids
                    ]
                )
                .on_conflict_do_nothing(index_elements=["webhook_id", "event_id"])
            )
    except Exception:
        logger.exception("The %s alert for project %s was not recorded", event, project_id)


def _who(actor: User | None) -> str:
    return actor.full_name if actor else _NOBODY


def _names(requirements: Collection[Requirement]) -> list[str]:
    """Printed IDs for the outside: protected ones stay unnamed, and are said once."""
    open_ones = sorted(subjects.requirement_label(r) for r in requirements if not r.is_protected)
    return open_ones + [_PROTECTED] * any(r.is_protected for r in requirements)


def _on(names: list[str]) -> str:
    return f" on {' and '.join(names)}" if names else ""


def finding_reviewed(
    db: Session, row: Finding, action: str, requirements: Collection[Requirement], actor: User
) -> None:
    if action not in _FINDING_EVENTS:
        return
    event, verb = _FINDING_EVENTS[action]

    def build(_: Project) -> tuple[Subject, dict[str, Any]]:
        names = _names(requirements)
        title = f"{_who(actor)} {verb} a finding ({row.category.value}){_on(names)}"
        severity = row.severity.value if row.severity else None
        return (
            subjects.finding(db, row, names, _literal(title)),
            {"category": row.category.value, "severity": severity, "status": row.status.value},
        )

    _record(db, row.project_id, event, actor, build)


def issue(db: Session, row: Issue, event: str, actor: User | None) -> None:
    verb = event.partition(".")[2]

    def build(_: Project) -> tuple[Subject, dict[str, Any]]:
        linked = db.scalars(
            select(Requirement)
            .join(IssueRequirement, IssueRequirement.requirement_id == Requirement.id)
            .where(IssueRequirement.issue_id == row.id)
            .order_by(Requirement.source_req_id, Requirement.id)
        ).all()
        title = f"{_who(actor)} {verb} ISS-{row.number}{_on(_names(linked))}"
        data = {"number": row.number, "status": row.status, "close_reason": row.close_reason}
        return subjects.issue(db, row, _literal(title)), data

    _record(db, row.project_id, event, actor, build)


def change_request(
    db: Session, row: ChangeRequest, event: str, actor: User, *, decision: str | None = None
) -> None:
    verb = event.partition(".")[2]
    if event == CHANGE_REQUEST_REVIEWED:
        if decision not in _REVIEW_WORDS:
            return  # a comment decides nothing
        verb = _REVIEW_WORDS[decision]
    elif row.status == WITHDRAWN:
        verb = "withdrew"

    def build(_: Project) -> tuple[Subject, dict[str, Any]]:
        requirement = db.get(Requirement, row.requirement_id)
        names = _names([requirement] if requirement else [])
        title = f"{_who(actor)} {verb} RCR-{row.number}{_on(names)}"
        data = {"number": row.number, "status": row.status, "decision": decision}
        return subjects.change_request(db, row, _literal(title)), data

    _record(db, row.project_id, event, actor, build)


def analysis_finished(db: Session, run: AnalysisRun) -> None:
    """A document always; a single requirement only when something was found in it."""

    def build(project: Project) -> tuple[Subject, dict[str, Any]]:
        total, high = _found(db, run)
        findings = "no findings" if total == 0 else f"{total} finding{'s' * (total != 1)}"
        severe = f", {high} of them High" if high else ""
        what = "a document" if run.scope is AnalysisScope.DOCUMENT else "a requirement"
        partly = " Some checks did not finish." if run.pairs_failed or run.checks_failed else ""
        title = f"The analysis of {what} is finished: {findings}{severe}.{partly}"
        url = f"/w/{project.workspace_id}/p/{project.id}/findings"
        data = {"findings": total, "high": high, "scope": run.scope.value}
        return Subject("analysis", run.id, "analysis", title, url), data

    if run.scope is AnalysisScope.CHANGE_REQUEST:
        return  # its result is the consequence report
    if run.scope is AnalysisScope.REQUIREMENT and _found(db, run)[0] == 0:
        return
    # The follow-ups of a run may be delivered twice; its alert is one.
    identity = uuid.uuid5(run.id, ANALYSIS_FINISHED)
    _record(db, run.project_id, ANALYSIS_FINISHED, None, build, event_id=identity)


def _found(db: Session, run: AnalysisRun) -> tuple[int, int]:
    total, high = db.execute(
        select(
            func.count(Finding.id),
            func.count(Finding.id).filter(Finding.severity == Severity.HIGH),
        ).where(Finding.analysis_run_id == run.id, ~Finding.is_stale)
    ).one()
    return total, high


def document_failed(db: Session, row: Document) -> None:
    def build(project: Project) -> tuple[Subject, dict[str, Any]]:
        url = f"/w/{project.workspace_id}/p/{project.id}"
        title = "An uploaded document could not be processed"  # its file name may say too much
        return Subject("document", row.id, "document", title, url), {}

    _record(db, row.project_id, DOCUMENT_FAILED, None, build)


def baseline_frozen(db: Session, row: Baseline, actor: User, requirements: int) -> None:
    def build(project: Project) -> tuple[Subject, dict[str, Any]]:
        count = f"{requirements} requirement{'s' * (requirements != 1)}"
        title = f"{_who(actor)} froze the baseline {row.label} ({count})"
        url = f"/w/{project.workspace_id}/p/{project.id}/baselines"
        return (
            Subject("baseline", row.id, row.label, title, url),
            {"label": row.label, "requirements": requirements},
        )

    _record(db, row.project_id, BASELINE_FROZEN, actor, build)


def srs_published(db: Session, row: SrsDocument, actor: User) -> None:
    def build(project: Project) -> tuple[Subject, dict[str, Any]]:
        title = f"{_who(actor)} published version {row.version_label} of the SRS"
        url = f"/w/{project.workspace_id}/p/{project.id}/baselines/srs"
        return (
            Subject("srs", row.id, f"SRS {row.version_label}", title, url),
            {"version": row.version_label},
        )

    _record(db, row.project_id, SRS_PUBLISHED, actor, build)


def _literal(title: str) -> str:
    """``subjects`` fills templates; a name with braces in it is not one."""
    return title.replace("{", "{{").replace("}", "}}")
