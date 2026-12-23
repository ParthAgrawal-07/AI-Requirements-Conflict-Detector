"""Requirements traceability matrix (DR-06, ADR-52): one line per requirement that still counts,
with where it came from, what it is related to, what was found about it, which change requests
touched it and the newest baseline that holds it.

A line's ``gaps`` say what is missing:

==================  =======================================================================
``unowned``         nobody owns it
``unlinked``        no confirmed dependency and no link a person made
``undecided``       a finding about it waits for a decision
``unbaselined``     approved or implemented, but no baseline holds its current version
==================  =======================================================================

There is no column for tests or code: CohereSpace knows neither.
"""

import csv
import io
import uuid
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, CompoundSelect, and_, exists, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Baseline,
    CandidatePair,
    ChangeRequest,
    Finding,
    FindingCategory,
    FindingStatus,
    Requirement,
    RequirementState,
)
from app.models.baseline import BaselineItem
from app.models.social import RequirementLink
from app.services.compliance import safe_cell

BATCH = 500  # requirements per round of queries of the file export
_RETIRED = (RequirementState.REJECTED, RequirementState.DEPRECATED)
_AGREED = (RequirementState.APPROVED, RequirementState.IMPLEMENTED)


class Gap(StrEnum):
    UNOWNED = "unowned"
    UNLINKED = "unlinked"
    UNDECIDED = "undecided"
    UNBASELINED = "unbaselined"


@dataclass(frozen=True)
class Related:
    requirement_id: uuid.UUID
    label: str
    relation: str  # as read from this line: "depends on", "needed by", "refines", …


@dataclass(frozen=True)
class Change:
    change_request_id: uuid.UUID
    key: str
    status: str


@dataclass
class Line:
    requirement: Requirement
    source: str
    related: list[Related] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    findings_open: int = 0
    findings_decided: int = 0
    baseline: str | None = None  # the newest one with this requirement
    baseline_version: int | None = None
    in_baseline: bool = False  # some baseline holds the current version
    gaps: list[Gap] = field(default_factory=list)


def _gap_condition(gap: Gap) -> ColumnElement[bool]:
    if gap is Gap.UNOWNED:
        return Requirement.owner_id.is_(None)
    if gap is Gap.UNBASELINED:
        held = exists().where(
            BaselineItem.requirement_id == Requirement.id,
            BaselineItem.version_no == Requirement.current_version,
        )
        return and_(Requirement.state.in_(_AGREED), ~held)
    # Lists built once, not a search per requirement: 10,000 requirements stay fast.
    if gap is Gap.UNDECIDED:
        return Requirement.id.in_(_ids_of_findings(Finding.status == FindingStatus.FLAGGED))
    linked = select(RequirementLink.source_id).union(select(RequirementLink.target_id))
    confirmed = _ids_of_findings(_is_dependency())
    return and_(Requirement.id.not_in(linked), Requirement.id.not_in(confirmed))


def _is_dependency() -> ColumnElement[bool]:
    return and_(
        Finding.category == FindingCategory.DEPENDENT, Finding.status == FindingStatus.CONFIRMED
    )


def _ids_of_findings(condition: ColumnElement[bool]) -> CompoundSelect[Any]:
    current = and_(condition, Finding.is_stale.is_(False))
    pairs = select(CandidatePair).join(Finding, Finding.candidate_pair_id == CandidatePair.id)
    return (
        select(Finding.requirement_id)
        .where(current, Finding.requirement_id.is_not(None))
        .union(
            pairs.with_only_columns(CandidatePair.requirement_a_id).where(current),
            pairs.with_only_columns(CandidatePair.requirement_b_id).where(current),
        )
    )


def _conditions(project_id: uuid.UUID, gap: Gap | None) -> list[ColumnElement[bool]]:
    conditions = [Requirement.project_id == project_id, Requirement.state.not_in(_RETIRED)]
    return [*conditions, _gap_condition(gap)] if gap else conditions


def counts(db: Session, project_id: uuid.UUID) -> dict[Gap, int]:
    return {
        gap: db.scalar(select(func.count(Requirement.id)).where(*_conditions(project_id, gap))) or 0
        for gap in Gap
    }


