"""What needs the signed-in person first (US-13, ADR-48)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.models import (
    AnalysisRun,
    BackgroundJob,
    ChangeRequest,
    FindingStatus,
    Issue,
    Project,
    Requirement,
    Severity,
    User,
)
from app.models.analysis import AnalysisRunStatus
from app.models.change_review import Review, ReviewRequest
from app.models.issue import IssueAssignee
from tests.api.conftest import headers_for
from tests.api.test_finding_review import make_finding


@pytest.fixture
def me(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.BUSINESS_ANALYST)


def ask(client: TestClient, project: Project, who: User) -> Any:
    response = client.get(f"/api/v1/projects/{project.id}/attention", headers=headers_for(who))
    assert response.status_code == 200
    return response.json()


def counts(body: Any) -> dict[str, int]:
    return {entry["key"]: entry["count"] for entry in body["entries"]}


def test_a_quiet_project_needs_nothing(client: TestClient, project: Project, me: User) -> None:
    assert ask(client, project, me) == {"analysis": "complete", "entries": []}


def test_findings_count_only_while_nobody_decided(
    client: TestClient,
    db_session: Session,
    project: Project,
    me: User,
    make_requirement: Callable[..., Requirement],
) -> None:
    def conflict(**extra: Any) -> None:
        make_finding(db_session, make_requirement("A 5 s."), make_requirement("A 9 s."), **extra)

    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    conflict(severity=Severity.HIGH, reviewer_id=me.id, review_due_on=yesterday)
    conflict(severity=Severity.HIGH)
    conflict(severity=Severity.LOW, review_due_on=yesterday + timedelta(days=1))  # due today
    conflict(severity=Severity.HIGH, status=FindingStatus.CONFIRMED, reviewer_id=me.id)
    conflict(severity=Severity.HIGH, is_stale=True)

    assert counts(ask(client, project, me)) == {"conflicts": 2, "overdue": 1, "my_findings": 1}
    late = client.get(
        f"/api/v1/projects/{project.id}/findings",
        params={"overdue": True, "status": "flagged"},
        headers=headers_for(me),
    )
    assert late.json()["total"] == 1  # the list the entry opens shows what was counted


def test_a_review_waits_until_i_answer_the_current_proposal(
    client: TestClient,
    db_session: Session,
    project: Project,
    user: User,
    me: User,
    make_requirement: Callable[..., Requirement],
) -> None:
    change = ChangeRequest(
        project_id=project.id, requirement_id=make_requirement("It works.").id, number=7,
        proposer_id=user.id, base_version=1, proposed_body="It works well.", reason="Why not",
    )  # fmt: skip
    db_session.add(change)
    db_session.flush()
    db_session.add(ReviewRequest(change_request_id=change.id, reviewer_id=me.id, reason="owner"))
    db_session.commit()

    (entry,) = ask(client, project, me)["entries"]
    assert entry == {
        "key": "my_reviews", "count": 1, "items": [{"id": str(change.id), "key": "RCR-7"}],
    }  # fmt: skip
    assert counts(ask(client, project, user)).get("my_reviews") is None  # not asked

    def answer(decision: str) -> None:
        db_session.add(
            Review(change_request_id=change.id, reviewer_id=me.id, decision=decision,
                   proposal_revision=change.proposal_revision, reviewed_base_version=1)
        )  # fmt: skip
        db_session.commit()

    answer("comment")
    assert counts(ask(client, project, me)) == {"my_reviews": 1}  # a comment decides nothing
    answer("approve")
    assert counts(ask(client, project, me)) == {}
    change.proposal_revision += 1  # the proposal changed: the approval was for the old text
    db_session.commit()
    assert counts(ask(client, project, me)) == {"my_reviews": 1}


def test_issues_show_the_first_three(
    client: TestClient, db_session: Session, project: Project, me: User
) -> None:
    for number in range(1, 6):
        issue = Issue(project_id=project.id, number=number, title="t",
                      status="closed" if number == 1 else "open",
                      close_reason="manual" if number == 1 else None)  # fmt: skip
        db_session.add(issue)
        db_session.flush()
        db_session.add(IssueAssignee(issue_id=issue.id, user_id=me.id))
    db_session.commit()

    (entry,) = ask(client, project, me)["entries"]
    assert entry["count"] == 4
    assert [i["key"] for i in entry["items"]] == ["ISS-2", "ISS-3", "ISS-4"]


def test_failed_jobs_are_for_people_who_can_retry_them(
    client: TestClient,
    db_session: Session,
    project: Project,
    me: User,
    make_user: Callable[..., User],
) -> None:
    db_session.add(
        BackgroundJob(
            key="k",
            task="t",
            args=[],
            project_id=project.id,
            subject_id=project.id,
            status="failed",
        )
    )
    db_session.commit()
    manager = make_user(role=DefaultRole.PROJECT_MANAGER)
    assert counts(ask(client, project, manager)) == {"failed_jobs": 1}
    assert counts(ask(client, project, me)) == {}


@pytest.mark.parametrize(
    ("statuses", "state"),
    [
        (["failed", "done"], "complete"),
        (["done", "failed"], "failed"),
        (["running", "failed"], "running"),
        (["done", "waiting_budget"], "running"),
    ],
)
def test_it_says_whether_the_analysis_is_complete(
    client: TestClient,
    db_session: Session,
    project: Project,
    me: User,
    statuses: list[str],
    state: str,
) -> None:
    start = datetime.now(UTC)
    for minute, status in enumerate(statuses):
        db_session.add(
            AnalysisRun(project_id=project.id, scope="document", subject_id=project.id, status=AnalysisRunStatus(status),
                        created_at=start + timedelta(minutes=minute))
        )  # fmt: skip
    db_session.commit()
    assert ask(client, project, me)["analysis"] == state
