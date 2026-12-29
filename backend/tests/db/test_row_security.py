"""The database's own wall between workspaces (Parth — NFR-11, NFR-27, ADR-66, migration 0026).

The routes check access before they ask for anything (tests/security/test_isolation.py). Here the
queries are ones that forgot to: no workspace, no project, as raw as they come.
"""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import Engine, create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import row_security
from app.core.config import get_settings
from app.core.permissions import DefaultRole
from app.models import (
    AuditAction,
    AuditLog,
    Base,
    Channel,
    Comment,
    Issue,
    Membership,
    Message,
    Notification,
    Project,
    Requirement,
    RequirementOrigin,
    RequirementVersion,
    Role,
    User,
    Workspace,
)
from app.models.notification import ASSIGNED

# Nobody who is signed in has any right to these; tested below.
CLOSED = {"pending_registrations", "audit_seals"}


@dataclass
class Side:
    workspace: Workspace
    project: Project
    requirement: Requirement
    owner: User


@pytest.fixture
def sides(
    db_session: Session,
    make_workspace: Callable[..., Workspace],
    make_project: Callable[..., Project],
    make_user: Callable[..., User],
) -> Iterator[tuple[Side, Side]]:
    """Two workspaces with one owner each and the same things in both."""

    def side(name: str) -> Side:
        workspace = make_workspace(name)
        project = make_project(workspace=workspace)
        owner = make_user(role=DefaultRole.OWNER, workspace=workspace)
        requirement = Requirement(
            project_id=project.id,
            body=f"{name} shall log in.",
            origin=RequirementOrigin.CHANGE_REQUEST,
        )
        channel = Channel(project_id=project.id, name="general")
        issue = Issue(project_id=project.id, number=1, title=name, author_id=owner.id)
        db_session.add_all([requirement, channel, issue])
        db_session.flush()
        db_session.add_all(
            [
                RequirementVersion(
                    requirement_id=requirement.id,
                    version_no=1,
                    body_snapshot=requirement.body,
                ),
                Message(channel_id=channel.id, author_id=owner.id, body=f"{name} says hello"),
                Comment(
                    subject_type="requirement",
                    subject_id=requirement.id,
                    author_id=owner.id,
                    body=name,
                ),
                Comment(subject_type="issue", subject_id=issue.id, author_id=owner.id, body=name),
                Notification(
                    user_id=owner.id,
                    workspace_id=workspace.id,
                    kind=ASSIGNED,
                    subject_type="issue",
                    subject_id=issue.id,
                ),
                AuditLog(
                    workspace_id=workspace.id,
                    actor_id=owner.id,
                    action=AuditAction.WORKSPACE_CREATED,
                ),
            ]
        )
        db_session.commit()
        return Side(workspace, project, requirement, owner)

    pair = side("Ours"), side("Theirs")
    yield pair
    row_security.lift(db_session)


def _count(db: Session, model: type[Base]) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_every_table_has_row_security_and_a_rule(db_session: Session) -> None:
    """A new table without a policy would be open to every signed-in person."""
    found = db_session.execute(
        text(
            "SELECT c.relname, c.relrowsecurity, count(p.polname) FROM pg_class c "
            "LEFT JOIN pg_policy p ON p.polrelid = c.oid "
            "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' "
            "GROUP BY c.oid, c.relname, c.relrowsecurity"
        )
    )
    guarded = {name for name, enabled, policies in found if enabled and policies}
    assert set(Base.metadata.tables) - guarded == CLOSED


def test_every_foreign_key_but_those_to_people_has_an_index(db_session: Session) -> None:
    bare = db_session.execute(
        text(
            "SELECT k.conrelid::regclass::text, a.attname FROM pg_constraint k "
            "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1] "
            "WHERE k.contype = 'f' AND k.connamespace = 'public'::regnamespace "
            "AND k.confrelid <> 'users'::regclass AND NOT EXISTS ("
            "  SELECT 1 FROM pg_index i WHERE i.indrelid = k.conrelid "
            "  AND i.indkey[0] = k.conkey[1] AND i.indpred IS NULL)"
        )
    ).all()
    assert bare == []


@pytest.mark.parametrize(
    "model",
    [Workspace, Project, Requirement, RequirementVersion, Channel, Message, Issue, AuditLog],
)
def test_a_query_that_forgets_the_workspace_still_sees_only_ours(
    db_session: Session, sides: tuple[Side, Side], model: type[Base]
) -> None:
    ours, _ = sides
    everything = _count(db_session, model)
    row_security.restrict(db_session, ours.owner.id)
    assert everything >= 2
    # One of each per workspace; joining wrote a second audit line.
    assert _count(db_session, model) == (2 if model is AuditLog else 1)