def page(
    db: Session, project_id: uuid.UUID, *, gap: Gap | None, limit: int, offset: int
) -> tuple[list[Line], int]:
    conditions = _conditions(project_id, gap)
    total = db.scalar(select(func.count(Requirement.id)).where(*conditions)) or 0
    requirements = db.scalars(
        select(Requirement)
        .where(*conditions)
        .options(joinedload(Requirement.owner), joinedload(Requirement.document))
        .order_by(Requirement.created_at, Requirement.order_index, Requirement.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return _lines(db, list(requirements)), total


def _label(printed: str | None, requirement_id: uuid.UUID) -> str:
    return printed or f"requirement {str(requirement_id)[:8]}"


def _source(requirement: Requirement) -> str:
    if requirement.document is not None:
        place = requirement.location or requirement.section_heading
        name = requirement.document.filename
        return f"{name}, {place}" if place else name
    return "Change request" if requirement.origin.value == "change_request" else "Post"


_LINK_WORDS = {
    "depends_on": ("depends on", "needed by"),
    "refines": ("refines", "refined by"),
    "related_to": ("related to", "related to"),
}


def _lines(db: Session, requirements: list[Requirement]) -> list[Line]:
    lines = {item.id: Line(item, _source(item)) for item in requirements}
    ids = list(lines)
    if not ids:
        return []
    edges: list[tuple[uuid.UUID, uuid.UUID, str]] = []  # source, target, kind

    pairs = select(
        CandidatePair.requirement_a_id,
        CandidatePair.requirement_b_id,
        Finding.category,
        Finding.status,
        Finding.original_ai_output["dependency_direction"].astext,
    ).join(CandidatePair, CandidatePair.id == Finding.candidate_pair_id)
    current = Finding.is_stale.is_(False)
    mine = or_(CandidatePair.requirement_a_id.in_(ids), CandidatePair.requirement_b_id.in_(ids))
    for a, b, category, status, direction in db.execute(pairs.where(current, mine)):
        for requirement_id in (a, b):
            if line := lines.get(requirement_id):
                _count(line, status)
        if category is FindingCategory.DEPENDENT and status is FindingStatus.CONFIRMED:
            edges.append(
                (b, a, "depends_on") if direction == "B_depends_on_A" else (a, b, "depends_on")
            )
    singles = select(Finding.requirement_id, Finding.status)
    for requirement_id, status in db.execute(
        singles.where(current, Finding.requirement_id.in_(ids), Finding.candidate_pair_id.is_(None))
    ):
        if requirement_id is not None:
            _count(lines[requirement_id], status)

    link = RequirementLink
    for source, target, kind in db.execute(
        select(link.source_id, link.target_id, link.kind).where(
            or_(link.source_id.in_(ids), link.target_id.in_(ids))
        )
    ):
        edges.append((source, target, kind))
    _relate(db, lines, edges)

    for change in db.scalars(
        select(ChangeRequest)
        .where(ChangeRequest.requirement_id.in_(ids))
        .order_by(ChangeRequest.number)
    ):
        lines[change.requirement_id].changes.append(
            Change(change.id, f"RCR-{change.number}", change.status)
        )

    held = (
        select(BaselineItem.requirement_id, BaselineItem.version_no, Baseline.label)
        .join(Baseline, Baseline.id == BaselineItem.baseline_id)
        .where(BaselineItem.requirement_id.in_(ids))
        .order_by(Baseline.created_at, Baseline.id)  # the newest is written last
    )
    for requirement_id, version, label in db.execute(held):
        line = lines[requirement_id]
        line.baseline, line.baseline_version = label, version
        line.in_baseline = line.in_baseline or version == line.requirement.current_version

    for line in lines.values():
        line.gaps = _gaps(line)
    return list(lines.values())


def _count(line: Line, status: FindingStatus) -> None:
    if status is FindingStatus.FLAGGED:
        line.findings_open += 1
    else:
        line.findings_decided += 1


def _relate(
    db: Session, lines: dict[uuid.UUID, Line], edges: list[tuple[uuid.UUID, uuid.UUID, str]]
) -> None:
    others = {end for source, target, _ in edges for end in (source, target)}
    labels = {
        requirement_id: _label(printed, requirement_id)
        for requirement_id, printed in db.execute(
            select(Requirement.id, Requirement.source_req_id).where(Requirement.id.in_(others))
        )
    }
    found: dict[uuid.UUID, set[Related]] = defaultdict(set)  # a link may repeat a finding
    for source, target, kind in edges:
        forward, back = _LINK_WORDS.get(kind, ("related to", "related to"))
        found[source].add(Related(target, labels[target], forward))
        found[target].add(Related(source, labels[source], back))
    for requirement_id, line in lines.items():
        line.related = sorted(found[requirement_id], key=lambda r: (r.relation, r.label))


def _gaps(line: Line) -> list[Gap]:
    missing = {
        Gap.UNOWNED: line.requirement.owner_id is None,
        Gap.UNLINKED: not line.related,
        Gap.UNDECIDED: line.findings_open > 0,
        Gap.UNBASELINED: line.requirement.state in _AGREED and not line.in_baseline,
    }
    return [gap for gap, is_missing in missing.items() if is_missing]


CSV_COLUMNS = (
    "requirement", "statement", "state", "version", "owner", "source", "related",
    "findings_open", "findings_decided", "change_requests", "baseline", "baseline_version", "gaps",
)  # fmt: skip


def batches(db: Session, project_id: uuid.UUID, gap: Gap | None) -> Iterator[list[Line]]:
    offset = 0
    while True:
        lines, total = page(db, project_id, gap=gap, limit=BATCH, offset=offset)
        if lines:
            yield lines
        offset += BATCH
        if offset >= total:
            return


def as_csv(lines: Iterator[Line]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for line in lines:
        item = line.requirement
        writer.writerow(
            safe_cell(str(value))
            for value in (
                _label(item.source_req_id, item.id),
                item.body,
                item.state.value.replace("_", " "),
                item.current_version,
                item.owner.full_name if item.owner else "",
                line.source,
                "; ".join(f"{r.relation} {r.label}" for r in line.related),
                line.findings_open,
                line.findings_decided,
                "; ".join(f"{c.key} ({c.status})" for c in line.changes),
                line.baseline or "",
                line.baseline_version or "",
                "; ".join(line.gaps),
            )
        )
    return out.getvalue()
