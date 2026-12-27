"""PostgreSQL itself keeps workspaces apart (NFR-11, NFR-27, ADR-66).

The API connects as the owner of the tables, for whom row level security does not count. Once it
knows who is asking, it switches the transaction to the role ``coherespace_member`` and says for
whom (``app/core/row_security.py``). That role sees the rows of workspaces the person is an active
member of, and nothing else, whatever the query says.

The policies call two functions that run as their owner, because the membership they read is itself
behind a policy. A table without a workspace or project of its own follows its parent, whose
policy counts inside the sub-query as well.

Revision ID: 0026
Revises: 0025
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

ROLE = "coherespace_member"
ME = "(SELECT rls_user_id())"
MY_WORKSPACES = "ANY ((SELECT rls_workspace_ids())::uuid[])"
MY_PROJECTS = "ANY ((SELECT rls_project_ids())::uuid[])"

BY_PROJECT = (
    "analysis_runs",
    "background_jobs",
    "baselines",
    "change_log_visits",
    "change_requests",
    "channels",
    "decision_rules",
    "document_sections",
    "findings",
    "graph_events",
    "graph_snapshots",
    "issues",
    "llm_usage_log",
    "node_positions",
    "project_contexts",
    "project_members",
    "requirement_attributes",
    "requirement_drafts",
    "requirement_links",
    "requirements",
    "srs_documents",
    "suggestions",
    "votes",
    "watches",
    "webhooks",
)
BY_WORKSPACE = ("audit_log", "documents", "join_codes", "join_requests", "projects")
# child table: (its column, the parent)
BY_PARENT = {
    "analysis_work_items": ("run_id", "analysis_runs"),
    "baseline_items": ("baseline_id", "baselines"),
    "candidate_pairs": ("requirement_a_id", "requirements"),
    "change_request_issues": ("change_request_id", "change_requests"),
    "change_request_revisions": ("change_request_id", "change_requests"),
    "channel_members": ("channel_id", "channels"),
    "channel_reads": ("channel_id", "channels"),
    "clarifications": ("finding_id", "findings"),
    "consequence_reports": ("change_request_id", "change_requests"),
    "embeddings": ("requirement_id", "requirements"),
    "finding_reviews": ("finding_id", "findings"),
    "issue_assignees": ("issue_id", "issues"),
    "issue_requirements": ("issue_id", "issues"),
    "member_permission_overrides": ("membership_id", "memberships"),
    "messages": ("channel_id", "channels"),
    "ownership_requests": ("requirement_id", "requirements"),
    "requirement_transitions": ("requirement_id", "requirements"),
    "requirement_versions": ("requirement_id", "requirements"),
    "review_comments": ("review_id", "reviews"),
    "review_requests": ("change_request_id", "change_requests"),
    "reviews": ("change_request_id", "change_requests"),
    "srs_sections": ("srs_id", "srs_documents"),
    "suggestion_feedback": ("suggestion_id", "suggestions"),
    "webhook_deliveries": ("webhook_id", "webhooks"),
}
BY_PERSON = ("two_step", "two_step_recovery_codes", "user_ai_keys", "user_sessions")


def _parent(table: str, column: str, parent: str) -> str:
    return f"EXISTS (SELECT 1 FROM {parent} parent WHERE parent.id = {table}.{column})"


def _rules() -> dict[str, tuple[str, str]]:
    """Table: (which rows are there, which rows may be written)."""
    both: dict[str, str] = {
        **dict.fromkeys(BY_PROJECT, f"project_id = {MY_PROJECTS}"),
        **dict.fromkeys(BY_WORKSPACE, f"workspace_id = {MY_WORKSPACES}"),
        **{table: _parent(table, *parent) for table, parent in BY_PARENT.items()},
        **dict.fromkeys(BY_PERSON, f"user_id = {ME}"),
        "workspaces": f"id = {MY_WORKSPACES}",
        "comments": " OR ".join(
            f"(subject_type = '{kind}' AND {_parent('comments', 'subject_id', parent)})"
            for kind, parent in (
                ("requirement", "requirements"),
                ("issue", "issues"),
                ("change_request", "change_requests"),
            )
        ),
    }
    rules = {table: (rule, rule) for table, rule in both.items()}
    mine = f"workspace_id = {MY_WORKSPACES}"
    # A person keeps seeing that they were a member, and what their inbox holds.
    rules["memberships"] = (f"{mine} OR user_id = {ME}", mine)
    rules["notifications"] = (f"{mine} OR user_id = {ME}", f"{mine} OR user_id = {ME}")
    # The default roles belong to nobody and are the same for everyone.
    rules["roles"] = (f"workspace_id IS NULL OR {mine}", mine)
    rules["role_permissions"] = (
        _parent("role_permissions", "role_id", "roles"),
        "EXISTS (SELECT 1 FROM roles parent WHERE parent.id = role_permissions.role_id"
        " AND parent.workspace_id IS NOT NULL)",
    )
    return rules


FUNCTIONS = (
    """
    CREATE FUNCTION rls_user_id() RETURNS uuid LANGUAGE sql STABLE
    SET search_path = pg_catalog AS
    $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$
    """,
    """
    CREATE FUNCTION rls_workspace_ids() RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog AS
    $$ SELECT coalesce(array_agg(m.workspace_id), '{}') FROM public.memberships m
       WHERE m.user_id = public.rls_user_id() AND m.ended_at IS NULL $$
    """,
    """
    CREATE FUNCTION rls_project_ids() RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog AS
    $$ SELECT coalesce(array_agg(p.id), '{}') FROM public.projects p
       JOIN public.memberships m ON m.workspace_id = p.workspace_id
       WHERE m.user_id = public.rls_user_id() AND m.ended_at IS NULL $$
    """,
)


def upgrade() -> None:
    # A role belongs to the whole server, so another database on it may have made it already.
    op.execute(
        f"""
        DO $$ BEGIN
            CREATE ROLE {ROLE} NOLOGIN;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
        """
    )
    op.execute(
        f"""
        DO $$ BEGIN
            IF NOT pg_has_role(current_user, '{ROLE}', 'USAGE') THEN
                EXECUTE format('GRANT {ROLE} TO %I', current_user);
            END IF;
        END $$
        """
    )
    for function in FUNCTIONS:
        op.execute(function)
    op.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {ROLE}")
    # Tables of later migrations. Each still needs its policy: tests/db/test_row_security.py.
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {ROLE}"
    )
    # Nobody who is signed in has business here.
    op.execute(f"REVOKE ALL ON pending_registrations, alembic_version FROM {ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON audit_log FROM {ROLE}")
    op.execute(f"REVOKE INSERT, DELETE ON users FROM {ROLE}")

    for table, (seen, written) in _rules().items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY member_rows ON {table} TO {ROLE} USING ({seen}) WITH CHECK ({written})"
        )
    # Accounts belong to no workspace: names are read everywhere, but each is changed by its owner.
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY everyone_reads ON users FOR SELECT TO {ROLE} USING (true)")
    op.execute(f"CREATE POLICY own_account ON users FOR UPDATE TO {ROLE} USING (id = {ME})")


def downgrade() -> None:
    op.execute("DROP POLICY own_account ON users")
    op.execute("DROP POLICY everyone_reads ON users")
    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
    for table in reversed(_rules()):
        op.execute(f"DROP POLICY member_rows ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM {ROLE}"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {ROLE}"
    )
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {ROLE}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {ROLE}")
    for name in ("rls_project_ids", "rls_workspace_ids", "rls_user_id"):
        op.execute(f"DROP FUNCTION {name}()")
    # The role stays: another database of the same server may use it, and without rights it is
    # nothing but a name.
