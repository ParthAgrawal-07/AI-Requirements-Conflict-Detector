"""What must stay secret about a webhook (ADR-53).

Both keys come from ``JOIN_CODE_PEPPER``, which is never in the database, so a leaked dump gives
nobody a working Slack address or a signing secret. A new pepper makes stored addresses unreadable:
they have to be entered again, like the join codes it also ends.
"""

import base64
import hashlib
import hmac
import uuid

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _key(purpose: str) -> bytes:
    pepper = get_settings().join_code_pepper.get_secret_value().encode()
    return hmac.new(pepper, f"webhooks:{purpose}".encode(), hashlib.sha256).digest()


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_key("address")))


def seal(url: str) -> str:
    return _fernet().encrypt(url.encode()).decode()


def unseal(sealed: str) -> str | None:
    """The address, or ``None`` when it was stored under another key."""
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except InvalidToken:
        return None


def _signing_key(webhook_id: uuid.UUID, version: int) -> bytes:
    return hmac.new(_key("signing"), f"{webhook_id}:{version}".encode(), hashlib.sha256).digest()


def signing_secret(webhook_id: uuid.UUID, version: int) -> str:
    """What the receiver checks signatures with, in the Standard Webhooks notation."""
    return "whsec_" + base64.b64encode(_signing_key(webhook_id, version)).decode()


def sign(webhook_id: uuid.UUID, version: int, message_id: str, timestamp: int, body: bytes) -> str:
    """The ``webhook-signature`` header (standardwebhooks.com): ``v1,<base64 HMAC-SHA256>``."""
    signed = f"{message_id}.{timestamp}.".encode() + body
    digest = hmac.new(_signing_key(webhook_id, version), signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()
