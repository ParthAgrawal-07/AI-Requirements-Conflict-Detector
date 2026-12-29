"""Celery tasks owned by Role 5 (orchestration)."""

import logging
import uuid
from typing import TYPE_CHECKING

from celery import Task
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.core.database import session_scope
from app.core.errors import AppError

if TYPE_CHECKING:
    from app.classification.llm_client import LLMClient, LLMUnavailableError
    from app.services.analysis_orchestrator import WorkKind
    from app.services.jobs import Attempt
    from app.services.processing import ProcessingOutcome

logger = logging.getLogger(__name__)


@celery_app.task(name="system.ping")
def ping() -> str:
    """Round-trips API -> Redis -> worker; used by the smoke test to prove the queue works."""
    return "pong"


@celery_app.task(name="documents.process")
def process_document_task(document_id: str) -> str:
    """Extract and persist the requirements of an uploaded document (US-01 -> US-02 -> US-04).

    Takes the id as a string because task arguments travel as JSON. Returns the outcome
    (``done`` / ``failed`` / ``skipped`` / ``retry``). See ``app.services.processing`` for
    semantics, and ``app.services.jobs`` for how a crash or a passing failure is retried.
    """
    # Imported here so the API process, which only *sends* this task, never loads the PDF/DOCX
    # parsing stack.
    from app.services import jobs
    from app.services.processing import ProcessingOutcome, process_document

    subject = uuid.UUID(document_id)
    with session_scope() as db:
        attempt = jobs.begin(db, jobs.PROCESS_DOCUMENT, subject)
        if attempt is None or attempt.is_last:
            outcome = process_document(db, subject)
        else:
            outcome = process_document(db, subject, final_attempt=False)
        _settle_document_job(db, attempt, subject, outcome)
    if outcome is ProcessingOutcome.DONE:
        dispatch_analysis(document_id)
    return outcome.value


def _settle_document_job(
    db: Session, attempt: "Attempt | None", document_id: uuid.UUID, outcome: "ProcessingOutcome"
) -> None:
    from app.models import Document, DocumentStatus
    from app.services import jobs
    from app.services.processing import ProcessingOutcome, Stage

    if attempt is None:
        return
    document = db.get(Document, document_id, populate_existing=True)
    if outcome is ProcessingOutcome.SKIPPED:
        # Another worker still holds the document: its own delivery settles the job.
        if document is None or document.status is not DocumentStatus.PROCESSING:
            jobs.finish(db, attempt)
        return
    reason = (document and document.error_message) or "The document could not be processed."
    if outcome is ProcessingOutcome.RETRY:
        jobs.retry(db, attempt, error=reason)
    elif outcome is ProcessingOutcome.FAILED and not reason.startswith(f"[{Stage.EXTRACTION}]"):
        jobs.finish(db, attempt, error=reason)
    else:  # done, or a document nobody could read: the job did its work either way
        jobs.finish(db, attempt)


def dispatch_analysis(document_id: str) -> None:
    """Send the analysis of a processed document: embedding, candidates, classification
    (``app.services.analysis_orchestrator``). Its job was stored with the requirements, so if the
    broker is down here the next delivery round sends it."""
    from app.models import BackgroundJob
    from app.services import jobs

    try:
        with session_scope() as db:
            key = jobs.job_key(jobs.RUN_DOCUMENT, document_id)
            job = db.scalar(select(BackgroundJob).where(BackgroundJob.key == key))
            if job is not None:
                jobs.deliver(db, job)
    except Exception:
        logger.warning("Could not send the analysis of document %s", document_id, exc_info=True)


@celery_app.task(name="jobs.deliver")
def deliver_jobs_task() -> int:
    """Send pending background jobs, and again those a worker or the broker lost (Celery beat)."""
    from app.services import jobs

    with session_scope() as db:
        return jobs.deliver_due(db)


@celery_app.task(name="documents.expire_files")
def expire_files_task() -> int:
    """Remove uploaded files past their project's retention period (ADR-42; daily, Celery beat)."""
    from app.services.documents import expire_files
    from app.services.storage import get_storage

    with session_scope() as db:
        return expire_files(db, get_storage())


@celery_app.task(name="join_codes.expire")
def expire_join_codes_task() -> list[int]:
    """Mark expired join codes and 14-day-old join requests (US-25; scheduled by Celery beat)."""
    from app.services.join_codes import expire_stale

    with session_scope() as db:
        return list(expire_stale(db))


