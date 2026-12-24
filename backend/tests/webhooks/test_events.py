"""What is announced, in which words, and what is left out (FR-69, CR-04, ADR-53)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.models import (
    AnalysisRun,
    AnalysisRunStatus,
    AnalysisScope,
    Document,
    Project,
    Requirement,
    Severity,
    SrsDocument,
    User,
)
from app.models.webhook import WebhookDelivery
from app.services import analysis_orchestrator, documents
from app.webhooks import events
from tests.api.conftest import headers_for
from tests.api.test_baselines import freeze
from tests.api.test_finding_review import make_finding
from tests.api.test_issues import open_issue
from tests.api.test_review_merge import World, w  # noqa: F401 — a fixture


@pytest.fixture
def riya(db_session: Session, make_user: Callable[..., User]) -> User:
    user = make_user(role=DefaultRole.BUSINESS_ANALYST)
    user.full_name = "Riya {S}"
    db_session.commit()
    return user


@pytest.fixture
def told(db_session: Session, make_webhook: Any) -> Callable[[], list[tuple[str, str]]]:
    """(event, title) of every message written so far, oldest first."""
    make_webhook()

    def read() -> list[tuple[str, str]]:
        db_session.expire_all()
        rows = db_session.scalars(select(WebhookDelivery).order_by(WebhookDelivery.created_at))
        return [(row.event, row.body["title"]) for row in rows]

    return read


def test_the_life_of_an_issue(
    client: TestClient,
    project: Project,
    riya: User,
    make_requirement: Callable[..., Requirement],
    told: Any,
) -> None:
    a = make_requirement("Sessions end.", source_req_id="REQ-1")
    b = make_requirement("Keep it secret.", source_req_id="REQ-2", is_protected=True)
    issue = open_issue(client, project, riya, [a, b])
    for status in ("closed", "open"):
        url = f"/api/v1/issues/{issue['id']}"
        assert client.patch(url, json={"status": status}, headers=headers_for(riya)).is_success

    on = " ISS-1 on REQ-1 and a protected requirement"
    assert told() == [
        ("issue.opened", f"Riya {{S}} opened{on}"),
        ("issue.closed", f"Riya {{S}} closed{on}"),
        ("issue.reopened", f"Riya {{S}} reopened{on}"),
    ]


def test_a_message_names_ids_and_people_but_no_text(
    client: TestClient,
    db_session: Session,
    project: Project,
    riya: User,
    make_requirement: Callable[..., Requirement],
    told: Any,
) -> None:
    requirement = make_requirement("Sessions end after 30 minutes.", source_req_id="REQ-1")
    issue = open_issue(client, project, riya, [requirement])

    row = db_session.scalars(select(WebhookDelivery)).one()
    created_at = row.body.pop("created_at")
    assert created_at.endswith("+00:00")
    assert row.body == {
        "id": str(row.event_id),
        "type": "issue.opened",
        "title": "Riya {S} opened ISS-1 on REQ-1",
        "url": f"http://localhost:5173/w/{project.workspace_id}/p/{project.id}/issues/{issue['id']}",
        "project": {"id": str(project.id), "name": project.name},
        "actor": {"id": str(riya.id), "name": "Riya {S}"},
        "subject": {"type": "issue", "id": issue["id"], "key": "ISS-1"},
        "data": {"number": 1, "status": "open", "close_reason": None},
    }
    assert "Which timeout?" not in str(row.body) and "minutes" not in str(row.body)


def test_the_life_of_a_change_request(w: World, told: Any) -> None:  # noqa: F811
    w.dev.full_name, w.owner.full_name = "Dev", "Owner"
    w.db.commit()
    first = w.propose(draft=True)
    assert told() == []  # a draft is nobody's business yet
    url = f"/api/v1/change-requests/{first['id']}"
    opened = w.client.patch(url, json={"open": True}, headers=headers_for(w.dev))
    assert opened.is_success, opened.text
    w.checks(first)
    assert (
        w.review(
            first,
            w.owner,
            "comment",
        ).status_code
        == 201
    )
    assert w.review(first, w.owner).status_code == 201
    assert w.merge(first).status_code == 200
    second = w.propose(proposed_body="Sessions shall expire after 5 minutes.")
    withdrawn = w.client.post(
        f"/api/v1/change-requests/{second['id']}/withdraw", headers=headers_for(w.dev)
    )
    assert withdrawn.is_success, withdrawn.text

    assert [t for t in told() if t[0].startswith("change_request")] == [
        ("change_request.opened", "Dev opened RCR-1 on REQ-014"),
        ("change_request.reviewed", "Owner approved RCR-1 on REQ-014"),
        ("change_request.merged", "Owner merged RCR-1 on REQ-014"),
        ("change_request.opened", "Dev opened RCR-2 on REQ-014"),
        ("change_request.closed", "Dev withdrew RCR-2 on REQ-014"),
    ]


def test_decisions_on_findings(
    client: TestClient,
    db_session: Session,
    riya: User,
    make_requirement: Callable[..., Requirement],
    told: Any,
) -> None:
    a = make_requirement("Sessions end after 30 minutes.", source_req_id="REQ-1")
    b = make_requirement("Sessions end after 5 minutes.", source_req_id="REQ-2")
    finding = make_finding(db_session, a, b)
    for action, extra in [("confirm", {}), ("reopen", {}), ("dismiss", {"reason": "Not real"})]:
        response = client.post(
            f"/api/v1/findings/{finding.id}/review",
            json={"action": action, **extra},
            headers=headers_for(riya),
        )
        assert response.is_success, response.text

    on = " a finding (Conflicting) on REQ-1 and REQ-2"
    assert [t for t in told() if t[0].startswith("finding")] == [
        ("finding.confirmed", f"Riya {{S}} confirmed{on}"),
        ("finding.reopened", f"Riya {{S}} reopened{on}"),
        ("finding.dismissed", f"Riya {{S}} dismissed{on}"),
    ]


def test_an_analysis_is_announced_once(
    db_session: Session,
    project: Project,
    make_requirement: Callable[..., Requirement],
    told: Any,
    followups: Any,
) -> None:
    requirement = make_requirement("Sessions end quickly.", source_req_id="REQ-1")

    def finished(scope: AnalysisScope, subject: uuid.UUID, found: int = 0) -> AnalysisRun:
        done = AnalysisRunStatus.DONE
        run = AnalysisRun(project_id=project.id, scope=scope, subject_id=subject, status=done)
        db_session.add(run)
        db_session.commit()
        for severity in [Severity.HIGH, Severity.LOW][:found]:
            make_finding(db_session, requirement, analysis_run_id=run.id, severity=severity)
        for _ in range(2):  # the queue may deliver the follow-ups twice
            analysis_orchestrator.after_run(db_session, run.id)
        return run

    finished(AnalysisScope.REQUIREMENT, requirement.id)  # nothing found in one: not worth a word
    finished(AnalysisScope.CHANGE_REQUEST, uuid.uuid4())
    finished(AnalysisScope.DOCUMENT, requirement.document_id)
    finished(AnalysisScope.DOCUMENT, requirement.document_id, found=2)
    finished(AnalysisScope.REQUIREMENT, requirement.id, found=1)

    titles = [title for event, title in told() if event == "analysis.finished"]
    assert titles == [
        "The analysis of a document is finished: no findings.",
        "The analysis of a document is finished: 2 findings, 1 of them High.",
        "The analysis of a requirement is finished: 1 finding, 1 of them High.",
    ]


def test_baselines_srs_and_failed_documents(
    client: TestClient,
    db_session: Session,
    project: Project,
    riya: User,
    make_requirement: Callable[..., Requirement],
    told: Any,
) -> None:
    requirement = make_requirement("Sessions end.", source_req_id="REQ-1")
    freeze(client, project, riya, "v1.0 {final}")
    srs = SrsDocument(
        project_id=project.id,
        baseline_revision=0,
        status="published",
        version_label="1.0",
        published_at=datetime.now(UTC),
    )
    db_session.add(srs)
    db_session.flush()
    events.srs_published(db_session, srs, riya)
    document = db_session.get(Document, requirement.document_id)
    assert document is not None
    document.status = "processing"
    documents.abandon_document(db_session, document.id, "The worker stopped.")
    db_session.commit()

    messages = [t for t in told() if not t[0].startswith("issue")]
    assert messages[0][1].startswith("Riya {S} froze the baseline v1.0 {final} (")
    assert messages[1:] == [
        ("srs.published", "Riya {S} published version 1.0 of the SRS"),
        ("document.failed", "An uploaded document could not be processed"),
    ]
    assert document.filename not in str(messages)


def test_only_what_was_asked_for_in_this_project_is_written(
    client: TestClient,
    db_session: Session,
    project: Project,
    riya: User,
    make_project: Callable[..., Project],
    make_requirement: Callable[..., Requirement],
    make_webhook: Any,
) -> None:
    make_webhook(wanted=["issue.closed"])
    make_webhook().active = False
    make_webhook(project=make_project(name="Another"))
    db_session.commit()

    open_issue(client, project, riya, [make_requirement("Sessions end.")])

    assert db_session.scalars(select(WebhookDelivery)).all() == []


def test_work_that_is_undone_is_not_announced(
    db_session: Session, project: Project, riya: User, told: Any
) -> None:
    srs = SrsDocument(
        project_id=project.id,
        baseline_revision=0,
        status="published",
        version_label="1.0",
        published_at=datetime.now(UTC),
    )
    db_session.add(srs)
    db_session.flush()
    events.srs_published(db_session, srs, riya)
    db_session.rollback()

    assert told() == []


def test_an_alert_that_fails_does_not_undo_the_work(
    client: TestClient,
    project: Project,
    riya: User,
    make_requirement: Callable[..., Requirement],
    told: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: object, **__: object) -> Any:
        raise DataError("x", {}, Exception())

    monkeypatch.setattr(events, "message", broken)

    assert open_issue(client, project, riya, [make_requirement("Sessions end.")])["number"] == 1
    assert told() == []
