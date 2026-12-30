"""Projects and workspaces can be deleted while the audit trail stays (ADR-76, NFR-14).

``audit_log`` holds identifiers only, and its rows are sealed and never change (ADR-70). Its foreign
keys kept every requirement, finding and workspace that was ever audited from being deleted. The
identifiers stay in the trail; what they point to may be gone. ``actor_id`` keeps its foreign key: the
row of a deleted account stays, without its name and address.

Revision ID: 0029
Revises: 0028
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

_KEYS = (
    ("workspace_id", "workspaces"),
    ("finding_id", "findings"),
    ("requirement_id", "requirements"),
)


def upgrade() -> None:
    for column, table in _KEYS:
        op.drop_constraint(op.f(f"fk_audit_log_{column}_{table}"), "audit_log", type_="foreignkey")


def downgrade() -> None:
    for column, table in _KEYS:
        # NOT VALID: entries about what was deleted meanwhile are left as they are.
        op.execute(
            f"ALTER TABLE audit_log ADD CONSTRAINT fk_audit_log_{column}_{table} "
            f"FOREIGN KEY ({column}) REFERENCES {table} (id) ON DELETE RESTRICT NOT VALID"
        )
