"""What Prometheus reads about the work, and that it stays inside (NFR-08, NFR-14, ADR-45)."""

import re
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import Metric
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    AnalysisRun,
    AnalysisRunStatus,
    AnalysisScope,
    BackgroundJob,
    Finding,
    FindingCategory,
    FindingStatus,
    JobStatus,
    LLMUsage,
    Project,
    Requirement,
)
from app.services import monitoring

ROOT = Path(__file__).parents[3]
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def _the_time_of_this_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """The database's clock moves on between the import and the test."""
    monkeypatch.setattr(f"{__name__}.NOW", datetime.now(UTC))


TEXT = "The vault shall open with code 4711."


def values(metrics: Iterator[Metric] | list[Metric]) -> dict[str, dict[tuple[str, ...], float]]:
    return {
        m.name: {tuple(s.labels.values()): s.value for s in m.samples} for m in metrics if m.samples
    }


def read(
    db: Session, *parts: Callable[[Connection], Iterator[Metric]]
) -> dict[str, dict[tuple[str, ...], float]]:
    db.flush()
    return values([metric for part in parts for metric in part(db.connection())])


def job(project: Project, status: JobStatus, waited: int) -> BackgroundJob:
    return BackgroundJob(
        key=uuid.uuid4().hex, task="documents.process", args=[], project_id=project.id,
        subject_id=uuid.uuid4(), status=status, requested_at=NOW - timedelta(seconds=waited),
    )  # fmt: skip


def test_jobs_show_every_status_and_the_oldest_that_waits(
    db_session: Session, project: Project
) -> None:
    empty = read(db_session, monitoring._jobs)
    assert empty["rcd_background_jobs"][("failed",)] == 0  # an alert needs the series
    assert empty["rcd_oldest_waiting_job_seconds"] == {(): 0}

    db_session.add_all(
        [job(project, JobStatus.SENT, 700), job(project, JobStatus.PENDING, 60),
         job(project, JobStatus.DONE, 9000), job(project, JobStatus.FAILED, 9000)]
    )  # fmt: skip
    found = read(db_session, monitoring._jobs)
    assert found["rcd_background_jobs"] == {
        ("pending",): 1, ("sent",): 1, ("running",): 0, ("done",): 1, ("failed",): 1,
    }  # fmt: skip
    assert found["rcd_oldest_waiting_job_seconds"][()] == pytest.approx(700, abs=30)


def test_analyses_have_a_typical_and_a_slow_time(db_session: Session, project: Project) -> None:
    assert "rcd_analysis_duration_seconds" not in read(db_session, monitoring._analyses)

    for minutes in (1, 1, 10):
        db_session.add(
            AnalysisRun(
                project_id=project.id, scope=AnalysisScope.DOCUMENT, subject_id=uuid.uuid4(),
                status=AnalysisRunStatus.DONE, created_at=NOW - timedelta(minutes=minutes + 5),
                finished_at=NOW - timedelta(minutes=5),
            )
        )  # fmt: skip
    found = read(db_session, monitoring._analyses)
    assert found["rcd_analysis_runs"][("done",)] == 3
    times = found["rcd_analysis_duration_seconds"]
    assert times[("0.5",)] == pytest.approx(60, abs=1)
    assert times[("0.95",)] > 400


def test_ai_calls_by_model_and_the_workspaces_that_use_most(
    db_session: Session, project: Project
) -> None:
    def call(status: str, took: int | None, at: datetime = NOW) -> LLMUsage:
        return LLMUsage(project_id=project.id, model="groq/m", status=status, input_tokens=100,
                        output_tokens=10, duration_ms=took, at=at)  # fmt: skip

    db_session.add_all(
        [call("ok", 1000), call("ok", 3000), call("failed", 200), call("blocked", None),
         call("ok", 9000, NOW - timedelta(hours=1))]
    )  # fmt: skip
    found = read(db_session, monitoring._ai_calls)
    assert found["rcd_ai_calls_last_15m"] == {
        ("groq/m", "ok"): 2, ("groq/m", "failed"): 1, ("groq/m", "blocked"): 1,
    }  # fmt: skip
    assert found["rcd_ai_call_p95_seconds"][("groq/m", "ok")] == pytest.approx(2.9)
    assert ("groq/m", "blocked") not in found["rcd_ai_call_p95_seconds"]
    assert found["rcd_ai_tokens_last_day"][(str(project.workspace_id), "input")] == 500


