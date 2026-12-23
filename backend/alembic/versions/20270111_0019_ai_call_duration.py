"""How long each AI call took, and an index for "the last fifteen minutes" (NFR-08, ADR-45).

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_usage_log", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.create_index("ix_llm_usage_log_at", "llm_usage_log", ["at"])


def downgrade() -> None:
    op.drop_index("ix_llm_usage_log_at", table_name="llm_usage_log")
    op.drop_column("llm_usage_log", "duration_ms")
