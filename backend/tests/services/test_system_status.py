"""System status (Parth — NFR-08, ADR-40): who reports what, and what people are told."""

from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
import redis
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.classification.llm_client import (
    AIKeyError,
    LLMClient,
    LLMError,
    LLMOutputError,
    LLMRateLimitedError,
    LLMRefusedError,
    LLMUnavailableError,
    report_health,
)
from app.core import celery_app as celery_module
from app.core.config import get_settings
from app.services import system_status
from app.services.system_status import Component, State, heartbeat, report, snapshot


class FakeRedis:
    """The five commands the module uses."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttl: dict[str, int] = {}
        self.down = False

    def _up(self) -> None:
        if self.down:
            raise redis.ConnectionError("down")

    def set(self, key: str, value: str, ex: int) -> None:
        self._up()
        self.values[key], self.ttl[key] = value, ex

    def delete(self, key: str) -> None:
        self._up()
        self.values.pop(key, None)

    def scan_iter(self, match: str, count: int) -> Iterator[str]:
        self._up()
        return iter([key for key in self.values if key.startswith(match.rstrip("*"))])

    def mget(self, keys: list[str]) -> list[str | None]:
        return [self.values.get(key) for key in keys]


@pytest.fixture(autouse=True)
def store(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    fake = FakeRedis()
    monkeypatch.setattr(system_status, "_client", lambda: fake)
    monkeypatch.setattr(system_status, "_last", {})
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("k"))
    return fake


def states() -> dict[Component, State]:
    return {part.component: part.state for part in snapshot(database_ok=True)}


ALL_QUEUES = ["analysis", "celery", "documents", "suggestions"]


@pytest.mark.unit
class TestSnapshot:
    def test_everything_works(self) -> None:
        heartbeat("celery@a", ALL_QUEUES)
        report(Component.EMBEDDINGS, State.OPERATIONAL, "all-MiniLM-L6-v2")
        report(Component.AI, State.OPERATIONAL, "gemini/x")
        assert set(states().values()) == {State.OPERATIONAL}

    def test_no_worker_means_no_extraction_and_no_rules(self) -> None:
        assert states()[Component.EXTRACTION] is State.UNAVAILABLE
        assert states()[Component.RULES] is State.UNAVAILABLE
        assert states()[Component.API] is State.OPERATIONAL

    def test_a_worker_counts_only_for_the_queues_it_listens_to(self) -> None:
        heartbeat("celery@docs", ["documents"])
        assert states()[Component.EXTRACTION] is State.OPERATIONAL
        assert states()[Component.RULES] is State.UNAVAILABLE

    def test_without_redis_the_api_works_and_the_background_does_not(
        self, store: FakeRedis
    ) -> None:
        store.down = True
        found = states()
        assert found[Component.API] is found[Component.DATABASE] is State.OPERATIONAL
        background = set(found) - {Component.API, Component.DATABASE}
        assert {found[part] for part in background} == {State.UNAVAILABLE}

    def test_the_app_needs_no_key_of_its_own(self) -> None:
        """People bring theirs (ADR-57): without a call yet, nothing is known and nothing is wrong."""
        assert states()[Component.AI] is State.UNKNOWN

    def test_reporting_never_fails_the_work(self, store: FakeRedis) -> None:
        store.down = True
        report(Component.EMBEDDINGS, State.OPERATIONAL)
        heartbeat("celery@a", ALL_QUEUES)
        system_status.forget_worker("celery@a")

    def test_the_same_state_is_written_once_a_minute_and_a_change_at_once(
        self, store: FakeRedis
    ) -> None:
        report(Component.AI, State.OPERATIONAL)
        first = dict(store.values)
        report(Component.AI, State.OPERATIONAL)
        assert store.values == first
        report(Component.AI, State.RATE_LIMITED)
        assert states()[Component.AI] is State.RATE_LIMITED
        assert store.ttl["status:ai_classification"] == system_status.AI_FAILURE_TTL


@pytest.mark.unit
class TestBackups:
    EARLY, LATE = datetime(2026, 12, 22, 9, tzinfo=UTC), datetime(2026, 12, 22, 10, tzinfo=UTC)

    @pytest.mark.parametrize(
        ("mode", "archived", "failed", "state"),
        [
            ("off", None, None, State.NOT_CONFIGURED),
            ("on", None, None, State.UNKNOWN),
            ("on", EARLY, None, State.OPERATIONAL),
            ("on", LATE, EARLY, State.OPERATIONAL),
            ("on", EARLY, LATE, State.UNAVAILABLE),
            ("on", None, LATE, State.UNAVAILABLE),
        ],
    )
    def test_follows_the_archiver(
        self, mode: str, archived: datetime | None, failed: datetime | None, state: State
    ) -> None:
        row = SimpleNamespace(one=lambda: (mode, archived, failed))
        db: Any = SimpleNamespace(execute=lambda _query: row)
        assert system_status.backup_status(db).state is state


def test_backups_are_read_from_the_real_server(db_session: Session) -> None:
    assert system_status.backup_status(db_session).state is State.NOT_CONFIGURED


@pytest.mark.unit
class TestReporters:
    @pytest.mark.parametrize(
        ("error", "state"),
        [
            (None, State.OPERATIONAL),
            (LLMRefusedError("no"), State.OPERATIONAL),
            (LLMOutputError("bad"), State.OPERATIONAL),
            # One person's limit or key says nothing about the provider (ADR-57).
            (LLMRateLimitedError("429"), State.UNKNOWN),
            (AIKeyError("rejected"), State.UNKNOWN),
            (LLMUnavailableError("503"), State.UNAVAILABLE),
            (LLMError("401 for key abc"), State.UNAVAILABLE),
        ],
    )
    def test_how_a_call_went(self, store: FakeRedis, error: Exception | None, state: State) -> None:
        report_health("gemini/x", error)
        assert states()[Component.AI] is state
        assert "abc" not in str(store.values)

    def test_the_client_reports_every_call(self) -> None:
        seen: list[tuple[str, str | None]] = []

        def health(model: str, error: Exception | None) -> None:
            seen.append((model, type(error).__name__ if error else None))

        replies: list[Any] = ["fine", LLMUnavailableError("503")]

        def send(_system: str, _user: str) -> str:
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return str(reply)

        client = LLMClient(SimpleNamespace(send=send, label="fake/x"), health=health)
        client.complete_text("s", "u")
        with pytest.raises(LLMUnavailableError):
            client.complete_text("s", "u")
        assert seen == [("fake/x", None), ("fake/x", "LLMUnavailableError")]

    @pytest.mark.parametrize(
        ("present", "offline", "state"),
        [
            (True, True, State.OPERATIONAL),
            (False, True, State.UNAVAILABLE),
            (False, False, State.UNKNOWN),  # it will be downloaded on first use
        ],
    )
    def test_a_starting_worker_says_whether_it_can_embed(
        self, monkeypatch: pytest.MonkeyPatch, present: bool, offline: bool, state: State
    ) -> None:
        monkeypatch.setattr("app.embeddings.artifacts.is_present", lambda _name: present)
        monkeypatch.setattr(celery_module.settings, "models_offline", offline)
        celery_module._worker_started(SimpleNamespace(hostname="celery@a"))
        assert states()[Component.EMBEDDINGS] is state

    def test_heartbeats_are_thinned_out_and_end_with_the_worker(
        self, store: FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = [100.0]
        monkeypatch.setattr(celery_module.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(celery_module, "_last_beat", float("-inf"))
        heart = SimpleNamespace(eventer=SimpleNamespace(hostname="celery@a"))
        celery_module._worker_heartbeat(heart)
        assert list(store.values) == ["status:worker:celery@a"]
        store.values.clear()
        clock[0] += 2
        celery_module._worker_heartbeat(heart)
        assert store.values == {}
        clock[0] += system_status.WORKER_BEAT
        celery_module._worker_heartbeat(heart)
        assert list(store.values) == ["status:worker:celery@a"]
        celery_module._worker_stopped(SimpleNamespace(hostname="celery@a"))
        assert store.values == {}


class TestReadiness:
    @pytest.fixture(autouse=True)
    def core_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("app.api.health._check_database", lambda: True)
        monkeypatch.setattr("app.api.health._check_redis", lambda: True)

    def test_a_release_waits_for_the_worker_and_the_model(self, plain_client: TestClient) -> None:
        path = "/health/ready?require=worker,embeddings"
        response = plain_client.get(path)
        assert response.status_code == 503
        assert response.json()["checks"]["worker"] == "error"
        heartbeat("celery@a", ALL_QUEUES)
        report(Component.EMBEDDINGS, State.OPERATIONAL)
        response = plain_client.get(path)
        assert response.status_code == 200
        assert response.json()["checks"] == dict.fromkeys(
            ("database", "redis", "worker", "embeddings"), "ok"
        )

    def test_the_plain_probe_does_not_need_them(self, plain_client: TestClient) -> None:
        response = plain_client.get("/health/ready")
        assert response.status_code == 200
        assert set(response.json()["checks"]) == {"database", "redis"}

    def test_an_unknown_requirement_is_refused(self, plain_client: TestClient) -> None:
        assert plain_client.get("/health/ready?require=nothing").status_code == 400
