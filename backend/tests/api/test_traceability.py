"""The requirements traceability matrix (DR-06, ADR-52)."""

import csv
import io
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
    AuditLog,
    Baseline,
    ChangeRequest,
    FindingCategory,
    FindingStatus,
    Project,
    Requirement,
    RequirementState,
    User,
)
from app.models.baseline import BaselineItem
from app.models.social import RequirementLink
from app.services import traceability
from tests.api.conftest import headers_for
from tests.api.test_finding_review import make_finding

Make = Callable[..., Requirement]


@pytest.fixture
def me(make_user: Callable[..., User]) -> User:
    return make_user(role=DefaultRole.BUSINESS_ANALYST)


def get(client: TestClient, project: Project, who: User, **params: Any) -> Any:
    response = client.get(
        f"/api/v1/projects/{project.id}/traceability", params=params, headers=headers_for(who)
    )
    assert response.status_code == 200, response.text
    return response if params.get("format") == "csv" else response.json()


def line(body: Any, requirement: Requirement) -> Any:
    return next(i for i in body["items"] if i["requirement_id"] == str(requirement.id))


def freeze(
    db: Session, label: str, requirement: Requirement, version: int, days_ago: int = 0
) -> None:
    baseline = Baseline(
        project_id=requirement.project_id,
        label=label,
        baseline_revision=1,
        requirement_count=1,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    db.add(baseline)
    db.flush()
    db.add(
        BaselineItem(baseline_id=baseline.id, requirement_id=requirement.id, version_no=version,
                     state="Approved", body=requirement.body)
    )  # fmt: skip
    db.commit()


def test_a_line_follows_a_requirement_from_its_source_to_its_baseline(
    client: TestClient, db_session: Session, project: Project, me: User, make_requirement: Make
) -> None:
    login = make_requirement(
        "Login.", source_req_id="REQ-1", location="page 3", owner_id=me.id,
        state=RequirementState.APPROVED,
    )  # fmt: skip
    session = make_requirement("Session.", source_req_id="REQ-2")
    audit = make_requirement("Audit.", source_req_id="REQ-3")
    pair = {"category": FindingCategory.DEPENDENT, "status": FindingStatus.CONFIRMED}
    finding = make_finding(db_session, login, session, **pair)
    first = finding.candidate_pair.requirement_a_id  # type: ignore[union-attr]
    finding.original_ai_output = {
        "dependency_direction": "A_depends_on_B" if first == session.id else "B_depends_on_A"
    }
    make_finding(db_session, login, category=FindingCategory.AMBIGUOUS)
    db_session.add(
        RequirementLink(
            project_id=project.id, source_id=login.id, target_id=audit.id, kind="refines"
        )
    )
    db_session.add(
        ChangeRequest(project_id=project.id, requirement_id=login.id, number=7, proposer_id=me.id,
                      status="merged",
        base_version=1, proposed_body="Log in.", reason="Clearer.")
    )  # fmt: skip
    db_session.commit()
    freeze(db_session, "Old", login, 1, days_ago=9)
    freeze(db_session, "R1", login, 1)

    body = get(client, project, me)
    found = line(body, login)
    assert found["source"] == "srs.docx, page 3"
    assert found["owner_name"] == me.full_name
    assert [(r["relation"], r["label"]) for r in found["related"]] == [
        ("needed by", "REQ-2"),
        ("refines", "REQ-3"),
    ]
    assert (found["findings_open"], found["findings_decided"]) == (1, 1)
    assert [(c["key"], c["status"]) for c in found["changes"]] == [("RCR-7", "merged")]
    assert (found["baseline"], found["baseline_version"]) == ("R1", 1)
    assert found["gaps"] == ["undecided"]
    assert [r["relation"] for r in line(body, session)["related"]] == ["depends on"]
    assert [r["relation"] for r in line(body, audit)["related"]] == ["refined by"]


def test_each_gap_filters_the_lines_that_have_it(
    client: TestClient, db_session: Session, project: Project, me: User, make_requirement: Make
) -> None:
    complete = make_requirement("A.", owner_id=me.id)
    linked = make_requirement("B.", owner_id=me.id)
    db_session.add(
        RequirementLink(
            project_id=project.id, source_id=complete.id, target_id=linked.id, kind="related_to"
        )
    )
    db_session.commit()
    # approved again after the baseline: the baseline holds an older version
    changed = make_requirement("C.", state=RequirementState.APPROVED, current_version=2)
    freeze(db_session, "R1", changed, 1)
    disputed = make_requirement("D.")
    make_finding(db_session, disputed, category=FindingCategory.INCOMPLETE)
    outdated = make_finding(db_session, linked, category=FindingCategory.INCOMPLETE)
    outdated.is_stale = True
    rejected = make_requirement("E.", state=RequirementState.REJECTED)
    db_session.commit()

    everything = get(client, project, me)
    assert everything["total"] == 4
    assert str(rejected.id) not in {i["requirement_id"] for i in everything["items"]}
    assert everything["gap_counts"] == {
        "unowned": 2,
        "unlinked": 2,
        "undecided": 1,
        "unbaselined": 1,
    }
    for gap in traceability.Gap:
        # The filter and the gaps on the lines are worked out apart, so they have to agree.
        expected = [i["requirement_id"] for i in everything["items"] if gap in i["gaps"]]
        body = get(client, project, me, gap=gap.value)
        assert [i["requirement_id"] for i in body["items"]] == expected
        assert body["total"] == everything["gap_counts"][gap] == len(expected)


def test_the_file_has_every_line_and_audits_protected_text(
    client: TestClient,
    db_session: Session,
    project: Project,
    me: User,
    make_requirement: Make,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(traceability, "BATCH", 2)
    for number in range(5):
        make_requirement(
            f"Requirement {number}.", source_req_id=f"REQ-{number}", order_index=number
        )
    secret = make_requirement("=HYPERLINK(1)", source_req_id="+1", is_protected=True, order_index=9)

    response = get(client, project, me, format="csv", limit=1)
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [r["requirement"] for r in rows] == [*(f"REQ-{n}" for n in range(5)), "'+1"]
    assert rows[5]["statement"] == "'=HYPERLINK(1)"  # never a formula in a spreadsheet
    assert rows[0]["gaps"] == "unowned; unlinked"
    seen = db_session.scalars(select(AuditLog).where(AuditLog.requirement_id == secret.id)).all()
    assert [entry.details for entry in seen] == [{"view": "traceability_export"}]


def test_an_empty_project_and_an_unknown_one(
    client: TestClient, project: Project, me: User
) -> None:
    body = get(client, project, me)
    assert (body["items"], body["total"]) == ([], 0)
    assert len(list(csv.reader(io.StringIO(get(client, project, me, format="csv").text)))) == 1
    unknown = client.get(f"/api/v1/projects/{uuid.uuid4()}/traceability", headers=headers_for(me))
    assert unknown.status_code == 404
