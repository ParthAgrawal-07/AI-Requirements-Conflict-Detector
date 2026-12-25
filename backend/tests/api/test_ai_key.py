"""Each person's own Groq key (NFR-12, NFR-14, ADR-57): saving, testing and removing it, what a
person without a working one is told, and that nobody's key serves anybody else.

Groq is ``tests.groq_stand_in``, reached through the real SDK."""

import contextlib
import json
import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.classification import ai_policy, llm_client, own_key
from app.classification.budget import CountingBudget
from app.classification.llm_client import (
    AIKeyError,
    LLMClient,
    LLMPausedError,
    LLMRateLimitedError,
    LLMUnavailableError,
    get_llm_client,
)
from app.classification.own_key import OwnKeyTransport
from app.core import database, sealing
from app.core.breaker import CircuitBreaker
from app.core.config import get_settings
from app.core.permissions import DefaultRole
from app.models import AuditLog, Membership, Project, User, UserAIKey
from app.services import ai_keys
from app.services.ai_keys import State
from tests.api.conftest import headers_for
from tests.groq_stand_in import StandIn, key_of

KEY = "/api/v1/me/groq-key"
GOOD = key_of("riya")


@pytest.fixture
def groq(monkeypatch: pytest.MonkeyPatch) -> Iterator[StandIn]:
    with StandIn() as stand_in:
        monkeypatch.setenv("GROQ_BASE_URL", stand_in.url)
        yield stand_in


