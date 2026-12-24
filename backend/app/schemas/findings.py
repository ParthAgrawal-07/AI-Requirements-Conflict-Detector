"""Finding schemas (Keval with Abhijeet — US-07; Parth — US-10 review). AI output is labelled
``source = "AI"``; after a human review the AI's own category stays visible as ``ai_category``
(FR-20)."""

import uuid
from datetime import date, datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from app.classification.reliability import Reliability, measured, rule_checks
from app.models import (
    Clarification,
    FindingCategory,
    FindingReview,
    FindingStatus,
    RequirementOrigin,
    RequirementState,
    Severity,
)
from app.search.rule_checker import RULES
from app.services.findings import FindingView
from app.services.review_state import ReviewAction

SeveritySource = Literal["system", "person", "reviewer"]


class FindingRequirement(BaseModel):
    """A requirement the finding is about, with where it came from (US-07)."""

    id: uuid.UUID
    label: str | None  # printed ID
    body: str
    state: RequirementState
    is_protected: bool
    origin: RequirementOrigin
    section_heading: str | None  # the source section of an extracted requirement
    location: str | None
    document_id: uuid.UUID | None
    origin_message_id: uuid.UUID | None  # the post a posted requirement came from


class ClarificationRead(BaseModel):
    """A finding's clarification question (US-09) — AI-written, answered by a person (FR-23)."""

    id: uuid.UUID
    finding_id: uuid.UUID
    source: Literal["AI"] = "AI"
    question: str
    addressed_to: str | None  # "owner" or "stakeholders"
    answered: bool
    resolution: str | None
    resolved_by: uuid.UUID | None
    resolved_at: datetime | None
    message_id: uuid.UUID | None  # the thread reply it was posted as
    prompt_version: str | None
    llm_model: str | None
    created_at: datetime

    @classmethod
    def from_model(cls, row: Clarification) -> "ClarificationRead":
        return cls(
            id=row.id,
            finding_id=row.finding_id,
            question=row.question,
            addressed_to=row.addressed_to,
            answered=row.resolved_at is not None,
            resolution=row.resolution,
            resolved_by=row.resolved_by,
            resolved_at=row.resolved_at,
            message_id=row.message_id,
            prompt_version=row.prompt_version,
            llm_model=row.llm_model,
            created_at=row.created_at,
        )


class EvidenceSpan(BaseModel):
    requirement_id: uuid.UUID
    label: str
    quote: str
    start: int  # character offsets into that requirement's ``body``
    end: int


class ReliabilityRead(BaseModel):
    """How often AI findings like this one were right when measured (NFR-21, ADR-43)."""

    right: int
    findings: int
    percent: int
    low_percent: int  # the 95% interval: wide when few findings were measured
    high_percent: int
    dataset: str

    @classmethod
    def of(cls, found: Reliability | None) -> "ReliabilityRead | None":
        if found is None:
            return None
        low, high = found.range_percent
        return cls(
            right=found.right,
            findings=found.findings,
            percent=found.percent,
            low_percent=low,
            high_percent=high,
            dataset=found.dataset,
        )


class FindingRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    # Who found it (ADR-25): the analysis, a rule check (S5) or a person's concern (US-56).
    source: Literal["AI", "Rule", "Person"] = "AI"
    raised_by: uuid.UUID | None = None  # for a concern
    external_ref: str | None = None  # what the concern cites, e.g. "Contract §7.2"
    ai_miss: bool = False  # a concern neither the AI nor a rule had found (NFR-37)
    rule_id: str | None = None  # the rule check that fired, for a Rule finding (US-58)
    category: FindingCategory
    status: FindingStatus
    severity: Severity | None
    # US-08: who set the severity in force (system, person, reviewer), what the system proposed
    # (kept after an override) and why. Severity is "how bad"; confidence is "how sure".
    severity_source: SeveritySource | None = None
    severity_proposed: Severity | None = None
    severity_reason: str | None = None
    severity_set_at: datetime | None = None
    # The model's own score, not a chance of being right: see ``reliability`` (ADR-43).
    confidence: float
    confidence_percent: int
    # Below the project's confidence threshold: "low confidence — recommend manual review".
    low_confidence: bool
    # Measured for this model, prompt version and AI category, or for the rule checks; null when
    # nobody measured it, and for a person's concern.
    reliability: ReliabilityRead | None = None
    # What rule checks say about the same pair when they find the same conflict (ADR-44).
    rules_agreeing: list[str] = []
    explanation: str
    evidence_spans: list[EvidenceSpan]
    requirements: list[FindingRequirement]
    dependency_direction: str | None = None
    vague_terms: list[str] = []
    missing_information: list[str] = []
    context_version: int | None
    prompt_version: str | None
    llm_model: str | None = None  # "<provider>/<model>" that produced it (ADR-31)
    analysis_run_id: uuid.UUID | None
    created_at: datetime
    # US-10: the category the model gave (unchanged by a reclassification) and the last review.
    ai_category: FindingCategory | None = None
    merged_into_id: uuid.UUID | None = None
    reviewed_by: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    reviewer_id: uuid.UUID | None = None  # who should decide it, and by when (ADR-46)
    review_due_on: date | None = None
    # US-09: the question, once generated. US-10: "resolved" = accepted and its question answered.
    clarification: ClarificationRead | None = None
    resolved: bool = False

    @classmethod
    def from_view(cls, view: FindingView) -> "FindingRead":
        finding = view.finding
        output: dict[str, Any] = finding.original_ai_output or {}
        ai_category = _category(output.get("category"))
        return cls(
            id=finding.id,
            project_id=finding.project_id,
            source=SOURCE_LABELS.get(finding.source, "AI"),
            raised_by=finding.raised_by,
            external_ref=finding.external_ref,
            ai_miss=finding.ai_miss,
            rule_id=finding.rule_id,
            category=finding.category,
            status=finding.status,
            severity=finding.severity,
            severity_source=cast(SeveritySource | None, finding.severity_source),
            severity_proposed=Severity(finding.severity_proposed)
            if finding.severity_proposed
            else None,
            severity_reason=finding.severity_reason,
            severity_set_at=finding.severity_set_at,
            confidence=finding.confidence,
            confidence_percent=round(finding.confidence * 100),
            low_confidence=view.low_confidence,
            reliability=ReliabilityRead.of(_measured(view, ai_category or finding.category)),
            rules_agreeing=[RULES[rule] for rule in view.rules_agreeing if rule in RULES],
            explanation=finding.explanation or finding.rationale,
            evidence_spans=[EvidenceSpan.model_validate(s) for s in finding.evidence_spans or []],
            requirements=[
                FindingRequirement(
                    id=r.id,
                    label=r.source_req_id,
                    body=r.body,
                    state=r.state,
                    is_protected=r.is_protected,
                    origin=r.origin,
                    section_heading=r.section_heading,
                    location=r.location,
                    document_id=r.document_id,
                    origin_message_id=r.origin_message_id,
                )
                for r in view.requirements
            ],
            dependency_direction=output.get("dependency_direction"),
            vague_terms=list(output.get("vague_terms") or []),
            missing_information=list(output.get("missing_information") or []),
            context_version=finding.context_version,
            prompt_version=finding.prompt_version,
            llm_model=finding.llm_model,
            analysis_run_id=finding.analysis_run_id,
            created_at=finding.created_at,
            ai_category=ai_category,
            merged_into_id=finding.merged_into_id,
            reviewed_by=finding.reviewed_by,
            reviewed_at=finding.reviewed_at,
            reviewer_id=finding.reviewer_id,
            review_due_on=finding.review_due_on,
            clarification=(
                ClarificationRead.from_model(finding.clarification)
                if finding.clarification is not None
                else None
            ),
            resolved=finding.status is FindingStatus.CONFIRMED
            and finding.clarification is not None
            and finding.clarification.resolved_at is not None,
        )


SOURCE_LABELS: dict[str, Literal["AI", "Rule", "Person"]] = {
    "ai": "AI",
    "rule": "Rule",
    "person": "Person",
}


def _measured(view: FindingView, category: FindingCategory) -> Reliability | None:
    finding = view.finding
    if finding.source == "rule":
        return rule_checks()
    if finding.source != "ai":
        return None
    return measured(
        finding.llm_model,
        finding.prompt_version,
        category.value,
        rule_agrees=bool(view.rules_agreeing),
    )


def _category(value: object) -> FindingCategory | None:
    try:
        return FindingCategory(str(value))
    except ValueError:  # "None" or a value from an older prompt
        return None


class ReviewRequest(BaseModel):
    """``POST /findings/{id}/review`` (US-10)."""

    model_config = ConfigDict(extra="forbid")

    action: ReviewAction
    reason: str | None = Field(default=None, max_length=2000)  # required to dismiss
    category: FindingCategory | None = None  # reclassify
    merge_into: uuid.UUID | None = None  # merge


class FindingReviewRead(BaseModel):
    id: uuid.UUID
    action: ReviewAction
    actor_id: uuid.UUID
    from_status: FindingStatus
    to_status: FindingStatus
    from_category: FindingCategory
    to_category: FindingCategory
    reason: str | None
    merged_into_id: uuid.UUID | None
    created_at: datetime

    @classmethod
    def from_model(cls, row: FindingReview) -> "FindingReviewRead":
        return cls(
            id=row.id,
            action=cast(ReviewAction, row.action),  # the CHECK constraint keeps it in range
            actor_id=row.actor_id,
            from_status=row.from_status,
            to_status=row.to_status,
            from_category=row.from_category,
            to_category=row.to_category,
            reason=row.reason,
            merged_into_id=row.merged_into_id,
            created_at=row.created_at,
        )
