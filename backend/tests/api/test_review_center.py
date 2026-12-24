"""The Review Center (US-10, ADR-46): progress, assignment, search and dismissing several at once."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.models import (
    AuditAction,
    AuditLog,
    Finding,
    FindingCategory,
    FindingReview,
    FindingStatus,
    Requirement,
    User,
)
from app.models.notification import Notification
from tests.api.conftest import headers_for
from tests.api.test_finding_review import make_finding

TODAY = datetime.now(UTC).date()


@pytest.fixture
def analyst(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.BUSINESS_ANALYST)


@pytest.fixture
def other(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.BUSINESS_ANALYST)


@pytest.fixture
def findings(db_session: Session, make_requirement: Callable[..., Requirement]) -> list[Finding]:
    bodies = ["Sessions end after 30 minutes.", "Files are at most 20 MB.", "100% of data_is safe."]
    return [
        make_finding(
            db_session,
            make_requirement(body, source_req_id=f"REQ-{i}"),
            category=FindingCategory.AMBIGUOUS,
        )
        for i, body in enumerate(bodies)
    ]


def url(finding: Finding, path: str) -> str:
    return f"/api/v1/projects/{finding.project_id}/findings{path}"


def dismiss(client: TestClient, who: User, some: list[Finding], reason: str = "Not real") -> Any:
    body = {"finding_ids": [str(f.id) for f in some], "reason": reason}
    return client.post(url(some[0], "/dismiss"), json=body, headers=headers_for(who))


def assign(client: TestClient, by: User, finding: Finding, to: User | None, due: Any = None) -> Any:
    body = {"reviewer_id": str(to.id) if to else None, "due_on": due.isoformat() if due else None}
    return client.put(
        f"/api/v1/findings/{finding.id}/assignment", json=body, headers=headers_for(by)
    )


def test_several_are_dismissed_with_one_reason_each_with_its_own_record(
    client: TestClient, db_session: Session, findings: list[Finding], analyst: User
) -> None:
    response = dismiss(client, analyst, findings[:2])

    assert response.json() == {"dismissed": [str(f.id) for f in findings[:2]], "skipped": []}
    records = db_session.scalars(select(FindingReview)).all()
    assert {(r.finding_id, r.reason) for r in records} == {(f.id, "Not real") for f in findings[:2]}
    actions = db_session.scalars(select(AuditLog.action).where(AuditLog.finding_id.is_not(None)))
    assert list(actions) == [AuditAction.DISMISSED] * 2


def test_what_may_not_be_dismissed_is_skipped_and_named(
    client: TestClient, db_session: Session, findings: list[Finding], analyst: User, other: User
) -> None:
    decided, protected, fine = findings
    decided.status = FindingStatus.CONFIRMED
    requirement = db_session.get(Requirement, protected.requirement_id)
    assert requirement is not None
    requirement.is_protected = True
    db_session.commit()
    stranger = uuid.uuid4()

    response = client.post(
        url(fine, "/dismiss"),
        json={"finding_ids": [*(str(f.id) for f in findings), str(stranger)], "reason": "Not real"},
        headers=headers_for(analyst),
    )

    body = response.json()
    assert body["dismissed"] == [str(fine.id)]
    assert [(s["finding_id"], s["code"]) for s in body["skipped"]] == [
        (str(decided.id), "already_decided"),
        (str(protected.id), "forbidden"),
        (str(stranger), "not_found"),
    ]
    db_session.expire_all()
    assert dismiss(client, analyst, [protected]).status_code == 403  # nothing of it was theirs
    assert decided.status is FindingStatus.CONFIRMED and protected.status is FindingStatus.FLAGGED


def test_a_batch_needs_a_reason_and_the_permission(
    client: TestClient, findings: list[Finding], analyst: User, make_user: Callable[..., User]
) -> None:
    assert dismiss(client, analyst, findings, reason="  x  ").status_code == 422
    viewer = make_user(role=DefaultRole.STAKEHOLDER)
    assert dismiss(client, viewer, findings).status_code == 403


def test_another_projects_finding_is_not_found_in_a_batch(
    client: TestClient,
    db_session: Session,
    findings: list[Finding],
    analyst: User,
    make_project: Callable[..., Any],
) -> None:
    elsewhere = make_project(name="Elsewhere")
    response = client.post(
        f"/api/v1/projects/{elsewhere.id}/findings/dismiss",
        json={"finding_ids": [str(findings[0].id)], "reason": "Not real"},
        headers=headers_for(analyst),
    )
    assert response.json()["skipped"][0]["code"] == "not_found"


def test_the_reviewer_hears_once_and_progress_counts_it(
    client: TestClient, db_session: Session, findings: list[Finding], analyst: User, other: User
) -> None:
    yesterday = TODAY - timedelta(days=1)
    first = assign(client, analyst, findings[0], other, yesterday)
    assign(client, analyst, findings[0], other, yesterday)  # the same again is not news

    assert first.json()["reviewer_id"] == str(other.id)
    assert first.json()["review_due_on"] == yesterday.isoformat()
    (note,) = db_session.scalars(select(Notification).where(Notification.user_id == other.id))
    assert note.payload["title"] == "Please review REQ-0"

    dismiss(client, analyst, findings[1:2])
    progress = client.get(url(findings[0], "/review-progress"), headers=headers_for(other)).json()
    assert progress == {"total": 3, "waiting": 2, "waiting_for_me": 1, "overdue": 1}
    mine = client.get(url(findings[0], f"?reviewer={other.id}"), headers=headers_for(other)).json()
    assert [f["id"] for f in mine["items"]] == [str(findings[0].id)]

    assert assign(client, analyst, findings[0], None).json()["reviewer_id"] is None


def test_only_somebody_who_may_decide_can_be_assigned(
    client: TestClient,
    db_session: Session,
    findings: list[Finding],
    analyst: User,
    make_user: Callable[..., User],
) -> None:
    viewer = make_user(role=DefaultRole.STAKEHOLDER)
    refused = assign(client, analyst, findings[0], viewer)
    assert refused.status_code == 400
    assert refused.json()["error"]["code"] == "reviewer_not_allowed"
    assert assign(client, viewer, findings[0], analyst).status_code == 403

    dismiss(client, analyst, findings[:1])
    assert assign(client, analyst, findings[0], analyst).status_code == 409


@pytest.mark.parametrize(
    ("words", "found"),
    [("req-1", [1]), ("30 MIN", [0]), ("100%", [2]), ("a_i", [2]), ("nothing", [])],
)
def test_search_looks_in_the_requirements_literally(
    client: TestClient, findings: list[Finding], analyst: User, words: str, found: list[int]
) -> None:
    response = client.get(url(findings[0], ""), params={"q": words}, headers=headers_for(analyst))
    assert {f["id"] for f in response.json()["items"]} == {str(findings[i].id) for i in found}


def test_search_finds_a_pair_by_either_side(
    client: TestClient,
    db_session: Session,
    make_requirement: Callable[..., Requirement],
    analyst: User,
) -> None:
    pair = make_finding(
        db_session,
        make_requirement("Sessions end after 30 minutes.", source_req_id="REQ-A"),
        make_requirement("Sessions end after 5 minutes.", source_req_id="REQ-B"),
    )
    for words in ("req-a", "req-b"):
        response = client.get(url(pair, ""), params={"q": words}, headers=headers_for(analyst))
        assert response.json()["total"] == 1
