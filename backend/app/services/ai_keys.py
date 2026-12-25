"""Each person's own Groq key: storing it, using it, saying what is wrong with it
(Parth — NFR-12, NFR-14, ADR-57).

Every AI call of the app runs on the key of the person whose action started it; there is no shared
key to fall back on. This module is the only one that reads or writes a key:

* it is stored encrypted under a key that is not in the database, and only :func:`open_key`
  decrypts it, for one call to Groq;
* a :class:`State` says whether it works. What Groq answers during a call is noted on the key, so
  the account page and the feature that failed tell the same story;
* a key Groq refused is not tried again until its owner replaces or tests it.

The texts here are for people. They never hold a key, and never what Groq wrote.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import sealing
from app.core.config import get_settings
from app.core.database import session_scope
from app.core.errors import AppError
from app.models import Membership, Project, User, UserAIKey

logger = logging.getLogger(__name__)

_SEALED_AS = "ai-key:groq"
USED_STEP = timedelta(minutes=1)  # "last used" is written at most this often
# When Groq limits an account without saying for how long.
DEFAULT_WAIT = timedelta(seconds=60)
MAX_WAIT = timedelta(days=1)


class State(StrEnum):
    READY = "ready"
    LIMITED = "limited"  # works, but Groq wants a pause
    MISSING = "missing"
    REJECTED = "rejected"
    BLOCKED = "blocked"  # spend limit reached, or the organization is restricted
    NO_MODEL = "no_model"  # the key may not use our model
    UNREADABLE = "unreadable"  # stored under an older JOIN_CODE_PEPPER


USABLE = (State.READY, State.LIMITED)


@dataclass(frozen=True)
class Status:
    state: State
    added_at: datetime | None = None
    last_used_at: datetime | None = None
    limited_until: datetime | None = None

    @property
    def usable(self) -> bool:
        return self.state in USABLE


# ── what people read ─────────────────────────────────────────────────────────
def explain(state: State) -> str:
    """To the owner of the key: what is wrong."""
    return {
        State.READY: "Your Groq key works.",
        State.LIMITED: "Your Groq account has reached its rate limit. Try again later.",
        State.MISSING: "AI features need your own Groq key.",
        State.REJECTED: "Groq does not accept your key.",
        State.BLOCKED: (
            "Groq has blocked calls with your key: a spend limit is reached or the organization "
            "is restricted. Check your Groq account."
        ),
        State.NO_MODEL: (
            f"Your Groq key may not use the model {get_settings().groq_model}. Allow it in your "
            "Groq account."
        ),
        State.UNREADABLE: "Your saved Groq key can no longer be read.",
    }[state]


# What to do about it, for someone who is not on their account page.
_THERE = {
    State.MISSING: "Add one on your account page.",
    State.REJECTED: "Replace it on your account page.",
    State.BLOCKED: "Then test the key on your account page.",
    State.NO_MODEL: "Then test the key on your account page.",
    State.UNREADABLE: "Enter it again on your account page.",
}


_ELSEWHERE = {
    State.LIMITED: "the Groq account of the person who started this has reached its rate limit",
    State.MISSING: "the person who started this has no Groq key on their account",
    State.REJECTED: "Groq does not accept the key of the person who started this",
    State.BLOCKED: "Groq has blocked calls with the key of the person who started this",
    State.NO_MODEL: "the Groq key of the person who started this may not use the app's model",
    State.UNREADABLE: "the Groq key of the person who started this has to be entered again",
}


def reason(state: State) -> str | None:
    """To a team that sees the result of someone's work; ``None`` when the key is fine."""
    return _ELSEWHERE.get(state)


class AIKeyProblemError(AppError):
    """The caller asked for AI and their key cannot do it. ``ai_key_<state>`` tells which.
    ``there``: say where to put it right as well; not when they are on that page."""

    def __init__(self, state: State, *, there: bool = True) -> None:
        message = " ".join(filter(None, (explain(state), _THERE.get(state) if there else None)))
        limited = state is State.LIMITED
        super().__init__(message, status_code=429 if limited else 409, code=f"ai_key_{state.value}")
        self.state = state


# ── the owner's side ─────────────────────────────────────────────────────────
def status(db: Session, user_id: uuid.UUID) -> Status:
    return _read(db, user_id)[1]


