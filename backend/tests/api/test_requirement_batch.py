"""Several requirements at once (US-04, US-36, US-37, ADR-54): each as a single change would be."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.models import (
    AuditAction,
    AuditLog,
    FindingCategory,
    GraphState,
    Project,
    Requirement,
    RequirementState,
    RequirementTransition,
    Severity,
    User,
)
from tests.api.conftest import headers_for
from tests.api.test_finding_review import make_finding

S = RequirementState


@pytest.fixture
def analyst(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.BUSINESS_ANALYST)


@pytest.fixture
def developer(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.DEVELOPER)


@pytest.fixture
def three(make_requirement: Callable[..., Requirement]) -> list[Requirement]:
    return [
        make_requirement(f"Rule {n} applies.", source_req_id=f"REQ-{n}", single_checked_version=1)
        for n in (1, 2, 3)
    ]


@pytest.fixture
def batch(client: TestClient, project: Project) -> Callable[..., Any]:
    def send(who: User, requirements: list[Any], **changes: Any) -> Any:
        items = [{"requirement_id": str(r.id), "version": r.current_version} for r in requirements]
        return client.post(
            f"/api/v1/projects/{project.id}/requirements/batch",
            json={"items": items, **changes},
            headers=headers_for(who),
        )

    return send


def ids(requirements: list[Requirement]) -> list[str]:
    return [str(r.id) for r in requirements]


def test_owner_and_group_of_all_with_one_audit_row_each(
    db_session: Session, batch: Any, three: list[Requirement], analyst: User, developer: User
) -> None:
    response = batch(analyst, three, owner_id=str(developer.id), stakeholder_group=" Finance ")

    assert response.json() == {"changed": ids(three), "skipped": []}
    db_session.expire_all()
    assert {(r.owner_id, r.stakeholder_group) for r in three} == {(developer.id, "Finance")}
    audited = db_session.scalars(
        select(AuditLog.requirement_id).where(AuditLog.action == AuditAction.OWNER_CHANGED)
    ).all()
    assert sorted(audited) == sorted(r.id for r in three)

    assert batch(analyst, three[:1], owner_id=None, stakeholder_group=None).status_code == 200
    db_session.refresh(three[0])
    assert (three[0].owner_id, three[0].stakeholder_group) == (None, None)


def test_what_cannot_move_is_named_and_the_rest_goes_through(
    db_session: Session,
    batch: Any,
    three: list[Requirement],
    analyst: User,
    make_requirement: Callable[..., Requirement],
) -> None:
    fine, risky, edited = three
    proposed = make_requirement("Rule 4 applies.", source_req_id="REQ-4")
    unchecked = make_requirement("Rule 5 applies.", source_req_id="REQ-5")
    for row in (*three, unchecked):
        row.state = S.UNDER_REVIEW
    proposed.state = S.PROPOSED
    make_finding(db_session, risky, category=FindingCategory.AMBIGUOUS, severity=Severity.HIGH)
    db_session.commit()
    items = [
        {"requirement_id": str(r.id), "version": 2 if r is edited else 1}
        for r in (*three, proposed, unchecked)
    ]

    response = batch(analyst, [], items=items, state="Approved", stakeholder_group="Finance")

    body = response.json()
    assert body["changed"] == [str(fine.id)]
    assert {s["requirement_id"]: s["code"] for s in body["skipped"]} == {
        str(risky.id): "open_high_severity",
        str(edited.id): "version_changed",
        str(proposed.id): "illegal_transition",
        str(unchecked.id): "analysis_not_current",
    }
    db_session.expire_all()
    assert (fine.state, fine.stakeholder_group) == (S.APPROVED, "Finance")
    # A refused move takes the new group with it.
    assert {r.stakeholder_group for r in (risky, edited, proposed, unchecked)} == {None}
    moves = db_session.scalars(select(RequirementTransition.requirement_id)).all()
    assert moves == [fine.id]


def test_a_rejection_needs_a_reason_and_records_it_on_each(
    db_session: Session, batch: Any, three: list[Requirement], analyst: User
) -> None:
    for row in three:
        row.state = S.UNDER_REVIEW
    db_session.commit()

    without = batch(analyst, three, state="Rejected").json()
    assert {s["code"] for s in without["skipped"]} == {"reason_required"}
    assert batch(analyst, three, state="Rejected", reason="Out of scope").json()["skipped"] == []
    reasons = db_session.scalars(select(RequirementTransition.reason)).all()
    assert reasons == ["Out of scope"] * 3


def test_another_projects_requirement_is_not_touched(
    db_session: Session,
    batch: Any,
    three: list[Requirement],
    analyst: User,
    project: Project,
    make_project: Callable[..., Project],
) -> None:
    three[0].project_id = make_project().id
    db_session.commit()
    unknown = Requirement(id=uuid.uuid4(), current_version=1)

    body = batch(analyst, [*three[:2], unknown], stakeholder_group="Finance").json()

    assert body["changed"] == ids(three[1:2])
    assert [s["code"] for s in body["skipped"]] == ["not_found", "not_found"]
    db_session.refresh(three[0])
    assert three[0].stakeholder_group is None


def test_who_may(
    db_session: Session,
    batch: Any,
    three: list[Requirement],
    developer: User,
    make_user: Callable[..., User],
) -> None:
    assert batch(developer, three, stakeholder_group="Finance").status_code == 403
    assert batch(developer, three, state="Under_Review").status_code == 403
    viewer = make_user(role=DefaultRole.VIEWER)
    assert batch(viewer, three, state="Implemented").status_code == 403
    three[0].state = S.APPROVED
    db_session.commit()
    body = batch(developer, three, state="Implemented").json()
    assert body["changed"] == ids(three[:1])
    assert {s["code"] for s in body["skipped"]} == {"illegal_transition"}


def test_what_is_refused_as_a_whole(
    db_session: Session,
    batch: Any,
    three: list[Requirement],
    analyst: User,
    make_user: Callable[..., User],
) -> None:
    outsider = make_user(role=None)
    response = batch(analyst, three, owner_id=str(outsider.id))
    assert response.json()["error"]["code"] == "unknown_owner"
    assert batch(analyst, three).status_code == 422
    assert batch(analyst, [], stakeholder_group="x").status_code == 422
    assert batch(analyst, three * 67, stakeholder_group="x").status_code == 422
    db_session.expire_all()
    assert {r.stakeholder_group for r in three} == {None}


def test_approving_several_is_one_stop_on_the_time_slider(
    db_session: Session, batch: Any, three: list[Requirement], analyst: User, project: Project
) -> None:
    for row in three:
        row.state = S.UNDER_REVIEW
    db_session.commit()
    before = project.baseline_revision

    assert len(batch(analyst, three, state="Approved").json()["changed"]) == 3

    db_session.refresh(project)
    assert project.baseline_revision == before + 3
    frozen = db_session.scalars(select(GraphState)).one()
    assert frozen.baseline_revision == project.baseline_revision
    assert {node["state"] for node in frozen.nodes or []} == {"Approved"}


def test_naming_one_twice_changes_it_once(
    db_session: Session, batch: Any, three: list[Requirement], analyst: User
) -> None:
    body = batch(analyst, [three[0], three[0]], state="Under_Review").json()
    assert body == {"changed": ids(three[:1]), "skipped": []}
