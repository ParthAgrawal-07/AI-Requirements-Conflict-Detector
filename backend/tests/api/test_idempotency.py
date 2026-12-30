"""The same request sent twice creates its thing once (Parth — NFR-28, ADR-59)."""

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.idempotency import IDEMPOTENCY_HEADER, REPLAYED_HEADER, get_claim_store
from app.core.permissions import DefaultRole
from app.models import Document, Issue, Membership, Project, Requirement, User
from app.services.membership import get_default_role
from tests.api.conftest import documents_url, headers_for
from tests.factories import make_docx

KEY = "a" * 32
ABOUT: list[str] = []  # the requirement of the running test


class MemoryStore:
    def __init__(self) -> None:
        self.held: dict[str, str] = {}

    def claim(self, name: str, value: str) -> str | None:
        if name in self.held:
            return self.held[name]
        self.held[name] = value
        return None

    def keep(self, name: str, value: str) -> None:
        self.held[name] = value

    def release(self, name: str) -> None:
        self.held.pop(name, None)


class DownStore(MemoryStore):
    def claim(self, name: str, value: str) -> str | None:
        raise redis.ConnectionError("down")


@pytest.fixture
def store(client: TestClient) -> Iterator[MemoryStore]:
    from app.main import app

    memory = MemoryStore()
    app.dependency_overrides[get_claim_store] = lambda: memory
    yield memory
    app.dependency_overrides.pop(get_claim_store, None)


@pytest.fixture
def person(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.DEVELOPER)


@pytest.fixture(autouse=True)
def about(make_requirement: Callable[..., Requirement]) -> None:
    requirement = make_requirement("Sessions end after 30 minutes.", source_req_id="REQ-014")
    ABOUT[:] = [str(requirement.id)]


def send(
    client: TestClient, project: Project, user: User, *, key: str | None = KEY, **body: Any
) -> Any:
    headers = headers_for(user) | ({IDEMPOTENCY_HEADER: key} if key else {})
    json = {"title": "Which timeout?", "body": "They disagree.", "requirement_ids": ABOUT, **body}
    return client.post(f"/api/v1/projects/{project.id}/issues", json=json, headers=headers)


def issues(db: Session, project: Project) -> int:
    return db.scalar(select(func.count(Issue.id)).where(Issue.project_id == project.id)) or 0


