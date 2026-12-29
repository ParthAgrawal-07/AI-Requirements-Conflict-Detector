"""The limits every API request has (Parth — NFR-28, ADR-59): how many, and how long a query may
run. The tighter limits of single routes are in ``tests/security/test_rate_limits.py``."""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.api.auth import CSRF_HEADER
from app.core import database
from app.core.config import Settings, get_settings
from app.core.permissions import DefaultRole
from app.models import User, Workspace
from tests.api.conftest import headers_for


@pytest.fixture
def three_a_minute(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = get_settings()
    monkeypatch.setattr(settings, "api_requests_per_minute", 3)
    return settings


def test_a_person_is_limited_over_all_routes_and_others_are_not(
    client: TestClient, three_a_minute: Settings, make_user: Callable[..., User]
) -> None:
    busy, calm = headers_for(make_user()), headers_for(make_user())
    paths = ["/api/v1/auth/me", "/api/v1/workspaces", "/api/v1/auth/me", "/api/v1/workspaces"]
    answers = [client.get(path, headers=busy) for path in paths]

    assert [a.status_code for a in answers] == [200, 200, 200, 429]
    assert answers[3].json()["error"]["code"] == "too_many_requests"
    assert int(answers[3].headers["Retry-After"]) > 0
    assert client.get("/api/v1/auth/me", headers=calm).status_code == 200


def test_a_workspace_is_limited_over_all_its_members(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: Callable[..., Workspace],
    make_user: Callable[..., User],
) -> None:
    """ADR-72. One customer cannot use up what all customers share."""
    monkeypatch.setattr(get_settings(), "workspace_requests_per_minute", 3)
    ours, theirs = make_workspace("Ours"), make_workspace("Theirs")
    ana, ben = (make_user(role=DefaultRole.OWNER, workspace=ours) for _ in range(2))
    eve = make_user(role=DefaultRole.OWNER, workspace=theirs)

    def ask(user: User, workspace: Workspace) -> int:
        path = f"/api/v1/workspaces/{workspace.id}/members"
        return client.get(path, headers=headers_for(user)).status_code

    assert {ask(eve, ours) for _ in range(5)} == {404}  # does not count against us
    assert [ask(ana, ours), ask(ben, ours), ask(ana, ours), ask(ben, ours)] == [200, 200, 200, 429]
    assert ask(eve, theirs) == 200
    assert client.get("/api/v1/auth/me", headers=headers_for(ana)).status_code == 200


def test_zero_switches_the_limit_off(
    client: TestClient, three_a_minute: Settings, make_user: Callable[..., User]
) -> None:
    three_a_minute.api_requests_per_minute = 0
    headers = headers_for(make_user())
    assert {client.get("/api/v1/auth/me", headers=headers).status_code for _ in range(5)} == {200}


def test_renewing_a_sign_in_is_limited_per_address(
    client: TestClient, three_a_minute: Settings
) -> None:
    answers = [
        client.post("/api/v1/auth/refresh", headers={CSRF_HEADER: "rcd"}).status_code
        for _ in range(4)
    ]
    assert answers == [401, 401, 401, 429]


@pytest.fixture
def one_second() -> Iterator[None]:
    before = database._statement_timeout_seconds
    database.limit_statements(1)
    yield
    database.limit_statements(before)


def test_a_statement_that_runs_too_long_is_ended(one_second: None) -> None:
    engine = create_engine(get_settings().database_url, connect_args=database.connect_args())
    try:
        with engine.connect() as connection, pytest.raises(OperationalError, match="timeout"):
            connection.execute(text("SELECT pg_sleep(5)"))
    finally:
        engine.dispose()


def test_a_worker_has_no_such_limit() -> None:
    before = database._statement_timeout_seconds
    try:
        database.limit_statements(0)
        assert "options" not in database.connect_args()
    finally:
        database.limit_statements(before)


def test_the_answer_to_a_query_that_took_too_long_says_so(
    client: TestClient, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    from psycopg2 import errors

    from app.api import workspaces

    def slow(*_: object) -> None:
        raise OperationalError("SELECT secret", {}, errors.QueryCanceled())

    headers = headers_for(make_user())
    monkeypatch.setattr(workspaces, "list_active_memberships", slow)
    response = client.get("/api/v1/workspaces", headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "query_timeout"
    assert "secret" not in response.text


def test_another_database_error_stays_an_unexpected_one(
    client: TestClient, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    from psycopg2 import OperationalError as Gone

    from app.api import workspaces

    def gone(*_: object) -> None:
        raise OperationalError("SELECT 1", {}, Gone("server closed the connection"))

    headers = headers_for(make_user())
    monkeypatch.setattr(workspaces, "list_active_memberships", gone)
    with pytest.raises(OperationalError):  # the test client shows what the server answers 500 to
        client.get("/api/v1/workspaces", headers=headers)
