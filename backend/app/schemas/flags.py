"""Feature switch schemas (Parth — ADR-67)."""

from datetime import datetime

from pydantic import BaseModel, Field


class FlagRead(BaseModel):
    name: str
    title: str
    about: str
    percent: int = Field(description="Share of the workspaces it is on for; 0 is off, 100 is on")
    shared_out: bool = Field(description="Whether anything between 0 and 100 can be set")
    updated_at: datetime | None = Field(description="Null while nobody has touched it")
    updated_by: str | None


class FlagChange(BaseModel):
    percent: int = Field(ge=0, le=100)
