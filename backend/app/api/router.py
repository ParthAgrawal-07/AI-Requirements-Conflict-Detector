"""Versioned API router (Role 5).

Every router except ``auth`` is mounted with ``get_current_user`` as a *router-level*
dependency, so any endpoint a teammate adds later is authenticated by default (FR-37).

On top of that, **every route must declare who may call it** (``app.core.auth``): a
``require_permission("...")`` for workspace/project resources, ``authenticated_only`` for
account-level routes, ``public_route`` for login/sign-up. ``tests/api/test_access_invariants.py``
fails if a route has none (or more than one), so a forgotten permission cannot ship.
"""

from typing import Any

from fastapi import APIRouter, Depends

from app.api import (
    ai_feedback,
    ai_key,
    analysis_runs,
    analytics,
    auth,
    baselines,
    change_requests,
    change_summary,
    channels,
    clarifications,
    client_errors,
    compliance,
    concerns,
    consequences,
    context,
    decision_rules,
    devices,
    documents,
    drafts,
    exports,
    findings,
    flags,
    intake,
    issues,
    jobs,
    join_codes,
    llm_usage,
    me,
    messages,
    projects,
    reports,
    requirements,
    requirements_compose,
    review_center,
    roles,
    severity,
    social,
    srs,
    suggestions,
    system_status,
    timeline,
    traceability,
    two_step,
    workspaces,
)
from app.core.auth import get_current_user
from app.graph import api as graph_api
from app.graph import changes_api
from app.lint import api as lint_api
from app.notifications import api as notifications_api
from app.schemas.common import ErrorResponse
from app.search import similar as search_similar
from app.search import thresholds as search_thresholds
from app.webhooks import api as webhooks_api

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)  # /auth/login and /auth/signup must stay public
api_router.include_router(two_step.router)
api_router.include_router(devices.router)
api_router.include_router(client_errors.router)  # public: signing in can crash too (ADR-68)

_authenticated = [Depends(get_current_user)]
_unauthorized: dict[int | str, dict[str, Any]] = {401: {"model": ErrorResponse}}

for _router in (
    me.router,
    ai_key.router,
    flags.router,
    workspaces.router,
    roles.router,
    projects.router,
    context.router,
    documents.router,
    jobs.router,
    system_status.router,
    requirements.router,
    requirements_compose.router,
    intake.router,
    drafts.router,
    join_codes.router,
    llm_usage.router,
    channels.router,
    messages.router,
    graph_api.router,
    findings.router,
    clarifications.router,
    issues.router,
    analysis_runs.router,
    search_similar.router,
    change_requests.router,
    concerns.router,
    consequences.router,
    decision_rules.router,
    search_thresholds.router,
    suggestions.router,
    notifications_api.router,
    webhooks_api.router,
    lint_api.router,
    baselines.router,
    analytics.router,
    social.router,
    changes_api.router,
    change_summary.router,
    compliance.router,
    timeline.router,
    traceability.router,
    review_center.router,
    severity.router,
    ai_feedback.router,
    srs.router,
    exports.router,
):
    api_router.include_router(_router, dependencies=_authenticated, responses=_unauthorized)

# Placeholders owned by later sprints; they get their own prefix and declarations when filled in.
api_router.include_router(
    reports.router,
    prefix="/reports",
    tags=["reports"],
    dependencies=_authenticated,
    responses=_unauthorized,
)
