"""The devices a person is signed in on (Parth — US-19, NFR-11, ADR-56).

``app.services.sessions`` issues and rotates tokens; this module keeps the row behind each session,
so that a person can see where they are signed in and end a session from somewhere else. Ending one
takes effect at the next request, because :func:`has_ended` is asked for every access token.

Sessions from before this table have no row until their next refresh, which writes one.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import UserSession

UNKNOWN = "Unknown device"
# The first match wins: Edge and Opera also call themselves Chrome, and Chrome calls itself Safari.
_BROWSERS = (
    (r"Edg(e|A|iOS)?/", "Edge"),
    (r"OPR/|Opera", "Opera"),
    (r"SamsungBrowser/", "Samsung Internet"),
    (r"Firefox/|FxiOS/", "Firefox"),
    (r"Chrome/|CriOS/", "Chrome"),
    (r"Version/.*Safari/", "Safari"),
)
_SYSTEMS = (
    (r"iPhone", "iPhone"),
    (r"iPad", "iPad"),
    (r"Android", "Android"),
    (r"CrOS", "ChromeOS"),
    (r"Windows", "Windows"),
    (r"Macintosh|Mac OS X", "Mac"),
    (r"Linux", "Linux"),
)


def device_name(user_agent: str | None) -> str:
    """ "Firefox on Linux", or the program's own name ("curl"). Never more than 80 characters."""
    text = (user_agent or "")[:500]
    browser = next((name for pattern, name in _BROWSERS if re.search(pattern, text)), None)
    system = next((name for pattern, name in _SYSTEMS if re.search(pattern, text)), None)
    if browser and system:
        return f"{browser} on {system}"
    if browser or system:
        return browser or system or UNKNOWN
    program = re.match(r"[A-Za-z][\w.-]{0,39}(?=/|$)", text)
    return program.group() if program else UNKNOWN


def remember(
    db: Session, session_id: uuid.UUID, user_id: uuid.UUID, *, device: str, expires_at: datetime
) -> bool:
    """Note that the session is in use. ``False`` when it was ended: it must not go on."""
    used = {"device": device, "last_used_at": datetime.now(UTC), "expires_at": expires_at}
    alive = db.scalar(
        insert(UserSession)
        .values(id=session_id, user_id=user_id, **used)
        .on_conflict_do_update(
            index_elements=[UserSession.id], set_=used, where=UserSession.ended_at.is_(None)
        )
        .returning(UserSession.id)
    )
    db.commit()
    return alive is not None


def has_ended(db: Session, session_id: uuid.UUID) -> bool:
    ended_at = db.scalar(select(UserSession.ended_at).where(UserSession.id == session_id))
    return ended_at is not None


def signed_in(db: Session, user_id: uuid.UUID) -> list[UserSession]:
    return list(
        db.scalars(
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.ended_at.is_(None),
                UserSession.expires_at > datetime.now(UTC),
            )
            .order_by(UserSession.last_used_at.desc(), UserSession.id)
        )
    )


def end(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
    """End one of the person's own sessions. ``False`` when they have no such session."""
    ended = db.scalar(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.user_id == user_id)
        .values(ended_at=func.coalesce(UserSession.ended_at, func.now()))
        .returning(UserSession.id)
    )
    db.commit()
    return ended is not None


def end_others(db: Session, user_id: uuid.UUID, keep: uuid.UUID | None) -> int:
    """End every session of the person but ``keep``. Returns how many."""
    query = update(UserSession).where(
        UserSession.user_id == user_id, UserSession.ended_at.is_(None)
    )
    if keep is not None:
        query = query.where(UserSession.id != keep)
    ended = db.scalars(query.values(ended_at=func.now()).returning(UserSession.id)).all()
    db.commit()
    return len(ended)


def forget_old(db: Session) -> int:
    """Delete rows no token can belong to any more. An ended one must outlive its tokens."""
    gone = db.scalars(
        delete(UserSession)
        .where(UserSession.expires_at < datetime.now(UTC) - timedelta(days=1))
        .returning(UserSession.id)
    ).all()
    db.commit()
    return len(gone)
