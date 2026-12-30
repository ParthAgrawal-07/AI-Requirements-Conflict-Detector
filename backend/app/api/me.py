"""``/me`` routes (Parth — US-27, FR-48).

``GET /me/permissions?project=<id>`` (or ``?workspace=<id>``) tells the UI which actions to show.
It is a *convenience*, never the gate: every route enforces its permission server-side with
``require_permission`` regardless of what the UI hides.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import Authenticated, DbSession
from app.api.two_step import limit_code_guesses
from app.core.errors import BadRequestError
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.security import verify_password
from app.schemas.auth import PasswordConfirmation, RoleRef
from app.schemas.common import ErrorResponse
from app.schemas.permissions import MyPermissions
from app.services import deletion, flags
from app.services.access import Scope, build_access_context, resolve_scope

router = APIRouter(prefix="/me", tags=["me"])


@router.get(
    "/permissions",
    response_model=MyPermissions,
    summary="The caller's effective permissions in a project or workspace",
    responses={
        400: {"model": ErrorResponse, "description": "Neither `project` nor `workspace` was given"},
        404: {"model": ErrorResponse, "description": "Not a member (or no such project/workspace)"},
    },
)
def my_permissions(
    user: Authenticated,
    db: DbSession,
    project: Annotated[uuid.UUID | None, Query(description="Project id")] = None,
    workspace: Annotated[uuid.UUID | None, Query(description="Workspace id")] = None,
) -> MyPermissions:
    if project is None and workspace is None:
        raise BadRequestError("Provide `project` or `workspace`", code="scope_required")
    # A project fixes its workspace; when both are given they must agree (else: not found).
    params: dict[str, object] = {}
    if workspace is not None:
        params["workspace_id"] = workspace
    if project is not None:
        params["project_id"] = project
    scope: Scope = resolve_scope(db, params)
    context = build_access_context(db, user, scope)
    return MyPermissions(
        workspace_id=context.workspace_id,
        project_id=context.project_id,
        role=RoleRef(
            id=context.role.id, name=context.role.name, is_default=context.role.is_default
        ),
        permissions=sorted(context.permissions),
        protected_only=sorted(context.protected_only),
        flags=flags.all_for(db, context.workspace_id),
    )


@router.post(
    "/delete-account",
    status_code=204,
    summary="Delete your own account for good (ADR-76)",
    responses={
        400: {"model": ErrorResponse, "description": "`wrong_password`"},
        409: {
            "model": ErrorResponse,
            "description": "`last_owner` of a workspace, or `platform_admin`",
        },
        429: {"model": ErrorResponse, "description": "Too many attempts"},
    },
)
def delete_account(
    body: PasswordConfirmation,
    user: Authenticated,
    db: DbSession,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> None:
    limit_code_guesses(limiter, user)
    if not verify_password(body.password, user.hashed_password):
        raise BadRequestError("That is not your password", code="wrong_password")
    deletion.delete_account(db, user=user)
