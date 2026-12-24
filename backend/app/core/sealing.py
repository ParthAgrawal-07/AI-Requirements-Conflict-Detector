"""Encrypting the few values the database must hold but must not show (ADR-53, ADR-55).

The keys come from ``JOIN_CODE_PEPPER``, which is never in the database, so a leaked dump holds
nothing usable. Each purpose has a key of its own. A new pepper makes stored values unreadable:
:func:`unseal` then answers ``None``, and the value has to be entered again.
"""

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def derive_key(purpose: str) -> bytes:
    pepper = get_settings().join_code_pepper.get_secret_value().encode()
    return hmac.new(pepper, purpose.encode(), hashlib.sha256).digest()


def _fernet(purpose: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(derive_key(purpose)))


def seal(purpose: str, value: str) -> str:
    return _fernet(purpose).encrypt(value.encode()).decode()


def unseal(purpose: str, sealed: str) -> str | None:
    """The value, or ``None`` when it was stored under another key."""
    try:
        return _fernet(purpose).decrypt(sealed.encode()).decode()
    except InvalidToken:
        return None
