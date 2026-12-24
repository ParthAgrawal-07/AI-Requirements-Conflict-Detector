"""Alerts to other apps API (Parth — ADR-53, FR-69). All of it needs ``project.manage``.

======================================================  =======================================
``GET /projects/{p}/webhooks``                          the project's alerts, with how the last
                                                        message went
``POST /projects/{p}/webhooks``                         add one; the answer holds its signing
                                                        secret
``PATCH /webhooks/{w}``                                 rename, new address, other events, on/off
``DELETE /webhooks/{w}``                                remove it and its messages
``POST /webhooks/{w}/secret``                           a new signing secret; the old one ends
``POST /webhooks/{w}/test``                             send a test message now
``GET /webhooks/{w}/deliveries``                        the latest 50 messages
``POST /webhooks/{w}/deliveries/{d}/resend``            send one again
======================================================  =======================================
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.deps import DbSession, requires
from app.core.errors import NotFoundError
from app.core.rate_limit import RateLimiter, enforce, get_rate_limiter
from app.models import Project
from app.models.webhook import PENDING, Webhook, WebhookDelivery
from app.schemas.common import ErrorResponse
from app.services.access import AccessContext, Scope, register_scope_resolver
from app.webhooks import service
from app.webhooks.events import EVENTS
from app.webhooks.secrets import signing_secret

router = APIRouter(tags=["webhooks"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorResponse} for code in (400, 403, 404, 409)
}
Kind = Literal["json", "slack", "teams", "discord"]
Manager = Annotated[AccessContext, requires("project.manage")]
TESTS_PER_MINUTE = 10


class _Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("events", check_fields=False)
    @classmethod
    def _known(cls, value: list[str] | None) -> list[str] | None:
        unknown = sorted(set(value or ()) - set(EVENTS))
        if unknown:
            raise ValueError(f"Unknown events: {', '.join(unknown)}")
        return value


class WebhookCreate(_Fields):
    name: str = Field(min_length=1, max_length=80)
    kind: Kind
    url: str = Field(min_length=1, max_length=2000)
    events: list[str] = Field(min_length=1, max_length=len(EVENTS))


class WebhookUpdate(_Fields):
    name: str = Field(default="", min_length=1, max_length=80)
    url: str = Field(default="", min_length=1, max_length=2000)
    events: list[str] = Field(default_factory=list, min_length=1, max_length=len(EVENTS))
    active: bool = True


class DeliveryRead(BaseModel):
    id: uuid.UUID
    event: str
    title: str
    status: str  # pending, delivered or failed
    attempts: int
    response_status: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    next_attempt_at: datetime | None  # while it is pending


class WebhookRead(BaseModel):
    id: uuid.UUID
    name: str
    kind: Kind
    host: str  # never the address: whoever knows it can post there
    events: list[str]
    active: bool
    paused_reason: str | None
    created_at: datetime
    last_delivery: DeliveryRead | None


class WebhookCreated(WebhookRead):
    secret: str | None  # only for ``json``: the other apps do not check signatures


class Secret(BaseModel):
    secret: str


def _delivery(row: WebhookDelivery) -> DeliveryRead:
    return DeliveryRead(
        id=row.id,
        event=row.event,
        title=str(row.body.get("title", "")),
        status=row.status,
        attempts=row.attempts,
        response_status=row.response_status,
        error=row.last_error,
        created_at=row.created_at,
        finished_at=row.finished_at,
        next_attempt_at=row.next_attempt_at if row.status == PENDING else None,
    )


def _fields(view: service.View) -> dict[str, Any]:
    row = view.webhook
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "host": row.host,
        "events": row.events,
        "active": row.active,
        "paused_reason": row.paused_reason,
        "created_at": row.created_at,
        "last_delivery": _delivery(view.last) if view.last else None,
    }


def _get(db: Session, webhook_id: uuid.UUID) -> tuple[Webhook, Project]:
    webhook = db.get(Webhook, webhook_id)
    project = db.get(Project, webhook.project_id) if webhook else None
    if webhook is None or project is None:  # removed since the access check
        raise NotFoundError("Alert not found")
    return webhook, project


@router.get(
    "/projects/{project_id}/webhooks",
    response_model=list[WebhookRead],
    summary="The apps this project alerts",
    responses=_ERRORS,
)
def list_webhooks(project_id: uuid.UUID, ctx: Manager, db: DbSession) -> list[WebhookRead]:
    return [WebhookRead(**_fields(view)) for view in service.of_project(db, project_id)]


@router.post(
    "/projects/{project_id}/webhooks",
    status_code=status.HTTP_201_CREATED,
    response_model=WebhookCreated,
    summary="Alert another app about chosen events",
    responses=_ERRORS,
)
def create_webhook(
    project_id: uuid.UUID, body: WebhookCreate, ctx: Manager, db: DbSession
) -> WebhookCreated:
    project = db.get(Project, project_id)
    if project is None:  # cannot happen after the access check; defensive
        raise NotFoundError("Project not found")
    webhook = service.create(
        db, project, ctx.user, name=body.name, kind=body.kind, url=body.url, wanted=body.events
    )
    secret = signing_secret(webhook.id, webhook.secret_version) if body.kind == "json" else None
    return WebhookCreated(**_fields(service.View(webhook, None)), secret=secret)


@router.patch(
    "/webhooks/{webhook_id}",
    response_model=WebhookRead,
    summary="Change an alert, or switch it on or off",
    responses=_ERRORS,
)
def update_webhook(
    webhook_id: uuid.UUID, body: WebhookUpdate, ctx: Manager, db: DbSession
) -> WebhookRead:
    webhook, project = _get(db, webhook_id)
    changes = body.model_dump(exclude_unset=True)
    if changes:
        service.update(db, project, ctx.user, webhook, changes)
    return WebhookRead(**_fields(service.view(db, webhook)))


@router.delete(
    "/webhooks/{webhook_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stop alerting this app",
    responses=_ERRORS,
)
def delete_webhook(webhook_id: uuid.UUID, ctx: Manager, db: DbSession) -> None:
    webhook, project = _get(db, webhook_id)
    service.remove(db, project, ctx.user, webhook)


@router.post(
    "/webhooks/{webhook_id}/secret",
    response_model=Secret,
    summary="Replace the signing secret",
    responses=_ERRORS,
)
def replace_secret(webhook_id: uuid.UUID, ctx: Manager, db: DbSession) -> Secret:
    webhook, project = _get(db, webhook_id)
    return Secret(secret=service.new_secret(db, project, ctx.user, webhook))


@router.post(
    "/webhooks/{webhook_id}/test",
    response_model=DeliveryRead,
    summary="Send a test message now",
    responses={**_ERRORS, 429: {"model": ErrorResponse}},
)
def test_webhook(
    webhook_id: uuid.UUID,
    ctx: Manager,
    db: DbSession,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> DeliveryRead:
    enforce(limiter, f"webhook-test:{ctx.user.id}", limit=TESTS_PER_MINUTE, window_seconds=60)
    webhook, project = _get(db, webhook_id)
    return _delivery(service.send_test(db, project, ctx.user, webhook))


@router.get(
    "/webhooks/{webhook_id}/deliveries",
    response_model=list[DeliveryRead],
    summary="The latest messages to this app",
    responses=_ERRORS,
)
def list_deliveries(webhook_id: uuid.UUID, ctx: Manager, db: DbSession) -> list[DeliveryRead]:
    return [_delivery(row) for row in service.deliveries(db, webhook_id)]


@router.post(
    "/webhooks/{webhook_id}/deliveries/{delivery_id}/resend",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DeliveryRead,
    summary="Send a message again",
    responses=_ERRORS,
)
def resend_delivery(
    webhook_id: uuid.UUID, delivery_id: uuid.UUID, ctx: Manager, db: DbSession
) -> DeliveryRead:
    webhook, _ = _get(db, webhook_id)
    return _delivery(service.resend(db, webhook, delivery_id))


def _webhook_scope(db: Session, webhook_id: uuid.UUID) -> Scope | None:
    webhook = db.get(Webhook, webhook_id)
    project = db.get(Project, webhook.project_id) if webhook else None
    return None if project is None else Scope(project.workspace_id, project.id)


register_scope_resolver("webhook_id", _webhook_scope)