def test_a_repeated_request_gets_the_first_answer_and_creates_nothing(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    first, second = send(client, project, person), send(client, project, person)

    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert REPLAYED_HEADER not in first.headers and second.headers[REPLAYED_HEADER] == "true"
    assert issues(db_session, project) == 1


def test_without_a_key_or_with_a_new_one_two_requests_are_two(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    for key in (None, None, "b" * 32, "c" * 32):
        assert send(client, project, person, key=key).status_code == 201
    assert issues(db_session, project) == 4


def test_a_key_belongs_to_one_person(
    client: TestClient,
    store: MemoryStore,
    project: Project,
    person: User,
    make_user: Callable[..., User],
    db_session: Session,
) -> None:
    other = make_user(role=DefaultRole.DEVELOPER)
    mine, theirs = send(client, project, person), send(client, project, other)
    assert mine.json()["id"] != theirs.json()["id"]
    assert REPLAYED_HEADER not in theirs.headers
    assert issues(db_session, project) == 2


def test_the_same_key_for_something_else_is_refused(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    send(client, project, person)
    other = send(client, project, person, title="Another question")
    assert (other.status_code, other.json()["error"]["code"]) == (422, "idempotency_key_reused")
    assert issues(db_session, project) == 1


def test_while_the_first_request_runs_the_second_is_told_to_wait(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    send(client, project, person)
    (name,) = store.held
    store.held[name] = store.held[name].replace('"status"', '"not-yet"')

    waiting = send(client, project, person)
    assert (waiting.status_code, waiting.json()["error"]["code"]) == (409, "request_in_progress")
    assert issues(db_session, project) == 1


def test_a_refused_request_can_be_sent_again_with_its_key(
    client: TestClient, store: MemoryStore, project: Project, person: User
) -> None:
    assert send(client, project, person, title="").status_code in (400, 422)
    assert store.held == {}
    assert send(client, project, person).status_code == 201


def test_somebody_who_left_does_not_get_the_old_answer(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    send(client, project, person)
    membership = db_session.scalars(select(Membership).where(Membership.user_id == person.id)).one()
    membership.ended_at = func.now()
    db_session.commit()
    assert send(client, project, person).status_code == 404


def test_a_key_that_is_too_short_is_refused(
    client: TestClient, store: MemoryStore, project: Project, person: User
) -> None:
    response = send(client, project, person, key="1")
    assert (response.status_code, response.json()["error"]["code"]) == (
        400,
        "invalid_idempotency_key",
    )


def test_without_redis_the_request_still_works(
    client: TestClient, store: MemoryStore, project: Project, person: User
) -> None:
    from app.main import app

    app.dependency_overrides[get_claim_store] = DownStore
    assert send(client, project, person).status_code == 201


def test_an_upload_that_is_sent_again_is_one_document(
    api: TestClient,
    store: MemoryStore,
    project: Project,
    make_user: Callable[..., User],
    dispatched: list[uuid.UUID],
    db_session: Session,
) -> None:
    headers = headers_for(make_user(role=DefaultRole.BUSINESS_ANALYST)) | {IDEMPOTENCY_HEADER: KEY}
    content = make_docx("REQ-1: The system shall log in.")
    answers = [
        api.post(documents_url(project), files={"file": ("a.docx", content)}, headers=headers)
        for _ in range(2)
    ]
    assert [a.status_code for a in answers] == [202, 202]
    assert answers[0].json()["document_id"] == answers[1].json()["document_id"]
    assert answers[0].headers["location"] == answers[1].headers["location"]
    count = select(func.count(Document.id)).where(Document.filename == "a.docx")
    assert db_session.scalar(count) == 1


def test_the_browser_may_send_the_header(client: TestClient) -> None:
    preflight = client.options(
        "/api/v1/channels/x/messages",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": IDEMPOTENCY_HEADER,
        },
    )
    assert preflight.status_code == 200
    assert IDEMPOTENCY_HEADER.lower() in preflight.headers["access-control-allow-headers"].lower()


def test_a_downgraded_member_cannot_replay_the_old_answer(
    client: TestClient, store: MemoryStore, project: Project, person: User, db_session: Session
) -> None:
    assert send(client, project, person).status_code == 201
    membership = db_session.scalars(select(Membership).where(Membership.user_id == person.id)).one()
    membership.role_id = get_default_role(db_session, DefaultRole.VIEWER).id
    db_session.commit()

    assert send(client, project, person).status_code == 403
    assert issues(db_session, project) == 1


def test_replays_count_towards_the_workspace_limit(
    client: TestClient,
    store: MemoryStore,
    project: Project,
    person: User,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "workspace_requests_per_minute", 2)

    responses = [send(client, project, person) for _ in range(3)]
    assert [response.status_code for response in responses] == [201, 201, 429]
    assert responses[1].headers[REPLAYED_HEADER] == "true"
    assert issues(db_session, project) == 1


def test_a_removed_private_channel_member_cannot_replay_a_message(
    client: TestClient,
    store: MemoryStore,
    project: Project,
    person: User,
    make_user: Callable[..., User],
) -> None:
    analyst = make_user(role=DefaultRole.BUSINESS_ANALYST)
    created = client.post(
        f"/api/v1/projects/{project.id}/channels",
        json={"name": "private", "is_private": True, "member_ids": [str(person.id)]},
        headers=headers_for(analyst),
    )
    assert created.status_code == 201, created.text
    channel = f"/api/v1/channels/{created.json()['id']}"
    headers = headers_for(person) | {IDEMPOTENCY_HEADER: KEY}
    body = {"body": "Private channel message"}

    assert client.post(f"{channel}/messages", json=body, headers=headers).status_code == 201
    replay = client.post(f"{channel}/messages", json=body, headers=headers)
    assert replay.headers[REPLAYED_HEADER] == "true"
    removed = client.delete(f"{channel}/members/{person.id}", headers=headers_for(analyst))
    assert removed.status_code == 204
    assert client.post(f"{channel}/messages", json=body, headers=headers).status_code == 404
