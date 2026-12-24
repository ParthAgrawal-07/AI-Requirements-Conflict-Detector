"""A person's own Groq key (Parth — NFR-12, NFR-14, ADR-57; migration 0024).

``sealed_key`` is encrypted (``app.core.sealing``) and leaves this table only to call Groq: no
route, log, export or audit entry carries it. ``problem`` is why Groq does not take it, until it is
replaced or tested again; ``limited_until`` is when Groq said the account may call again.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

REJECTED, BLOCKED, NO_MODEL = "rejected", "blocked", "no_model"
PROBLEMS = (REJECTED, BLOCKED, NO_MODEL)
_PROBLEM_LIST = ", ".join(f"'{p}'" for p in PROBLEMS)


class UserAIKey(Base):
    __tablename__ = "user_ai_keys"
    __table_args__ = (
        CheckConstraint(
            f"problem IS NULL OR problem IN ({_PROBLEM_LIST})",
            name="problem_values",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    sealed_key: Mapped[str] = mapped_column(Text)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    problem: Mapped[str | None] = mapped_column(String(16))
    limited_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
