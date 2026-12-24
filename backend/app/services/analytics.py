"""Quality dashboard counts (Parth — US-13 aggregation, FR-27, FR-28, FR-42, NFR-16).

One function per dashboard: :func:`project_dashboard` and :func:`workspace_dashboard`. Every
number is a ``COUNT`` over the same rows the lists show, so a card's number equals the list it
drills into (and a direct database count on demo data — the US-13 acceptance test):

=====================  ========================================================================
findings               live (not stale) findings by category, severity, status and source
requirements           by lifecycle state
change requests        open ones (open, needs update, approved) by the risk of their latest
                       consequence report (``unknown`` before the checks ran)
issues                 open and closed, and closed by reason
=====================  ========================================================================

**Filters** narrow the requirements first (ID, type, stakeholder group, owner, state, priority);
findings, change requests and issues then count when they concern one of those requirements.
The lists a card links to apply the same filters through the same queries
(:func:`matching_requirements`, :func:`findings_about`, :func:`issues_about`,
:func:`open_change_requests`), so the list shows exactly the rows counted (FR-28, review B16).
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    CandidatePair,
    ChangeRequest,
    ConsequenceReport,
    Finding,
    FindingStatus,
    Issue,
    IssueRequirement,
    Project,
    Requirement,
    RequirementState,
    Severity,
)
from app.models.change_request import APPROVED, NEEDS_UPDATE, OPEN
from app.models.issue import CLOSED
from app.models.issue import OPEN as ISSUE_OPEN

OPEN_REQUESTS = (OPEN, NEEDS_UPDATE, APPROVED)


@dataclass(frozen=True)
class Filters:
    requirement_id: uuid.UUID | None = None
    req_type: str | None = None
    stakeholder_group: str | None = None
    owner_id: uuid.UUID | None = None
    state: RequirementState | None = None
    priority: str | None = None

    @property
    def any(self) -> bool:
        return any(value is not None for value in vars(self).values())

    def as_json(self) -> dict[str, str]:
        return {k: str(getattr(v, "value", v)) for k, v in vars(self).items() if v is not None}


RISKS = ("low", "medium", "high", "unknown")


def matching_requirements(project_id: uuid.UUID, filters: Filters) -> Select[Any]:
    """The ids of the project's requirements that match ``filters``."""
    query = select(Requirement.id).where(Requirement.project_id == project_id)
    if filters.requirement_id is not None:
        query = query.where(Requirement.id == filters.requirement_id)
    if filters.req_type is not None:
        query = query.where(Requirement.req_type == filters.req_type)
    if filters.stakeholder_group is not None:
        query = query.where(
            func.lower(Requirement.stakeholder_group) == filters.stakeholder_group.lower()
        )
    if filters.owner_id is not None:
        query = query.where(Requirement.owner_id == filters.owner_id)
    if filters.state is not None:
        query = query.where(Requirement.state == filters.state)
    if filters.priority is not None:
        query = query.where(Requirement.priority == filters.priority)
    return query


def findings_about(requirement_ids: Select[Any]) -> ColumnElement[bool]:
    """A finding concerns one of the requirements: on its own or as one side of its pair."""
    pairs = select(CandidatePair.id).where(
        or_(
            CandidatePair.requirement_a_id.in_(requirement_ids),
            CandidatePair.requirement_b_id.in_(requirement_ids),
        )
    )
    return or_(Finding.requirement_id.in_(requirement_ids), Finding.candidate_pair_id.in_(pairs))


def issues_about(requirement_ids: Select[Any]) -> ColumnElement[bool]:
    linked = select(IssueRequirement.issue_id).where(
        IssueRequirement.requirement_id.in_(requirement_ids)
    )
    return Issue.id.in_(linked)


def open_change_requests(project_id: uuid.UUID) -> tuple[Select[Any], ColumnElement[str]]:
    """Open change requests (open, needs update, approved) joined to the risk of their latest
    consequence report, and that risk (``unknown`` before the checks ran)."""
    return _open_requests([project_id])


def _open_requests(project_ids: list[uuid.UUID]) -> tuple[Select[Any], ColumnElement[str]]:
    scope = (ChangeRequest.project_id.in_(project_ids), ChangeRequest.status.in_(OPEN_REQUESTS))
    latest = (
        select(
            ConsequenceReport.change_request_id,
            ConsequenceReport.risk_level,
            func.row_number()
            .over(
                partition_by=ConsequenceReport.change_request_id,
                order_by=ConsequenceReport.created_at.desc(),
            )
            .label("n"),
        )
        .join(ChangeRequest, ChangeRequest.id == ConsequenceReport.change_request_id)
        .where(*scope)
    ).subquery()
    risk = func.coalesce(latest.c.risk_level, "unknown")
    requests = (
        select(ChangeRequest)
        .outerjoin(latest, (latest.c.change_request_id == ChangeRequest.id) & (latest.c.n == 1))
        .where(*scope)
    )
    return requests, risk