# ── Analysis (Parth — orchestration of Heet's and Keval's stages, US-05) ───────────────────
@celery_app.task(name="analysis.run_document")
def run_document_task(document_id: str) -> str | None:
    """Embed a processed document, then (once the project is active) find candidate pairs and fan
    out their classification. Returns the analysis run id, or ``None`` while in Setup."""
    from app.embeddings.artifacts import ModelUnavailableError
    from app.embeddings.model import get_embedder
    from app.embeddings.store import embed_document
    from app.services import jobs
    from app.services.analysis_orchestrator import start_document_run

    subject = uuid.UUID(document_id)
    with session_scope() as db:
        attempt = jobs.begin(db, jobs.RUN_DOCUMENT, subject)
        try:
            embed_document(db, subject, get_embedder())
            asked_by = jobs.requester(db, jobs.RUN_DOCUMENT, subject)
            run = start_document_run(db, subject, started_by=asked_by)
        except ModelUnavailableError:
            if attempt is None:
                raise
            db.rollback()
            jobs.postpone(db, attempt, error="Waiting for the similarity model.")
            return None
        except Exception as exc:
            if attempt is None:
                raise
            db.rollback()
            logger.exception("Analysis of document %s could not start", document_id)
            # The type only: messages of model and database errors can hold paths or content.
            jobs.retry(db, attempt, error=f"The analysis could not start ({type(exc).__name__}).")
            return None
        jobs.finish(db, attempt)
        return str(run.id) if run else None


