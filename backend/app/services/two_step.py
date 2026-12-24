"""Two-step sign-in with an authenticator app (Parth — US-19, NFR-11, ADR-55).

The second step is a time-based code (TOTP, RFC 6238: SHA-1, 30 seconds, 6 digits), the kind every
authenticator app makes. What keeps it a real second step:

* the shared key is stored encrypted under a key that is not in the database;
* a code works once. ``last_step`` only moves forward, in one conditional UPDATE, so two requests
  with the same code cannot both pass;
* one step early or late is accepted, because phones' clocks drift;
* guesses are limited per person by the callers (:data:`GUESSES_PER_HOUR`).

Ten recovery codes stand in for a lost phone. They are 80 random bits each, so a plain SHA-256 is
enough to store them, and unlike the key they still work after ``JOIN_CODE_PEPPER`` is changed.
Without phone and codes, somebody with access to the server runs ``app.cli reset-two-step``.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import sealing
from app.core.errors import ConflictError, TwoStepInvalidError
from app.models import TwoStep, TwoStepRecoveryCode, User

ISSUER = "CohereSpace"
STEP_SECONDS = 30
DIGITS = 6
RECOVERY_CODES = 10
GUESSES_PER_HOUR = 10
_SEALED_AS = "two-step:secret"

clock: Callable[[], float] = time.time  # tests move it


@dataclass(frozen=True)
class Status:
    enabled_at: datetime | None
    recovery_codes_left: int


@dataclass(frozen=True)
class Setup:
    secret: str  # for typing in by hand
    uri: str  # for the QR code


def code_at(secret: str, step: int) -> str:
    """The code an authenticator app shows during ``step`` (RFC 4226 §5.3)."""
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def current_step() -> int:
    return int(clock()) // STEP_SECONDS


def status(db: Session, user_id: uuid.UUID) -> Status:
    enabled_at = db.scalar(select(TwoStep.confirmed_at).where(TwoStep.user_id == user_id))
    left = db.scalar(
        select(func.count()).where(
            TwoStepRecoveryCode.user_id == user_id, TwoStepRecoveryCode.used_at.is_(None)
        )
    )
    return Status(enabled_at, left or 0)


def is_on(db: Session, user_id: uuid.UUID) -> bool:
    return status(db, user_id).enabled_at is not None


def set_up(db: Session, user: User) -> Setup:
    """A new key for the person's app. Nothing changes at sign-in until :func:`confirm`."""
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    sealed = sealing.seal(_SEALED_AS, secret)
    # Never over a confirmed app: that would switch it off without a code.
    stored = db.scalar(
        insert(TwoStep)
        .values(user_id=user.id, sealed_secret=sealed)
        .on_conflict_do_update(
            index_elements=[TwoStep.user_id],
            set_={"sealed_secret": sealed, "last_step": 0},
            where=TwoStep.confirmed_at.is_(None),
        )
        .returning(TwoStep.user_id)
    )
    if stored is None:
        raise ConflictError("Two-step sign-in is already on", code="two_step_already_on")
    db.commit()
    label = quote(f"{ISSUER}:{user.email}")
    query = urlencode({"secret": secret, "issuer": ISSUER})
    return Setup(secret, f"otpauth://totp/{label}?{query}")


def confirm(db: Session, user_id: uuid.UUID, code: str) -> list[str]:
    """Switch it on, once the app gave a right code. Returns the recovery codes, this once."""
    if is_on(db, user_id):
        raise ConflictError("Two-step sign-in is already on", code="two_step_already_on")
    if not _use_app_code(db, user_id, _clean(code)):
        raise TwoStepInvalidError()
    db.execute(
        update(TwoStep).where(TwoStep.user_id == user_id).values(confirmed_at=datetime.now(UTC))
    )
    codes = _new_recovery_codes(db, user_id)
    db.commit()
    return codes


def check(db: Session, user_id: uuid.UUID, code: str) -> None:
    """Use up one code, from the app or a recovery code. Raises :class:`TwoStepInvalidError`."""
    cleaned = _clean(code)
    use = _use_app_code if len(cleaned) == DIGITS else _use_recovery_code
    if not use(db, user_id, cleaned):
        raise TwoStepInvalidError()
    db.commit()


def renew_recovery_codes(db: Session, user_id: uuid.UUID, code: str) -> list[str]:
    """Ten new recovery codes; the old ones stop working."""
    check(db, user_id, code)
    codes = _new_recovery_codes(db, user_id)
    db.commit()
    return codes


def switch_off(db: Session, user_id: uuid.UUID) -> bool:
    """Back to a password only. ``False`` when it was not on."""
    was_on = is_on(db, user_id)
    db.execute(delete(TwoStepRecoveryCode).where(TwoStepRecoveryCode.user_id == user_id))
    db.execute(delete(TwoStep).where(TwoStep.user_id == user_id))
    db.commit()
    return was_on


def _clean(code: str) -> str:
    return "".join(code.split()).replace("-", "").upper()


def _use_app_code(db: Session, user_id: uuid.UUID, code: str) -> bool:
    sealed = db.scalar(select(TwoStep.sealed_secret).where(TwoStep.user_id == user_id))
    secret = sealing.unseal(_SEALED_AS, sealed) if sealed else None
    if secret is None:
        return False
    now = current_step()
    for step in (now - 1, now, now + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            used = db.scalar(
                update(TwoStep)
                .where(TwoStep.user_id == user_id, TwoStep.last_step < step)
                .values(last_step=step)
                .returning(TwoStep.user_id)
            )
            return used is not None
    return False


def _use_recovery_code(db: Session, user_id: uuid.UUID, code: str) -> bool:
    used = db.scalar(
        update(TwoStepRecoveryCode)
        .where(
            TwoStepRecoveryCode.user_id == user_id,
            TwoStepRecoveryCode.code_hash == _hash(code),
            TwoStepRecoveryCode.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
        .returning(TwoStepRecoveryCode.id)
    )
    return used is not None


def _new_recovery_codes(db: Session, user_id: uuid.UUID) -> list[str]:
    db.execute(delete(TwoStepRecoveryCode).where(TwoStepRecoveryCode.user_id == user_id))
    codes = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    db.add_all(TwoStepRecoveryCode(user_id=user_id, code_hash=_hash(code)) for code in codes)
    return ["-".join(code[i : i + 4] for i in range(0, 16, 4)) for code in codes]


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()
