"""Background jobs written with the work they belong to (US-03, ADR-39).

Documents that are queued or processing when this runs get a job, so uploads that were stranded
before this release are picked up by the first delivery round.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "background_jobs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("task", sa.String(100), nullable=False),
        sa.Column("args", postgresql.JSONB(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("request_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="4", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_background_jobs")),
        sa.UniqueConstraint("key", name=op.f("uq_background_jobs_key")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_background_jobs_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'running', 'done', 'failed')",
            name=op.f("ck_background_jobs_background_job_status"),
        ),
        sa.CheckConstraint(
            "attempts >= 0 AND max_attempts > 0", name=op.f("ck_background_jobs_attempts_range")
        ),
    )
    op.create_index(
        "ix_background_jobs_due",
        "background_jobs",
        ["next_attempt_at"],
        postgresql_where=sa.text("status IN ('pending', 'sent', 'running')"),
    )
    op.create_index(
        "ix_background_jobs_project_id_status", "background_jobs", ["project_id", "status"]
    )
    # A document being processed right now keeps its claim: its job is due when the claim ends.
    op.execute(
        """
        INSERT INTO background_jobs (key, task, args, project_id, subject_id, next_attempt_at)
        SELECT 'documents.process:' || id, 'documents.process', jsonb_build_array(id::text),
               project_id, id, greatest(now(), coalesce(processing_lease_until, now()))
        FROM documents
        WHERE status IN ('queued', 'processing') AND archived_at IS NULL
        """
    )


def downgrade() -> None:
    op.drop_table("background_jobs")
