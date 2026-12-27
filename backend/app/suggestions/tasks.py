"""Suggestion tasks (Madhav — US-45, NFR-36; design update §3.7).

``suggestions.generate`` runs on its own ``suggestions`` queue, so options never delay findings,
the map or the result card. ``after_run`` queues one per new finding of a closed analysis run
(the finding is already committed and on the map); opening a finding without a suggestion queues
one too, which covers rule and person findings and anything parked for budget.
"""

import logging
import uuid

from celery import Task
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classification.llm_client import (
    LLMRateLimitedError,
    LLMUnavailableError,
    get_llm_client,
)
from app.classification.own_key import come_back
from app.core.celery_app import celery_app
from app.core.database import session_scope
from app.models import AnalysisRun, Finding, Project, Suggestion
from app.models.suggestion import FAILED
from app.services import ai_keys, flags
from app.services.ai_keys import State
from app.services.flags import Flag
from app.suggestions import service

logger = logging.getLogger(__name__)


def enqueue(suggestion_id: uuid.UUID) -> None:
    from app.services import analysis_orchestrator

    # The orchestrator's ``send`` (looked up now): tests record it instead of needing a broker.
    analysis_orchestrator.send(service.GENERATE, [str(suggestion_id)])


def for_run(db: Session, run: AnalysisRun) -> list[uuid.UUID]:
    """Request a suggestion for every live finding of the run; returns those queued."""
    project = db.get(Project, run.project_id)
    if project is None or not flags.is_on(db, Flag.AI_SUGGESTIONS, project.workspace_id):
        return []
    findings = db.scalars(
        select(Finding)
        .where(Finding.analysis_run_id == run.id, ~Finding.is_stale)
        .order_by(Finding.created_at, Finding.id)
    ).all()
    queued: list[uuid.UUID] = []
    for finding in findings:
        suggestion, created = service.request(db, finding, requested_by=run.started_by)
        if created:
            queued.append(suggestion.id)
    for suggestion_id in queued:
        enqueue(suggestion_id)
    return queued


@celery_app.task(
    name=service.GENERATE,
    bind=True,
    autoretry_for=(LLMUnavailableError,),
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=5,
)
def generate_task(self: Task, suggestion_id: str) -> str | None:
    """On the key of the person who asked for it (ADR-57)."""
    subject = uuid.UUID(suggestion_id)
    with session_scope() as db:
        asked = db.get(Suggestion, subject)
        if asked is None:
            return None
        llm = get_llm_client(asked.requested_by, asked.project_id)
        if llm is None:  # removed or refused since it was asked for
            state = ai_keys.state_for(db, asked.requested_by, asked.project_id)
            service.give_up(db, subject, state)
            return FAILED
        try:
            row = service.generate(db, subject, llm)
        except LLMRateLimitedError as error:
            db.rollback()
            come_back(self, error)
            service.give_up(db, subject, State.LIMITED)
            return FAILED
        return row.status if row else None