@pytest.fixture(autouse=True)
def one_session(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """The calls open transactions of their own; here they must see the test's."""

    @contextmanager
    def scope() -> Iterator[Session]:
        yield db_session
        db_session.commit()

    for module in (ai_keys, database):
        monkeypatch.setattr(module, "session_scope", scope)
    monkeypatch.setattr("app.services.llm_usage.record", lambda *_: None)
    monkeypatch.setattr("app.classification.budget.get_budget_guard", lambda: CountingBudget(99))


@pytest.fixture
def riya(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.DEVELOPER)


def put(client: TestClient, user: User, key: str) -> tuple[int, dict[str, object]]:
    response = client.put(KEY, json={"key": key}, headers=headers_for(user))
    assert key.strip() not in response.text
    return response.status_code, response.json()


def ask(user: User, project: Project) -> str:
    llm = get_llm_client(user.id, project.id)
    assert llm is not None
    return llm.complete_text("s", "u", project_id=project.id)


class TestSaving:
    def test_a_person_starts_without_one(self, client: TestClient, riya: User) -> None:
        body = client.get(KEY, headers=headers_for(riya)).json()
        assert body["state"] == "missing" and "your own Groq key" in body["message"]

    def test_saved_encrypted_and_never_returned(
        self, client: TestClient, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        status, body = put(client, riya, f"  {GOOD}\n")
        assert (status, body["state"]) == (200, "ready")
        assert set(body) == {"state", "message", "added_at", "last_used_at", "limited_until"}
        assert groq.asked == [(GOOD, "check")]  # asked before it was kept, and trimmed

        stored = db_session.scalar(select(UserAIKey.sealed_key))
        assert stored is not None and GOOD not in stored
        assert ai_keys.saved_key(db_session, riya.id) == GOOD
        read = client.get(KEY, headers=headers_for(riya))
        assert GOOD not in read.text and GOOD[-4:] not in read.text
        assert read.headers["cache-control"] == "no-store"

    @pytest.mark.parametrize(
        ("who", "state"),
        [("rejected", "rejected"), ("blocked", "blocked"), ("nomodel", "no_model")],
    )
    def test_a_key_groq_refuses_is_not_kept_and_the_old_one_stays(
        self, client: TestClient, db_session: Session, riya: User, groq: StandIn,
        who: str, state: str,
    ) -> None:  # fmt: skip
        put(client, riya, GOOD)
        status, body = put(client, riya, key_of(who))
        assert (status, body["error"]["code"]) == (409, f"ai_key_{state}")  # type: ignore[index]
        assert ai_keys.saved_key(db_session, riya.id) == GOOD

    def test_when_groq_does_not_answer_nothing_changes(
        self, client: TestClient, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        status, body = put(client, riya, key_of("down"))
        assert (status, body["error"]["code"]) == (503, "groq_unavailable")  # type: ignore[index]
        assert ai_keys.saved_key(db_session, riya.id) is None

    def test_a_key_at_its_rate_limit_is_good_and_nobody_waits_for_the_limit(
        self, client: TestClient, riya: User, groq: StandIn
    ) -> None:
        status, body = put(client, riya, key_of("limited"))
        assert (status, body["state"]) == (200, "ready")
        assert len(groq.asked) == 1  # the SDK would sit out Groq's pause before a second try

    @pytest.mark.parametrize("bad", ["short", "x" * 201, "two words in one key 000000", "ключ" * 9])
    def test_what_cannot_be_a_key_is_refused_without_repeating_it(
        self, client: TestClient, riya: User, groq: StandIn, bad: str
    ) -> None:
        status, _ = put(client, riya, bad)
        assert status == 422 and groq.asked == []

    def test_checks_are_limited(self, client: TestClient, riya: User, groq: StandIn) -> None:
        codes = {put(client, riya, key_of("rejected"))[0] for _ in range(21)}
        assert codes == {409, 429}

    def test_nothing_about_it_is_logged_or_audited(
        self,
        client: TestClient,
        db_session: Session,
        project: Project,
        riya: User,
        groq: StandIn,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        with caplog.at_level(logging.DEBUG):
            put(client, riya, GOOD)
            ask(riya, project)
            put(client, riya, key_of("rejected"))
        assert "stand-in-key" not in caplog.text
        audit = db_session.scalars(select(AuditLog.details)).all()
        assert "stand-in-key" not in json.dumps(audit, default=str)

    def test_signed_out_people_have_no_key(self, client: TestClient) -> None:
        assert client.get(KEY).status_code == client.delete(KEY).status_code == 401


class TestRemovingAndTesting:
    def test_removed_is_gone_for_work_that_is_already_running(
        self, client: TestClient, project: Project, riya: User, groq: StandIn
    ) -> None:
        put(client, riya, GOOD)
        running = get_llm_client(riya.id, project.id)
        assert running is not None and running.complete_text("s", "u")

        assert client.delete(KEY, headers=headers_for(riya)).status_code == 204
        with pytest.raises(AIKeyError):
            running.complete_text("s", "u")
        assert get_llm_client(riya.id, project.id) is None
        assert groq.asked == [(GOOD, "check"), (GOOD, "chat")]

    def test_a_test_finds_out_that_it_stopped_working_and_that_it_works_again(
        self, client: TestClient, riya: User, groq: StandIn
    ) -> None:
        put(client, riya, GOOD)
        groq.answers["riya"] = groq.answers["rejected"]
        tested = client.post(f"{KEY}/test", headers=headers_for(riya)).json()
        assert tested["state"] == "rejected" and "does not accept your key" in tested["message"]
        del groq.answers["riya"]
        assert client.post(f"{KEY}/test", headers=headers_for(riya)).json()["state"] == "ready"

    def test_there_is_nothing_to_test_without_one(self, client: TestClient, riya: User) -> None:
        response = client.post(f"{KEY}/test", headers=headers_for(riya))
        assert (response.status_code, response.json()["error"]["code"]) == (409, "ai_key_missing")

    def test_a_new_pepper_asks_for_the_key_again(
        self, client: TestClient, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        put(client, riya, GOOD)
        db_session.execute(text("UPDATE user_ai_keys SET sealed_key = 'from another pepper'"))
        db_session.commit()
        body = client.get(KEY, headers=headers_for(riya)).json()
        assert body["state"] == "unreadable" and "no longer be read" in body["message"]


class TestWhoseKey:
    def test_two_people_never_share_one(
        self,
        client: TestClient,
        project: Project,
        riya: User,
        make_user: Callable[..., User],
        groq: StandIn,
    ) -> None:
        arjun = make_user(role=DefaultRole.DEVELOPER)
        put(client, riya, GOOD)
        assert get_llm_client(arjun.id, project.id) is None  # not even when nobody else has one
        put(client, arjun, key_of("arjun"))
        groq.asked.clear()

        ask(riya, project), ask(arjun, project), ask(riya, project)
        assert [key for key, _ in groq.asked] == [GOOD, key_of("arjun"), GOOD]

    def test_the_keys_of_the_server_are_never_used(
        self, project: Project, riya: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "LLM_API_KEY"):
            monkeypatch.setenv(name, key_of("server"))
        get_settings.cache_clear()
        try:
            assert get_llm_client(riya.id, project.id) is None
            assert get_llm_client(None, project.id) is None
        finally:
            get_settings.cache_clear()

    def test_the_key_of_someone_who_left_does_not_pay_for_the_project(
        self,
        client: TestClient,
        db_session: Session,
        project: Project,
        riya: User,
        groq: StandIn,
    ) -> None:
        put(client, riya, GOOD)
        assert get_llm_client(riya.id, project.id) is not None
        membership = db_session.scalar(select(Membership).where(Membership.user_id == riya.id))
        assert membership is not None
        membership.ended_at = datetime.now(UTC)
        db_session.commit()
        assert get_llm_client(riya.id, project.id) is None

    def test_a_closed_account_has_none(
        self, client: TestClient, db_session: Session, project: Project, riya: User, groq: StandIn
    ) -> None:
        put(client, riya, GOOD)
        riya.is_active = False
        db_session.commit()
        assert get_llm_client(riya.id, project.id) is None

    def test_a_project_that_does_not_allow_groq_sends_nothing(
        self,
        client: TestClient,
        db_session: Session,
        project: Project,
        riya: User,
        groq: StandIn,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        put(client, riya, GOOD)
        project.ai_providers = ["gemini"]
        db_session.commit()
        groq.asked.clear()
        with pytest.raises(llm_client.ExternalAIDisabledError):
            ask(riya, project)
        assert groq.asked == [] and not ai_policy.external_ai_allowed(db_session, project.id)


class TestWhatGroqAnswersDuringACall:
    def _with(self, db: Session, user: User, who: str) -> OwnKeyTransport:
        ai_keys.save(db, user.id, key_of(who))
        return OwnKeyTransport(user.id)

    @pytest.mark.parametrize(
        ("who", "state"),
        [("rejected", State.REJECTED), ("blocked", State.BLOCKED), ("nomodel", State.NO_MODEL)],
    )
    def test_a_refused_key_is_noted_and_not_tried_again(
        self, db_session: Session, riya: User, project: Project, groq: StandIn,
        who: str, state: State,
    ) -> None:  # fmt: skip
        transport = self._with(db_session, riya, who)
        for _ in range(3):
            with pytest.raises(AIKeyError) as refused:
                transport.send_json("s", "u")
            assert refused.value.state == state and "stand-in" not in str(refused.value)
        assert len(groq.asked) == 1
        assert ai_keys.state_for(db_session, riya.id, project.id) is state

    def test_a_pause_is_kept_and_then_over(
        self, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        transport = self._with(db_session, riya, "limited")
        for _ in range(3):
            with pytest.raises(LLMRateLimitedError) as pause:
                transport.send("s", "u")
            assert pause.value.retry_after is not None and 5 < pause.value.retry_after <= 7
        assert len(groq.asked) == 1  # the others waited without asking Groq
        assert ai_keys.status(db_session, riya.id).state is State.LIMITED

        row = db_session.get_one(UserAIKey, riya.id)
        row.limited_until = datetime.now(UTC) - timedelta(seconds=1)
        db_session.commit()
        groq.answers.pop("limited")
        assert transport.send("s", "u")
        assert ai_keys.status(db_session, riya.id).state is State.READY

    def test_an_outage_is_tried_twice_and_says_nothing_about_the_key(
        self, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        with pytest.raises(LLMUnavailableError):
            self._with(db_session, riya, "down").send("s", "u")
        assert len(groq.asked) == 2
        assert ai_keys.status(db_session, riya.id).state is State.READY

    def test_during_an_outage_nobody_asks_and_no_allowance_is_spent(
        self, db_session: Session, riya: User, project: Project, groq: StandIn,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:  # fmt: skip
        """ADR-60: a worker is not held by a provider that is known to be down."""
        client = redis.Redis.from_url(get_settings().redis_url)
        name = f"test-{uuid.uuid4().hex}"
        breaker = CircuitBreaker(client, name, failures=2, pause_seconds=60, trial_seconds=60)
        monkeypatch.setattr(own_key, "groq_breaker", lambda: breaker)
        budget, seen = CountingBudget(5), []
        llm = LLMClient(
            self._with(db_session, riya, "down"),
            budget,
            usage=lambda *row: seen.append(row[2]),
            health=lambda _, error: seen.append(type(error).__name__),
        )
        try:
            for expected in (LLMUnavailableError, LLMUnavailableError, LLMPausedError):
                with pytest.raises(expected):
                    llm.complete_text("s", "u", project_id=project.id)
        finally:
            for key in client.scan_iter(f"breaker:{name}:*"):
                client.delete(key)
            client.close()
        assert len(groq.asked) == 4  # two calls, each tried twice; the third asked nobody
        assert budget.remaining(project.id) == 3
        assert seen == ["failed", "LLMUnavailableError"] * 2

    @pytest.mark.parametrize("who", ["limited", "rejected", "riya"])
    def test_any_answer_of_groq_counts_as_working(
        self, db_session: Session, riya: User, groq: StandIn, who: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:  # fmt: skip
        breaker = Mock()
        monkeypatch.setattr(own_key, "groq_breaker", lambda: breaker)
        with contextlib.suppress(LLMRateLimitedError, AIKeyError):
            self._with(db_session, riya, who).send("s", "u")
        breaker.worked.assert_called_once_with()
        breaker.failed.assert_not_called()

    def test_a_key_replaced_during_a_call_keeps_its_clean_record(
        self, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        self._with(db_session, riya, "rejected")
        _, before = ai_keys.open_key(riya.id)
        ai_keys.save(db_session, riya.id, GOOD)
        ai_keys.note_problem(riya.id, before, State.REJECTED)
        assert ai_keys.status(db_session, riya.id).state is State.READY

    def test_a_call_groq_did_not_serve_costs_the_project_nothing(
        self, db_session: Session, riya: User, project: Project, groq: StandIn
    ) -> None:
        budget = CountingBudget(5)
        llm = LLMClient(self._with(db_session, riya, "limited"), budget)
        with pytest.raises(LLMRateLimitedError):
            llm.complete_text("s", "u", project_id=project.id)
        assert budget.remaining(project.id) == 5

    def test_the_transport_never_shows_its_key(
        self, db_session: Session, riya: User, groq: StandIn
    ) -> None:
        transport = self._with(db_session, riya, "riya")
        transport.send("s", "u")
        assert "stand-in" not in repr(transport) and transport.label.startswith("groq/")


class TestWaiting:
    def test_a_task_comes_back_after_a_short_pause_only(self) -> None:
        seen: list[dict[str, object]] = []

        class Task:
            class request:
                retries = 0

            def retry(self, **options: object) -> Exception:
                seen.append(options)
                return RuntimeError("again")

        task = Task()
        with pytest.raises(RuntimeError):
            own_key.come_back(task, LLMRateLimitedError("429", retry_after=12.4))
        assert seen[0]["countdown"] == 13
        own_key.come_back(task, LLMRateLimitedError("429", retry_after=3600))
        task.request.retries = own_key.WAITS
        own_key.come_back(task, LLMRateLimitedError("429", retry_after=5))
        assert len(seen) == 1


class TestWithoutAKey:
    """What asks for AI says why there is none, and what needs no AI goes on."""

    def test_wording(self, client: TestClient, project: Project, user: User) -> None:
        response = client.post(
            f"/api/v1/projects/{project.id}/improve-wording",
            json={"text": "It shall be fast."},
            headers=headers_for(user),
        )
        error = response.json()["error"]
        assert (response.status_code, error["code"]) == (409, "ai_key_missing")
        assert "account page" in error["message"]

    def test_someone_elses_failed_key_is_described_without_a_name(self) -> None:
        for state in State:
            said = ai_keys.reason(state)
            assert said is None if state is State.READY else said is not None


def test_sealed_under_a_purpose_of_its_own(riya: User) -> None:
    sealed = sealing.seal("ai-key:groq", GOOD)
    assert sealing.unseal("two-step:secret", sealed) is None
    assert uuid.UUID(str(riya.id))
