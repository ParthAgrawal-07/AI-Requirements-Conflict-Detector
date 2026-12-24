"""Who should review a finding, and by when (US-10, ADR-46).

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("reviewer_id", sa.Uuid(), nullable=True))
    op.add_column("findings", sa.Column("review_due_on", sa.Date(), nullable=True))
    op.create_foreign_key(
        "fk_findings_reviewer_id_users",
        "findings",
        "users",
        ["reviewer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_findings_reviewer_id", "findings", ["reviewer_id"])


def downgrade() -> None:
    op.drop_index("ix_findings_reviewer_id", table_name="findings")
    op.drop_constraint("fk_findings_reviewer_id_users", "findings", type_="foreignkey")
    op.drop_column("findings", "review_due_on")
    op.drop_column("findings", "reviewer_id")
