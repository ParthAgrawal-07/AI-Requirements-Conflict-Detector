"""Slow reports kept for a moment (Parth — NFR-02, ADR-63)."""

import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.classification import feedback_loop
from app.core import report_cache
from app.core.report_cache import KEEP_SECONDS, ReportCache
from app.graph import deltas
from app.models import Project, User
from tests.api.conftest import headers_for


class Numbers(BaseModel):
    count: int


class Store:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.kept_for: list[int] = []
        self.lock = threading.Lock()

    def get(self, name: str) -> bytes | None:
        return self.values.get(name)

    def set(self, name: str, value: bytes, *, ex: int, nx: bool = False) -> object:
        with self.lock:
            if nx and name in self.values:
                return None
            self.values[name] = value
        if not nx:
            self.kept_for.append(ex)
        return True

    def keep_if_owner(self, name: str, lock: str, token: bytes, value: bytes) -> None:
        with self.lock:
            if self.values.get(lock) == token:
                self.values[name] = value
                self.kept_for.append(KEEP_SECONDS)

    def release_lock(self, name: str, token: bytes) -> None:
        with self.lock:
            if self.values.get(name) == token:
                self.values.pop(name, None)


class Down(Store):
    def get(self, name: str) -> bytes | None:
        raise redis.ConnectionError("down")


@pytest.fixture
def built() -> list[int]:
    return []


@pytest.fixture
def build(built: list[int]) -> Callable[[], Numbers]:
    def once_more() -> Numbers:
        built.append(1)
        return Numbers(count=len(built))

    return once_more


def test_the_same_question_is_answered_once(build: Callable[[], Numbers]) -> None:
    project = Project(id=uuid.uuid4(), graph_revision=4)
    store = Store()
    cache = ReportCache(store)
    assert [cache.get_or_build(project, Numbers, build, 0.5).count for _ in range(3)] == [1, 1, 1]
    assert cache.get_or_build(project, Numbers, build, 0.6).count == 2  # another question
    project.graph_revision = 5
    assert cache.get_or_build(project, Numbers, build, 0.5).count == 3  # something changed
    assert set(store.kept_for) == {KEEP_SECONDS}


def test_an_answer_of_another_release_or_no_redis_builds_again(
    build: Callable[[], Numbers], built: list[int]
) -> None:
    project = Project(id=uuid.uuid4(), graph_revision=1)
    store = Store()
    cache = ReportCache(store)
    cache.get_or_build(project, Numbers, build)
    store.values = dict.fromkeys(store.values, b'{"total": 1}')
    assert cache.get_or_build(project, Numbers, build).count == 2
    down = ReportCache(Down())
    assert [down.get_or_build(project, Numbers, build).count for _ in range(2)] == [3, 4]


def test_the_feedback_report_is_read_once_until_something_changes(
    client: TestClient,
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[object] = []
    report = feedback_loop.report

    def counted(db: Session, about: Project) -> feedback_loop.Report:
        asked.append(about.id)
        return report(db, about)

    monkeypatch.setattr(feedback_loop, "report", counted)
    path = f"/api/v1/projects/{project.id}/ai-feedback"
    headers = headers_for(make_user())
    first = client.get(path, headers=headers)
    assert first.status_code == 200 and client.get(path, headers=headers).json() == first.json()
    assert len(asked) == 1

    # What is kept is never shown to somebody who may not see the project.
    assert client.get(path, headers=headers_for(make_user(role=None))).status_code == 404
    deltas.publish(db_session, project.id, deltas.Change(sentences=["Something changed"]))
    client.get(path, headers=headers)
    assert len(asked) == 2


def test_twenty_people_at_once_build_it_once(built: list[int]) -> None:
    """ADR-72. The page was open everywhere when the kept report ran out."""
    project = Project(id=uuid.uuid4(), graph_revision=1)
    store = Store()

    def slow() -> Numbers:
        time.sleep(0.2)
        built.append(1)
        return Numbers(count=len(built))

    with ThreadPoolExecutor(20) as people:
        answers = [
            people.submit(ReportCache(store).get_or_build, project, Numbers, slow)
            for _ in range(20)
        ]
    assert [answer.result().count for answer in answers] == [1] * 20
    assert not any(name.endswith(":building") for name in store.values)


def test_a_builder_that_fails_or_hangs_holds_nobody_up(
    build: Callable[[], Numbers], monkeypatch: pytest.MonkeyPatch
) -> None:
    project = Project(id=uuid.uuid4(), graph_revision=1)
    store = Store()

    def fails() -> Numbers:
        raise LookupError

    with pytest.raises(LookupError):
        ReportCache(store).get_or_build(project, Numbers, fails)
    assert store.values == {}

    monkeypatch.setattr(report_cache, "WAIT_SECONDS", 0.1)
    monkeypatch.setattr(Store, "get", lambda _self, name: b"1" if "building" in name else None)
    monkeypatch.setattr(Store, "set", lambda *_args, **_more: None)
    assert ReportCache(store).get_or_build(project, Numbers, build).count == 1


def test_a_timed_out_waiter_does_not_take_the_builders_lock_or_replace_its_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = Project(id=uuid.uuid4(), graph_revision=1)
    store = Store()
    cache = ReportCache(store)
    monkeypatch.setattr(report_cache, "WAIT_SECONDS", 0)

    def owner() -> Numbers:
        (lock,) = store.values
        token = store.values[lock]
        assert cache.get_or_build(project, Numbers, lambda: Numbers(count=2)).count == 2
        assert store.values == {lock: token}  # no publish or unlock by the waiter
        return Numbers(count=1)

    assert cache.get_or_build(project, Numbers, owner).count == 1
    assert cache.get_or_build(project, Numbers, lambda: Numbers(count=3)).count == 1


def test_an_expired_builder_cannot_overwrite_or_release_a_new_lease() -> None:
    project = Project(id=uuid.uuid4(), graph_revision=1)
    store = Store()
    cache = ReportCache(store)

    def expired() -> Numbers:
        (lock,) = store.values
        # Redis has expired the first builder's lease, and another request acquired it.
        store.values[lock] = b"new-owner"
        return Numbers(count=1)

    assert cache.get_or_build(project, Numbers, expired).count == 1
    assert list(store.values.values()) == [b"new-owner"]
