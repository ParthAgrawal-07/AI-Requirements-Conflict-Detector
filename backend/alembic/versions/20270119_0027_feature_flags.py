"""Feature switches (NFR-08, ADR-67).

Everybody signed in may read them, because the answer to "is this on?" is needed in every request;
only a platform administrator may change them, and the database checks that as well (ADR-66).

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

ADMIN = (
    "EXISTS (SELECT 1 FROM users u WHERE u.id = (SELECT rls_user_id()) "
    "AND u.platform_role = 'platform_admin')"
)


def upgrade() -> None:
    op.create_table(
        "feature_flags",
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("percent", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "percent BETWEEN 0 AND 100", name=op.f("ck_feature_flags_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_feature_flags_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_feature_flags")),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON feature_flags TO coherespace_member")
    op.execute("ALTER TABLE feature_flags ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY everyone_reads ON feature_flags FOR SELECT TO coherespace_member USING (true)"
    )
    op.execute(
        "CREATE POLICY admins_add ON feature_flags FOR INSERT TO coherespace_member "
        f"WITH CHECK ({ADMIN})"
    )
    op.execute(
        "CREATE POLICY admins_change ON feature_flags FOR UPDATE TO coherespace_member "
        f"USING ({ADMIN})"
    )


def downgrade() -> None:
    op.drop_table("feature_flags")
