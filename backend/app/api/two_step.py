"""Two-step sign-in settings of the signed-in person (Parth — US-19, NFR-11, ADR-55).

Every change asks for the password again, and once it is on for a code too: an unlocked laptop
must not be enough to switch it off, or to lock its owner out by switching it on. The guesses
count towards the same limits as at sign-in.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response

from app.api.deps import Authenticated, DbSession
from app.core.auth import CurrentSessionId
from app.core.config import get_settings
from app.core.errors import ForbiddenError
from app.core.rate_limit import RateLimiter, enforce, get_rate_limiter, hash_key_part
from app.core.security import verify_password
from app.models import User
from app.schemas.auth import (
    PasswordConfirmation,
    RecoveryCodes,
    TwoStepChange,
    TwoStepCode,
    TwoStepSetup,
    TwoStepStatus,
)
from app.schemas.common import ErrorResponse
from app.services import devices, two_step

router = APIRouter(prefix="/auth/two-step", tags=["auth"])

Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
WRONG: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorResponse, "description": "`wrong_password`, or `two_step_invalid`"},
    429: {"model": ErrorResponse, "description": "Too many attempts"},
}


class WrongPasswordError(ForbiddenError):
    """403 and not 401: the session is fine, so the client must not sign the person out."""

    code = "wrong_password"

    def __init__(self) -> None:
        super().__init__("That password is not right")


def limit_code_guesses(limiter: RateLimiter, user: User) -> None:
    """Six digits can be guessed; ten tries an hour cannot do it (also used by sign-in)."""
    enforce(limiter, f"two-step:{user.id}", limit=two_step.GUESSES_PER_HOUR, window_seconds=60 * 60)


def _confirm_password(limiter: RateLimiter, user: User, password: str) -> None:
    enforce(
        limiter,
        f"login:email:{hash_key_part(user.email)}",
        limit=get_settings().login_attempts_per_minute,
    )
    if not verify_password(password, user.hashed_password):
        raise WrongPasswordError()


def _never_cached(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("", response_model=TwoStepStatus, summary="Whether two-step sign-in is on")
def read_status(user: Authenticated, db: DbSession) -> TwoStepStatus:
    return TwoStepStatus.model_validate(two_step.status(db, user.id), from_attributes=True)


@router.post(
    "/setup",
    response_model=TwoStepSetup,
    summary="Get the key for an authenticator app (nothing changes until it is confirmed)",
    responses={**WRONG, 409: {"model": ErrorResponse, "description": "`two_step_already_on`"}},
)
def set_up(
    body: PasswordConfirmation,
    user: Authenticated,
    db: DbSession,
    limiter: Limiter,
    response: Response,
) -> TwoStepSetup:
    _confirm_password(limiter, user, body.password)
    _never_cached(response)
    return TwoStepSetup.model_validate(two_step.set_up(db, user), from_attributes=True)


@router.post(
    "/confirm",
    response_model=RecoveryCodes,
    summary="Switch two-step sign-in on with a first code; returns the recovery codes once",
    responses={**WRONG, 409: {"model": ErrorResponse, "description": "`two_step_already_on`"}},
)
def confirm(
    body: TwoStepCode,
    user: Authenticated,
    current: CurrentSessionId,
    db: DbSession,
    limiter: Limiter,
    response: Response,
) -> RecoveryCodes:
    limit_code_guesses(limiter, user)
    codes = two_step.confirm(db, user.id, body.code)
    # Whoever got in with the password alone must not stay in (ADR-56).
    devices.end_others(db, user.id, current)
    _never_cached(response)
    return RecoveryCodes(recovery_codes=codes)


@router.post(
    "/recovery-codes",
    response_model=RecoveryCodes,
    summary="Replace the recovery codes",
    responses=WRONG,
)
def renew_recovery_codes(
    body: TwoStepChange, user: Authenticated, db: DbSession, limiter: Limiter, response: Response
) -> RecoveryCodes:
    _confirm_password(limiter, user, body.password)
    limit_code_guesses(limiter, user)
    _never_cached(response)
    return RecoveryCodes(recovery_codes=two_step.renew_recovery_codes(db, user.id, body.code))


@router.post("/off", status_code=204, summary="Switch two-step sign-in off", responses=WRONG)
def switch_off(body: TwoStepChange, user: Authenticated, db: DbSession, limiter: Limiter) -> None:
    _confirm_password(limiter, user, body.password)
    limit_code_guesses(limiter, user)
    two_step.check(db, user.id, body.code)
    two_step.switch_off(db, user.id)
