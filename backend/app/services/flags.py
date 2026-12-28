"""Feature switches: turn something off, or on for a few first, without a release (Parth — ADR-67).

A flag is named here, with its default and a sentence for the people who switch it. A platform
administrator changes it under *Feature switches* (``app/api/flags.py``); the row they write wins over
the default. The code asks::

    if flags.is_on(db, Flag.BATCH_EDIT, workspace_id): ...
    flags.require(db, Flag.BATCH_EDIT, workspace_id)      # or answers 503 `feature_off`

The share is counted in workspaces, not people, so a team always sees one version. Which workspaces
are in is a hash of the flag and the workspace: raising 10 to 30 percent keeps the first ones in.

Answers are kept in the process for :data:`KEEP_SECONDS`, so asking costs nothing and a change is
everywhere within that time. When the rows cannot be read the defaults count.

**A new flag:** a member of :class:`Flag` and a line in :data:`KNOWN`. **An old one:** delete both once
the feature stays; a row without a flag does nothing.
"""

import hashlib
import logging
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ServiceUnavailableError
from app.models import FeatureFlag, User

logger = logging.getLogger(__name__)

KEEP_SECONDS = 15.0


class Flag(StrEnum):
    AI_SUGGESTIONS = "ai_suggestions"
    BATCH_EDIT = "batch_edit"
    ALERTS_TO_APPS = "alerts_to_apps"


@dataclass(frozen=True)
class Known:
    title: str
    about: str  # what people notice when it is off
    percent: int = 100
    shared_out: bool = True  # False: on or off for everybody, a share makes no sense


KNOWN: Mapping[Flag, Known] = {
    Flag.AI_SUGGESTIONS: Known(
        "AI suggestions",
        "The AI proposes ways to resolve a finding. Off: no new proposals, and the panel is hidden.",
    ),
    Flag.BATCH_EDIT: Known(
        "Changing several requirements at once",
        "Tick rows of the requirements table and change them together. Off: one at a time.",
    ),
    Flag.ALERTS_TO_APPS: Known(
        "Alerts to other apps",
        "Messages to Slack, Teams, Discord and webhooks. Off: they wait and go out later.",
        shared_out=False,
    ),
}


@dataclass(frozen=True)
class FlagState:
    flag: Flag
    known: Known
    percent: int
    updated_at: datetime | None = None
    updated_by: str | None = None  # a name, for the list


_kept: tuple[float, dict[str, int]] | None = None
_lock = threading.Lock()


def forget() -> None:
    """Ask the database again next time."""
    global _kept
    with _lock:
        _kept = None


def _set_percents(db: Session) -> dict[str, int]:
    global _kept
    kept = _kept
    if kept is not None and time.monotonic() - kept[0] < KEEP_SECONDS:
        return kept[1]
    rows = db.execute(select(FeatureFlag.name, FeatureFlag.percent)).all()
    percents = {row.name: row.percent for row in rows}
    with _lock:
        _kept = (time.monotonic(), percents)
    return percents


def _bucket(flag: Flag, workspace_id: uuid.UUID) -> int:
    """0 to 99, always the same for one flag and workspace."""
    digest = hashlib.sha256(f"{flag.value}:{workspace_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def is_on(db: Session, flag: Flag, workspace_id: uuid.UUID | None = None) -> bool:
    """Whether the feature is on, in this workspace. Without one, only a flag that is fully on is."""
    percent = _set_percents(db).get(flag.value, KNOWN[flag].percent)
    if percent in (0, 100) or workspace_id is None:
        return percent == 100
    return _bucket(flag, workspace_id) < percent


def all_for(db: Session, workspace_id: uuid.UUID) -> dict[str, bool]:
    """Every flag in this workspace, for the web app to hide what is off."""
    return {flag.value: is_on(db, flag, workspace_id) for flag in Flag}


def require(db: Session, flag: Flag, workspace_id: uuid.UUID) -> None:
    if not is_on(db, flag, workspace_id):
        raise ServiceUnavailableError(
            f"{KNOWN[flag].title}: switched off for now.", code="feature_off"
        )


# ── for platform administrators ──────────────────────────────────────────────
def list_all(db: Session) -> list[FlagState]:
    rows = {
        row.name: (row, name)
        for row, name in db.execute(
            select(FeatureFlag, User.full_name).outerjoin(User, User.id == FeatureFlag.updated_by)
        ).all()
    }
    states = []
    for flag, known in KNOWN.items():
        row, by = rows.get(flag.value, (None, None))
        states.append(
            FlagState(flag, known, row.percent, row.updated_at, by)
            if row is not None
            else FlagState(flag, known, known.percent)
        )
    return states


def change(db: Session, name: str, percent: int, *, actor: User) -> FlagState:
    """Set a flag. The caller has checked that ``actor`` is a platform administrator."""
    try:
        flag = Flag(name)
    except ValueError:
        raise NotFoundError("There is no such switch") from None
    if not KNOWN[flag].shared_out and percent not in (0, 100):
        percent = 100 if percent >= 50 else 0
    values = {"percent": percent, "updated_by": actor.id, "updated_at": datetime.now(UTC)}
    db.execute(
        insert(FeatureFlag)
        .values(name=flag.value, **values)
        .on_conflict_do_update(index_elements=[FeatureFlag.name], set_=values)
    )
    db.commit()
    forget()
    logger.warning("Feature %s set to %d%% by user %s", flag.value, percent, actor.id)
    return next(state for state in list_all(db) if state.flag is flag)
