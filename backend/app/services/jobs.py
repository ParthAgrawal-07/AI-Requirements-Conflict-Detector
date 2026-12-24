"""Durable background jobs (Parth — US-03, ADR-39).

The transactional outbox for work that must not get lost: processing an upload, and analysing a
processed document. The life of a job::

    enqueue ─→ pending ─→ sent ─→ running ─→ done
                  ↑         │         │
                  └─────────┴─────────┴─→ failed   (gave up: listed, and a person can retry it)

* :func:`enqueue` writes the row **in the caller's transaction**. Asking again for the same work
  resets that one row; a job is never duplicated.
* :func:`deliver` hands a job to Celery after the commit. If the broker is down the job simply stays
  pending. :func:`deliver_due` (Celery beat) sends what is pending, and sends again what was sent or
  started and never finished, so restarting Redis or a worker loses nothing.
* The worker brackets its work with :func:`begin` and :func:`finish` / :func:`retry`. A failed
  attempt waits longer each time; after ``max_attempts`` the job is ``failed`` with its reason.

A task may therefore run twice, and must stay idempotent (both of ours are).
"""

import logging
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.core.errors import ConflictError, NotFoundError
from app.models import AuditAction, AuditLog, BackgroundJob, JobStatus, Project, User

logger = logging.getLogger(__name__)

PROCESS_DOCUMENT = "documents.process"
RUN_DOCUMENT = "analysis.run_document"

MAX_ATTEMPTS = 4
# Longer than the hard task limit and than a document's processing claim (25 minutes), so work that
# is still going is never started a second time.
LEASE = timedelta(minutes=26)
BROKER_RETRY = timedelta(seconds=30)
BACKOFF_FIRST = timedelta(seconds=30)
BACKOFF_MAX = timedelta(minutes=15)
# A job no worker even started for this long is given up, so nothing waits forever unseen.
MAX_WAIT = timedelta(hours=24)
MISSING_WAIT = timedelta(minutes=5)
BATCH = 100

LOST = "The worker stopped before finishing this job."
NEVER_STARTED = "No worker picked this job up within 24 hours."

Send = Callable[[str, list[str]], bool | None]
GiveUp = Callable[[Session, BackgroundJob], None]


@dataclass(frozen=True)
class Attempt:
    """One start of a job by a worker."""

    job_id: uuid.UUID
    request_no: int
    number: int
    is_last: bool


def job_key(task: str, subject_id: uuid.UUID | str) -> str:
    return f"{task}:{subject_id}"


def send(task: str, args: list[str]) -> bool:
    """Hand a task to the broker; ``False`` when it cannot be reached."""
    try:
        celery_app.send_task(task, args=args, retry=False)
    except Exception:
        logger.warning("Could not queue %s; it stays pending", task, exc_info=True)
        return False
    return True


# ── asking for work ──────────────────────────────────────────────────────────
def enqueue(
    db: Session,
    *,
    task: str,
    subject_id: uuid.UUID,
    project_id: uuid.UUID,
    requested_by: uuid.UUID | None,
) -> BackgroundJob:
    """Record that ``task`` must run for ``subject_id``. No commit: it is the caller's transaction.

    A job that already exists for the same work starts over (a retry, a re-analysis), whatever
    state it was in. Deliver it after the commit with :func:`deliver`.
    """
    now = datetime.now(UTC)
    fresh = {
        "status": JobStatus.PENDING,
        "attempts": 0,
        "max_attempts": MAX_ATTEMPTS,
        "next_attempt_at": now,
        "requested_at": now,
        "requested_by": requested_by,
        "last_error": None,
        "finished_at": None,
    }
    statement = insert(BackgroundJob).values(
        key=job_key(task, subject_id),
        task=task,
        args=[str(subject_id)],
        project_id=project_id,
        subject_id=subject_id,
        **fresh,
    )
    db.flush()
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[BackgroundJob.key],
            set_={**fresh, "request_no": BackgroundJob.request_no + 1, "updated_at": now},
        )
    )
    return _by_key(db, job_key(task, subject_id))


