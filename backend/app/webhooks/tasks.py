"""Webhook tasks (ADR-53), started by Celery beat on the default queue."""

from app.core.celery_app import celery_app
from app.core.database import session_scope
from app.webhooks import delivery


@celery_app.task(name="webhooks.deliver", ignore_result=True)
def deliver_task() -> int:
    with session_scope() as db:
        return delivery.deliver_due(db)


@celery_app.task(name="webhooks.forget_old", ignore_result=True)
def forget_old_task() -> int:
    with session_scope() as db:
        return delivery.forget_old(db)
