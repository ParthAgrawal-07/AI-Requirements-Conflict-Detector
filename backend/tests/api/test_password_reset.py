"""A forgotten password (Parth — ADR-75, FR-37, NFR-35)."""

import re
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Environment, get_settings
from app.core.mail import Mail, get_mailer
from app.models import User
from app.services import password_reset
from tests.conftest import TEST_PASSWORD

FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
NEW_PASSWORD = "a-brand-new-long-password"

pytestmark = pytest.mark.integration


class Outbox:
    def __init__(self) -> None:
        self.sent: list[Mail] = []

    def send(self, mail: Mail) -> None:
        self.sent.append(mail)


@pytest.fixture
def outbox(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Outbox]:
    from app.main import app

    box = Outbox()
    monkeypatch.setattr(get_settings(), "app_base_url", "https://rcd.example/")
    app.dependency_overrides[get_mailer] = lambda: box
    try:
        yield box
    finally:
        app.dependency_overrides.pop(get_mailer, None)


def token_for(client: TestClient, outbox: Outbox, email: str) -> str:
    assert client.post(FORGOT, json={"email": email}).status_code == 202
    found = re.search(r"https://rcd\.example/reset-password\?token=(\S+)", outbox.sent[-1].body)
    assert found is not None
    return found.group(1)


def sign_in(client: TestClient, email: str, password: str) -> int:
    return client.post(LOGIN, data={"username": email, "password": password}).status_code


def test_the_link_sets_a_new_password_once(client: TestClient, outbox: Outbox, user: User) -> None:
    token = token_for(client, outbox, user.email.upper())
    assert outbox.sent[-1].to == user.email

    assert client.post(RESET, json={"token": token, "password": NEW_PASSWORD}).status_code == 204

    assert sign_in(client, user.email, TEST_PASSWORD) == 401
    assert sign_in(client, user.email, NEW_PASSWORD) == 200
    again = client.post(RESET, json={"token": token, "password": "yet-another-password"})
    assert (again.status_code, again.json()["error"]["code"]) == (400, "reset_invalid")


def test_an_address_without_an_account_gets_the_same_answer_and_no_mail(
    client: TestClient, outbox: Outbox, user: User, make_user: Callable[..., User]
) -> None:
    known = client.post(FORGOT, json={"email": user.email})
    unknown = client.post(FORGOT, json={"email": "nobody@acme.example"})

    assert known.json() == unknown.json() == {"status": "link_sent", "expires_in_minutes": 60}
    assert [mail.to for mail in outbox.sent] == [user.email]


def test_a_new_password_signs_out_everywhere(
    client: TestClient, outbox: Outbox, user: User
) -> None:
    signed_in = client.post(LOGIN, data={"username": user.email, "password": TEST_PASSWORD}).json()
    headers = {"Authorization": f"Bearer {signed_in['access_token']}"}
    assert client.get(ME, headers=headers).status_code == 200

    token = token_for(client, outbox, user.email)
    client.post(RESET, json={"token": token, "password": NEW_PASSWORD})

    assert client.get(ME, headers=headers).status_code == 401


def test_a_weak_password_is_refused_and_the_link_still_works(
    client: TestClient, outbox: Outbox, user: User
) -> None:
    token = token_for(client, outbox, user.email)
    weak = client.post(RESET, json={"token": token, "password": "short"})
    assert (weak.status_code, weak.json()["error"]["code"]) == (400, "weak_password")
    assert client.post(RESET, json={"token": token, "password": NEW_PASSWORD}).status_code == 204


def test_expired_forged_and_other_tokens_are_refused(
    client: TestClient, outbox: Outbox, user: User
) -> None:
    proof = password_reset._proof(user)
    expired = security.create_reset_token(user.id, proof=proof, expires_delta=timedelta(minutes=-5))
    wrong = security.create_reset_token(user.id, proof="0" * 64, expires_delta=timedelta(hours=1))
    access, _ = security.create_access_token(user.id)
    for token in (expired, wrong, access, "nonsense"):
        answer = client.post(RESET, json={"token": token, "password": NEW_PASSWORD})
        assert (answer.status_code, answer.json()["error"]["code"]) == (400, "reset_invalid")
    assert sign_in(client, user.email, TEST_PASSWORD) == 200


def test_a_reset_token_is_not_a_sign_in(client: TestClient, outbox: Outbox, user: User) -> None:
    token = token_for(client, outbox, user.email)
    assert client.get(ME, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_a_deactivated_account_gets_no_link_and_an_old_one_stops_working(
    client: TestClient, outbox: Outbox, user: User, db_session: Session
) -> None:
    token = token_for(client, outbox, user.email)
    user.is_active = False
    db_session.commit()

    assert client.post(FORGOT, json={"email": user.email}).status_code == 202
    assert len(outbox.sent) == 1
    assert client.post(RESET, json={"token": token, "password": NEW_PASSWORD}).status_code == 400


def test_a_production_server_without_mail_offers_no_reset(
    client: TestClient, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    monkeypatch.setattr(get_settings(), "smtp_host", None)

    assert client.get("/api/v1/auth/signup-options").json()["password_reset"] is False
    assert client.post(FORGOT, json={"email": user.email}).status_code == 404
    reset = client.post(RESET, json={"token": "x", "password": NEW_PASSWORD})
    assert reset.status_code == 404


def test_asking_is_rate_limited(client: TestClient, outbox: Outbox, user: User) -> None:
    answers = [client.post(FORGOT, json={"email": user.email}).status_code for _ in range(6)]
    assert answers == [202] * 5 + [429]
