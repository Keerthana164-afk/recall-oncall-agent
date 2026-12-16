from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.incident import (
    EvidenceType,
    FixAttemptStatus,
    InvestigationStatus,
    TimelineActorType,
)
from app.schemas.feedback import FeedbackRead
from app.schemas.incident import normalize_datetime, require_non_blank


class InvestigationCreate(BaseModel):
    status: InvestigationStatus = InvestigationStatus.ACTIVE
    ai_summary: str | None = None
    ai_hypotheses: list[str] = Field(default_factory=list)
    completed_at: datetime | None = None

    @field_validator("ai_hypotheses")
    @classmethod
    def validate_hypotheses(cls, values: list[str]) -> list[str]:
        return [require_non_blank(value) for value in values]

    @field_validator("ai_summary", mode="before")
    @classmethod
    def normalize_summary(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("completed_at")
    @classmethod
    def normalize_completed_at(cls, value: datetime | None) -> datetime | None:
        return normalize_datetime(value)

    @model_validator(mode="after")
    def validate_completion(self) -> "InvestigationCreate":
        if self.completed_at is not None and self.status != InvestigationStatus.COMPLETED:
            raise ValueError("completed_at requires completed status.")
        return self


class EvidenceReferenceCreate(BaseModel):
    evidence_type: EvidenceType
    source_incident_id: UUID | None = None
    reference_uri: str | None = Field(default=None, max_length=2048)
    title: str = Field(min_length=1, max_length=300)
    excerpt: str | None = None
    relevance_reason: str | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("reference_uri", mode="before")
    @classmethod
    def normalize_uri(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def require_source_reference(self) -> "EvidenceReferenceCreate":
        if self.source_incident_id is None and self.reference_uri is None:
            raise ValueError("Provide a source incident or reference URI.")
        if (
            self.evidence_type == EvidenceType.HISTORICAL_INCIDENT
            and self.source_incident_id is None
        ):
            raise ValueError("Historical incident evidence requires a source incident.")
        return self


class FixAttemptCreate(BaseModel):
    attempt_number: int = Field(ge=1)
    proposed_fix: str = Field(min_length=1)
    status: FixAttemptStatus
    outcome: str = Field(min_length=1)
    performed_by: str = Field(min_length=1, max_length=200)
    attempted_at: datetime | None = None

    @field_validator("proposed_fix", "outcome", "performed_by")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("attempted_at")
    @classmethod
    def normalize_attempted_at(cls, value: datetime | None) -> datetime | None:
        return normalize_datetime(value)


class TimelineEventCreate(BaseModel):
    investigation_id: UUID | None = None
    event_type: str = Field(min_length=1, max_length=100)
    actor_type: TimelineActorType
    actor: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1)
    event_data: dict[str, object] = Field(default_factory=dict)
    created_at: datetime | None = None

    @field_validator("event_type", "actor", "message")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("created_at")
    @classmethod
    def normalize_created_at(cls, value: datetime | None) -> datetime | None:
        return normalize_datetime(value)


class EvidenceReferenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investigation_id: UUID
    evidence_type: EvidenceType
    source_incident_id: UUID | None
    reference_uri: str | None
    title: str
    excerpt: str | None
    relevance_reason: str | None
    created_at: datetime


class FixAttemptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investigation_id: UUID
    attempt_number: int
    proposed_fix: str
    status: FixAttemptStatus
    outcome: str
    performed_by: str
    attempted_at: datetime


class TimelineEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    incident_id: UUID
    investigation_id: UUID | None
    event_type: str
    actor_type: TimelineActorType
    actor: str
    message: str
    event_data: dict[str, object]
    created_at: datetime


class InvestigationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    incident_id: UUID
    status: InvestigationStatus
    ai_summary: str | None
    ai_hypotheses: list[str]
    created_at: datetime
    completed_at: datetime | None
    evidence_references: list[EvidenceReferenceRead]
    fix_attempts: list[FixAttemptRead]
    feedback: list["FeedbackRead"]
    timeline_events: list[TimelineEventRead]
InvestigationRead.model_rebuild()
