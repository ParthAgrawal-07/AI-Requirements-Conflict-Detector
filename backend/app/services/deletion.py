"""Deleting a project, a workspace or one's own account for good (Parth — ADR-76, NFR-14).

* A **project** goes with everything in it, its uploaded files included. Only an Owner of the workspace
  may do it, by typing the project's name.
* A **workspace** goes with all its projects, memberships, roles and join codes, in the same way.
* An **account** loses its name, address, password, keys and sessions, and nobody can sign in to it
  again. The empty row stays, because what the person wrote in a team's workspace belongs to the team
  and stays there, as the work of "Deleted user".

The audit trail stays: it holds identifiers only, and an entry says who deleted what (ADR-70). This is
the human action that ADR-06 asks for; nothing here is ever called by a job or by the AI.
"""

import logging
import secrets
import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core import row_security
from app.core.errors import BadRequestError, ConflictError
from app.core.security import hash_password
from app.models import (
    AuditAction,
    AuditLog,
    ChangeLogVisit,
    ChangeRequest,
    ChannelRead,
    Comment,
    Document,
    Issue,
    JoinCode,
    JoinRequest,
    Membership,
    Notification,
    PendingRegistration,
    Project,
    ProjectMember,
    Requirement,
    RequirementDraft,
    TwoStep,
    TwoStepRecoveryCode,
    User,
    UserAIKey,
    UserSession,
    Watch,
    Workspace,
)
from app.realtime import bus
from app.realtime.events import membership_revoked
from app.services import membership as membership_service
from app.services.storage import LocalFileStorage

logger = logging.getLogger(__name__)

DELETED_NAME = "Deleted user"


def _confirm(typed: str, name: str) -> None:
    if typed.strip() != name.strip():
        raise BadRequestError("The name does not match. Nothing was deleted.", code="name_mismatch")


def _erase_projects(db: Session, project_ids: list[uuid.UUID]) -> list[str]:
    """Delete the projects' rows in the caller's transaction. Returns the files that go with them."""
    # A large project takes longer than a request's statement may (ADR-59).
    db.execute(text("SET LOCAL statement_timeout = 0"))
    db.execute(select(Project.id).where(Project.id.in_(project_ids)).with_for_update())
    files = list(
        db.scalars(select(Document.storage_path).where(Document.project_id.in_(project_ids)))
    )
    # Comments name their subject without a foreign key, so nothing else would take them along.
    for subject in (Requirement, Issue, ChangeRequest):
        subjects = select(subject.id).where(subject.project_id.in_(project_ids))
        db.execute(delete(Comment).where(Comment.subject_id.in_(subjects)))
    # Requirements and documents restrict the deletion of their project; the rest cascades.
    db.execute(delete(Requirement).where(Requirement.project_id.in_(project_ids)))
    db.execute(delete(Document).where(Document.project_id.in_(project_ids)))
    db.execute(delete(Project).where(Project.id.in_(project_ids)))
    return files


def _remove_files(storage: LocalFileStorage, files: list[str]) -> None:
    """After the commit: a rolled back deletion must not have lost its files."""
    for key in files:
        try:
            storage.delete(key)
            left = storage.exists(key)
        except Exception:  # one file that cannot go must not keep the others
            logger.exception("Deleting a stored file failed")
            left = True
        if left:
            logger.error("The file %s of a deleted project is still stored; delete it by hand", key)


def delete_project(
    db: Session, *, project: Project, actor: User, typed_name: str, storage: LocalFileStorage
) -> None:
    _confirm(typed_name, project.name)
    project_id, workspace_id = project.id, project.workspace_id
    with row_security.unrestricted(db):
        files = _erase_projects(db, [project_id])
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=actor.id,
                action=AuditAction.PROJECT_DELETED,
                details={"project_id": str(project_id), "files": len(files)},
            )
        )
        db.commit()
    _remove_files(storage, files)


def delete_workspace(
    db: Session, *, workspace: Workspace, actor: User, typed_name: str, storage: LocalFileStorage
) -> None:
    _confirm(typed_name, workspace.name)
    workspace_id = workspace.id
    with row_security.unrestricted(db):
        projects = list(db.scalars(select(Project.id).where(Project.workspace_id == workspace_id)))
        members = list(
            db.scalars(
                select(Membership.user_id).where(
                    Membership.workspace_id == workspace_id, Membership.ended_at.is_(None)
                )
            )
        )
        files = _erase_projects(db, projects)
        # These hold on to the roles, which go with the workspace.
        for model in (JoinRequest, JoinCode, Membership):
            db.execute(delete(model).where(model.workspace_id == workspace_id))
        db.execute(delete(Workspace).where(Workspace.id == workspace_id))
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=actor.id,
                action=AuditAction.WORKSPACE_DELETED,
                details={"projects": [str(item) for item in projects], "files": len(files)},
            )
        )
        db.commit()
    _remove_files(storage, files)
    for user_id in members:  # closes their live connections
        bus.publish(membership_revoked(workspace_id=workspace_id, user_id=user_id))


def delete_account(db: Session, *, user: User) -> None:
    """The caller has checked the password."""
    if user.platform_role is not None:
        raise ConflictError(
            "An administrator of this server cannot delete their account here. Give the role to "
            "somebody else on the server first.",
            code="platform_admin",
        )
    user_id, email = user.id, user.email
    with row_security.unrestricted(db):
        memberships = list(
            db.scalars(
                select(Membership).where(
                    Membership.user_id == user_id, Membership.ended_at.is_(None)
                )
            )
        )
        kept = [m.workspace.name for m in memberships if membership_service.is_last_owner(db, m)]
        if kept:
            db.rollback()
            raise ConflictError(
                "You are the only Owner of "
                + ", ".join(sorted(kept))
                + ". Make somebody else Owner, or delete the workspace, first.",
                code="last_owner",
            )
        left = [m.workspace_id for m in memberships]
        for item in memberships:
            membership_service.end_own(db, item)
        for model in (
            UserAIKey,
            TwoStepRecoveryCode,
            TwoStep,
            UserSession,
            Notification,
            Watch,
            ChannelRead,
            ChangeLogVisit,
            JoinRequest,
            ProjectMember,
        ):
            db.execute(delete(model).where(model.user_id == user_id))
        db.execute(delete(RequirementDraft).where(RequirementDraft.author_id == user_id))
        db.execute(delete(PendingRegistration).where(PendingRegistration.email == email))
        user.full_name = DELETED_NAME
        user.email = f"deleted-{user_id}@deleted.invalid"  # the address may register again
        user.hashed_password = hash_password(secrets.token_urlsafe(48))
        user.is_active = False
        user.last_login_at = None
        db.commit()
    logger.info("Account %s deleted by its owner", user_id)
    for workspace_id in left:
        bus.publish(membership_revoked(workspace_id=workspace_id, user_id=user_id))
