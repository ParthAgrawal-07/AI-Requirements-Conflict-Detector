"""Pages whose number of queries must not grow with what they show (Parth — NFR-02)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.export import open_items
from app.models import (
    ChangeRequest,
    Issue,
    IssueRequirement,
    MemberPermissionOverride,
    Membership,
    Project,
    ProjectMember,
    Requirement,
    Review,
    ReviewRequest,
    User,
)
from app.services import compliance, decision_rules, reviews
from app.services.access import Scope, access_of_members, build_access_context
from app.services.membership import get_default_role
from tests.api.conftest import headers_for


@pytest.fixture
def queries(db_engine: Engine) -> Callable[..., object]:
    @contextmanager
    def count() -> Iterator[list[str]]:
        seen: list[str] = []

        def note(_c: object, _cur: object, statement: str, *_: object) -> None:
            if not statement.startswith(("SAVEPOINT", "SELECT set_config(")):  # ADR-66
                seen.append(statement)

        event.listen(db_engine, "before_cursor_execute", note)
        try:
            yield seen
        finally:
            event.remove(db_engine, "before_cursor_execute", note)

    return count


Count = Callable[..., Iterator[list[str]]]


def change(
    db: Session, project: Project, requirement: Requirement, number: int, proposer: User
) -> ChangeRequest:
    row = ChangeRequest(
        project_id=project.id, requirement_id=requirement.id, number=number, kind="modify",
        status="open", base_version=1, proposal_revision=1, proposed_body="Shorter.",
        reason="because", proposer_id=proposer.id,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def test_everybodys_access_is_what_each_of_them_gets_alone(
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    queries: Count,
) -> None:
    people = [make_user(role=role) for role in DefaultRole]
    gone, special, elsewhere = make_user(), make_user(), make_user(role=None)
    db_session.query(Membership).filter_by(user_id=gone.id).one().ended_at = datetime.now(UTC)
    mine = db_session.query(Membership).filter_by(user_id=special.id).one()
    db_session.add_all(
        [
            MemberPermissionOverride(
                membership_id=mine.id, permission="audit.export", granted=True, set_by=people[0].id
            ),
            MemberPermissionOverride(
                membership_id=mine.id, permission="req.propose", granted=False, set_by=people[0].id
            ),
            ProjectMember(
                project_id=project.id,
                user_id=people[0].id,
                role_override_id=get_default_role(db_session, DefaultRole.VIEWER).id,
            ),
        ]
    )
    db_session.commit()

    for scope in (
        Scope(project.workspace_id, project.id),
        Scope(project.workspace_id),
    ):
        with queries() as seen:
            together = access_of_members(db_session, scope)
        assert len(seen) <= 6
        assert {p.user.id for p in together} == {p.id for p in [*people, special]}
        assert gone.id not in {p.user.id for p in together}
        assert elsewhere.id not in {p.user.id for p in together}
        for person in together:
            alone = build_access_context(db_session, person.user, scope)
            assert (person.role.id, person.permissions, person.protected_only) == (
                alone.role.id,
                alone.permissions,
                alone.protected_only,
            )


def test_the_compliance_queue_asks_once_for_all_change_requests(
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    make_requirement: Callable[..., Requirement],
    queries: Count,
) -> None:
    proposer, reviewer = make_user(), make_user(role=DefaultRole.COMPLIANCE_REVIEWER)
    requirement = make_requirement("Keep logs.", source_req_id="REQ-1", is_protected=True)
    first = change(db_session, project, requirement, 1, proposer)
    db_session.add(
        Review(
            change_request_id=first.id, reviewer_id=reviewer.id, decision="approve",
            proposal_revision=1, reviewed_base_version=1,
        )
    )  # fmt: skip
    db_session.commit()
    with queries() as few:
        compliance.queue(db_session, project)

    for number in range(2, 12):
        change(db_session, project, requirement, number, proposer)
    with queries() as many:
        waiting = compliance.queue(db_session, project)
    assert len(many) == len(few)
    by_status = {i.id: i.status for i in waiting.pending if i.kind == "change_request"}
    assert by_status.pop(first.id) == "approved"
    assert set(by_status.values()) == {"awaiting_approval"} and len(by_status) == 10


def test_the_list_of_change_requests_says_whom_each_one_waits_for(
    client: TestClient,
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    make_requirement: Callable[..., Requirement],
    queries: Count,
) -> None:
    proposer, asked, optional = make_user(), make_user(), make_user()
    requirement = make_requirement("Sessions end.", source_req_id="REQ-1")
    changes = [change(db_session, project, requirement, n, proposer) for n in range(1, 4)]
    for row in changes[:2]:
        db_session.add_all(
            [
                ReviewRequest(change_request_id=row.id, reviewer_id=optional.id, required=False,
                              reason="requested"),
                ReviewRequest(change_request_id=row.id, reviewer_id=asked.id, required=True,
                              reason="owner"),
            ]
        )  # fmt: skip
    # An approval of what is proposed now, one of an older proposal, and a comment.
    db_session.add_all(
        [
            Review(change_request_id=changes[0].id, reviewer_id=asked.id, decision="approve",
                   proposal_revision=1, reviewed_base_version=1),
            Review(change_request_id=changes[0].id, reviewer_id=optional.id, decision="comment",
                   rationale="Hm.", proposal_revision=1, reviewed_base_version=1),
        ]
    )  # fmt: skip
    changes[1].proposal_revision = 2
    db_session.flush()
    db_session.add(
        Review(change_request_id=changes[1].id, reviewer_id=asked.id, decision="approve",
               proposal_revision=1, reviewed_base_version=1)
    )  # fmt: skip
    db_session.commit()

    headers = headers_for(proposer)
    listed = client.get(f"/api/v1/projects/{project.id}/change-requests", headers=headers).json()
    by_number = {item["number"]: item["review_requests"] for item in listed["items"]}
    assert [(r["reviewer"]["id"], r["required"], r["approved"]) for r in by_number[1]] == [
        (str(asked.id), True, True),
        (str(optional.id), False, False),
    ]
    assert [r["approved"] for r in by_number[2]] == [False, False]
    assert by_number[3] == []
    for row in changes:  # the same people as the request's own page shows
        page = client.get(f"/api/v1/change-requests/{row.id}/reviews", headers=headers).json()
        assert page["requests"] == by_number[row.number]
        one = client.get(f"/api/v1/change-requests/{row.id}", headers=headers).json()
        assert one["review_requests"] is None

    with queries() as seen:
        reviews.asked_of(db_session, changes)
    assert len(seen) == 2


def test_the_open_items_report_asks_once_who_decides(
    db_session: Session,
    project: Project,
    make_user: Callable[..., User],
    make_requirement: Callable[..., Requirement],
    queries: Count,
) -> None:
    owner, manager = make_user(), make_user(role=DefaultRole.PROJECT_MANAGER)
    requirement = make_requirement("Sessions end.", source_req_id="REQ-1", owner_id=owner.id)
    manager_role = str(get_default_role(db_session, DefaultRole.PROJECT_MANAGER).id)
    by_owner = decision_rules.BUILT_IN.as_json()
    by_role = by_owner | {"owner_kind": decision_rules.ROLE, "owner_role_id": manager_role}

    def report() -> open_items.OpenItems:
        return open_items.build(
            db_session, project, baseline_revision=1, baseline_label=None,
            generated_at=datetime.now(UTC),
        )  # fmt: skip

    def issue(number: int, decision: dict[str, object]) -> None:
        row = Issue(project_id=project.id, number=number, title="Which?", body="", labels=[],
                    author_id=owner.id, decision=decision)  # fmt: skip
        db_session.add(row)
        db_session.flush()
        db_session.add(IssueRequirement(issue_id=row.id, requirement_id=requirement.id))
        db_session.commit()

    issue(1, by_owner)
    issue(2, by_role)
    with queries() as few:
        first = report()
    assert owner.full_name in first.issues[0]["decision_owner"]
    assert manager.full_name in first.issues[1]["decision_owner"]

    for number in range(3, 13):
        issue(number, by_role if number % 2 else by_owner)
    with queries() as many:
        assert len(report().issues) == 12
    assert len(many) == len(few)
