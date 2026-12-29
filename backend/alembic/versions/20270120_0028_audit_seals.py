"""Seals over the audit trail (FR-36, NFR-13, ADR-70).

The first seal, made by the worker within the hour, covers every entry there is by then. The index
is for finding one hour of the trail over all workspaces.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_seals",
        sa.Column("number", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entries", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("key_id", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("number", name=op.f("pk_audit_seals")),
        sa.UniqueConstraint("until", name=op.f("uq_audit_seals_until")),
    )
    op.create_index("ix_audit_log_at", "audit_log", ["at"])
    op.execute(
        """
        CREATE FUNCTION audit_seals_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_seals is append-only: % is not permitted', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_seals_no_update_delete BEFORE UPDATE OR DELETE ON audit_seals "
        "FOR EACH ROW EXECUTE FUNCTION audit_seals_reject_mutation()"
    )
    op.execute(
        "CREATE TRIGGER audit_seals_no_truncate BEFORE TRUNCATE ON audit_seals "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_seals_reject_mutation()"
    )
    # Nobody who is signed in has business here.
    op.execute("REVOKE ALL ON audit_seals FROM coherespace_member")
    op.execute("ALTER TABLE audit_seals ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("audit_seals")
    op.execute("DROP FUNCTION audit_seals_reject_mutation()")
    op.drop_index("ix_audit_log_at", table_name="audit_log")
