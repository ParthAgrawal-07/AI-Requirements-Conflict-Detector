"""What a project allows an external AI provider to see (Parth — NFR-14, ADR-42).

Read from the project for **every** call and enforced in one place, ``LLMClient``: switching
external AI off stops the next call, whatever feature makes it. With it off the project is local
only: extraction, the similarity model and the rules run on our own servers, nothing is sent out.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

PROVIDERS = ("gemini", "groq")
OWN_KEY_PROVIDER = "groq"  # what people's own keys are for (ADR-57)


@dataclass(frozen=True)
class AIPolicy:
    external: bool = True
    providers: frozenset[str] = frozenset(PROVIDERS)
    redact: bool = True
    terms: tuple[str, ...] = ()


PolicySource = Callable[[uuid.UUID | None], AIPolicy]


def policy_of(db: Session, project_id: uuid.UUID | None) -> AIPolicy:
    from app.models import Project

    project = db.get(Project, project_id) if project_id is not None else None
    if project is None:  # a call outside any project, e.g. drafting a brief before one exists
        return AIPolicy()
    allowed = PROVIDERS if project.ai_providers is None else project.ai_providers
    return AIPolicy(
        external=project.ai_external_enabled,
        providers=frozenset(allowed),
        redact=project.ai_redaction_enabled,
        terms=tuple(project.ai_redacted_terms),
    )


def load_policy(project_id: uuid.UUID | None) -> AIPolicy:
    """The stored policy, in a session of its own. If it cannot be read the call fails: nothing is
    sent on a guess."""
    if project_id is None:
        return AIPolicy()
    from app.core.database import session_scope

    with session_scope() as db:
        return policy_of(db, project_id)


def external_ai_allowed(db: Session, project_id: uuid.UUID) -> bool:
    policy = policy_of(db, project_id)
    return policy.external and OWN_KEY_PROVIDER in policy.providers
