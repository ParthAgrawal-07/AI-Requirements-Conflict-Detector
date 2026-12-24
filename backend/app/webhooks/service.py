"""Setting up a project's webhooks (ADR-53). Managers only (``project.manage``), every change
audited with ids, the kind and the host, never the address itself."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import AuditAction, AuditLog, Project, User
from app.models.webhook import DELIVERED, FAILED, PENDING, Webhook, WebhookDelivery
from app.notifications.service import Subject
from app.webhooks import delivery, events, secrets
from app.webhooks.sender import AddressError, Message, check_url, send

MAX_PER_PROJECT = 10
SHOWN = 50


@dataclass(frozen=True)
class View:
    webhook: Webhook
    last: WebhookDelivery | None


def of_project(db: Session, project_id: uuid.UUID) -> list[View]:
    last = (
        select(WebhookDelivery.id)
        .where(WebhookDelivery.webhook_id == Webhook.id, WebhookDelivery.attempts > 0)
        .order_by(func.coalesce(WebhookDelivery.finished_at, WebhookDelivery.updated_at).desc())
        .limit(1)
        .correlate(Webhook)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Webhook, WebhookDelivery)
        .outerjoin(WebhookDelivery, WebhookDelivery.id == last)
        .where(Webhook.project_id == project_id)
        .order_by(Webhook.created_at, Webhook.id)
    )
    return [View(webhook, newest) for webhook, newest in rows]


def view(db: Session, webhook: Webhook) -> View:
    return next(v for v in of_project(db, webhook.project_id) if v.webhook.id == webhook.id)


def create(
    db: Session, project: Project, actor: User, *, name: str, kind: str, url: str, wanted: list[str]
) -> Webhook:
    db.refresh(project, with_for_update=True)  # two people at once cannot pass the limit
    count = db.scalar(select(func.count(Webhook.id)).where(Webhook.project_id == project.id)) or 0
    if count >= MAX_PER_PROJECT:
        raise ConflictError(
            f"A project can alert {MAX_PER_PROJECT} apps at most. Remove one first.",
            code="too_many_webhooks",
        )
    webhook = Webhook(
        project_id=project.id, name=name, kind=kind, events=_ordered(wanted), created_by=actor.id
    )
    _set_url(webhook, url)
    db.add(webhook)
    db.flush()
    _audit(db, project, actor, AuditAction.WEBHOOK_CREATED, webhook)
    db.commit()
    return webhook


def update(
    db: Session, project: Project, actor: User, webhook: Webhook, changes: dict[str, Any]
) -> Webhook:
    db.refresh(webhook, with_for_update=True)
    if "url" in changes:
        _set_url(webhook, changes["url"])
    if "name" in changes:
        webhook.name = changes["name"]
    if "events" in changes:
        webhook.events = _ordered(changes["events"])
    if "active" in changes and changes["active"] != webhook.active:
        webhook.active = changes["active"]
        if not webhook.active:
            delivery.drop_pending(db, webhook.id)
    if webhook.active:
        webhook.failures, webhook.paused_reason = 0, None
    _audit(db, project, actor, AuditAction.WEBHOOK_UPDATED, webhook, fields=sorted(changes))
    db.commit()
    return webhook


def remove(db: Session, project: Project, actor: User, webhook: Webhook) -> None:
    _audit(db, project, actor, AuditAction.WEBHOOK_DELETED, webhook)
    db.delete(webhook)
    db.commit()


def new_secret(db: Session, project: Project, actor: User, webhook: Webhook) -> str:
    """The old secret stops working at once."""
    db.refresh(webhook, with_for_update=True)
    webhook.secret_version += 1
    _audit(db, project, actor, AuditAction.WEBHOOK_UPDATED, webhook, fields=["secret"])
    db.commit()
    return secrets.signing_secret(webhook.id, webhook.secret_version)


def send_test(db: Session, project: Project, actor: User, webhook: Webhook) -> WebhookDelivery:
    """Send a message now and say how it went. It never switches the webhook off."""
    event_id, now = uuid.uuid4(), datetime.now(UTC)
    subject = Subject(
        type="project",
        id=project.id,
        key=project.name,
        title=f"This is a test. {webhook.name} now gets alerts from this project.",
        url=f"/w/{project.workspace_id}/p/{project.id}",
    )
    row = WebhookDelivery(
        webhook_id=webhook.id,
        event_id=event_id,
        event=events.TEST,
        body=events.message(project, events.TEST, event_id, subject, actor, {}),
        created_at=now,
        next_attempt_at=now + delivery.LEASE,  # the worker leaves it alone meanwhile
    )
    db.add(row)
    db.flush()
    message = Message(
        webhook_id=webhook.id,
        secret_version=webhook.secret_version,
        kind=webhook.kind,
        url=secrets.unseal(webhook.sealed_url),
        event_id=event_id,
        body=row.body,
    )
    db.commit()  # no transaction is open while the other app thinks
    result = send(message)
    row.attempts = 1
    row.response_status, row.last_error = result.status, result.error
    row.status = DELIVERED if result.ok else FAILED
    row.finished_at = datetime.now(UTC)
    db.commit()
    return row


def deliveries(db: Session, webhook_id: uuid.UUID) -> list[WebhookDelivery]:
    return list(
        db.scalars(
            select(WebhookDelivery)
            .where(WebhookDelivery.webhook_id == webhook_id)
            .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id)
            .limit(SHOWN)
        )
    )


def resend(db: Session, webhook: Webhook, delivery_id: uuid.UUID) -> WebhookDelivery:
    row = db.scalar(
        select(WebhookDelivery)
        .where(WebhookDelivery.id == delivery_id, WebhookDelivery.webhook_id == webhook.id)
        .with_for_update()
    )
    if row is None:
        raise NotFoundError("Message not found")
    if not webhook.active:
        raise ConflictError("Switch the alert on first", code="webhook_off")
    if row.status == PENDING:
        raise ConflictError("This message is still being sent", code="still_sending")
    row.status, row.attempts, row.finished_at = PENDING, 0, None
    row.next_attempt_at = datetime.now(UTC)
    db.commit()
    return row


def _set_url(webhook: Webhook, url: str) -> None:
    try:
        parts = check_url(url)
    except AddressError as error:
        raise BadRequestError(str(error), code="bad_address") from None
    webhook.sealed_url, webhook.host = secrets.seal(url), (parts.hostname or "")[:255]


def _ordered(wanted: list[str]) -> list[str]:
    return [event for event in events.EVENTS if event in wanted]


def _audit(
    db: Session,
    project: Project,
    actor: User,
    action: AuditAction,
    webhook: Webhook,
    **details: object,
) -> None:
    db.add(
        AuditLog(
            workspace_id=project.workspace_id,
            actor_id=actor.id,
            action=action,
            details={
                "project_id": str(project.id),
                "webhook_id": str(webhook.id),
                "kind": webhook.kind,
                "host": webhook.host,
                **details,
            },
        )
    )
