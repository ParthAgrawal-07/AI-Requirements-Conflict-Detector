"""Changing several requirements at once (Parth — US-04, US-36, US-37, ADR-54).

A batch is a loop over the change of one requirement, each in its own transaction, so permissions,
the agreement rules (FR-98), the transition record, the audit row and the map event are exactly
those of a single change. What cannot be changed is left as it is and named with the reason; the
rest goes through. An open High-severity finding is never accepted as a risk for many at once:
that decision is made on one requirement, with its own reason.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.graph import deltas
from app.intake import ownership
from app.models import Requirement, RequirementState
from app.services import lifecycle
from app.services.access import AccessContext

MAX_BATCH = 200  # one page of the requirements table


@dataclass(frozen=True)
class Item:
    requirement_id: uuid.UUID
    version: int  # the text the caller saw


@dataclass(frozen=True)
class Changes:
    """What to change; ``fields`` says which were sent, so ``None`` can clear an owner or a group."""

    fields: frozenset[str]
    owner_id: uuid.UUID | None = None
    stakeholder_group: str | None = None
    state: RequirementState | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Skipped:
    requirement_id: uuid.UUID
    code: str
    message: str


@dataclass
class Outcome:
    changed: list[uuid.UUID] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)


def update_many(
    db: Session,
    ctx: AccessContext,
    project_id: uuid.UUID,
    items: Sequence[Item],
    changes: Changes,
) -> Outcome:
    reassign = bool(changes.fields & {"owner_id", "stakeholder_group"})
    if reassign:  # wrong for one is wrong for all: say it once, before anything changes
        ownership.check_reassignment(db, ctx, changes.owner_id)
    here = set(
        db.scalars(
            select(Requirement.id).where(
                Requirement.project_id == project_id,
                Requirement.id.in_([item.requirement_id for item in items]),
            )
        )
    )
    outcome = Outcome()
    with deltas.one_snapshot(db):
        for item in {item.requirement_id: item for item in items}.values():
            try:
                if item.requirement_id not in here:
                    raise NotFoundError("It is not in this project")
                _update(db, ctx, item, changes, reassign=reassign)
            except AppError as error:
                db.rollback()  # a refused move takes its new owner with it
                outcome.skipped.append(Skipped(item.requirement_id, error.code, error.message))
            else:
                outcome.changed.append(item.requirement_id)
    if not outcome.changed and {s.code for s in outcome.skipped} == {ForbiddenError.code}:
        raise ForbiddenError(outcome.skipped[0].message)  # none of it was theirs to do
    return outcome


def _update(
    db: Session, ctx: AccessContext, item: Item, changes: Changes, *, reassign: bool
) -> None:
    sentences: list[str] = []
    if reassign:
        sentences = ownership.reassign(
            db,
            ctx,
            item.requirement_id,
            owner_id=changes.owner_id,
            set_owner="owner_id" in changes.fields,
            group=changes.stakeholder_group,
            set_group="stakeholder_group" in changes.fields,
            commit=changes.state is None,
        )
    if changes.state is not None:
        lifecycle.transition(
            db,
            ctx,
            item.requirement_id,
            changes.state,
            version=item.version,
            reason=changes.reason,
        )
        ownership.announce(db, ctx, item.requirement_id, sentences)
