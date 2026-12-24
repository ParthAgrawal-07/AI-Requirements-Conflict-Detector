"""Signed-in devices (US-19, NFR-11, ADR-56): seeing them, and signing out from somewhere else."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.core.security import create_access_token, create_refresh_token
from app.models import User, UserSession
from app.services import devices, sessions, two_step
from tests.conftest import TEST_PASSWORD

URL = "/api/v1/auth/sessions"
CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/143.0.0.0 Safari/537.36"
)
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/19.1 Mobile/15E148 Safari/604.1"
)


class Device:
    """One browser: its own cookie and access token."""

    def __init__(self, client: TestClient, user: User, agent: str) -> None:
        self.client, self.agent = client, agent
        form = {"username": user.email, "password": TEST_PASSWORD}
        self._keep(self._send("POST", "/api/v1/auth/login", data=form))

    def _send(self, method: str, url: str, **more: Any) -> Response:
        self.client.cookies.clear()
        headers = {"User-Agent": self.agent, **more.pop("headers", {})}
        return self.client.request(method, url, headers=headers, **more)

    def _keep(self, response: Response) -> None:
        assert response.status_code == 200, response.text
        self.token = response.json()["access_token"]
        self.cookie = response.cookies["rcd_refresh"]

    def call(self, method: str, url: str, **more: Any) -> Response:
        return self._send(method, url, headers={"Authorization": f"Bearer {self.token}"}, **more)

    def refresh(self) -> Response:
        headers = {"X-Requested-With": "rcd", "Cookie": f"rcd_refresh={self.cookie}"}
        return self._send("POST", "/api/v1/auth/refresh", headers=headers)

    def logout(self) -> Response:
        headers = {"X-Requested-With": "rcd", "Cookie": f"rcd_refresh={self.cookie}"}
        return self._send("POST", "/api/v1/auth/logout", headers=headers)

    def list(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self.call("GET", URL).json()
        return rows

    @property
    def works(self) -> bool:
        return self.call("GET", "/api/v1/auth/me").status_code == 200


@pytest.fixture
def store() -> Iterator[sessions.InMemorySessionStore]:
    from app.main import app

    store = sessions.InMemorySessionStore()
    app.dependency_overrides[sessions.get_session_store] = lambda: store
    yield store
    app.dependency_overrides.pop(sessions.get_session_store, None)


@pytest.fixture
def laptop(client: TestClient, user: User, store: object) -> Device:
    return Device(client, user, CHROME)


@pytest.fixture
def phone(client: TestClient, user: User, laptop: Device) -> Device:
    return Device(client, user, IPHONE)


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        (CHROME, "Chrome on Windows"),
        (CHROME + " Edg/143.0", "Edge on Windows"),
        (IPHONE, "Safari on iPhone"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14.7; rv:145.0) Firefox/145.0", "Firefox on Mac"),
        ("Mozilla/5.0 (X11; Linux x86_64) Something", "Linux"),
        ("Mozilla/5.0 (Linux; Android 15) Chrome/143.0 Mobile Safari/537.36", "Chrome on Android"),
        ("curl/8.9.1", "curl"),
        ("<script>alert(1)</script>", "Unknown device"),
        ("", "Unknown device"),
        (None, "Unknown device"),
    ],
)
def test_a_device_gets_a_name_people_know(agent: str | None, name: str) -> None:
    assert devices.device_name(agent) == name


def test_the_list_shows_each_sign_in_and_marks_this_one(laptop: Device, phone: Device) -> None:
    assert [(d["device"], d["current"]) for d in phone.list()] == [
        ("Safari on iPhone", True),
        ("Chrome on Windows", False),
    ]
    assert [d["current"] for d in laptop.list()] == [False, True]


def test_signing_out_another_device_works_at_its_next_request(
    laptop: Device, phone: Device
) -> None:
    lost = next(d["id"] for d in laptop.list() if not d["current"])

    assert laptop.call("DELETE", f"{URL}/{lost}").status_code == 204

    assert not phone.works
    refused = phone.refresh()
    assert (refused.status_code, refused.json()["error"]["code"]) == (401, "session_expired")
    assert laptop.works and laptop.refresh().status_code == 200
    assert len(laptop.list()) == 1


def test_signing_out_every_other_device(client: TestClient, user: User, laptop: Device) -> None:
    others = [Device(client, user, IPHONE) for _ in range(2)]
    assert laptop.call("POST", f"{URL}/end-others").status_code == 204
    assert laptop.works
    assert not any(other.works or other.refresh().status_code == 200 for other in others)


def test_logging_out_stops_the_access_token_too(laptop: Device, phone: Device) -> None:
    assert phone.logout().status_code == 204
    assert not phone.works
    assert [d["device"] for d in laptop.list()] == ["Chrome on Windows"]


def test_a_replayed_cookie_ends_the_device(
    laptop: Device, store: sessions.InMemorySessionStore
) -> None:
    assert laptop.refresh().status_code == 200
    store._clock = lambda: 9e9  # long past the grace period
    assert laptop.refresh().status_code == 401
    assert not laptop.works


def test_somebody_elses_device_is_not_found(
    client: TestClient, laptop: Device, make_user: Callable[..., User]
) -> None:
    other = Device(client, make_user(), IPHONE)
    theirs = other.list()[0]["id"]
    assert laptop.call("DELETE", f"{URL}/{theirs}").status_code == 404
    assert laptop.call("DELETE", f"{URL}/{uuid.uuid4()}").status_code == 404
    assert laptop.call("POST", f"{URL}/end-others").status_code == 204
    assert other.works


def test_a_session_from_before_gets_its_row_at_the_next_refresh(
    db_session: Session, client: TestClient, user: User, laptop: Device
) -> None:
    laptop.token = create_access_token(user.id)[0]
    laptop.cookie = create_refresh_token(user.id)[0]
    assert laptop.works
    unknown = laptop.call("POST", f"{URL}/end-others")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (409, "session_unknown")

    laptop._keep(laptop.refresh())

    assert [d["current"] for d in laptop.list()].count(True) == 1
    assert laptop.call("POST", f"{URL}/end-others").status_code == 204
    assert laptop.works


def test_switching_on_two_step_sign_in_signs_out_the_others(
    laptop: Device, phone: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = phone.call("POST", "/api/v1/auth/two-step/setup", json={"password": TEST_PASSWORD})
    code = two_step.code_at(setup.json()["secret"], two_step.current_step())
    done = phone.call("POST", "/api/v1/auth/two-step/confirm", json={"code": code})
    assert done.status_code == 200
    assert phone.works and not laptop.works


def test_a_live_connection_ends_with_its_device(
    client: TestClient, laptop: Device, phone: Device
) -> None:
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "token": phone.token})
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "ping"})
        assert socket.receive_json() == {"type": "pong"}

        laptop.call("POST", f"{URL}/end-others")

        socket.send_json({"type": "ping"})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 4401
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "auth", "token": phone.token})
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()


def test_rows_go_once_no_token_can_belong_to_them(
    db_session: Session, laptop: Device, phone: Device
) -> None:
    now = datetime.now(UTC)
    first, second = db_session.scalars(select(UserSession.id).order_by(UserSession.device))
    for row, expired in ((first, timedelta(hours=1)), (second, timedelta(days=2))):
        db_session.execute(
            update(UserSession).where(UserSession.id == row).values(expires_at=now - expired)
        )
    db_session.commit()

    assert laptop.list() == []  # neither can be used any more
    assert devices.forget_old(db_session) == 1
    assert db_session.scalars(select(UserSession.id)).all() == [first]
