"""The replay stage must use current authorisation (US-27, ADR-59, ADR-72)."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import auth, idempotency
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import NotFoundError, install_exception_handlers
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.models import Channel, Membership, Role, User
from app.services.access import AccessContext, Scope

KEY = {"Idempotency-Key": "a" * 32}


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


@dataclass
class Harness:
    client: TestClient
    context: AccessContext
    channel: uuid.UUID
    visible: bool = True
    calls: int = 0

    def create(self) -> dict[str, object]:
        self.calls += 1
        return {"message": {"channel_id": str(self.channel)}, "id": str(uuid.uuid4())}

    def send(self, path: str) -> int:
        return self.client.post(path, json={"body": "test"}, headers=KEY).status_code


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    app = FastAPI()
    app.add_middleware(idempotency.IdempotencyMiddleware)
    install_exception_handlers(app)
    idempotency.install_replay_handler(app)

    context = AccessContext(
        user=User(id=uuid.uuid4()),
        workspace_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        membership=Membership(id=uuid.uuid4()),
        role=Role(id=uuid.uuid4()),
        permissions=frozenset({"view", "issue.open"}),
        protected_only=frozenset(),
    )
    client = TestClient(app)
    h = Harness(client, context, uuid.uuid4())
    store = MemoryStore()
    limiter = InMemoryRateLimiter(clock=lambda: 60)
    monkeypatch.setattr(get_settings(), "workspace_requests_per_minute", 0)
    app.dependency_overrides[get_db] = lambda: Session()
    app.dependency_overrides[auth.get_current_user] = lambda: h.context.user
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[idempotency.get_claim_store] = lambda: store
    monkeypatch.setattr(auth, "resolve_scope", lambda *_: Scope(h.context.workspace_id))
    monkeypatch.setattr(auth, "build_access_context", lambda *_: h.context)

    def visible(_db: Session, channel_id: uuid.UUID, _user: User) -> Channel:
        assert channel_id == h.channel
        if not h.visible:
            raise NotFoundError()
        return Channel(id=channel_id)

    monkeypatch.setattr(idempotency, "get_visible_channel", visible)

    @app.post(
        "/projects/{project_id}/issues", dependencies=[idempotency.OncePerKey], status_code=201
    )
    def issue(
        project_id: uuid.UUID,
        ctx: Annotated[AccessContext, Depends(auth.require_permission("issue.open"))],
    ) -> dict[str, object]:
        return h.create()

    @app.post(
        "/projects/{project_id}/requirements",
        dependencies=[idempotency.OncePerKey],
        status_code=201,
    )
    def requirement(
        project_id: uuid.UUID,
        ctx: Annotated[AccessContext, Depends(auth.require_permission("issue.open"))],
    ) -> dict[str, object]:
        return h.create()

    @app.post(
        "/channels/{channel_id}/messages", dependencies=[idempotency.OncePerKey], status_code=201
    )
    def message(
        channel_id: uuid.UUID,
        ctx: Annotated[AccessContext, Depends(auth.require_permission("issue.open"))],
    ) -> dict[str, object]:
        return h.create()

    yield h


def test_replay_uses_the_same_access_context_and_does_not_run_the_handler_again(
    harness: Harness,
) -> None:
    path = f"/projects/{harness.context.project_id}/issues"
    first = harness.client.post(path, json={"body": "test"}, headers=KEY)
    second = harness.client.post(path, json={"body": "test"}, headers=KEY)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert second.headers[idempotency.REPLAYED_HEADER] == "true"
    assert harness.calls == 1

    harness.context = replace(harness.context, permissions=frozenset({"view"}))
    assert harness.send(path) == 403
    assert harness.calls == 1


def test_replay_refuses_a_new_membership_even_if_permissions_match(harness: Harness) -> None:
    path = f"/projects/{harness.context.project_id}/issues"
    assert harness.send(path) == 201
    harness.context = replace(harness.context, membership=Membership(id=uuid.uuid4()))
    assert harness.send(path) == 403
    assert harness.calls == 1


def test_replay_obeys_workspace_limit(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "workspace_requests_per_minute", 2)
    path = f"/projects/{harness.context.project_id}/issues"
    assert [harness.send(path) for _ in range(3)] == [201, 201, 429]
    assert harness.calls == 1


@pytest.mark.parametrize("route", ["composer", "message"])
def test_replay_rechecks_the_channel_in_the_path_or_created_card(
    harness: Harness, route: str
) -> None:
    path = (
        f"/projects/{harness.context.project_id}/requirements"
        if route == "composer"
        else f"/channels/{harness.channel}/messages"
    )
    assert harness.send(path) == 201
    assert harness.send(path) == 201
    harness.visible = False
    assert harness.send(path) == 404
    assert harness.calls == 1
