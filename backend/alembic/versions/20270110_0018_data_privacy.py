"""AI data policy per project and retention of uploaded files (NFR-14, ADR-42).

Every new column has a default that keeps what the release before does, except that confidential
details are replaced before text goes to an AI provider.

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    true, empty = sa.text("true"), sa.text("'[]'::jsonb")
    op.add_column(
        "projects",
        sa.Column("ai_external_enabled", sa.Boolean(), server_default=true, nullable=False),
    )
    op.add_column("projects", sa.Column("ai_providers", postgresql.JSONB(), nullable=True))
    op.add_column(
        "projects",
        sa.Column("ai_redaction_enabled", sa.Boolean(), server_default=true, nullable=False),
    )
    op.add_column(
        "projects",
        sa.Column("ai_redacted_terms", postgresql.JSONB(), server_default=empty, nullable=False),
    )
    op.add_column("projects", sa.Column("document_retention_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "document_retention_range", "projects", "document_retention_days BETWEEN 1 AND 3650"
    )
    op.add_column(
        "documents", sa.Column("file_removed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("documents", "file_removed_at")
    op.drop_constraint("document_retention_range", "projects", type_="check")
    for column in (
        "document_retention_days",
        "ai_redacted_terms",
        "ai_redaction_enabled",
        "ai_providers",
        "ai_external_enabled",
    ):
        op.drop_column("projects", column)
