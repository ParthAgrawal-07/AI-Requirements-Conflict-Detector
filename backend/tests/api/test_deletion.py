"""Deleting a project, a workspace or one's own account for good (Parth — ADR-76, NFR-14)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import security
from app.core.permissions import DefaultRole
from app.models import (
    AuditAction,
    AuditLog,
    Baseline,
    BaselineItem,
    Channel,
    Comment,
    Document,
    Finding,
    FindingCategory,
    Membership,
    Message,
    PlatformRole,
    Project,
    Requirement,
    User,
    UserSession,
    Workspace,
)
from app.services import audit_seals, sessions
from app.services.storage import LocalFileStorage
from tests.api.conftest import documents_url, headers_for, stored_files
from tests.conftest import TEST_PASSWORD
from tests.factories import unique_docx

ACCOUNT = "/api/v1/me/delete-account"


def project_delete(project: Project | uuid.UUID) -> str:
    key = project if isinstance(project, uuid.UUID) else project.id
    return f"/api/v1/projects/{key}/delete"


def workspace_delete(workspace: Workspace | uuid.UUID) -> str:
    key = workspace if isinstance(workspace, uuid.UUID) else workspace.id
    return f"/api/v1/workspaces/{key}/delete"


@pytest.fixture
def owner(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.OWNER)


def upload(api: TestClient, project: Project, user: User) -> None:
    response = api.post(
        documents_url(project),
        files={"file": ("srs.docx", unique_docx())},
        headers=headers_for(user),
    )
    assert response.status_code in (201, 202), response.text


def count(db: Session, model: type, **where: object) -> int:
    return db.scalar(select(func.count()).select_from(model).filter_by(**where)) or 0


def actions(db: Session, workspace_id: uuid.UUID) -> list[str]:
    return list(db.scalars(select(AuditLog.action).where(AuditLog.workspace_id == workspace_id)))


@pytest.fixture
def filled(
    db_session: Session,
    project: Project,
    owner: User,
    make_requirement: Callable[..., Requirement],
) -> Requirement:
    """A project with an audited finding, a comment and a frozen baseline: what used to hold on."""
    requirement = make_requirement()
    finding = Finding(
        project_id=project.id,
        requirement_id=requirement.id,
        category=FindingCategory.AMBIGUOUS,
        confidence=0.8,
        rationale="Vague",
        original_ai_output={},
    )
    baseline = Baseline(
        project_id=project.id,
        label="v1",
        baseline_revision=1,
        requirement_count=1,
        created_by=owner.id,
    )
    db_session.add_all([finding, baseline])
    db_session.flush()
    db_session.add_all(
        [
            BaselineItem(
                baseline_id=baseline.id,
                requirement_id=requirement.id,
                version_no=1,
                state="active",
                body=requirement.body,
            ),
            Comment(
                subject_type="requirement",
                subject_id=requirement.id,
                author_id=owner.id,
                body="Which attempts?",
            ),
            AuditLog(
                workspace_id=project.workspace_id,
                actor_id=owner.id,
                finding_id=finding.id,
                requirement_id=requirement.id,
                action=AuditAction.FINDING_REOPENED,
                at=datetime.now(UTC) - timedelta(hours=2),  # old enough for a seal
            ),
        ]
    )
    db_session.commit()
    return requirement


class TestProject:
    def test_it_goes_with_its_content_and_its_files_and_the_trail_stays(
        self,
        api: TestClient,
        db_session: Session,
        storage: LocalFileStorage,
        make_project: Callable[..., Project],
        project: Project,
        owner: User,
        filled: Requirement,
    ) -> None:
        other = make_project(name="Kept")
        upload(api, project, owner)
        upload(api, other, owner)
        assert len(stored_files(storage)) == 2
        project_id, workspace_id, requirement_id = project.id, project.workspace_id, filled.id

        response = api.post(
            project_delete(project), json={"name": project.name}, headers=headers_for(owner)
        )

        assert response.status_code == 204, response.text
        db_session.expire_all()
        assert db_session.get(Project, project_id) is None
        for model in (Requirement, Document, Finding, Baseline):
            assert count(db_session, model, project_id=project_id) == 0
        assert count(db_session, Comment, subject_id=requirement_id) == 0
        assert count(db_session, Document, project_id=other.id) == 1
        assert len(stored_files(storage)) == 1
        trail = db_session.scalars(
            select(AuditLog).where(AuditLog.requirement_id == requirement_id)
        ).all()
        assert [entry.action for entry in trail] == [AuditAction.FINDING_REOPENED]
        entry = db_session.scalars(
            select(AuditLog).where(AuditLog.action == AuditAction.PROJECT_DELETED)
        ).one()
        assert (entry.workspace_id, entry.actor_id) == (workspace_id, owner.id)
        assert entry.details is not None and entry.details["project_id"] == str(project_id)
        assert project.name not in str(entry.details)  # identifiers only
        gone = api.get(f"/api/v1/projects/{project_id}", headers=headers_for(owner))
        assert gone.status_code == 404

    def test_the_seals_over_the_trail_still_fit(
        self,
        api: TestClient,
        db_session: Session,
        project: Project,
        owner: User,
        filled: Requirement,
    ) -> None:
        assert audit_seals.seal(db_session) is not None
        api.post(project_delete(project), json={"name": project.name}, headers=headers_for(owner))
        db_session.expire_all()
        found = audit_seals.check(db_session)
        assert (found.seals, found.broken) == (1, ())

    def test_a_name_that_does_not_match_deletes_nothing(
        self, api: TestClient, db_session: Session, project: Project, owner: User
    ) -> None:
        response = api.post(
            project_delete(project), json={"name": "Another"}, headers=headers_for(owner)
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "name_mismatch"
        assert db_session.get(Project, project.id) is not None

    @pytest.mark.parametrize(
        "role", [DefaultRole.PROJECT_MANAGER, DefaultRole.BUSINESS_ANALYST, DefaultRole.VIEWER]
    )
    def test_only_an_owner_may(
        self,
        api: TestClient,
        project: Project,
        as_role: Callable[[DefaultRole], dict[str, str]],
        role: DefaultRole,
    ) -> None:
        response = api.post(
            project_delete(project), json={"name": project.name}, headers=as_role(role)
        )
        assert response.status_code == 403

    def test_an_owner_elsewhere_gets_a_404(
        self,
        api: TestClient,
        project: Project,
        make_workspace: Callable[..., Workspace],
        make_user: Callable[..., User],
    ) -> None:
        stranger = make_user(role=DefaultRole.OWNER, workspace=make_workspace("Elsewhere"))
        for url in (project_delete(project), project_delete(uuid.uuid4())):
            response = api.post(url, json={"name": project.name}, headers=headers_for(stranger))
            assert response.status_code == 404


class TestWorkspace:
    def test_it_goes_with_every_project_and_another_one_is_untouched(
        self,
        api: TestClient,
        db_session: Session,
        storage: LocalFileStorage,
        workspace: Workspace,
        make_workspace: Callable[..., Workspace],
        make_project: Callable[..., Project],
        project: Project,
        owner: User,
        make_user: Callable[..., User],
        filled: Requirement,
    ) -> None:
        other = make_workspace("Other")
        kept = make_project(workspace=other)
        elsewhere = make_user(role=DefaultRole.OWNER, workspace=other)
        member = make_user()
        upload(api, project, owner)
        upload(api, kept, elsewhere)
        api.post(f"/api/v1/workspaces/{workspace.id}/join-codes", headers=headers_for(owner))
        workspace_id = workspace.id

        response = api.post(
            workspace_delete(workspace), json={"name": workspace.name}, headers=headers_for(owner)
        )

        assert response.status_code == 204, response.text
        db_session.expire_all()
        assert db_session.get(Workspace, workspace_id) is None
        assert count(db_session, Project, workspace_id=workspace_id) == 0
        assert count(db_session, Membership, workspace_id=workspace_id) == 0
        assert db_session.get(Project, kept.id) is not None
        assert count(db_session, Membership, workspace_id=other.id) == 1
        assert len(stored_files(storage)) == 1
        assert AuditAction.WORKSPACE_DELETED in actions(db_session, workspace_id)
        for person in (owner, member):  # the accounts stay
            assert api.get("/api/v1/workspaces", headers=headers_for(person)).json() == []

    def test_a_name_that_does_not_match_deletes_nothing(
        self, api: TestClient, db_session: Session, workspace: Workspace, owner: User
    ) -> None:
        response = api.post(
            workspace_delete(workspace), json={"name": "Another"}, headers=headers_for(owner)
        )
        assert response.status_code == 400
        assert db_session.get(Workspace, workspace.id) is not None

    def test_who_may_not(
        self,
        api: TestClient,
        workspace: Workspace,
        make_workspace: Callable[..., Workspace],
        make_user: Callable[..., User],
        as_role: Callable[[DefaultRole], dict[str, str]],
    ) -> None:
        body = {"name": workspace.name}
        manager = as_role(DefaultRole.PROJECT_MANAGER)
        assert api.post(workspace_delete(workspace), json=body, headers=manager).status_code == 403
        stranger = headers_for(make_user(role=DefaultRole.OWNER, workspace=make_workspace("B")))
        assert api.post(workspace_delete(workspace), json=body, headers=stranger).status_code == 404


class TestAccount:
    def test_what_names_the_person_goes_and_the_work_stays(
        self,
        api: TestClient,
        db_session: Session,
        project: Project,
        owner: User,
        make_user: Callable[..., User],
        filled: Requirement,
    ) -> None:
        person = make_user(email="leaving@example.com")
        headers = headers_for(person)
        channel = db_session.scalars(
            select(Channel).where(Channel.project_id == project.id)
        ).first()
        if channel is None:
            channel = Channel(project_id=project.id, name="general")
            db_session.add(channel)
            db_session.flush()
        db_session.add_all(
            [
                Comment(
                    subject_type="requirement",
                    subject_id=filled.id,
                    author_id=person.id,
                    body="A question",
                ),
                Message(channel_id=channel.id, author_id=person.id, body="Hello"),
            ]
        )
        sessions.start_session(db_session, person.id, "Firefox on Linux")
        db_session.commit()
        user_id, workspace_id = person.id, project.workspace_id

        response = api.post(ACCOUNT, json={"password": TEST_PASSWORD}, headers=headers)

        assert response.status_code == 204, response.text
        db_session.expire_all()
        row = db_session.get(User, user_id)
        assert row is not None
        assert (row.full_name, row.is_active) == ("Deleted user", False)
        assert row.email == f"deleted-{user_id}@deleted.invalid"
        assert not security.verify_password(TEST_PASSWORD, row.hashed_password)
        assert count(db_session, UserSession, user_id=user_id) == 0
        assert count(db_session, Comment, author_id=user_id) == 1
        assert count(db_session, Message, author_id=user_id) == 1
        assert AuditAction.MEMBER_LEFT in actions(db_session, workspace_id)
        assert api.get("/api/v1/auth/me", headers=headers).status_code == 401
        members = api.get(f"/api/v1/workspaces/{workspace_id}/members", headers=headers_for(owner))
        assert str(user_id) not in members.text
        login = api.post(
            "/api/v1/auth/login",
            data={"username": "leaving@example.com", "password": TEST_PASSWORD},
        )
        assert login.status_code == 401
        make_user(email="leaving@example.com")  # the address is free again

    def test_a_wrong_password_deletes_nothing_and_tries_are_limited(
        self, api: TestClient, db_session: Session, user: User
    ) -> None:
        answers = [
            api.post(ACCOUNT, json={"password": "not it"}, headers=headers_for(user))
            for _ in range(11)
        ]
        assert answers[0].json()["error"]["code"] == "wrong_password"
        assert {answer.status_code for answer in answers[:10]} == {400}
        assert answers[10].status_code == 429
        db_session.refresh(user)
        assert user.is_active

    def test_the_only_owner_first_hands_over_or_deletes_the_workspace(
        self,
        api: TestClient,
        db_session: Session,
        workspace: Workspace,
        owner: User,
        make_user: Callable[..., User],
    ) -> None:
        headers, body = headers_for(owner), {"password": TEST_PASSWORD}
        refused = api.post(ACCOUNT, json=body, headers=headers)
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "last_owner"
        assert workspace.name in refused.json()["error"]["message"]
        db_session.refresh(owner)
        assert owner.is_active
        make_user(role=DefaultRole.OWNER)
        assert api.post(ACCOUNT, json=body, headers=headers).status_code == 204

    def test_a_platform_administrator_cannot(
        self, api: TestClient, make_user: Callable[..., User]
    ) -> None:
        admin = make_user(role=None, platform_role=PlatformRole.PLATFORM_ADMIN)
        response = api.post(ACCOUNT, json={"password": TEST_PASSWORD}, headers=headers_for(admin))
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "platform_admin"

    def test_signed_out_is_a_401(self, api: TestClient) -> None:
        assert api.post(ACCOUNT, json={"password": TEST_PASSWORD}).status_code == 401


def test_the_trail_itself_still_refuses_changes(db_session: Session) -> None:
    keys = db_session.scalars(
        text(
            "SELECT conname FROM pg_constraint WHERE conrelid='audit_log'::regclass AND contype='f'"
        )
    ).all()
    assert keys == ["fk_audit_log_actor_id_users"]
