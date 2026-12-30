"""A forgotten password (Parth — ADR-75, FR-37, NFR-35).

:func:`start` returns the e-mail with a link, or ``None`` for an address without an active account;
the route answers the same either way. :func:`finish` trades the link's token for a new password.

The token is signed, and stored nowhere. It carries a proof made from the password hash it replaces,
so it stops working once the password has changed: a link works once, and an older link dies with it.
A new password ends every session of the person. Two-step sign-in stays on.
"""

import hashlib
import hmac
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BadRequestError, ResetLinkInvalidError
from app.core.mail import Mail
from app.core.security import (
    TokenError,
    WeakPasswordError,
    create_reset_token,
    decode_reset_token,
    hash_password,
    validate_password_strength,
)
from app.models import User
from app.services import devices
from app.services.users import get_user_by_email

logger = logging.getLogger(__name__)


def _proof(user: User) -> str:
    secret = get_settings().jwt_secret.get_secret_value().encode("utf-8")
    message = f"password-reset:{user.hashed_password}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def start(db: Session, *, email: str) -> Mail | None:
    user = get_user_by_email(db, email)
    if user is None or not user.is_active:
        return None
    settings = get_settings()
    minutes = settings.password_reset_ttl_minutes
    token = create_reset_token(
        user.id, proof=_proof(user), expires_delta=timedelta(minutes=minutes)
    )
    return Mail(
        to=user.email,
        subject="Set a new password",
        body=(
            f"Hello {user.full_name},\n\n"
            "Someone (hopefully you) asked for a new password for your CohereSpace account.\n"
            "Set it here:\n\n"
            f"{settings.app_base_url.rstrip('/')}/reset-password?token={token}\n\n"
            f"The link works once and expires in {minutes} minutes. A new password signs you out\n"
            "everywhere.\n"
            "If this was not you, ignore this message. Your password stays as it is.\n"
        ),
    )


def finish(db: Session, *, token: str, password: str) -> None:
    try:
        user_id, proof = decode_reset_token(token)
    except TokenError:
        raise ResetLinkInvalidError() from None
    # Locked, so that of two uses at the same time only one finds the old password hash.
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or not user.is_active or not hmac.compare_digest(proof, _proof(user)):
        db.rollback()
        raise ResetLinkInvalidError()
    try:
        validate_password_strength(password)
    except WeakPasswordError as exc:
        db.rollback()
        raise BadRequestError(str(exc), code="weak_password") from None
    user.hashed_password = hash_password(password)
    devices.end_others(db, user.id, keep=None)  # commits the password with it
    logger.info("Password reset for user %s", user.id)
