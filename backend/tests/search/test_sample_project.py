"""The sample project of the web app (Parth — US-24, US-58): what a visitor sees without an AI key.

``frontend/public/samples/quickcart-sample-srs.docx`` disagrees with itself on purpose. The rules
have to find that by themselves, or the first impression is an empty list."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.ingestion.pipeline import ingest_document
from app.models import Requirement
from app.search.rule_checker import RuleChecker

SAMPLE = Path(__file__).parents[3] / "frontend/public/samples/quickcart-sample-srs.docx"

pytestmark = pytest.mark.integration


@pytest.mark.skipif(not SAMPLE.exists(), reason="the backend image has no frontend folder")
def test_the_rules_find_the_planted_conflicts(
    db_session: Session, make_requirement: Callable[..., Requirement]
) -> None:
    read = ingest_document(str(SAMPLE)).requirements
    assert [item.source_req_id for item in read] == [f"QC-{n:03d}" for n in range(1, 21)]
    stored = [
        make_requirement(item.raw_text, source_req_id=item.source_req_id, order_index=index)
        for index, item in enumerate(read)
    ]

    findings = RuleChecker(db_session).check_all(stored)

    pairs = {tuple(re.findall(r"QC-\d{3}", finding.rationale or "")) for finding in findings}
    assert pairs == {
        ("QC-001", "QC-013"),  # 30 or 5 minutes
        ("QC-008", "QC-020"),  # 1 or 10 minutes
        ("QC-014", "QC-015"),  # 5 or 7 years
        ("QC-016", "QC-017"),  # who approves refunds
        ("QC-018", "QC-019"),  # store or do not store
    }
