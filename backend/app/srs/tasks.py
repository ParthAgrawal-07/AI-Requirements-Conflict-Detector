"""Updated-SRS tasks (Bansil — US-61, NFR-38).

Each runs on the key of the person who asked (ADR-57). They run on the ``suggestions`` queue (task names ``suggestions.srs_*``), next to AI suggestions,
so writing an SRS never delays findings or the map. Without a working key the sections get
their template text — the draft is never left waiting.
"""

import logging
import uuid

from celery import Task

from app.classification.llm_client import LLMRateLimitedError, get_llm_client
from app.classification.own_key import come_back
from app.core.celery_app import celery_app
from app.core.database import session_scope
from app.models import SrsDocument
from app.srs import generator, service

logger = logging.getLogger(__name__)


@celery_app.task(name=generator.GENERATE, bind=True)
def generate_task(self: Task, srs_id: str) -> str | None:
    subject = uuid.UUID(srs_id)
    with session_scope() as db:
        found = db.get(SrsDocument, subject)
        llm = get_llm_client(found.created_by, found.project_id) if found else None
        try:
            document = generator.generate(db, subject, llm, patient=True)
        except LLMRateLimitedError as error:
            come_back(self, error)
            document = generator.generate(db, subject, llm)
        return document.status if document else None


@celery_app.task(name=generator.REGENERATE, bind=True)
def regenerate_task(self: Task, srs_id: str, key: str, asked_by: str | None = None) -> str | None:
    subject = uuid.UUID(srs_id)
    with session_scope() as db:
        found = db.get(SrsDocument, subject)
        llm = None
        if found is not None and asked_by is not None:
            llm = get_llm_client(uuid.UUID(asked_by), found.project_id)
        try:
            section = service.regenerate(db, subject, key, llm, patient=True)
        except LLMRateLimitedError as error:
            db.rollback()
            come_back(self, error)
            section = service.regenerate(db, subject, key, llm)
        return section.status if section else None
