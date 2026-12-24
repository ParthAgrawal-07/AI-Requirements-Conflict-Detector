"""Two-step sign-in: authenticator apps and recovery codes (NFR-11, ADR-55).

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "two_step",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("sealed_secret", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_step", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        *(
            sa.Column(n, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
            for n in ("created_at", "updated_at")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_two_step")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_two_step_user_id_users"),
            ondelete="CASCADE",
        ),
    )
    op.create_table(
        "two_step_recovery_codes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_two_step_recovery_codes")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_two_step_recovery_codes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "user_id", "code_hash", name="uq_two_step_recovery_codes_user_id_code_hash"
        ),
    )


def downgrade() -> None:
    op.drop_table("two_step_recovery_codes")
    op.drop_table("two_step")
