"""Two-step sign-in (Parth — ADR-55, NFR-11; migration 0022).

:class:`TwoStep` is a person's authenticator app: the shared key, encrypted, and the last code
used, so that no code works twice. It counts from the moment the person proved the app works
(``confirmed_at``). :class:`TwoStepRecoveryCode` rows are the ten codes for a lost phone: hashed,
one use each.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TwoStep(TimestampMixin, Base):
    __tablename__ = "two_step"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    sealed_secret: Mapped[str] = mapped_column(Text)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The 30-second step of the last accepted code; only a later one is accepted.
    last_step: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))


class TwoStepRecoveryCode(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "two_step_recovery_codes"
    __table_args__ = (UniqueConstraint("user_id", "code_hash"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