def _grouped(db: Session, column: Any, query: Select[Any]) -> dict[str, int]:
    rows = db.execute(
        query.with_only_columns(column, func.count()).group_by(column).order_by(column)
    )
    return {str(getattr(key, "value", key) if key is not None else "unset"): n for key, n in rows}


def _with_zeros(counts: dict[str, int], keys: Iterable[str]) -> dict[str, int]:
    return {**dict.fromkeys(keys, 0), **counts}


def project_dashboard(
    db: Session, project: Project, filters: Filters | None = None
) -> dict[str, Any]:
    filters = filters or Filters()
    requirement_ids = matching_requirements(project.id, filters)
    findings = select(Finding).where(Finding.project_id == project.id, ~Finding.is_stale)
    if filters.any:
        findings = findings.where(findings_about(requirement_ids))
    requirements = select(Requirement).where(Requirement.id.in_(requirement_ids))

    requests, risk = open_change_requests(project.id)
    if filters.any:
        requests = requests.where(ChangeRequest.requirement_id.in_(requirement_ids))

    issues = select(Issue).where(Issue.project_id == project.id)
    if filters.any:
        issues = issues.where(issues_about(requirement_ids))

    def total(query: Select[Any]) -> int:
        return db.scalar(query.with_only_columns(func.count())) or 0

    return {
        "project_id": str(project.id),
        "filters": filters.as_json(),
        "findings": {
            "total": total(findings),
            "by_category": _grouped(db, Finding.category, findings),
            "by_severity": _grouped(db, Finding.severity, findings),
            "by_status": _grouped(db, Finding.status, findings),
            "by_source": _with_zeros(
                _grouped(db, Finding.source, findings), ("ai", "rule", "person")
            ),
        },
        "requirements": {
            "total": total(requirements),
            "by_state": _with_zeros(
                _grouped(db, Requirement.state, requirements), (s.value for s in RequirementState)
            ),
        },
        "change_requests": {
            "open": total(requests),
            "by_risk": _with_zeros(_grouped(db, risk, requests), RISKS),
        },
        "issues": {
            "open": total(issues.where(Issue.status == ISSUE_OPEN)),
            "closed": total(issues.where(Issue.status == CLOSED)),
            "closed_by_reason": _grouped(
                db, Issue.close_reason, issues.where(Issue.status == CLOSED)
            ),
            "auto_open": total(issues.where(Issue.status == ISSUE_OPEN, Issue.auto.is_(True))),
        },
    }


def workspace_dashboard(db: Session, projects: list[Project]) -> dict[str, Any]:
    """US-13. Fetch only headline counts in four queries regardless of project count."""
    if not projects:
        return {"projects": [], "totals": {}}

    ids = [project.id for project in projects]
    requirements = dict(
        db.execute(
            select(Requirement.project_id, func.count())
            .where(Requirement.project_id.in_(ids))
            .group_by(Requirement.project_id)
        ).all()
    )
    issues = dict(
        db.execute(
            select(Issue.project_id, func.count())
            .where(Issue.project_id.in_(ids), Issue.status == ISSUE_OPEN)
            .group_by(Issue.project_id)
        ).all()
    )
    findings = {
        pid: (flagged, high)
        for pid, flagged, high in db.execute(
            select(
                Finding.project_id,
                func.count().filter(Finding.status == FindingStatus.FLAGGED),
                func.count().filter(Finding.severity == Severity.HIGH),
            )
            .where(Finding.project_id.in_(ids), ~Finding.is_stale)
            .group_by(Finding.project_id)
        )
    }
    requests, risk = _open_requests(ids)
    changes = {
        pid: (opened, high)
        for pid, opened, high in db.execute(
            requests.with_only_columns(
                ChangeRequest.project_id, func.count(), func.count().filter(risk == "high")
            ).group_by(ChangeRequest.project_id)
        )
    }

    rows = []
    for project in projects:
        flagged, high_findings = findings.get(project.id, (0, 0))
        opened, high_risk = changes.get(project.id, (0, 0))
        rows.append(
            {
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status.value,
                "requirements": requirements.get(project.id, 0),
                "open_findings": flagged,
                "high_findings": high_findings,
                "open_change_requests": opened,
                "high_risk_change_requests": high_risk,
                "open_issues": issues.get(project.id, 0),
            }
        )
    keys = [k for k in rows[0] if k not in ("project_id", "name", "status")]
    return {"projects": rows, "totals": {k: sum(r[k] for r in rows) for k in keys}}
