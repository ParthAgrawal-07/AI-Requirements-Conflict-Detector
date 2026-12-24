"""Two-step sign-in (US-19, NFR-11, ADR-55): codes, recovery codes, and what a password is not
enough for."""

import base64
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import cli
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.models import TwoStep, TwoStepRecoveryCode, User
from app.services import two_step
from tests.api.conftest import headers_for
from tests.conftest import TEST_PASSWORD

URL = "/api/v1/auth/two-step"
NOW = 1_800_000_000.0


@dataclass
class Person:
    client: TestClient
    user: User
    now: list[float]
    secret: str = ""

    def login(self, code: str | None = None, password: str = TEST_PASSWORD) -> Response:
        form = {"username": self.user.email, "password": password}
        return self.client.post(
            "/api/v1/auth/login", data=form if code is None else {**form, "code": code}
        )

    def post(self, action: str, **body: str) -> Response:
        return self.client.post(f"{URL}/{action}", json=body, headers=headers_for(self.user))

    def status(self) -> dict[str, object]:
        body: dict[str, object] = self.client.get(URL, headers=headers_for(self.user)).json()
        return body

    def code(self, steps: int = 0) -> str:
        return two_step.code_at(self.secret, two_step.current_step() + steps)

    def switch_on(self) -> list[str]:
        self.secret = self.post("setup", password=TEST_PASSWORD).json()["secret"]
        response = self.post("confirm", code=self.code())
        assert response.status_code == 200, response.text
        self.now[0] += 30
        codes: list[str] = response.json()["recovery_codes"]
        return codes


@pytest.fixture
def limiter(client: TestClient) -> Iterator[InMemoryRateLimiter]:
    from app.main import app

    limiter = InMemoryRateLimiter()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    yield limiter
    app.dependency_overrides.pop(get_rate_limiter, None)


@pytest.fixture
def person(
    client: TestClient, user: User, limiter: InMemoryRateLimiter, monkeypatch: pytest.MonkeyPatch
) -> Person:
    now = [NOW]
    monkeypatch.setattr(two_step, "clock", lambda: now[0])
    monkeypatch.setattr("app.core.config.Settings.login_attempts_per_minute", 1000, raising=False)
    return Person(client, user, now)


