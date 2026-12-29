"""Feature switches (Parth — NFR-08, ADR-67): who may set them, what they do, and to whom."""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import row_security
from app.core.config import get_settings
from app.core.permissions import DefaultRole
from app.models import FeatureFlag, PlatformRole, Project, Requirement, User, Workspace
from app.services import flags, two_step
from app.services.flags import KNOWN, Flag
from app.webhooks import delivery
from tests.api.conftest import headers_for

API = "/api/v1/admin/flags"


@pytest.fixture
def admin(make_user: Callable[..., User]) -> User:
    return make_user(platform_role=PlatformRole.PLATFORM_ADMIN)


def _set(db: Session, flag: Flag, percent: int) -> None:
    db.merge(FeatureFlag(name=flag.value, percent=percent))
    db.commit()
    flags.forget()


def test_everything_is_on_until_somebody_switches_it_off(
    client: TestClient, admin: User, project: Project
) -> None:
    listed = client.get(API, headers=headers_for(admin)).json()
    assert [(item["name"], item["percent"]) for item in listed] == [(f.value, 100) for f in Flag]
    assert all(item["title"] and item["about"] and not item["updated_by"] for item in listed)

    mine = client.get(f"/api/v1/me/permissions?project={project.id}", headers=headers_for(admin))
    assert mine.json()["flags"] == {flag.value: True for flag in Flag}


def test_an_administrator_switches_a_feature_off_and_on(
    client: TestClient, admin: User, project: Project
) -> None:
    for percent, on in ((0, False), (100, True)):
        answer = client.put(
            f"{API}/batch_edit", json={"percent": percent}, headers=headers_for(admin)
        )
        assert answer.status_code == 200, answer.text
        assert (answer.json()["percent"], answer.json()["updated_by"]) == (percent, "Test User")
        mine = client.get(
            f"/api/v1/me/permissions?project={project.id}", headers=headers_for(admin)
        )
        assert mine.json()["flags"]["batch_edit"] is on


def test_a_workspace_owner_is_no_platform_administrator(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    owner = headers_for(make_user(role=DefaultRole.OWNER))
    assert client.get(API, headers=owner).status_code == 403
    assert client.put(f"{API}/batch_edit", json={"percent": 0}, headers=owner).status_code == 403
    assert client.get(API).status_code == 401


def test_administrators_can_be_asked_for_two_step_sign_in(
    client: TestClient, db_session: Session, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-71. Off by default, so nobody is locked out by an update."""
    headers = headers_for(admin)
    assert client.get(API, headers=headers).status_code == 200
    monkeypatch.setattr(get_settings(), "admin_requires_two_step", True)
    refused = client.get(API, headers=headers)
    assert refused.status_code == 403
    assert "two-step" in refused.json()["error"]["message"]
    setup = two_step.set_up(db_session, admin)
    two_step.confirm(db_session, admin.id, two_step.code_at(setup.secret, two_step.current_step()))
    assert client.get(API, headers=headers).status_code == 200


def test_the_database_refuses_anybody_else_as_well(db_session: Session, user: User) -> None:
    row_security.restrict(db_session, user.id)
    with pytest.raises(DBAPIError, match="row-level security"), db_session.begin_nested():
        db_session.execute(text("INSERT INTO feature_flags (name, percent) VALUES ('x', 0)"))
    row_security.lift(db_session)


def test_only_known_switches_and_real_shares(client: TestClient, admin: User) -> None:
    headers = headers_for(admin)
    assert client.put(f"{API}/nope", json={"percent": 0}, headers=headers).status_code == 404
    for percent in (-1, 101, "many"):
        answer = client.put(f"{API}/batch_edit", json={"percent": percent}, headers=headers)
        assert answer.status_code == 422


def test_a_share_of_the_workspaces_grows_without_dropping_anyone(db_session: Session) -> None:
    workspaces = [uuid.uuid5(uuid.NAMESPACE_DNS, str(i)) for i in range(400)]

    def inside(percent: int) -> set[uuid.UUID]:
        _set(db_session, Flag.BATCH_EDIT, percent)
        return {w for w in workspaces if flags.is_on(db_session, Flag.BATCH_EDIT, w)}

    ten, half = inside(10), inside(50)
    assert ten < half
    assert 20 <= len(ten) <= 60 and 160 <= len(half) <= 240
    assert not flags.is_on(db_session, Flag.BATCH_EDIT)  # no workspace: on for everybody or not


def test_one_that_is_on_or_off_for_everybody_takes_no_share(
    client: TestClient, admin: User
) -> None:
    assert not KNOWN[Flag.ALERTS_TO_APPS].shared_out
    answer = client.put(f"{API}/alerts_to_apps", json={"percent": 40}, headers=headers_for(admin))
    assert answer.json()["percent"] == 0


def test_a_change_is_kept_for_a_moment_and_then_asked_again(
    db_session: Session, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr(flags.time, "monotonic", lambda: now[0])
    assert flags.is_on(db_session, Flag.BATCH_EDIT, workspace.id)
    db_session.merge(FeatureFlag(name="batch_edit", percent=0))
    db_session.commit()
    assert flags.is_on(db_session, Flag.BATCH_EDIT, workspace.id)
    now[0] += flags.KEEP_SECONDS + 1
    assert not flags.is_on(db_session, Flag.BATCH_EDIT, workspace.id)


def test_batch_edit_is_refused_while_it_is_off(
    client: TestClient,
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    make_requirement: Callable[..., Requirement],
) -> None:
    requirement = make_requirement()
    owner = make_user(role=DefaultRole.OWNER)
    body = {
        "items": [{"requirement_id": str(requirement.id), "version": 1}],
        "stakeholder_group": "Users",
    }
    url = f"/api/v1/projects/{project.id}/requirements/batch"
    _set(db_session, Flag.BATCH_EDIT, 0)
    refused = client.post(url, json=body, headers=headers_for(owner))
    assert (refused.status_code, refused.json()["error"]["code"]) == (503, "feature_off")
    _set(db_session, Flag.BATCH_EDIT, 100)
    assert client.post(url, json=body, headers=headers_for(owner)).status_code == 200


def test_alerts_wait_while_they_are_off(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    claimed: list[int] = []
    monkeypatch.setattr(delivery, "_claim", lambda _db: claimed.append(1) or [])
    _set(db_session, Flag.ALERTS_TO_APPS, 0)
    delivery.deliver_due(db_session)
    assert claimed == []
    _set(db_session, Flag.ALERTS_TO_APPS, 100)
    delivery.deliver_due(db_session)
    assert claimed == [1]
