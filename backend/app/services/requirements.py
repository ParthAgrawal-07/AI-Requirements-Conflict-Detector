"""Requirement listing (Parth — US-04, FR-04, DR-06).

Read side of the requirements table for the UI's requirements screen: a paginated,
searchable list for one project, filterable by lifecycle state, origin, owner and document.
Source order is kept within a document so printed IDs read naturally (FR-04).

Not here yet: the "issue badges" of the US-04 card need the issues tables (Sprint 4).
"""

import uuid
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Requirement, RequirementOrigin
from app.services import analytics


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_requirements(
    db: Session,
    project_id: uuid.UUID,
    *,
    query: str | None = None,
    origin: RequirementOrigin | None = None,
    match: analytics.Filters | None = None,
    document_id: uuid.UUID | None = None,
    best_match_first: bool = False,
    limit: int,
    offset: int,
) -> tuple[list[Requirement], int]:
    """A page of the project's requirements and the total number of matches.

    In source order, or with ``best_match_first`` for a picker: "REQ-5" lists REQ-5 before REQ-50 and
    before a requirement that only mentions it."""
    conditions = [Requirement.project_id == project_id]
    if query and query.strip():
        pattern = f"%{_escape_like(query.strip())}%"
        conditions.append(
            Requirement.body.ilike(pattern, escape="\\")
            | Requirement.source_req_id.ilike(pattern, escape="\\")
        )
    if origin is not None:
        conditions.append(Requirement.origin == origin)
    if match is not None and match.any:  # the dashboard's filters, same query (B16)
        conditions.append(Requirement.id.in_(analytics.matching_requirements(project_id, match)))
    if document_id is not None:
        conditions.append(Requirement.document_id == document_id)

    # created_at groups a document's rows (inserted together); order_index keeps source order inside
    # it; id makes pagination stable when both tie.
    order: list[Any] = [Requirement.created_at, Requirement.order_index, Requirement.id]
    if best_match_first and query and query.strip():
        term = query.strip()
        printed = func.lower(Requirement.source_req_id)
        order.insert(
            0,
            case(
                (printed == term.lower(), 0),
                (printed.like(f"{_escape_like(term.lower())}%", escape="\\"), 1),
                (printed.like(f"%{_escape_like(term.lower())}%", escape="\\"), 2),
                else_=3,
            ),
        )

    total = db.scalar(select(func.count(Requirement.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Requirement)
        .where(*conditions)
        .options(joinedload(Requirement.owner))
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total
