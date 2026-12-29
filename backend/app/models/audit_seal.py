"""Seals over the audit trail (Parth — FR-36, NFR-13, ADR-70; migration 0028).

One row covers every ``audit_log`` entry after the previous seal's ``until`` and up to its own. Like
the trail itself, the table refuses UPDATE, DELETE and TRUNCATE. ``app.services.audit_seals`` writes
and checks them.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin


class AuditSeal(CreatedAtMixin, Base):
    __tablename__ = "audit_seals"

    number: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # 1, 2, 3…
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), unique=True)
    entries: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(String(64))
    key_id: Mapped[str] = mapped_column(String(16))  # which secret it was made with, not the secret
