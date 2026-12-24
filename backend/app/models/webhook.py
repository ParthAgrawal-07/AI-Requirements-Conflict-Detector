"""Alerts to other apps (Parth — ADR-53, FR-69; migration 0021).

A :class:`Webhook` is one address outside CohereSpace that a project tells about some of its
events. A :class:`WebhookDelivery` is one message to it, written in the transaction of the event it
announces, so nothing is announced that did not happen and nothing that happened is forgotten.
Like notifications, a message holds ids, printed keys, names and counts, never requirement or
message text (CR-04).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

JSON, SLACK, TEAMS, DISCORD = "json", "slack", "teams", "discord"
KINDS = (JSON, SLACK, TEAMS, DISCORD)

PENDING, DELIVERED, FAILED = "pending", "delivered", "failed"


class Webhook(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "webhooks"
    __table_args__ = (
        CheckConstraint("kind IN ('json', 'slack', 'teams', 'discord')", name="kind_values"),
        Index("ix_webhooks_project_id", "project_id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16))
    # Whoever knows a Slack or Teams address can post there: it is stored encrypted, and people see
    # the host only.
    sealed_url: Mapped[str] = mapped_column(Text)
    host: Mapped[str] = mapped_column(String(255))
    events: Mapped[list[str]] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # The signing secret is derived from this number and a server key; it is not in the database.
    secret_version: Mapped[int] = mapped_column(default=1, server_default=text("1"))
    # Messages given up in a row. Too many switch it off, with the reason for the people who see it.
    failures: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    paused_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class WebhookDelivery(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'delivered', 'failed')", name="status_values"),
        # Asking twice to announce the same thing is one message.
        UniqueConstraint("webhook_id", "event_id"),
        Index("ix_webhook_deliveries_webhook_id_created_at", "webhook_id", "created_at"),
        Index(
            "ix_webhook_deliveries_due",
            "next_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    webhook_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("webhooks.id", ondelete="CASCADE"))
    event_id: Mapped[uuid.UUID]  # the same for every receiver and every attempt
    event: Mapped[str] = mapped_column(String(64))
    body: Mapped[dict[str, Any]] = mapped_column(JSONB)

    status: Mapped[str] = mapped_column(String(16), default=PENDING, server_default=PENDING)
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    response_status: Mapped[int | None]
    last_error: Mapped[str | None] = mapped_column(Text)  # our words, never the receiver's
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
