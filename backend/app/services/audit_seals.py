"""Proof that nobody changed the audit trail afterwards (Parth — FR-36, NFR-13, ADR-70).

The database already refuses to change or delete ``audit_log`` rows (a trigger) and nobody who is
signed in may try (row level security). That does not stop a person who has the database password:
they can drop the trigger. So every hour the new entries are sealed. A seal is a keyed digest (HMAC)
of the entries and of the seal before it; the key comes from ``JOIN_CODE_PEPPER``, which is never in
the database. An entry changed, added or removed later no longer fits its seal, and a seal cannot be
made again without the key.

What it does not show: an entry that was gone before its seal was made (an hour at most), and the
newest seals and their entries removed together. For the second, each seal's number is also in the
worker's log.
"""

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session

from app.core.sealing import derive_key
from app.models import AuditLog, AuditSeal
from app.services.system_status import Component, State, report

logger = logging.getLogger(__name__)

# ``audit_log.at`` is when a transaction began. The longest one is a background job, which is
# stopped after 20 minutes: an hour later, no entry with an earlier time can still arrive.
SETTLE = timedelta(hours=1)
_LOCK = 7_020_028  # any number, the same for every worker
_ROWS = 2000


@dataclass(frozen=True)
class Check:
    seals: int = 0
    entries: int = 0  # covered by the seals that fit
    until: datetime | None = None  # everything up to here is sealed
    broken: tuple[int, ...] = ()
    unreadable: tuple[int, ...] = ()  # made with another JOIN_CODE_PEPPER


def _key() -> bytes:
    return derive_key("audit:seals")


def _key_id(key: bytes) -> str:
    return hmac.new(key, b"id", hashlib.sha256).hexdigest()[:16]


def _digest(
    db: Session, key: bytes, previous: AuditSeal | None, number: int, until: datetime
) -> tuple[int, str]:
    """``(entries, digest)`` of what is in the trail now between the previous seal and ``until``."""
    query = select(
        AuditLog.id,
        AuditLog.workspace_id,
        AuditLog.actor_id,
        AuditLog.finding_id,
        AuditLog.requirement_id,
        AuditLog.action,
        cast(AuditLog.details, Text),  # JSONB has one way to write a value
        AuditLog.at,
    ).where(AuditLog.at <= until)
    if previous is not None:
        query = query.where(AuditLog.at > previous.until)
    mac = hmac.new(key, digestmod=hashlib.sha256)
    head = [number, _utc(until), previous.digest if previous is not None else None]
    mac.update(json.dumps(head).encode())
    entries = 0
    rows = db.execute(query.order_by(AuditLog.at, AuditLog.id).execution_options(yield_per=_ROWS))
    for *ids, action, details, at in rows:
        line = [*(str(value) if value else None for value in ids), action, details, _utc(at)]
        mac.update(b"\n" + json.dumps(line).encode())
        entries += 1
    return entries, mac.hexdigest()


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def seal(db: Session, now: datetime | None = None) -> AuditSeal | None:
    """Seal what came in since the last seal. ``None`` when nothing did. Commits."""
    db.execute(select(func.pg_advisory_xact_lock(_LOCK)))  # two workers never write the same number
    last = db.scalar(select(AuditSeal).order_by(AuditSeal.number.desc()).limit(1))
    until = (now or datetime.now(UTC)) - SETTLE
    if last is not None and until <= last.until:
        db.rollback()
        return None
    key = _key()
    number = last.number + 1 if last is not None else 1
    entries, digest = _digest(db, key, last, number, until)
    if not entries:
        db.rollback()
        return None
    row = AuditSeal(number=number, until=until, entries=entries, digest=digest, key_id=_key_id(key))
    db.add(row)
    db.commit()
    logger.info("Audit trail: seal %d covers %d entries, digest %s", number, entries, digest)
    return row


def check(db: Session) -> Check:
    """Work every seal out again from what the trail holds now."""
    key = _key()
    key_id = _key_id(key)
    broken: list[int] = []
    unreadable: list[int] = []
    count = entries = 0
    previous: AuditSeal | None = None
    for row in db.scalars(select(AuditSeal).order_by(AuditSeal.number)).all():
        count += 1
        if row.number != (previous.number + 1 if previous is not None else 1):
            broken.append(row.number)  # the seal before it is gone
        elif row.key_id != key_id:
            unreadable.append(row.number)
        else:
            found, digest = _digest(db, key, previous, row.number, row.until)
            if hmac.compare_digest(digest, row.digest) and found == row.entries:
                entries += found
            else:
                broken.append(row.number)
        previous = row
    if broken:
        logger.error("Audit trail: seals %s do not fit the entries any more", broken)
    until = previous.until if previous is not None else None
    return Check(count, entries, until, tuple(broken), tuple(unreadable))


def check_and_report(db: Session) -> Check:
    """:func:`check`, with its result on the *System status* tab."""
    result = check(db)
    if result.broken:
        detail = "Entries were changed or removed after they were sealed. See the worker's log."
        report(Component.AUDIT_TRAIL, State.UNAVAILABLE, detail)
    elif result.unreadable:
        detail = f"{len(result.unreadable)} seals were made with an earlier JOIN_CODE_PEPPER."
        report(Component.AUDIT_TRAIL, State.UNKNOWN, detail)
    else:
        detail = f"{result.entries} entries are sealed and unchanged."
        report(Component.AUDIT_TRAIL, State.OPERATIONAL, detail)
    return result
