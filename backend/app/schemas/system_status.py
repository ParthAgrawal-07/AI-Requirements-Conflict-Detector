"""System status schemas (Parth — NFR-08, ADR-40)."""

from datetime import datetime

from pydantic import BaseModel

from app.services.system_status import Component, State


class ComponentRead(BaseModel):
    component: Component
    state: State
    detail: str | None  # one sentence for people, or the model in use
    reported_at: datetime | None  # when it was last seen working or failing


class SystemStatusRead(BaseModel):
    checked_at: datetime
    components: list[ComponentRead]
