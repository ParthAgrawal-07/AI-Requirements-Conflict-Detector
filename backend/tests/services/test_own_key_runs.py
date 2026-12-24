"""Analysis runs on the key of the person who started them (US-31, ADR-57)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DefaultRole
from app.embeddings.model import HashingEmbedder
from app.models import (
    AnalysisRun,
    AnalysisRunStatus,
    BackgroundJob,
    Finding,
    FindingCategory,
    Project,
    Requirement,
    User,
)
from app.models.analysis import AnalysisWorkItem
from app.models.suggestion import FAILED, PENDING
from app.services import ai_keys, jobs
from app.services import analysis_orchestrator as orchestrator
from app.services.ai_keys import State
from app.suggestions import service as suggestions
from tests.analysis_helpers import Recorder, make_post
from tests.groq_stand_in import key_of

TEXT = "The system shall respond quickly."


def give_key(db: Session, user: User) -> None:
    ai_keys.save(db, user.id, key_of(f"u{user.id.hex[:6]}"))


def note(db: Session, user: User, **values: object) -> None:
    row = db.get_one(ai_keys.UserAIKey, user.id)
    for name, value in values.items():
        setattr(row, name, value)
    db.commit()


def started(db: Session, project: Project, user: User) -> tuple[AnalysisRun, Recorder]:
    post = make_post(db, project, user, TEXT, label="REQ-1")
    run = orchestrator.queue_requirement_run(db, post, started_by=user.id)
    db.commit()
    sent = Recorder()
    orchestrator.start_requirement_run(db, run.id, embedder=HashingEmbedder(), dispatch=sent)
    db.refresh(run)
    return run, sent


def item_of(db: Session, run: AnalysisRun) -> AnalysisWorkItem:
    return db.scalars(select(AnalysisWorkItem).where(AnalysisWorkItem.run_id == run.id)).one()


def test_with_a_key_the_ai_checks_are_sent(
    db_session: Session, project: Project, user: User
) -> None:
    give_key(db_session, user)
    run, sent = started(db_session, project, user)
    assert run.status is AnalysisRunStatus.RUNNING and run.started_by == user.id
    assert [name for name, _ in sent.sent] == [orchestrator.CHECK_REQUIREMENT]


@pytest.mark.parametrize(
    ("problem", "said"),
    [
        (None, "has no Groq key on their account"),
        ("rejected", "Groq does not accept the key"),
        ("blocked", "Groq has blocked calls"),
        ("no_model", "may not use the app's model"),
    ],
)
def test_without_a_working_key_the_run_ends_and_says_why(
    db_session: Session, project: Project, user: User, problem: str | None, said: str
) -> None:
    if problem is not None:
        give_key(db_session, user)
        note(db_session, user, problem=problem)
    run, sent = started(db_session, project, user)
    assert run.status is AnalysisRunStatus.DONE and sent.sent == []
    assert said in (run.error_message or "") and "account page" in (run.error_message or "")


def test_a_project_that_does_not_allow_groq_says_so(
    db_session: Session, project: Project, user: User
) -> None:
    give_key(db_session, user)
    project.ai_providers = ["gemini"]
    db_session.commit()
    run, _ = started(db_session, project, user)
    assert run.error_message == orchestrator.GROQ_NOT_ALLOWED


def test_a_short_pause_puts_the_work_back_until_it_is_over(
    db_session: Session, project: Project, user: User
) -> None:
    give_key(db_session, user)
    run, _ = started(db_session, project, user)
    item = item_of(db_session, run)

    assert orchestrator.defer(db_session, run.id, "check", [item.subject_id], 30)
    db_session.refresh(item)
    assert item.outcome is None and item.next_dispatch_at is not None
    again = Recorder()
    orchestrator.dispatch_due_work(db_session, dispatch=again)
    assert again.sent == []  # not yet
    item.next_dispatch_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    orchestrator.dispatch_due_work(db_session, dispatch=again)
    assert len(again.sent) == 1


def test_it_does_not_wait_for_a_days_allowance_or_for_ever(
    db_session: Session, project: Project, user: User
) -> None:
    give_key(db_session, user)
    run, _ = started(db_session, project, user)
    item = item_of(db_session, run)
    assert not orchestrator.defer(db_session, run.id, "check", [item.subject_id], 3 * 60 * 60)
    run.started_at = datetime.now(UTC) - orchestrator.RATE_LIMIT_PATIENCE - timedelta(minutes=1)
    db_session.commit()
    assert not orchestrator.defer(db_session, run.id, "check", [item.subject_id], 30)

    note(db_session, user, limited_until=datetime.now(UTC) + timedelta(hours=3))
    orchestrator.record(db_session, run.id, "check", item.subject_id, "failed")
    db_session.refresh(run)
    assert run.status is AnalysisRunStatus.DONE and run.checks_failed == 1
    assert "has reached its rate limit" in (run.error_message or "")


def test_whoever_analyses_again_pays_for_it(
    db_session: Session, project: Project, user: User, make_user: Callable[..., User]
) -> None:
    """Riya posted during Setup and has a key; the manager who activates the project starts it."""
    manager = make_user(role=DefaultRole.PROJECT_MANAGER)
    give_key(db_session, user)
    post = make_post(db_session, project, user, TEXT, label="REQ-1")
    run = orchestrator.queue_requirement_run(db_session, post, started_by=user.id)
    db_session.commit()
    orchestrator.analyse_project(db_session, project.id, Recorder(), started_by=manager.id)
    db_session.refresh(run)
    assert run.started_by == manager.id
    assert orchestrator.ai_state(db_session, run) is State.MISSING


def test_what_was_posted_without_a_key_is_checked_when_a_manager_analyses_again(
    db_session: Session, project: Project, user: User, make_user: Callable[..., User]
) -> None:
    """Its approval waits for the AI (FR-98), and its author's run is over."""
    closed, _ = started(db_session, project, user)
    assert closed.status is AnalysisRunStatus.DONE
    manager = make_user(role=DefaultRole.PROJECT_MANAGER)
    give_key(db_session, manager)

    sent = Recorder()
    assert orchestrator.analyse_project(db_session, project.id, sent, started_by=manager.id) == 1
    run = db_session.scalars(select(AnalysisRun).where(AnalysisRun.id != closed.id)).one()
    assert (run.subject_id, run.started_by) == (closed.subject_id, manager.id)
    # a second click finds it on its way
    orchestrator.analyse_project(db_session, project.id, Recorder(), started_by=manager.id)
    assert len(db_session.scalars(select(AnalysisRun)).all()) == 2

    orchestrator.start_requirement_run(
        db_session, run.id, embedder=HashingEmbedder(), dispatch=Recorder()
    )
    post = db_session.get_one(Requirement, run.subject_id)
    post.single_checked_version = post.current_version
    orchestrator.record(db_session, run.id, "check", post.id, "done")
    assert orchestrator.analyse_project(db_session, project.id, sent, started_by=manager.id) == 0


