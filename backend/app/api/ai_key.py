"""The signed-in person's own Groq key (Parth — NFR-12, NFR-14, ADR-57).

=============================  ================================================================
``GET /me/groq-key``           whether there is one, since when, and whether it works
``PUT /me/groq-key``           save or replace it; Groq is asked first, and a refused key is not kept
``POST /me/groq-key/test``     ask Groq about the saved key again
``DELETE /me/groq-key``        forget it
=============================  ================================================================

No reply holds the key or a part of it, and no error repeats it. Each person sees and changes only
their own; there is no route to another person's, for an administrator either.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

from app.api.deps import Authenticated, DbSession
from app.classification.llm_client import LLMUnavailableError
from app.classification.own_key import check_groq_key
from app.core.errors import AppError
from app.core.rate_limit import RateLimiter, enforce, get_rate_limiter
from app.models import User
from app.schemas.common import ErrorResponse
from app.services import ai_keys
from app.services.ai_keys import AIKeyProblemError, State

router = APIRouter(prefix="/me/groq-key", tags=["me"])

CHECKS_PER_HOUR = 20
MIN_LENGTH, MAX_LENGTH = 20, 200

Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
KeyCheck = Callable[[str], State]


def get_key_check() -> KeyCheck:
    """Asks Groq about a key; tests put a stand-in here."""
    return check_groq_key


Check = Annotated[KeyCheck, Depends(get_key_check)]
_ERRORS: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "`ai_key_<state>`: Groq does not take the key"},
    429: {"model": ErrorResponse, "description": "Too many checks"},
    503: {"model": ErrorResponse, "description": "`groq_unavailable`: nothing was changed"},
}


class GroqKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: SecretStr

    @field_validator("key")
    @classmethod
    def looks_like_a_key(cls, value: SecretStr) -> SecretStr:
        """Only the shape; Groq says whether it is right. The message never repeats the value."""
        key = value.get_secret_value().strip()
        if not (MIN_LENGTH <= len(key) <= MAX_LENGTH and key.isascii() and key.isprintable()):
            raise ValueError("This does not look like a Groq key")
        if any(c.isspace() for c in key):
            raise ValueError("A Groq key has no spaces")
        return SecretStr(key)


class GroqKeyStatus(BaseModel):
    state: State
    message: str
    added_at: datetime | None
    last_used_at: datetime | None
    limited_until: datetime | None


def _read(db: DbSession, user: User) -> GroqKeyStatus:
    found = ai_keys.status(db, user.id)
    return GroqKeyStatus(
        state=found.state,
        message=ai_keys.explain(found.state),
        added_at=found.added_at,
        last_used_at=found.last_used_at,
        limited_until=found.limited_until,
    )


def _ask_groq(limiter: RateLimiter, user: User, check: KeyCheck, key: str) -> State:
    enforce(limiter, f"groq-key:{user.id}", limit=CHECKS_PER_HOUR, window_seconds=60 * 60)
    try:
        return check(key)
    except LLMUnavailableError:
        raise AppError(
            "Groq does not answer right now, so the key could not be checked. Nothing was changed.",
            status_code=503,
            code="groq_unavailable",
        ) from None


@router.get("", response_model=GroqKeyStatus, summary="Whether your Groq key is set and works")
def read_key(user: Authenticated, db: DbSession, response: Response) -> GroqKeyStatus:
    response.headers["Cache-Control"] = "no-store"
    return _read(db, user)


@router.put(
    "",
    response_model=GroqKeyStatus,
    summary="Save or replace your Groq key (checked with Groq first, never shown again)",
    responses={**_ERRORS, 422: {"model": ErrorResponse}},
)
def save_key(
    body: GroqKeyIn, user: Authenticated, db: DbSession, limiter: Limiter, check: Check
) -> GroqKeyStatus:
    key = body.key.get_secret_value()
    state = _ask_groq(limiter, user, check, key)
    if state is not State.READY:
        raise AIKeyProblemError(state, there=False)
    ai_keys.save(db, user.id, key)
    return _read(db, user)


@router.post(
    "/test", response_model=GroqKeyStatus, summary="Test your saved Groq key", responses=_ERRORS
)
def test_key(user: Authenticated, db: DbSession, limiter: Limiter, check: Check) -> GroqKeyStatus:
    key = ai_keys.saved_key(db, user.id)
    if key is None:
        raise AIKeyProblemError(ai_keys.status(db, user.id).state, there=False)
    ai_keys.record_check(db, user.id, _ask_groq(limiter, user, check, key))
    return _read(db, user)


@router.delete("", status_code=204, summary="Remove your Groq key")
def remove_key(user: Authenticated, db: DbSession) -> None:
    ai_keys.remove(db, user.id)