def _read(db: Session, user_id: uuid.UUID) -> tuple[str | None, Status]:
    row = db.get(UserAIKey, user_id, populate_existing=True)
    if row is None:
        return None, Status(State.MISSING)
    key = sealing.unseal(_SEALED_AS, row.sealed_key)
    if key is None:
        state = State.UNREADABLE
    elif row.problem is not None:
        state = State(row.problem)
    elif row.limited_until is not None and row.limited_until > datetime.now(UTC):
        state = State.LIMITED
    else:
        state = State.READY
    limited = row.limited_until if state is State.LIMITED else None
    return key, Status(state, row.added_at, row.last_used_at, limited)


def save(db: Session, user_id: uuid.UUID, key: str) -> None:
    """Store a key Groq has just accepted, in place of an earlier one. Commits."""
    fresh = {
        "sealed_key": sealing.seal(_SEALED_AS, key),
        "added_at": datetime.now(UTC),
        "last_used_at": None,
        "problem": None,
        "limited_until": None,
    }
    db.execute(
        insert(UserAIKey)
        .values(user_id=user_id, **fresh)
        .on_conflict_do_update(index_elements=[UserAIKey.user_id], set_=fresh)
    )
    db.commit()


def saved_key(db: Session, user_id: uuid.UUID) -> str | None:
    """For its owner's test, also when Groq refused it before."""
    return _read(db, user_id)[0]


def record_check(db: Session, user_id: uuid.UUID, state: State) -> None:
    """What Groq said when the owner tested the key. Commits."""
    db.execute(
        update(UserAIKey)
        .where(UserAIKey.user_id == user_id)
        .values(problem=None if state is State.READY else state.value)
    )
    db.commit()


def remove(db: Session, user_id: uuid.UUID) -> bool:
    """Forget the key. The next call finds none, in work that is already running too. Commits."""
    gone = db.scalar(
        delete(UserAIKey).where(UserAIKey.user_id == user_id).returning(UserAIKey.user_id)
    )
    db.commit()
    return gone is not None


# ── whose key pays for a piece of work ───────────────────────────────────────
def state_for(db: Session, user_id: uuid.UUID | None, project_id: uuid.UUID) -> State:
    """Whether ``user_id``'s key may work for the project now. Someone who left the workspace or
    whose account is closed counts as having none: their key does not pay for work they left."""
    if user_id is None:
        return State.MISSING
    member = db.scalar(
        select(User.id)
        .join(Membership, Membership.user_id == User.id)
        .join(Project, Project.workspace_id == Membership.workspace_id)
        .where(
            User.id == user_id,
            User.is_active,
            Membership.ended_at.is_(None),
            Project.id == project_id,
        )
    )
    return State.MISSING if member is None else status(db, user_id).state


def require(db: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> None:
    """Before work that is pointless without AI: tell the person what is wrong with their key."""
    state = state_for(db, user_id, project_id)
    if state not in USABLE:
        raise AIKeyProblemError(state)


# ── the call's side (each in a transaction of its own) ───────────────────────
def open_key(user_id: uuid.UUID) -> tuple[str | None, Status]:
    """The key for one call to Groq, or ``None`` with the state that says why there is none."""
    with session_scope() as db:
        key, found = _read(db, user_id)
    return (key if found.state is State.READY else None), found


def note_used(user_id: uuid.UUID, found: Status) -> None:
    """Groq answered: the key works."""
    now = datetime.now(UTC)
    if found.last_used_at is None or now - found.last_used_at > USED_STEP:
        _note(user_id, found, {"last_used_at": now, "limited_until": None})


def note_problem(user_id: uuid.UUID, found: Status, state: State) -> None:
    _note(user_id, found, {"problem": state.value})


def note_limited(user_id: uuid.UUID, found: Status, retry_after: float | None) -> float:
    """Groq wants a pause: it is not asked with this key before then. Returns the seconds."""
    wait = DEFAULT_WAIT if retry_after is None else timedelta(seconds=max(1.0, retry_after))
    wait = min(wait, MAX_WAIT)
    _note(user_id, found, {"limited_until": datetime.now(UTC) + wait})
    return wait.total_seconds()


def _note(user_id: uuid.UUID, found: Status, values: dict[str, object]) -> None:
    """On the key the call was made with: one saved in the meantime keeps its clean record. Best
    effort: a note that could not be written must not fail an answered call."""
    try:
        with session_scope() as db:
            db.execute(
                update(UserAIKey)
                .where(UserAIKey.user_id == user_id, UserAIKey.added_at == found.added_at)
                .values(**values)
            )
    except Exception:
        logger.warning("Could not note the state of an AI key", exc_info=True)
