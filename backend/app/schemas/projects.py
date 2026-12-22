"""Project schemas (Parth — US-24, FR-47)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.classification.redaction import MAX_TERMS
from app.models import Project
from app.models.enums import ProjectStatus
from app.schemas.auth import RoleRef


def _clean_name(value: str) -> str:
    """Trim, and refuse a blank name. Trimming here means create and update store the same form."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Name must not be blank")
    return cleaned


class ProjectSettings(BaseModel):
    """The tunable settings of a project (FR-47). All optional; unset means "database default".

    Unknown fields are rejected (422), notably ``status``: a project becomes active by confirming
    its context (US-60), never by sending a flag, and a silently ignored field would hide that.
    """

    model_config = ConfigDict(extra="forbid")

    similarity_threshold: float | None = Field(default=None, ge=0, le=1)
    confidence_threshold: float | None = Field(default=None, ge=0, le=1)
    llm_budget_monthly_calls: int | None = Field(default=None, ge=0, le=1_000_000)
    required_approvals: int | None = Field(default=None, ge=1, le=3)
    chat_detection_enabled: bool | None = None
    # ADR-42: what may be sent to an AI provider, and how long uploaded files are kept.
    ai_external_enabled: bool | None = None
    ai_providers: list[Literal["gemini", "groq"]] | None = Field(default=None, max_length=2)
    ai_redaction_enabled: bool | None = None
    ai_redacted_terms: list[Annotated[str, Field(min_length=2, max_length=100)]] | None = Field(
        default=None, max_length=MAX_TERMS
    )
    document_retention_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("ai_redacted_terms")
    @classmethod
    def _terms(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        terms = list(dict.fromkeys(term.strip() for term in value))
        if any(len(term) < 2 for term in terms):
            raise ValueError("a term needs at least two characters")
        return terms


class ProjectCreate(ProjectSettings):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)


class ProjectUpdate(ProjectSettings):
    """Partial update: send only the fields to change. ``null`` clears ``description``, allows every
    AI provider (``ai_providers``) and keeps files (``document_retention_days``)."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @model_validator(mode="after")
    def _no_other_nulls(self) -> "ProjectUpdate":
        may_be_null = {"description", "ai_providers", "document_retention_days"}
        for field in self.model_fields_set - may_be_null:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str | None
    status: ProjectStatus
    context_version: int
    # False while the project is in Setup: no analysis, composer or change requests (FR-103).
    analysis_enabled: bool
    similarity_threshold: float
    confidence_threshold: float
    llm_budget_monthly_calls: int
    required_approvals: int
    chat_detection_enabled: bool
    ai_external_enabled: bool
    ai_providers: list[str] | None
    ai_redaction_enabled: bool
    ai_redacted_terms: list[str]
    document_retention_days: int | None
    created_at: datetime

    @classmethod
    def from_model(cls, project: Project) -> "ProjectRead":
        return cls(
            id=project.id,
            workspace_id=project.workspace_id,
            name=project.name,
            description=project.description,
            status=project.status,
            context_version=project.context_version,
            analysis_enabled=project.status is ProjectStatus.ACTIVE,
            similarity_threshold=project.similarity_threshold,
            confidence_threshold=project.confidence_threshold,
            llm_budget_monthly_calls=project.llm_budget_monthly_calls,
            required_approvals=project.required_approvals,
            chat_detection_enabled=project.chat_detection_enabled,
            ai_external_enabled=project.ai_external_enabled,
            ai_providers=project.ai_providers,
            ai_redaction_enabled=project.ai_redaction_enabled,
            ai_redacted_terms=project.ai_redacted_terms,
            document_retention_days=project.document_retention_days,
            created_at=project.created_at,
        )


class ProjectMemberUpdate(BaseModel):
    """``PUT /projects/{p}/members/{u}``: the project-level role, or null for the workspace role."""

    role_override_id: uuid.UUID | None = None


class ProjectMemberRead(BaseModel):
    user_id: uuid.UUID
    full_name: str
    role_override: RoleRef | None
    added_at: datetime
