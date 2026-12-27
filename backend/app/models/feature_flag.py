"""Feature switches somebody has set (Parth — NFR-08, ADR-67). ``app/services/flags.py`` names the
flags that exist and what each is without a row here."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FeatureFlag(Base):
    __tablename__ = "feature_flags"
    __table_args__ = (CheckConstraint("percent BETWEEN 0 AND 100", name="percent_range"),)

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    percent: Mapped[int]  # of the workspaces: 0 is off, 100 is on
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
