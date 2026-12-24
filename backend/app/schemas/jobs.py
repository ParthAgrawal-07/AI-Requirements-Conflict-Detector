"""Background job schemas (Parth — US-03, ADR-39)."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models import BackgroundJob, JobStatus


class JobRead(BaseModel):
    job_id: uuid.UUID
    task: str
    subject_id: uuid.UUID  # the document the job works on
    status: JobStatus
    attempts: int
    max_attempts: int
    next_attempt_at: datetime | None  # None once it is done or has failed
    last_error: str | None
    requested_at: datetime
    finished_at: datetime | None

    @classmethod
    def from_model(cls, job: BackgroundJob) -> "JobRead":
        final = job.status in (JobStatus.DONE, JobStatus.FAILED)
        return cls(
            job_id=job.id,
            task=job.task,
            subject_id=job.subject_id,
            status=job.status,
            attempts=job.attempts,
            max_attempts=job.max_attempts,
            next_attempt_at=None if final else job.next_attempt_at,
            last_error=job.last_error,
            requested_at=job.requested_at,
            finished_at=job.finished_at,
        )
