"""Background jobs that must not get lost (Parth — US-03, ADR-39): a transactional outbox.

A row is written in the same transaction as the work it belongs to (an upload, a processed
document), so there is never a document without its job or a job without its document. Delivery to
Celery happens after the commit and can be repeated: the row, not Redis, is the record of what
still has to run.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column
from app.models.enums import JobStatus


class BackgroundJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "background_jobs"
    __table_args__ = (
        CheckConstraint("attempts >= 0 AND max_attempts > 0", name="attempts_range"),
        # What the delivery task looks for, every few seconds.
        Index(
            "ix_background_jobs_due",
            "next_attempt_at",
            postgresql_where=text("status IN ('pending', 'sent', 'running')"),
        ),
        Index("ix_background_jobs_project_id_status", "project_id", "status"),
    )

    # The idempotency key, "<task>:<subject>": asking twice for the same work is one job.
    key: Mapped[str] = mapped_column(String(200), unique=True)
    task: Mapped[str] = mapped_column(String(100))
    args: Mapped[list[Any]] = mapped_column(JSONB)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    subject_id: Mapped[uuid.UUID]  # e.g. the document; not a foreign key, so any task can use it
    # Who last asked for it: the AI calls it leads to run on this person's own key (ADR-57).
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus, "background_job_status"),
        default=JobStatus.PENDING,
        server_default=JobStatus.PENDING.value,
    )
    # Raised each time the work is asked for again: a run that started before the latest request
    # must not mark that request as done.
    request_no: Mapped[int] = mapped_column(default=1, server_default=text("1"))
    # Times a worker *started* the job. Waiting in a long queue or an unreachable broker costs none.
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(default=4, server_default=text("4"))
    # pending: when to send it. sent / running: when to assume it was lost.
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Plain words for the people who retry it; never exception text (it can hold paths or content).
    last_error: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
