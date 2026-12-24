"""Durable background jobs (Parth — US-03, ADR-39): nothing accepted is lost, nothing runs forever.

The document jobs run the real tasks against the test database, with the broker replaced by a
recorder, so a "restart" is simply a message that never arrives.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import tasks
from app.core.errors import ConflictError
from app.core.permissions import DefaultRole
from app.embeddings.artifacts import ModelUnavailableError
from app.models import (
    AuditAction,
    AuditLog,
    BackgroundJob,
    Document,
    DocumentStatus,
    JobStatus,
    Project,
    Requirement,
    User,
)
from app.services import documents as document_service
from app.services import jobs, processing
from app.services.storage import LocalFileStorage, get_storage
from tests.api.conftest import headers_for
from tests.factories import make_docx

MakeDoc = Callable[..., Document]
Sent = list[tuple[str, list[str]]]


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    messages: Sent = []
    monkeypatch.setattr(jobs, "send", lambda task, args: messages.append((task, args)) or True)
    return messages


@pytest.fixture
def worker(
    db_session: Session, storage: LocalFileStorage, monkeypatch: pytest.MonkeyPatch, sent: Sent
) -> None:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield db_session

    monkeypatch.setattr(tasks, "session_scope", scope)
    monkeypatch.setattr(processing, "get_storage", lambda: storage)


@pytest.fixture
def document(db_session: Session, make_stored_document: MakeDoc) -> Document:
    document = make_stored_document(make_docx("REQ-001: The system shall log every login."))
    jobs.enqueue(
        db_session,
        task=jobs.PROCESS_DOCUMENT,
        subject_id=document.id,
        project_id=document.project_id,
        requested_by=document.uploaded_by,
    )
    db_session.commit()
    return document


def job_of(db: Session, document: Document, task: str = jobs.PROCESS_DOCUMENT) -> BackgroundJob:
    return db.scalars(
        select(BackgroundJob)
        .where(BackgroundJob.key == jobs.job_key(task, document.id))
        .execution_options(populate_existing=True)
    ).one()


def make_due(db: Session, job: BackgroundJob) -> None:
    job.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()


class TestDelivery:
    def test_a_message_lost_before_a_worker_saw_it_is_sent_again(
        self, db_session: Session, document: Document, sent: Sent
    ) -> None:
        """The gap the roadmap names: ``queued`` documents nobody would ever look at again."""
        assert jobs.deliver_due(db_session) == 1
        assert jobs.deliver_due(db_session) == 0  # on its way: not sent twice
        job = job_of(db_session, document)
        assert job.status is JobStatus.SENT

        make_due(db_session, job)  # Redis was restarted and forgot it
        assert jobs.deliver_due(db_session) == 1
        assert sent == [(jobs.PROCESS_DOCUMENT, [str(document.id)])] * 2
        assert job_of(db_session, document).attempts == 0  # waiting costs no attempt

    def test_a_broker_outage_leaves_the_rest_for_the_next_round(
        self, db_session: Session, make_stored_document: MakeDoc
    ) -> None:
        for _ in range(3):
            stored = make_stored_document(make_docx("REQ-1: x"))
            jobs.enqueue(
                db_session,
                task=jobs.PROCESS_DOCUMENT,
                subject_id=stored.id,
                project_id=stored.project_id,
                requested_by=stored.uploaded_by,
            )
        db_session.commit()
        tried: Sent = []

        def down(task: str, args: list[str]) -> bool:
            tried.append((task, args))
            return False

        assert jobs.deliver_due(db_session, dispatch=down) == 0
        assert len(tried) == 1
        states = set(db_session.scalars(select(BackgroundJob.status)))
        assert states == {JobStatus.PENDING}

    def test_a_worker_that_finished_before_the_sender_looked_keeps_its_result(
        self, db_session: Session, document: Document, worker: None
    ) -> None:
        job = job_of(db_session, document)

        def instant(_task: str, args: list[str]) -> None:
            tasks.process_document_task(args[0])

        jobs.deliver(db_session, job, dispatch=instant)
        assert job_of(db_session, document).status is JobStatus.DONE

    def test_a_job_nobody_picks_up_for_a_day_fails_visibly(
        self, db_session: Session, document: Document, sent: Sent
    ) -> None:
        job = job_of(db_session, document)
        job.requested_at = datetime.now(UTC) - jobs.MAX_WAIT - timedelta(minutes=1)
        make_due(db_session, job)
        assert jobs.deliver_due(db_session) == 0 and sent == []
        assert job_of(db_session, document).last_error == jobs.NEVER_STARTED
        db_session.refresh(document)
        assert document.status is DocumentStatus.FAILED
        assert "24 hours" in (document.error_message or "")

    def test_send_reports_an_unreachable_broker(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def down(*_: object, **__: object) -> None:
            raise ConnectionError("redis is down")

        monkeypatch.setattr(jobs.celery_app, "send_task", down)
        assert jobs.send("documents.process", ["x"]) is False


class TestProcessingADocument:
    def test_success_finishes_the_job_and_records_the_analysis_with_the_requirements(
        self, db_session: Session, document: Document, worker: None, sent: Sent
    ) -> None:
        assert tasks.process_document_task(str(document.id)) == "done"
        assert job_of(db_session, document).status is JobStatus.DONE
        analysis = job_of(db_session, document, jobs.RUN_DOCUMENT)
        assert analysis.status is JobStatus.SENT
        assert sent == [(jobs.RUN_DOCUMENT, [str(document.id)])]

    def test_delivered_twice_it_creates_the_requirements_once(
        self, db_session: Session, document: Document, worker: None
    ) -> None:
        assert tasks.process_document_task(str(document.id)) == "done"
        assert tasks.process_document_task(str(document.id)) == "skipped"
        count = db_session.scalar(
            select(func.count(Requirement.id)).where(Requirement.document_id == document.id)
        )
        assert count == 1
        assert job_of(db_session, document).status is JobStatus.DONE

    def test_a_passing_failure_is_retried_and_then_succeeds(
        self,
        db_session: Session,
        document: Document,
        worker: None,
        sent: Sent,
        storage: LocalFileStorage,
    ) -> None:
        path = storage.resolve(document.storage_path)
        content = path.read_bytes()
        path.unlink()  # the volume is not mounted yet

        assert tasks.process_document_task(str(document.id)) == "retry"
        db_session.refresh(document)
        assert document.status is DocumentStatus.QUEUED
        job = job_of(db_session, document)
        assert job.status is JobStatus.PENDING and job.attempts == 1
        assert job.next_attempt_at > datetime.now(UTC)
        assert (job.last_error or "").startswith("[storage]")

        path.write_bytes(content)
        make_due(db_session, job)
        assert jobs.deliver_due(db_session) == 1
        assert tasks.process_document_task(str(document.id)) == "done"
        db_session.refresh(document)
        assert document.error_message is None

    def test_it_stops_after_the_last_attempt_with_the_reason(
        self, db_session: Session, document: Document, worker: None, storage: LocalFileStorage
    ) -> None:
        storage.resolve(document.storage_path).unlink()
        outcomes = [tasks.process_document_task(str(document.id)) for _ in range(jobs.MAX_ATTEMPTS)]
        assert outcomes == ["retry"] * (jobs.MAX_ATTEMPTS - 1) + ["failed"]
        db_session.refresh(document)
        assert document.status is DocumentStatus.FAILED
        job = job_of(db_session, document)
        assert job.status is JobStatus.FAILED and job.last_error == document.error_message

    def test_an_unreadable_document_fails_at_once_and_its_job_is_over(
        self, db_session: Session, make_stored_document: MakeDoc, worker: None
    ) -> None:
        document = make_stored_document(b"PK\x03\x04" + b"\x00" * 100)
        jobs.enqueue(
            db_session,
            task=jobs.PROCESS_DOCUMENT,
            subject_id=document.id,
            project_id=document.project_id,
            requested_by=document.uploaded_by,
        )
        db_session.commit()
        assert tasks.process_document_task(str(document.id)) == "failed"
        job = job_of(db_session, document)
        assert job.status is JobStatus.DONE and job.attempts == 1

    def test_a_worker_killed_again_and_again_ends_in_a_failed_document(
        self, db_session: Session, document: Document, sent: Sent
    ) -> None:
        for number in range(1, jobs.MAX_ATTEMPTS + 1):
            attempt = jobs.begin(db_session, jobs.PROCESS_DOCUMENT, document.id)
            assert attempt is not None and attempt.number == number
            document.status = DocumentStatus.PROCESSING  # ... and the worker dies here
            make_due(db_session, job_of(db_session, document))
            jobs.deliver_due(db_session)
        assert len(sent) == jobs.MAX_ATTEMPTS - 1
        job = job_of(db_session, document)
        assert job.status is JobStatus.FAILED and job.last_error == jobs.LOST
        db_session.refresh(document)
        assert document.status is DocumentStatus.FAILED and document.processing_token is None

    def test_a_second_worker_leaves_the_job_to_the_one_holding_the_document(
        self, db_session: Session, document: Document, worker: None
    ) -> None:
        document.status = DocumentStatus.PROCESSING
        document.processing_token = uuid.uuid4()
        document.processing_lease_until = datetime.now(UTC) + timedelta(minutes=5)
        db_session.commit()
        assert tasks.process_document_task(str(document.id)) == "skipped"
        assert job_of(db_session, document).status is JobStatus.RUNNING

    def test_a_task_sent_by_an_older_release_still_runs(
        self, db_session: Session, make_stored_document: MakeDoc, worker: None
    ) -> None:
        document = make_stored_document(make_docx("REQ-1: x"))
        assert tasks.process_document_task(str(document.id)) == "done"


class TestAnalysisJob:
    def test_a_model_that_cannot_load_is_retried_and_never_shows_its_message(
        self,
        db_session: Session,
        document: Document,
        worker: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        tasks.process_document_task(str(document.id))

        def no_model() -> None:
            raise OSError("/home/app/.cache/huggingface: secret path")

        monkeypatch.setattr("app.embeddings.model.get_embedder", no_model)
        assert tasks.run_document_task(str(document.id)) is None
        job = job_of(db_session, document, jobs.RUN_DOCUMENT)
        assert job.status is JobStatus.PENDING and job.attempts == 1
        assert job.last_error == "The analysis could not start (OSError)."

    def test_asking_again_while_it_runs_is_not_swallowed_by_the_running_attempt(
        self, db_session: Session, document: Document, sent: Sent
    ) -> None:
        attempt = jobs.begin(db_session, jobs.PROCESS_DOCUMENT, document.id)
        jobs.enqueue(
            db_session,
            task=jobs.PROCESS_DOCUMENT,
            subject_id=document.id,
            project_id=document.project_id,
            requested_by=document.uploaded_by,
        )
        db_session.commit()
        jobs.finish(db_session, attempt)
        jobs.retry(db_session, attempt, error="late")
        job = job_of(db_session, document)
        assert job.status is JobStatus.PENDING and job.last_error is None
        assert db_session.scalar(select(func.count(BackgroundJob.id))) == 1


def test_backoff_grows_and_is_capped() -> None:
    waits = [jobs.backoff(n).total_seconds() for n in range(1, 12)]
    assert 24 <= waits[0] <= 36 and 48 <= waits[1] <= 72
    assert max(waits) <= jobs.BACKOFF_MAX.total_seconds() * 1.2


class TestRetryByAPerson:
    @pytest.fixture
    def api(
        self, client: TestClient, storage: LocalFileStorage, sent: Sent
    ) -> Iterator[TestClient]:
        from app.main import app

        app.dependency_overrides[get_storage] = lambda: storage
        yield client
        app.dependency_overrides.pop(get_storage, None)

    @pytest.fixture
    def failed(self, db_session: Session, document: Document) -> Document:
        attempt = jobs.begin(db_session, jobs.PROCESS_DOCUMENT, document.id)
        document.status = DocumentStatus.FAILED
        document.error_message = "[storage] gone"
        db_session.commit()
        jobs.finish(db_session, attempt, error="[storage] gone")
        return document

    def test_the_uploader_can_process_a_failed_srs_again(
        self,
        api: TestClient,
        db_session: Session,
        failed: Document,
        make_user: Callable[..., User],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dispatched: list[uuid.UUID] = []
        monkeypatch.setattr(
            document_service, "dispatch_processing", lambda i: dispatched.append(i) or "task-9"
        )
        headers = headers_for(make_user(role=DefaultRole.DEVELOPER))
        url = f"/api/v1/documents/{failed.id}/retry"
        response = api.post(url, headers=headers)
        assert response.status_code == 202
        assert response.json()["status"] == "queued" and response.json()["error_message"] is None
        assert dispatched == [failed.id]
        actions = set(db_session.scalars(select(AuditLog.action)))
        assert AuditAction.DOCUMENT_RETRIED in actions
        # A second click finds it queued.
        assert api.post(url, headers=headers).json()["error"]["code"] == "document_not_failed"

    def test_a_missing_file_asks_for_a_new_upload(
        self,
        api: TestClient,
        failed: Document,
        storage: LocalFileStorage,
        make_user: Callable[..., User],
    ) -> None:
        storage.delete(failed.storage_path)
        response = api.post(
            f"/api/v1/documents/{failed.id}/retry",
            headers=headers_for(make_user(role=DefaultRole.PROJECT_MANAGER)),
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "stored_file_missing"

    def test_a_manager_sees_the_failed_jobs_and_retries_one(
        self,
        api: TestClient,
        db_session: Session,
        project: Project,
        failed: Document,
        make_user: Callable[..., User],
        sent: Sent,
    ) -> None:
        headers = headers_for(make_user(role=DefaultRole.PROJECT_MANAGER))
        url = f"/api/v1/projects/{project.id}/jobs"
        page = api.get(url, params={"status": "failed"}, headers=headers).json()
        assert page["total"] == 1
        item = page["items"][0]
        assert item["subject_id"] == str(failed.id) and item["last_error"] == "[storage] gone"
        assert item["next_attempt_at"] is None

        response = api.post(f"{url}/{item['job_id']}/retry", headers=headers)
        assert response.status_code == 202 and response.json()["attempts"] == 0
        assert sent == [(jobs.PROCESS_DOCUMENT, [str(failed.id)])]
        db_session.refresh(failed)
        assert failed.status is DocumentStatus.QUEUED
        assert api.post(f"{url}/{item['job_id']}/retry", headers=headers).status_code == 409
        assert api.post(f"{url}/{uuid.uuid4()}/retry", headers=headers).status_code == 404

    @pytest.mark.parametrize("path", ["jobs", f"jobs/{uuid.uuid4()}/retry"])
    def test_members_without_the_permission_and_strangers_are_refused(
        self,
        api: TestClient,
        project: Project,
        make_user: Callable[..., User],
        make_workspace: Callable[..., object],
        path: str,
    ) -> None:
        url = f"/api/v1/projects/{project.id}/{path}"
        call = api.post if path.endswith("retry") else api.get
        assert call(url, headers=headers_for(make_user(role=DefaultRole.VIEWER))).status_code == 403
        stranger = make_user(role=DefaultRole.OWNER, workspace=make_workspace())
        assert call(url, headers=headers_for(stranger)).status_code == 404

    def test_a_viewer_cannot_retry_a_document(
        self, api: TestClient, failed: Document, make_user: Callable[..., User]
    ) -> None:
        headers = headers_for(make_user(role=DefaultRole.VIEWER))
        url = f"/api/v1/documents/{failed.id}/retry"
        assert api.post(url, headers=headers).status_code == 403


def test_only_a_failed_document_is_put_back(
    db_session: Session, make_stored_document: MakeDoc, user: User, project: Project
) -> None:
    document = make_stored_document(make_docx("x"), status=DocumentStatus.DONE)
    document_service.requeue_document(db_session, document.id)
    document_service.abandon_document(db_session, document.id, "late")
    assert document.status is DocumentStatus.DONE
    with pytest.raises(ConflictError):
        document_service.retry_document(
            db_session, user=user, project=project, document=document, storage=LocalFileStorage("x")
        )


class TestMissingModel:
    """The similarity model is gone (ADR-40): the analysis waits for it and uses up no attempt."""

    @pytest.fixture
    def analysis(
        self,
        db_session: Session,
        document: Document,
        worker: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> Document:
        def missing(*_: object) -> None:
            raise ModelUnavailableError

        monkeypatch.setattr("app.embeddings.store.embed_document", missing)
        jobs.enqueue(
            db_session,
            task=jobs.RUN_DOCUMENT,
            subject_id=document.id,
            project_id=document.project_id,
            requested_by=document.uploaded_by,
        )
        db_session.commit()
        return document

    def test_waits_without_using_up_attempts(self, db_session: Session, analysis: Document) -> None:
        for _ in range(jobs.MAX_ATTEMPTS + 1):
            assert tasks.run_document_task(str(analysis.id)) is None
            job = job_of(db_session, analysis, jobs.RUN_DOCUMENT)
            assert (job.status, job.attempts) == (JobStatus.PENDING, 0)
            assert job.next_attempt_at > datetime.now(UTC) + timedelta(minutes=4)
            assert job.last_error == "Waiting for the similarity model."

    def test_gives_up_after_a_day(self, db_session: Session, analysis: Document) -> None:
        job = job_of(db_session, analysis, jobs.RUN_DOCUMENT)
        job.requested_at = datetime.now(UTC) - jobs.MAX_WAIT - timedelta(minutes=1)
        db_session.commit()
        tasks.run_document_task(str(analysis.id))
        assert job_of(db_session, analysis, jobs.RUN_DOCUMENT).status is JobStatus.FAILED