def error(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


@pytest.mark.parametrize(
    ("at", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_the_codes_are_those_of_rfc_6238(at: int, code: str) -> None:
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert two_step.code_at(secret, at // 30) == code


def test_signing_in_takes_a_code_once_it_is_on(person: Person) -> None:
    assert person.login().status_code == 200
    person.switch_on()

    assert error(person.login()) == (401, "two_step_required")
    assert error(person.login(code=" ")) == (401, "two_step_required")
    assert error(person.login(code="000000")) == (403, "two_step_invalid")
    refused = person.login(password="not-the-password", code=person.code())
    assert error(refused) == (401, "invalid_credentials")  # says nothing about a second step
    code = person.code()
    accepted = person.login(code=f"{code[:3]} {code[3:]}")
    assert accepted.status_code == 200
    assert accepted.cookies.get("rcd_refresh")


def test_no_code_works_twice_or_after_a_later_one(person: Person) -> None:
    person.switch_on()
    code, following = person.code(), person.code(1)
    assert person.login(code=following).status_code == 200  # a phone half a minute ahead
    assert error(person.login(code=following)) == (403, "two_step_invalid")
    assert error(person.login(code=code)) == (403, "two_step_invalid")


def test_a_code_from_a_minute_ago_is_refused(person: Person) -> None:
    person.switch_on()
    code = person.code()
    person.now[0] += 60
    assert error(person.login(code=code)) == (403, "two_step_invalid")
    assert person.login(code=person.code(-1)).status_code == 200


def test_setting_up_changes_nothing_until_the_app_gives_a_right_code(person: Person) -> None:
    assert error(person.post("setup", password="not-the-password")) == (403, "wrong_password")
    setup = person.post("setup", password=TEST_PASSWORD)
    assert setup.headers["cache-control"] == "no-store"
    uri = urlparse(setup.json()["uri"])
    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert parse_qs(uri.query) == {"secret": [setup.json()["secret"]], "issuer": ["CohereSpace"]}

    assert error(person.post("confirm", code="000000")) == (403, "two_step_invalid")
    assert person.status() == {"enabled_at": None, "recovery_codes_left": 0}
    assert person.login().status_code == 200


def test_the_key_and_the_recovery_codes_are_not_readable_in_the_database(
    db_session: Session, person: Person
) -> None:
    codes = person.switch_on()
    row = db_session.scalars(select(TwoStep)).one()
    assert person.secret not in row.sealed_secret
    stored = set(db_session.scalars(select(TwoStepRecoveryCode.code_hash)))
    assert len(stored) == len(codes) == 10
    assert not stored & {code.replace("-", "") for code in codes}


def test_a_recovery_code_works_once_even_after_the_server_key_changed(
    db_session: Session, person: Person
) -> None:
    codes = person.switch_on()
    db_session.execute(update(TwoStep).values(sealed_secret="stored under another key"))
    db_session.commit()

    assert error(person.login(code=person.code())) == (403, "two_step_invalid")
    assert person.login(code=codes[0].lower()).status_code == 200
    assert error(person.login(code=codes[0])) == (403, "two_step_invalid")
    assert person.status()["recovery_codes_left"] == 9


def test_new_recovery_codes_end_the_old_ones(person: Person) -> None:
    old = person.switch_on()
    refused = person.post("recovery-codes", password="not-the-password", code=person.code())
    assert error(refused) == (403, "wrong_password")
    renewed = person.post("recovery-codes", password=TEST_PASSWORD, code=person.code())
    new = renewed.json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)
    assert error(person.login(code=old[0])) == (403, "two_step_invalid")
    assert person.login(code=new[0]).status_code == 200


def test_switching_off_takes_the_password_and_a_code(person: Person) -> None:
    person.switch_on()
    assert error(person.post("setup", password=TEST_PASSWORD)) == (409, "two_step_already_on")
    assert error(person.post("confirm", code=person.code())) == (409, "two_step_already_on")
    without = person.post("off", password=TEST_PASSWORD, code="000000")
    assert error(without) == (403, "two_step_invalid")
    wrong = person.post("off", password="not-the-password", code=person.code())
    assert error(wrong) == (403, "wrong_password")
    assert person.status()["enabled_at"] is not None

    assert person.post("off", password=TEST_PASSWORD, code=person.code()).status_code == 204
    assert person.status() == {"enabled_at": None, "recovery_codes_left": 0}
    assert person.login().status_code == 200


def test_guesses_are_limited_across_sign_in_and_settings(person: Person) -> None:
    person.switch_on()  # one of the ten
    for _ in range(5):
        assert person.login(code="000000").status_code == 403
    for _ in range(4):
        response = person.post("off", password=TEST_PASSWORD, code="000000")
        assert response.status_code == 403
    assert person.login(code=person.code()).status_code == 429  # even a right one


def test_the_command_line_helps_somebody_who_lost_everything(
    db_session: Session,
    person: Person,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "session_scope", lambda: nullcontext(db_session))
    person.switch_on()
    assert cli.main(["reset-two-step", "--email", person.user.email]) == 0
    assert person.login().status_code == 200
    assert cli.main(["reset-two-step", "--email", person.user.email]) == 0
    assert "does not use" in capsys.readouterr().out
    assert cli.main(["reset-two-step", "--email", "nobody@example.com"]) == 1


def test_only_one_of_two_people_is_affected(
    person: Person, make_user: Callable[..., User], client: TestClient
) -> None:
    person.switch_on()
    other = Person(client, make_user(), person.now)
    assert other.login().status_code == 200
    assert other.status()["enabled_at"] is None
