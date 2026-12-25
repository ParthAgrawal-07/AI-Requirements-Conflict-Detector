"""Slow reports kept for a moment (Parth — NFR-02, ADR-63)."""

import uuid
from collections.abc import Callable

import pytest
import redis
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.classification import feedback_loop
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

    def get(self, name: str) -> bytes | None:
        return self.values.get(name)

    def set(self, name: str, value: bytes, *, ex: int) -> object:
        self.values[name] = value
        self.kept_for.append(ex)
        return True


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
