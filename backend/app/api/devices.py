"""Where the signed-in person is signed in, and signing out from there (Parth — ADR-56)."""

import uuid

from fastapi import APIRouter

from app.api.deps import Authenticated, DbSession
from app.core.auth import CurrentSessionId
from app.core.errors import ConflictError, NotFoundError
from app.schemas.auth import DeviceRead
from app.schemas.common import ErrorResponse
from app.services import devices

router = APIRouter(prefix="/auth/sessions", tags=["auth"])


@router.get("", response_model=list[DeviceRead], summary="The devices you are signed in on")
def list_devices(user: Authenticated, current: CurrentSessionId, db: DbSession) -> list[DeviceRead]:
    return [
        DeviceRead(
            id=row.id,
            device=row.device,
            signed_in_at=row.created_at,
            last_used_at=row.last_used_at,
            current=row.id == current,
        )
        for row in devices.signed_in(db, user.id)
    ]


@router.delete(
    "/{session_id}",
    status_code=204,
    summary="Sign out one of your devices",
    responses={404: {"model": ErrorResponse}},
)
def sign_out(session_id: uuid.UUID, user: Authenticated, db: DbSession) -> None:
    if not devices.end(db, user.id, session_id):
        raise NotFoundError("You are not signed in there")


@router.post(
    "/end-others",
    status_code=204,
    summary="Sign out every device but this one",
    responses={
        409: {
            "model": ErrorResponse,
            "description": "`session_unknown`: the token is from before ADR-56; refresh it first",
        }
    },
)
def sign_out_others(user: Authenticated, current: CurrentSessionId, db: DbSession) -> None:
    if current is None:  # it would sign this device out as well
        raise ConflictError("Reload the page and try again", code="session_unknown")
    devices.end_others(db, user.id, current)
