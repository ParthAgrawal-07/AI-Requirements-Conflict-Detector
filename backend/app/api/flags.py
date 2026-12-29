"""Feature switches for platform administrators (Parth — NFR-08, ADR-67).

What is on in a workspace comes with ``GET /me/permissions``, which every page asks for anyway.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import Authenticated, DbSession
from app.core.config import get_settings
from app.core.errors import ForbiddenError
from app.models import User
from app.schemas.common import ErrorResponse
from app.schemas.flags import FlagChange, FlagRead
from app.services import flags, two_step
from app.services.flags import FlagState

router = APIRouter(prefix="/admin/flags", tags=["feature switches"])

_ERRORS: dict[int | str, dict[str, Any]] = {403: {"model": ErrorResponse}}


def _admin(user: Authenticated, db: DbSession) -> User:
    if not user.is_platform_admin:
        raise ForbiddenError("Only platform administrators can switch features")
    if get_settings().admin_requires_two_step and not two_step.is_on(db, user.id):  # ADR-71
        raise ForbiddenError("Switch on two-step sign-in under Your account first")
    return user


Admin = Annotated[User, Depends(_admin)]


def _read(state: FlagState) -> FlagRead:
    return FlagRead(
        name=state.flag.value,
        title=state.known.title,
        about=state.known.about,
        percent=state.percent,
        shared_out=state.known.shared_out,
        updated_at=state.updated_at,
        updated_by=state.updated_by,
    )


@router.get("", response_model=list[FlagRead], summary="Every feature switch", responses=_ERRORS)
def list_flags(user: Admin, db: DbSession) -> list[FlagRead]:
    return [_read(state) for state in flags.list_all(db)]


@router.put(
    "/{name}",
    response_model=FlagRead,
    summary="Switch a feature on, off, or on for a share of the workspaces",
    responses={**_ERRORS, 404: {"model": ErrorResponse}},
)
def set_flag(name: str, body: FlagChange, user: Admin, db: DbSession) -> FlagRead:
    return _read(flags.change(db, name, body.percent, actor=user))