def deliver(db: Session, job: BackgroundJob, *, dispatch: Send | None = None) -> bool:
    """Send one job now. Commits. ``False`` means the broker was unreachable: the job stays pending
    and :func:`deliver_due` tries again."""
    accepted = (dispatch or send)(job.task, [str(arg) for arg in job.args]) is not False
    now = datetime.now(UTC)
    if accepted:
        # A fast worker may already have started or finished it: only a pending job becomes sent.
        db.refresh(job, with_for_update=True)
        if job.status is JobStatus.PENDING:
            job.status = JobStatus.SENT
            job.next_attempt_at = now + LEASE
    else:
        job.next_attempt_at = now + BROKER_RETRY
    db.commit()
    return accepted


def deliver_due(db: Session, *, dispatch: Send | None = None) -> int:
    """Send every job whose time has come (Celery beat). Returns how many were handed over."""
    now = datetime.now(UTC)
    unfinished = (JobStatus.PENDING, JobStatus.SENT, JobStatus.RUNNING)
    due = list(
        db.scalars(
            select(BackgroundJob)
            .where(BackgroundJob.status.in_(unfinished), BackgroundJob.next_attempt_at <= now)
            .order_by(BackgroundJob.next_attempt_at)
            .limit(BATCH)
            .with_for_update(skip_locked=True)  # two beats or workers never send the same job
            .execution_options(populate_existing=True)
        )
    )
    ready: list[BackgroundJob] = []
    for job in due:
        if job.status is JobStatus.RUNNING:
            if job.attempts >= job.max_attempts:
                _give_up(db, job, LOST)
                continue
            job.last_error = LOST
        elif job.attempts == 0 and now - job.requested_at > MAX_WAIT:
            _give_up(db, job, NEVER_STARTED)
            continue
        job.status = JobStatus.PENDING
        ready.append(job)
    db.commit()

    sent = 0
    for job in ready:
        if not deliver(db, job, dispatch=dispatch):
            break  # the broker is down: the rest stay pending for the next round
        sent += 1
    return sent


def requester(db: Session, task: str, subject_id: uuid.UUID) -> uuid.UUID | None:
    """Who asked for the job last."""
    key = job_key(task, subject_id)
    return db.scalar(select(BackgroundJob.requested_by).where(BackgroundJob.key == key))


# ── the worker's side ────────────────────────────────────────────────────────
def begin(db: Session, task: str, subject_id: uuid.UUID) -> Attempt | None:
    """A worker starts the job. ``None`` when there is no such job (sent by an older release)."""
    job = _locked(db, job_key(task, subject_id))
    if job is None:
        db.rollback()
        return None
    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.next_attempt_at = datetime.now(UTC) + LEASE
    job.finished_at = None
    attempt = Attempt(job.id, job.request_no, job.attempts, job.attempts >= job.max_attempts)
    db.commit()
    return attempt


def finish(db: Session, attempt: Attempt | None, *, error: str | None = None) -> None:
    """The work is over: done, or with ``error`` finally failed (retrying would not help)."""
    job = _current(db, attempt)
    if job is None:
        return
    if error is None:
        job.status, job.last_error = JobStatus.DONE, None
        job.finished_at = datetime.now(UTC)
    else:
        _give_up(db, job, error)
    db.commit()


def retry(db: Session, attempt: Attempt | None, *, error: str) -> None:
    """The attempt failed for a reason that may pass: wait and try again, or give up."""
    job = _current(db, attempt)
    if job is None:
        return
    if job.attempts >= job.max_attempts:
        _give_up(db, job, error)
    else:
        job.status, job.last_error = JobStatus.PENDING, error
        job.next_attempt_at = datetime.now(UTC) + backoff(job.attempts)
    db.commit()


