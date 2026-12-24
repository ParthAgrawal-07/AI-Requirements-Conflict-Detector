"""Setting up alerts (ADR-53): who, what is refused, what is never shown again."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.models import AuditLog, Project, User
from app.models.webhook import Webhook, WebhookDelivery
from app.webhooks import delivery, sender, service
from tests.api.conftest import headers_for
from tests.webhooks.conftest import Receiver

SLACK = "https://hooks.slack.com/services/T0/B0/secret-part"


@pytest.fixture
def manager(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.PROJECT_MANAGER)


@pytest.fixture
def call(client: TestClient, manager: User) -> Callable[..., Any]:
    def request(method: str, path: str, **json: Any) -> Any:
        body = {"json": json} if json or method == "PATCH" else {}
        return client.request(method, f"/api/v1/{path}", headers=headers_for(manager), **body)

    return request


@pytest.fixture
def add(call: Callable[..., Any], project: Project) -> Callable[..., Any]:
    def create(**fields: Any) -> Any:
        values = {"name": " Team chat ", "kind": "slack", "url": SLACK, "events": ["issue.opened"]}
        return call("POST", f"projects/{project.id}/webhooks", **{**values, **fields})

    return create


def test_the_address_is_never_shown_or_stored_readable(
    db_session: Session, call: Any, add: Any, project: Project
) -> None:
    created = add(events=["srs.published", "issue.opened"])

    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["name"], body["host"], body["secret"]) == ("Team chat", "hooks.slack.com", None)
    assert body["events"] == ["issue.opened", "srs.published"]
    listed = call("GET", f"projects/{project.id}/webhooks")
    assert listed.json() == [{k: v for k, v in body.items() if k != "secret"}]
    stored = db_session.scalars(select(Webhook)).one()
    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == "webhook_created")).one()
    for text in (created.text, listed.text, stored.sealed_url, str(audit.details)):
        assert "secret-part" not in text
    assert audit.details is not None and audit.details["host"] == "hooks.slack.com"


@pytest.mark.parametrize(
    ("fields", "status", "code"),
    [
        ({"url": "http://hooks.slack.com/x"}, 400, "bad_address"),
        ({"url": "https://10.0.0.1/x"}, 400, "bad_address"),
        ({"events": []}, 422, None),
        ({"events": ["test"]}, 422, None),
        ({"kind": "carrier-pigeon"}, 422, None),
        ({"name": "  "}, 422, None),
    ],
)
def test_what_is_refused(add: Any, fields: dict[str, Any], status: int, code: str | None) -> None:
    response = add(**fields)
    assert response.status_code == status, response.text
    assert code is None or response.json()["error"]["code"] == code


def test_a_project_has_ten_at_most(add: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "MAX_PER_PROJECT", 1)
    assert add().status_code == 201
    assert add().json()["error"]["code"] == "too_many_webhooks"


def test_editing_and_switching(db_session: Session, call: Any, add: Any) -> None:
    webhook_id = add().json()["id"]
    row = db_session.get(Webhook, uuid.UUID(webhook_id))
    assert row is not None
    waiting = WebhookDelivery(
        webhook_id=row.id, event_id=uuid.uuid4(), event="issue.opened", body={"title": "x"}
    )
    db_session.add(waiting)
    db_session.commit()

    off = call("PATCH", f"webhooks/{webhook_id}", active=False)
    assert off.json()["active"] is False
    db_session.refresh(waiting)
    assert (waiting.status, waiting.last_error) == ("failed", delivery.WAS_OFF)
    again = call("POST", f"webhooks/{webhook_id}/deliveries/{waiting.id}/resend")
    assert again.json()["error"]["code"] == "webhook_off"

    row.failures, row.paused_reason = 5, "Too many"
    db_session.commit()
    on = call("PATCH", f"webhooks/{webhook_id}", active=True, url="https://chat.example.com/h")
    assert (on.json()["active"], on.json()["paused_reason"]) == (True, None)
    assert on.json()["host"] == "chat.example.com"
    assert call("PATCH", f"webhooks/{webhook_id}", url="https://redis/").status_code == 400
    assert call("PATCH", f"webhooks/{webhook_id}", name=None).status_code == 422
    assert call("PATCH", f"webhooks/{webhook_id}").json()["name"] == "Team chat"

    assert call("DELETE", f"webhooks/{webhook_id}").status_code == 204
    assert call("GET", f"webhooks/{webhook_id}/deliveries").status_code == 404
    assert db_session.scalars(select(WebhookDelivery)).all() == []


def test_a_new_secret_ends_the_old_one(add: Any, call: Any) -> None:
    created = add(kind="json").json()
    assert created["secret"].startswith("whsec_")

    replaced = call("POST", f"webhooks/{created['id']}/secret").json()["secret"]

    assert replaced.startswith("whsec_") and replaced != created["secret"]


def test_a_test_message_says_how_it_went(
    db_session: Session, call: Any, add: Any, receiver: Receiver, project: Project
) -> None:
    webhook_id = add(kind="json", url=receiver.url).json()["id"]
    receiver.answers = [(200, {}), (404, {})]

    good = call("POST", f"webhooks/{webhook_id}/test").json()
    bad = call("POST", f"webhooks/{webhook_id}/test").json()

    assert (good["status"], good["response_status"], good["error"]) == ("delivered", 200, None)
    assert (bad["status"], bad["error"]) == (
        "failed",
        "The other app refused the message (status 404).",
    )
    assert receiver.bodies[0]["type"] == "test"
    listed = call("GET", f"projects/{project.id}/webhooks").json()[0]
    assert listed["last_delivery"]["id"] == bad["id"]
    assert [d["id"] for d in call("GET", f"webhooks/{webhook_id}/deliveries").json()] == [
        bad["id"],
        good["id"],
    ]
    assert delivery.deliver_due(db_session) == 0  # the worker has nothing left to do

    again = call("POST", f"webhooks/{webhook_id}/deliveries/{bad['id']}/resend")
    assert (again.status_code, again.json()["status"]) == (202, "pending")
    twice = call("POST", f"webhooks/{webhook_id}/deliveries/{bad['id']}/resend")
    assert twice.json()["error"]["code"] == "still_sending"
    assert delivery.deliver_due(db_session) == 1
    assert receiver.got[1][1]["webhook-id"] == receiver.got[2][1]["webhook-id"]


def test_tests_are_limited(add: Any, call: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    refused = sender.Result(ok=False, error="x")
    monkeypatch.setattr(service, "send", lambda _: refused)
    webhook_id = add().json()["id"]
    codes = {call("POST", f"webhooks/{webhook_id}/test").status_code for _ in range(11)}
    assert codes == {200, 429}


def test_an_unknown_message_is_404(add: Any, call: Any) -> None:
    path = f"webhooks/{add().json()['id']}/deliveries/{uuid.uuid4()}/resend"
    assert call("POST", path).status_code == 404