def test_comments_and_the_inbox_follow_what_they_are_about(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    ours, theirs = sides
    row_security.restrict(db_session, ours.owner.id)
    assert set(db_session.scalars(select(Comment.body))) == {"Ours"}
    assert set(db_session.scalars(select(Notification.user_id))) == {ours.owner.id}
    assert db_session.get(Project, theirs.project.id, populate_existing=True) is None


def test_default_roles_are_there_for_everyone(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    row_security.restrict(db_session, sides[0].owner.id)
    names = set(db_session.scalars(select(Role.name).where(Role.is_default)))
    assert {role.value for role in DefaultRole} == names


def test_changing_and_deleting_foreign_rows_touches_nothing(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    ours, theirs = sides
    row_security.restrict(db_session, ours.owner.id)
    changed = db_session.execute(
        update(Requirement).values(body="x").where(Requirement.id == theirs.requirement.id)
    )
    gone = db_session.execute(delete(Message).where(Message.body == "Theirs says hello"))
    assert (changed.rowcount, gone.rowcount) == (0, 0)
    ours_changed = db_session.execute(
        update(Requirement).values(body="x").where(Requirement.id == ours.requirement.id)
    )
    assert ours_changed.rowcount == 1


@pytest.mark.parametrize("what", ["requirement", "message", "membership", "own role"])
def test_writing_into_a_foreign_workspace_is_refused(
    db_session: Session, sides: tuple[Side, Side], what: str
) -> None:
    ours, theirs = sides
    channel = db_session.scalar(select(Channel).where(Channel.project_id == theirs.project.id))
    default = db_session.scalar(select(Role).where(Role.is_default))
    assert channel is not None and default is not None
    row: Base = {
        "requirement": Requirement(
            project_id=theirs.project.id,
            body="Sneaked in.",
            origin=RequirementOrigin.CHANGE_REQUEST,
        ),
        "message": Message(channel_id=channel.id, author_id=ours.owner.id, body="hi"),
        "membership": Membership(
            user_id=ours.owner.id, workspace_id=theirs.workspace.id, role_id=default.id
        ),
        "own role": Role(name="Mine for all", workspace_id=theirs.workspace.id),
    }[what]
    row_security.restrict(db_session, ours.owner.id)
    with pytest.raises(DBAPIError, match="row-level security"), db_session.begin_nested():
        db_session.add(row)
        db_session.flush()


def test_the_audit_trail_and_accounts_are_out_of_reach(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    ours, theirs = sides
    row_security.restrict(db_session, ours.owner.id)
    for statement in (
        "DELETE FROM audit_log",
        "UPDATE audit_log SET action = 'x'",
        "SELECT * FROM pending_registrations",
        "SELECT * FROM audit_seals",
        "DELETE FROM users",
        "ALTER TABLE requirements DISABLE ROW LEVEL SECURITY",
    ):
        with pytest.raises(DBAPIError), db_session.begin_nested():
            db_session.execute(text(statement))
    renamed = db_session.execute(
        update(User).values(full_name="Hacked").where(User.id == theirs.owner.id)
    )
    assert renamed.rowcount == 0


def test_a_removed_member_sees_nothing_from_the_next_query_on(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    ours, _ = sides
    db_session.execute(
        update(Membership).values(ended_at=func.now()).where(Membership.user_id == ours.owner.id)
    )
    row_security.restrict(db_session, ours.owner.id)
    assert _count(db_session, Requirement) == 0
    assert _count(db_session, Membership) == 1  # that they were one


def test_looking_past_the_wall_ends_with_the_block(
    db_session: Session, sides: tuple[Side, Side]
) -> None:
    row_security.restrict(db_session, sides[0].owner.id)
    with row_security.unrestricted(db_session):
        assert _count(db_session, Requirement) >= 2
        db_session.commit()
        assert _count(db_session, Requirement) >= 2
    assert _count(db_session, Requirement) == 1

    with pytest.raises(LookupError), row_security.unrestricted(db_session):
        raise LookupError
    assert _count(db_session, Requirement) == 1


@pytest.fixture
def pooled(db_engine: Engine) -> Iterator[Engine]:
    """One real connection, handed from request to request."""
    engine = create_engine(db_engine.url, pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


def _who(db: Session) -> tuple[str, str]:
    row = db.execute(text("SELECT current_user::text, current_setting('app.user_id', true)")).one()
    return row[0], row[1] or ""


def test_the_role_comes_back_after_a_commit_and_a_rollback(pooled: Engine) -> None:
    person = uuid.uuid4()
    with Session(pooled) as db:
        owner, _ = _who(db)
        row_security.restrict(db, person)
        restricted = (row_security.ROLE, str(person))
        assert _who(db) == restricted
        db.commit()
        assert _who(db) == restricted
        db.rollback()
        assert _who(db) == restricted
        with pytest.raises(DBAPIError):
            db.execute(text("SELECT 1/0"))
        db.rollback()
        assert _who(db) == restricted
    with Session(pooled) as next_request:  # the same connection
        assert _who(next_request) == (owner, "")


def test_a_failed_statement_inside_the_block_does_not_hide_its_error(pooled: Engine) -> None:
    with Session(pooled) as db:
        row_security.restrict(db, uuid.uuid4())
        with pytest.raises(DBAPIError, match="division"), row_security.unrestricted(db):
            db.execute(text("SELECT 1/0"))
        db.rollback()
        assert _who(db)[0] == row_security.ROLE


def test_it_can_be_switched_off(pooled: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "db_row_security", False)
    with Session(pooled) as db:
        owner, _ = _who(db)
        row_security.restrict(db, uuid.uuid4())
        assert _who(db) == (owner, "")
