"""Admin command line (Role 5; Parth — FR-37, SX-02).

Run inside the backend container (or a local venv)::

    python -m app.cli create-admin --email ana@example.com --name "Ana Shah"
    python -m app.cli reset-two-step --email ana@example.com  # lost phone and codes (ADR-55)
    python -m app.cli check-audit   # was the audit trail changed after it was sealed? (ADR-70)
    python -m app.cli copy-uploads  # existing uploads -> Azure Blob storage (ADR-41)
    python -m app.cli seed-demo     # dev only: "Demo Workspace" with one member per default role

There is deliberately no open sign-up (SX-02): people join with a code (``POST /auth/signup``).
The CLI exists for exactly one job in production — creating the **first platform administrator**
(FR-37), who then creates a workspace, becomes its Owner and issues join codes. ``seed-demo`` is
for development only and refuses to run unless ENVIRONMENT is ``development`` or ``test``
(staging and production are refused: the accounts have a published password).
"""

import argparse
import getpass
import sys
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.core.database import session_scope
from app.core.errors import ConflictError
from app.core.permissions import DefaultRole
from app.core.security import WeakPasswordError
from app.models import Document, PlatformRole, Project, ProjectStatus, Workspace
from app.services import audit_seals, two_step
from app.services.membership import active_membership, add_member, get_default_role
from app.services.projects import create_project
from app.services.storage import AzureBlobStorage, LocalFileStorage, get_storage
from app.services.users import create_user, get_user_by_email
from app.services.workspaces import create_workspace

DEMO_WORKSPACE = "Demo Workspace"
DEMO_PROJECT = "Demo Project"
DEMO_PASSWORD = "demo-password-123"  # noqa: S105 — dev-only seed data, refused outside development/test


def _cmd_reset_two_step(args: argparse.Namespace) -> int:
    with session_scope() as db:
        user = get_user_by_email(db, args.email)
        if user is None:
            raise ConflictError(f"No account with e-mail {args.email}")
        if two_step.switch_off(db, user.id):
            print(f"{user.email} signs in with a password only, until they set it up again")
        else:
            print(f"{user.email} does not use two-step sign-in")
    return 0


def _cmd_check_audit(_: argparse.Namespace) -> int:
    with session_scope() as db:
        result = audit_seals.check(db)
    until = f" up to {result.until:%Y-%m-%d %H:%M %Z}" if result.until else ""
    print(f"{result.entries} entries under {result.seals} seals{until}")
    if result.unreadable:
        print(f"Made with another JOIN_CODE_PEPPER, not checked: seals {list(result.unreadable)}")
    if result.broken:
        print(f"CHANGED after sealing: seals {list(result.broken)}", file=sys.stderr)
        return 1
    print("No changed or missing entries")
    return 0


def _cmd_create_admin(args: argparse.Namespace) -> int:
    with session_scope() as db:
        existing = get_user_by_email(db, args.email)
        if existing is not None:
            if not args.promote:
                raise ConflictError(
                    f"{existing.email} already exists; pass --promote to make them a platform admin"
                )
            existing.platform_role = PlatformRole.PLATFORM_ADMIN
            print(f"Promoted {existing.email} to platform administrator")
            return 0
        password: str = args.password or getpass.getpass("Password: ")
        user = create_user(
            db,
            email=args.email,
            password=password,
            full_name=args.name,
            platform_role=PlatformRole.PLATFORM_ADMIN,
        )
        print(f"Created platform administrator {user.email}")
    return 0


def _demo_email(role: DefaultRole) -> str:
    return f"{role.value.lower().replace(' ', '.')}@demo.local"


