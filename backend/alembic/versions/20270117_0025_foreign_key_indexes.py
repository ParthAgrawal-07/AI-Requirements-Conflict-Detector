"""An index for every foreign key that is followed or cascaded (NFR-02, ADR-65).

PostgreSQL indexes the key a foreign key points at, not the column that holds it. Without one,
"the findings of these pairs" read every finding of every project, and deleting a requirement read
eight whole tables to see who refers to it. Columns that point at ``users`` stay without: people are
deactivated, never deleted.

Revision ID: 0025
Revises: 0024
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

COLUMNS = (
    ("baseline_items", "requirement_id"),
    ("change_log_visits", "project_id"),
    ("change_requests", "source_suggestion_id"),
    ("clarifications", "message_id"),
    ("decision_rules", "owner_role_id"),
    ("finding_reviews", "merged_into_id"),
    ("findings", "analysis_run_id"),
    ("findings", "candidate_pair_id"),
    ("findings", "merged_into_id"),
    ("issues", "finding_id"),
    ("join_codes", "project_id"),
    ("join_codes", "role_id"),
    ("join_requests", "join_code_id"),
    ("join_requests", "project_id"),
    ("join_requests", "role_id"),
    ("memberships", "role_id"),
    ("notifications", "project_id"),
    ("notifications", "workspace_id"),
    ("project_contexts", "source_document_id"),
    ("project_members", "role_override_id"),
    ("project_members", "user_id"),
    ("requirement_drafts", "project_id"),
    ("requirement_versions", "change_request_id"),
    ("requirements", "origin_message_id"),
    ("roles", "workspace_id"),
    ("srs_documents", "baseline_id"),
    ("suggestion_feedback", "change_request_id"),
    ("suggestions", "change_request_id"),
    ("suggestions", "finding_id"),
    ("watches", "project_id"),
)


def upgrade() -> None:
    for table, column in COLUMNS:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