def test_a_job_remembers_who_asked_last(
    db_session: Session, project: Project, user: User, make_user: Callable[..., User]
) -> None:
    other, subject = make_user(role=DefaultRole.PROJECT_MANAGER), uuid.uuid4()
    for who in (user, other):
        jobs.enqueue(
            db_session,
            task=jobs.RUN_DOCUMENT,
            subject_id=subject,
            project_id=project.id,
            requested_by=who.id,
        )
    db_session.commit()
    assert jobs.requester(db_session, jobs.RUN_DOCUMENT, subject) == other.id
    assert db_session.scalar(select(BackgroundJob.request_no)) == 2


class TestSuggestions:
    @pytest.fixture
    def finding(
        self,
        db_session: Session,
        project: Project,
        make_requirement: Callable[..., Requirement],
    ) -> Finding:
        requirement = make_requirement(TEXT, source_req_id="REQ-1")
        finding = Finding(
            project_id=project.id,
            requirement_id=requirement.id,
            confidence=0.9,
            category=FindingCategory.AMBIGUOUS,
            rationale="Quickly is vague.",
            original_ai_output={},
        )
        db_session.add(finding)
        db_session.commit()
        return finding

    def test_without_a_key_it_says_so_once_and_a_reader_with_one_gets_options(
        self,
        db_session: Session,
        finding: Finding,
        user: User,
        make_user: Callable[..., User],
    ) -> None:
        first, created = suggestions.request(db_session, finding, requested_by=user.id)
        assert not created and (first.status, first.error) == (FAILED, "ai_key_missing")
        # An open page asks again and again: no new row, nothing queued.
        assert suggestions.request(db_session, finding, requested_by=user.id) == (first, False)

        reader = make_user(role=DefaultRole.DEVELOPER)
        give_key(db_session, reader)
        second, created = suggestions.request(db_session, finding, requested_by=reader.id)
        assert created and second.status == PENDING and second.requested_by == reader.id

    def test_a_key_that_fails_meanwhile_ends_the_wait(
        self, db_session: Session, finding: Finding, user: User
    ) -> None:
        give_key(db_session, user)
        row, _ = suggestions.request(db_session, finding, requested_by=user.id)
        suggestions.give_up(db_session, row.id, State.REJECTED)
        db_session.refresh(row)
        assert (row.status, row.error) == (FAILED, "ai_key_rejected")