def _seed_demo(db: Session) -> None:
    """Idempotent: re-running adds whatever is missing and leaves the rest alone."""
    workspace = db.scalar(
        select(Workspace).where(Workspace.name == DEMO_WORKSPACE).order_by(Workspace.created_at)
    )

    for role in DefaultRole:
        email = _demo_email(role)
        user = get_user_by_email(db, email)
        created = user is None
        if user is None:
            user = create_user(
                db,
                email=email,
                password=DEMO_PASSWORD,
                full_name=f"Demo {role.value}",
                commit=False,
            )
        if workspace is None:
            # The first role in the enum is Owner; it creates the workspace and owns it.
            workspace = create_workspace(db, owner=user, name=DEMO_WORKSPACE)
        elif active_membership(db, user.id, workspace.id) is None:
            add_member(
                db,
                workspace_id=workspace.id,
                user_id=user.id,
                role_id=get_default_role(db, role).id,
                actor_id=user.id,
                commit=False,
            )
        print(f"{'Created' if created else 'Exists '} {email}  ({role.value})")

    if workspace is None:  # DefaultRole is never empty, so the loop above always set it
        raise RuntimeError("demo workspace was not created")
    project = db.scalar(
        select(Project).where(Project.workspace_id == workspace.id, Project.name == DEMO_PROJECT)
    )
    if project is None:
        owner = get_user_by_email(db, _demo_email(DefaultRole.OWNER))
        if owner is None:
            raise RuntimeError("demo owner was not created")
        project = create_project(db, workspace_id=workspace.id, creator=owner, name=DEMO_PROJECT)
        # Development convenience only: real projects stay in Setup until their context is
        # confirmed (US-60). The demo project is active so analysis can be exercised right away.
        project.status = ProjectStatus.ACTIVE
        print(f"Created project '{DEMO_PROJECT}' (active)")
    db.commit()


def _cmd_seed_demo(_: argparse.Namespace) -> int:
    environment = get_settings().environment
    if environment not in (Environment.DEVELOPMENT, Environment.TEST):
        print(
            f"Refusing to seed demo accounts with a known password in a '{environment}' "
            "environment: seed-demo is for development only",
            file=sys.stderr,
        )
        return 1
    with session_scope() as db:
        _seed_demo(db)
    print(f"\nDemo password for every account: {DEMO_PASSWORD}")
    return 0


def _cmd_copy_uploads(_: argparse.Namespace) -> int:
    """Existing uploads -> the container of UPLOAD_STORAGE=azure. Safe to run again: files that are
    there already are skipped, and nothing is deleted on either side."""
    settings = get_settings()
    source, target = LocalFileStorage(settings.upload_dir), get_storage()
    if not isinstance(target, AzureBlobStorage):
        print("Set UPLOAD_STORAGE=azure and AZURE_STORAGE_CONNECTION_STRING first", file=sys.stderr)
        return 1
    copied = present = 0
    missing: list[str] = []
    with session_scope() as db:
        keys = db.scalars(
            select(Document.storage_path)
            .where(Document.archived_at.is_(None))
            .order_by(Document.id)
        )
        for key in keys:
            if target.exists(key):
                present += 1
            elif source.exists(key):
                with source.local_copy(key) as path, path.open("rb") as file:
                    target.commit(target.stage(file, max_bytes=path.stat().st_size), key)
                copied += 1
            else:
                missing.append(key)
    print(f"Copied {copied}, already there {present}, missing on this disk {len(missing)}")
    for key in missing:
        print(f"  missing: {key}")
    return 1 if missing else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    admin = sub.add_parser("create-admin", help="Create the platform administrator (FR-37)")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True, help="Full name")
    admin.add_argument("--password", help="Omit to be prompted (keeps it out of shell history)")
    admin.add_argument(
        "--promote",
        action="store_true",
        help="If the e-mail already has an account, make that account a platform administrator",
    )
    admin.set_defaults(handler=_cmd_create_admin)

    reset = sub.add_parser(
        "reset-two-step",
        help="Switch two-step sign-in off for somebody who lost their phone and recovery codes. "
        "Make sure it is really them (ADR-55)",
    )
    reset.add_argument("--email", required=True)
    reset.set_defaults(handler=_cmd_reset_two_step)

    seed = sub.add_parser(
        "seed-demo",
        help="Create a demo workspace, one member per default role (development/test only)",
    )
    seed.set_defaults(handler=_cmd_seed_demo)

    check = sub.add_parser(
        "check-audit", help="Was the audit trail changed after it was sealed? (ADR-70)"
    )
    check.set_defaults(handler=_cmd_check_audit)

    copy = sub.add_parser(
        "copy-uploads", help="Copy the files in UPLOAD_DIR to the Azure container (ADR-41)"
    )
    copy.set_defaults(handler=_cmd_copy_uploads)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code: int = args.handler(args)
    except (WeakPasswordError, ConflictError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
