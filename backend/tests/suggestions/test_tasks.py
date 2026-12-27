"""Suggestion tasks (Madhav — US-45, NFR-36): queue one per new finding of a run, and the Celery
wrapper that generates one (pending without a model). Services are replaced; no broker or LLM."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import analysis_orchestrator, flags
from app.suggestions import service
from app.suggestions import tasks as suggestion_tasks

pytestmark = pytest.mark.unit


class FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def all(self) -> list[Any]:
        return self.rows


class FakeDb:
    def __init__(self, findings: list[Any]) -> None:
        self.findings = findings

    def scalars(self, _query: Any) -> FakeScalars:
        return FakeScalars(self.findings)

    def get(self, _model: Any, _id: uuid.UUID) -> Any:
        return SimpleNamespace(workspace_id=uuid.uuid4())


def test_only_newly_requested_suggestions_are_queued(monkeypatch: pytest.MonkeyPatch) -> None:
    fresh, existing = SimpleNamespace(id=uuid.uuid4()), SimpleNamespace(id=uuid.uuid4())
    first, second = SimpleNamespace(name="first"), SimpleNamespace(name="second")
    answers = {"first": (fresh, True), "second": (existing, False)}
    monkeypatch.setattr(
        service, "request", lambda _db, finding, requested_by: answers[finding.name]
    )
    monkeypatch.setattr(flags, "is_on", lambda *_: True)
    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(analysis_orchestrator, "send", lambda name, args: sent.append((name, args)))

    queued = suggestion_tasks.for_run(
        FakeDb([first, second]),
        SimpleNamespace(id=uuid.uuid4(), project_id=uuid.uuid4(), started_by=None),
    )  # type: ignore[arg-type]

    assert queued == [fresh.id]
    assert sent == [(service.GENERATE, [str(fresh.id)])]


@pytest.mark.parametrize(
    ("row", "expected"), [(SimpleNamespace(status="ready"), "ready"), (None, None)]
)
def test_generate_returns_the_stored_status(
    monkeypatch: pytest.MonkeyPatch, row: Any, expected: str | None
) -> None:
    llm = object()
    asked = SimpleNamespace(requested_by="reader", project_id="project")
    session = SimpleNamespace(get=lambda *_: asked)

    @contextmanager
    def scope() -> Iterator[object]:
        yield session

    seen: list[tuple[object, uuid.UUID, object]] = []

    def generate(db: object, suggestion_id: uuid.UUID, client: object) -> Any:
        seen.append((db, suggestion_id, client))
        return row

    monkeypatch.setattr(
        suggestion_tasks,
        "get_llm_client",
        lambda *who: llm if who == ("reader", "project") else None,
    )
    monkeypatch.setattr(suggestion_tasks, "session_scope", scope)
    monkeypatch.setattr(service, "generate", generate)
    suggestion_id = uuid.uuid4()

    assert suggestion_tasks.generate_task.run(str(suggestion_id)) == expected
    assert seen == [(session, suggestion_id, llm)]