def postpone(db: Session, attempt: Attempt | None, *, error: str) -> None:
    """Something the work needs is missing (the AI model, ADR-40). Wait for it without using up
    an attempt; :data:`MAX_WAIT` after the request the job gives up like any other."""
    job = _current(db, attempt)
    if job is None:
        return
    if datetime.now(UTC) - job.requested_at > MAX_WAIT:
        _give_up(db, job, error)
    else:
        job.status, job.last_error = JobStatus.PENDING, error
        job.attempts = max(0, job.attempts - 1)
        job.next_attempt_at = datetime.now(UTC) + MISSING_WAIT
    db.commit()


def backoff(attempts: int) -> timedelta:
    """30 s, 1 min, 2 min ... at most 15 min, spread by ±20% so failures do not return together."""
    seconds = min(
        BACKOFF_FIRST.total_seconds() * 2 ** max(0, attempts - 1), BACKOFF_MAX.total_seconds()
    )
    return timedelta(seconds=seconds * random.uniform(0.8, 1.2))  # noqa: S311 — jitter, not crypto


# ── people ───────────────────────────────────────────────────────────────────
def list_jobs(
    db: Session, project_id: uuid.UUID, *, status: JobStatus | None, limit: int, offset: int
) -> tuple[list[BackgroundJob], int]:
    conditions = [BackgroundJob.project_id == project_id]
    if status is not None:
        conditions.append(BackgroundJob.status == status)
    total = db.scalar(select(func.count(BackgroundJob.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(BackgroundJob)
        .where(*conditions)
        .order_by(BackgroundJob.updated_at.desc(), BackgroundJob.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def retry_failed(db: Session, *, project: Project, job_id: uuid.UUID, actor: User) -> BackgroundJob:
    """A person asks for a failed job again. Audited; only a job that gave up can be retried."""
    job = db.scalar(
        select(BackgroundJob)
        .where(BackgroundJob.id == job_id, BackgroundJob.project_id == project.id)
        .with_for_update()
    )
    if job is None:
        raise NotFoundError("Job not found")
    if job.status is not JobStatus.FAILED:
        raise ConflictError("Only a failed job can be retried", code="job_not_failed")
    before_retry(db, job)
    db.add(
        AuditLog(
            workspace_id=project.workspace_id,
            actor_id=actor.id,
            action=AuditAction.JOB_RETRIED,
            details={"job_id": str(job.id), "task": job.task, "subject_id": str(job.subject_id)},
        )
    )
    job = enqueue(
        db,
        task=job.task,
        subject_id=job.subject_id,
        project_id=job.project_id,
        requested_by=actor.id,
    )
    db.commit()
    deliver(db, job)
    return job


def before_retry(db: Session, job: BackgroundJob) -> None:
    if job.task == PROCESS_DOCUMENT:
        from app.services.documents import requeue_document

        requeue_document(db, job.subject_id)


# ── internals ────────────────────────────────────────────────────────────────
def _give_up(db: Session, job: BackgroundJob, reason: str) -> None:
    logger.error("Background job %s gave up after %d attempts", job.key, job.attempts)
    job.status, job.last_error = JobStatus.FAILED, reason
    job.finished_at = datetime.now(UTC)
    if job.task == PROCESS_DOCUMENT:
        # The uploader sees a failed document, never one that is "queued" for ever (US-03).
        from app.services.documents import abandon_document

        abandon_document(db, job.subject_id, reason)


def _by_key(db: Session, key: str) -> BackgroundJob:
    return db.scalars(
        select(BackgroundJob)
        .where(BackgroundJob.key == key)
        .execution_options(populate_existing=True)
    ).one()


def _locked(db: Session, key: str) -> BackgroundJob | None:
    return db.scalar(
        select(BackgroundJob)
        .where(BackgroundJob.key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _current(db: Session, attempt: Attempt | None) -> BackgroundJob | None:
    """The attempt's job, unless the work was asked for again since (that request stands)."""
    if attempt is None:
        return None
    job = db.get(BackgroundJob, attempt.job_id, with_for_update=True, populate_existing=True)
    if job is None or job.request_no != attempt.request_no:
        db.rollback()
        return None
    return job
