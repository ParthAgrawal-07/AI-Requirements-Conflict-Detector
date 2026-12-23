"""Requirements traceability matrix (DR-06, ADR-52): a page of it as JSON, or all of it as CSV."""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict

from app.api.deps import DbSession, requires
from app.models import RequirementState
from app.schemas.common import ErrorResponse
from app.services import compliance, traceability
from app.services.access import AccessContext
from app.services.traceability import Gap

router = APIRouter(tags=["traceability"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
}


class RelatedRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    requirement_id: uuid.UUID
    label: str
    relation: str


class ChangeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    change_request_id: uuid.UUID
    key: str
    status: str


class TraceLine(BaseModel):
    requirement_id: uuid.UUID
    source_req_id: str | None
    body: str
    state: RequirementState
    version: int
    owner_name: str | None
    source: str
    related: list[RelatedRead]
    findings_open: int
    findings_decided: int
    changes: list[ChangeRead]
    baseline: str | None
    baseline_version: int | None
    gaps: list[Gap]


class TracePage(BaseModel):
    items: list[TraceLine]
    total: int
    limit: int
    offset: int
    gap_counts: dict[Gap, int]


def _read(line: traceability.Line) -> TraceLine:
    item = line.requirement
    return TraceLine(
        requirement_id=item.id,
        source_req_id=item.source_req_id,
        body=item.body,
        state=item.state,
        version=item.current_version,
        owner_name=item.owner.full_name if item.owner else None,
        source=line.source,
        related=[RelatedRead.model_validate(r) for r in line.related],
        findings_open=line.findings_open,
        findings_decided=line.findings_decided,
        changes=[ChangeRead.model_validate(c) for c in line.changes],
        baseline=line.baseline,
        baseline_version=line.baseline_version,
        gaps=line.gaps,
    )


@router.get(
    "/projects/{project_id}/traceability",
    response_model=TracePage,
    summary="Traceability matrix: source, relations, findings, changes and baseline (or CSV)",
    responses={**_ERRORS, 200: {"content": {"text/csv": {}}}},
)
def traceability_matrix(
    project_id: uuid.UUID,
    ctx: Annotated[AccessContext, requires("view")],
    db: DbSession,
    gap: Annotated[Gap | None, Query(description="Only lines with this gap")] = None,
    format: Annotated[Literal["json", "csv"], Query(description="`csv`: every line")] = "json",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TracePage | Response:
    if format == "csv":
        lines = [line for batch in traceability.batches(db, project_id, gap) for line in batch]
        content = traceability.as_csv(iter(lines))
        # The file carries the text of protected requirements out of the application (FR-75).
        ids = [line.requirement.id for line in lines]
        compliance.record_views(db, ctx, ids, "traceability_export", deduplicate=False)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="traceability-{project_id}.csv"'
            },
        )
    items, total = traceability.page(db, project_id, gap=gap, limit=limit, offset=offset)
    return TracePage(
        items=[_read(line) for line in items],
        total=total,
        limit=limit,
        offset=offset,
        gap_counts=traceability.counts(db, project_id),
    )