def test_decisions_on_findings(
    db_session: Session, make_requirement: Callable[..., Requirement]
) -> None:
    requirement = make_requirement(TEXT)
    for status in (FindingStatus.CONFIRMED, FindingStatus.DISMISSED, FindingStatus.FLAGGED):
        db_session.add(
            Finding(
                project_id=requirement.project_id, requirement_id=requirement.id, status=status,
                category=FindingCategory.AMBIGUOUS, confidence=0.9, rationale=TEXT,
                original_ai_output={}, reviewed_at=NOW,
            )
        )  # fmt: skip
    found = read(db_session, monitoring._reviews)["rcd_findings_decided_last_week"]
    assert found == {("ai", "Ambiguous", "confirmed"): 1, ("ai", "Ambiguous", "dismissed"): 1}


def test_a_dead_database_still_gives_an_answer() -> None:
    dead = create_engine(
        "postgresql+psycopg2://x:x@127.0.0.1:1/x", connect_args={"connect_timeout": 1}
    )
    found = values(monitoring.collect(dead))
    assert found["rcd_component_up"][("database",)] == 0
    assert "rcd_background_jobs" not in found  # unknown, not zero


def test_one_broken_part_does_not_hide_the_others(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(db: Connection) -> Iterator[Metric]:
        db.execute(text("SELECT * FROM no_such_table"))
        yield from ()

    monkeypatch.setattr(monitoring, "_FROM_DATABASE", (broken, monitoring._connections))
    found = values(monitoring.collect(db_engine))
    assert found["rcd_database_connections"][("used",)] >= 1
    assert found["rcd_component_up"][("database",)] == 1


def test_scrapes_share_one_reading() -> None:
    readings: list[int] = []

    def once() -> list[Metric]:
        readings.append(1)
        return []

    collector = monitoring.WorkCollector(once)
    list(collector.collect())
    list(collector.collect())
    assert len(readings) == 1


@pytest.fixture
def switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "metrics_enabled", True)


def test_the_page_is_off_by_default_and_never_served_through_a_proxy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/metrics").status_code == 404
    monkeypatch.setattr(get_settings(), "metrics_enabled", True)
    assert client.get("/metrics", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 404
    page = client.get("/metrics")
    assert page.status_code == 200
    assert "rcd_background_jobs{" in page.text


def test_no_content_reaches_the_metrics(
    db_session: Session, make_requirement: Callable[..., Requirement]
) -> None:
    make_requirement(TEXT, source_req_id="REQ-4711")

    class Now:
        def collect(self) -> Iterator[Metric]:
            for part in monitoring._FROM_DATABASE:
                yield from part(db_session.connection())

    registry = CollectorRegistry()
    registry.register(Now())
    page = generate_latest(registry).decode()
    assert "rcd_background_jobs" in page
    assert "4711" not in page


@pytest.mark.skipif(not (ROOT / "ops" / "monitoring").exists(), reason="ops/ is not mounted")
@pytest.mark.usefixtures("switched_on")
def test_alerts_and_dashboard_only_use_metrics_that_exist(client: TestClient) -> None:
    """A renamed metric would leave an alert that never fires."""
    client.get("/api/v1/auth/me")
    known = set(re.findall(r"^# TYPE (\w+)", client.get("/metrics").text, re.MULTILINE))
    used = set()
    for name in ("alerts.yml", "grafana/dashboards/coherespace.json"):
        used |= set(re.findall(r"\brcd_\w+", (ROOT / "ops" / "monitoring" / name).read_text()))
    base = {re.sub(r"_(count|sum|bucket)$", "", name) for name in used}
    assert base
    assert base <= known