@celery_app.task(
    name="analysis.run_requirement",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def run_requirement_task(run_id: str) -> str | None:
    """Live analysis of a posted requirement (US-31): embed it, pair it with its neighbours and
    fan out. Returns the run id, or ``None`` if the run was not waiting to start. A failed start
    hands the run back as queued, so the retry (or the project's next activation) starts it."""
    from app.embeddings.model import get_embedder
    from app.services.analysis_orchestrator import start_requirement_run

    with session_scope() as db:
        run = start_requirement_run(db, uuid.UUID(run_id), embedder=get_embedder())
        return str(run.id) if run else None


@celery_app.task(name="analysis.after_run")
def after_run_task(run_id: str, transition: str = "closed") -> None:
    """Follow-ups of a closed or parked run: map delta, result card, clarification questions."""
    from app.services.analysis_orchestrator import after_run

    with session_scope() as db:
        after_run(db, uuid.UUID(run_id), transition)


@celery_app.task(name="analysis.resume_waiting")
def resume_waiting_task() -> list[str]:
    """Resume runs parked for budget once their project has calls left (NFR-28, Celery beat)."""
    from app.classification.budget import get_budget_guard
    from app.services.analysis_orchestrator import resume_waiting

    with session_scope() as db:
        resumed = resume_waiting(db, budget=get_budget_guard())
        return [str(run_id) for run_id in resumed]


@celery_app.task(name="analysis.recover")
def recover_analysis_task() -> None:
    """Retry the deliveries of running analyses (US-03). Whole documents: ``jobs.deliver``."""
    from app.services.analysis_orchestrator import recover_analysis

    with session_scope() as db:
        recover_analysis(db)


def _backoff(retries: int) -> int:
    return int(min(300, 10 * 2**retries))


LATER = "later"  # Groq asked for a pause; the item is sent again after it


def _llm_of(db: Session, run_id: uuid.UUID) -> "LLMClient | None":
    """The AI of the run's work, on the key of the person who started it (ADR-57)."""
    from app.classification.llm_client import get_llm_client
    from app.models import AnalysisRun

    run = db.get(AnalysisRun, run_id)
    return get_llm_client(run.started_by, run.project_id) if run is not None else None


def _comes_back(
    task: Task,
    db: Session,
    exc: "LLMUnavailableError",
    run_id: uuid.UUID,
    kind: "WorkKind",
    subjects: list[uuid.UUID],
) -> bool:
    """The provider did not serve the call. After a pause Groq asked for the items are sent again
    (``True``); an outage retries this task (raises). ``False``: give up on them."""
    from app.classification.llm_client import LLMRateLimitedError
    from app.services import analysis_orchestrator as orchestrator

    db.rollback()
    if isinstance(exc, LLMRateLimitedError):
        return orchestrator.defer(db, run_id, kind, subjects, exc.retry_after or 60)
    if task.request.retries < (task.max_retries or 0):
        raise task.retry(exc=exc, countdown=_backoff(task.request.retries)) from exc
    return False


def _gave_up(exc: "LLMUnavailableError") -> str:
    from app.classification.llm_client import LLMRateLimitedError

    return "rate_limited" if isinstance(exc, LLMRateLimitedError) else "provider_unavailable"


@celery_app.task(name="analysis.classify_pair", bind=True, max_retries=5)
def classify_pair_in_run_task(self: Task, run_id: str, pair_id: str) -> str:
    """Classify one pair of a run and count it (done, failed or waiting for budget)."""
    from app.classification.budget import BudgetExceededError
    from app.classification.llm_client import LLMUnavailableError
    from app.classification.tasks import classify_candidate_pair
    from app.models import CandidatePair, ClassificationStatus
    from app.services import analysis_orchestrator as orchestrator

    run_uuid, pair_uuid = uuid.UUID(run_id), uuid.UUID(pair_id)
    with session_scope() as db:
        if not orchestrator.work_pending(db, run_uuid, "pair", pair_uuid):
            return "skipped"
        llm = _llm_of(db, run_uuid)
        try:
            if llm is not None:
                classify_candidate_pair(db, pair_uuid, llm, run_id=run_uuid)
        except LLMUnavailableError as exc:
            if _comes_back(self, db, exc, run_uuid, "pair", [pair_uuid]):
                return LATER
            pair = db.get(CandidatePair, pair_uuid, with_for_update=True)
            if (
                pair is not None and pair.classification_status is ClassificationStatus.PENDING
            ):  # gave up: recorded, never dropped (G1)
                pair.classification_status = ClassificationStatus.FAILED
                pair.last_error = _gave_up(exc)
                db.commit()
        except BudgetExceededError:
            db.rollback()
        except AppError:  # e.g. the project went back to Setup
            db.rollback()
        outcome = orchestrator.pair_outcome(db, pair_uuid)
        orchestrator.record(db, run_uuid, "pair", pair_uuid, outcome)
        return outcome


@celery_app.task(name="analysis.classify_group", bind=True, max_retries=5)
def classify_group_in_run_task(self: Task, run_id: str, anchor_id: str, *pair_ids: str) -> str:
    """Classify the pairs of one group (all share ``anchor_id``) in one LLM call and count each
    (done, failed or waiting for budget). A retry pays only for the pairs still pending."""
    from app.classification.budget import BudgetExceededError
    from app.classification.llm_client import LLMUnavailableError
    from app.classification.tasks import classify_pair_group
    from app.models import CandidatePair, ClassificationStatus
    from app.services import analysis_orchestrator as orchestrator

    run_uuid, anchor_uuid = uuid.UUID(run_id), uuid.UUID(anchor_id)
    ids = [uuid.UUID(pair_id) for pair_id in pair_ids]
    with session_scope() as db:
        ids = [
            pair_id for pair_id in ids if orchestrator.work_pending(db, run_uuid, "pair", pair_id)
        ]
        if not ids:
            return "skipped"
        llm = _llm_of(db, run_uuid)
        try:
            if llm is not None:
                classify_pair_group(db, anchor_uuid, ids, llm, run_id=run_uuid)
        except LLMUnavailableError as exc:
            if _comes_back(self, db, exc, run_uuid, "pair", ids):
                return LATER
            for pair in db.scalars(
                select(CandidatePair).where(CandidatePair.id.in_(ids)).with_for_update()
            ):
                if pair.classification_status is ClassificationStatus.PENDING:
                    pair.classification_status = ClassificationStatus.FAILED  # gave up (G1)
                    pair.last_error = _gave_up(exc)
            db.commit()
        except BudgetExceededError:
            db.rollback()
        except AppError:  # e.g. the project went back to Setup
            db.rollback()
        outcomes = [(pair_id, orchestrator.pair_outcome(db, pair_id)) for pair_id in ids]
        orchestrator.record_pairs(db, run_uuid, outcomes)
        return ",".join(outcome for _, outcome in outcomes)


@celery_app.task(name="analysis.check_requirement", bind=True, max_retries=5)
def check_requirement_in_run_task(self: Task, run_id: str, requirement_id: str) -> str:
    """Check one requirement of a run for Ambiguous / Incomplete and count it."""
    from app.classification.budget import BudgetExceededError
    from app.classification.llm_client import LLMUnavailableError
    from app.classification.tasks import classify_requirement
    from app.services import analysis_orchestrator as orchestrator

    run_uuid, requirement_uuid = uuid.UUID(run_id), uuid.UUID(requirement_id)
    budget = False
    with session_scope() as db:
        if not orchestrator.work_pending(db, run_uuid, "check", requirement_uuid):
            return "skipped"
        llm = _llm_of(db, run_uuid)
        try:
            if llm is not None:
                classify_requirement(db, requirement_uuid, llm, run_id=run_uuid)
        except LLMUnavailableError as exc:
            if _comes_back(self, db, exc, run_uuid, "check", [requirement_uuid]):
                return LATER
        except BudgetExceededError:
            db.rollback()
            budget = True
        except AppError:
            db.rollback()
        outcome = "budget" if budget else orchestrator.check_outcome(db, requirement_uuid)
        orchestrator.record(db, run_uuid, "check", requirement_uuid, outcome)
        return outcome


@celery_app.task(name="sessions.forget_old", ignore_result=True)
def forget_old_sessions_task() -> int:
    """Rows of sign-ins that ran out (ADR-56)."""
    from app.services import devices

    with session_scope() as db:
        return devices.forget_old(db)


@celery_app.task(name="audit.seal", ignore_result=True)
def seal_audit_trail_task() -> int | None:
    """Seal the last hour's audit entries (ADR-70). Returns the seal's number."""
    from app.services import audit_seals

    with session_scope() as db:
        row = audit_seals.seal(db)
        return row.number if row is not None else None


@celery_app.task(name="audit.check", ignore_result=True)
def check_audit_trail_task() -> int:
    """Whether the audit trail still fits its seals. Returns how many do not."""
    from app.services import audit_seals

    with session_scope() as db:
        return len(audit_seals.check_and_report(db).broken)
