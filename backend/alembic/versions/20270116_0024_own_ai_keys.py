"""Each person's own Groq key, and who started a piece of AI work (ADR-57).

The key is stored encrypted. ``started_by`` / ``requested_by`` stay NULL for work from before this
release: nobody had a key then.

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

STARTERS = (("analysis_runs", "started_by"), ("background_jobs", "requested_by"))


def upgrade() -> None:
    op.create_table(
        "user_ai_keys",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("sealed_key", sa.Text(), nullable=False),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.String(16), nullable=True),
        sa.Column("limited_until", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "problem IS NULL OR problem IN ('rejected', 'blocked', 'no_model')",
            name=op.f("ck_user_ai_keys_problem_values"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_ai_keys_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_ai_keys")),
    )
    for table, column in STARTERS:
        op.add_column(table, sa.Column(column, sa.Uuid(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_{column}_users"),
            table,
            "users",
            [column],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    for table, column in reversed(STARTERS):
        op.drop_column(table, column)
    op.drop_table("user_ai_keys")
