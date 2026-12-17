from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.incident import FeedbackType, IncidentStatus
from app.schemas.incident import require_non_blank
from app.services.provider_interface import InvestigationResponse


class FeedbackCreate(BaseModel):
    fix_attempt_id: UUID | None = None
    feedback_type: FeedbackType
    confirmed_root_cause: str | None = None
    time_to_resolve_minutes: int | None = Field(default=None, ge=0)
    comments: str = Field(min_length=1)
    confirmed_by: str = Field(min_length=1, max_length=200)

    @field_validator("comments", "confirmed_by")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("confirmed_root_cause")
    @classmethod
    def normalize_root_cause(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @model_validator(mode="after")
    def validate_confirmation(self) -> "FeedbackCreate":
        if (
            self.feedback_type == FeedbackType.ROOT_CAUSE_CONFIRMED
            and self.confirmed_root_cause is None
        ):
            raise ValueError("Confirmed root cause feedback requires a root cause.")
        if (
            self.feedback_type in {FeedbackType.FIX_SUCCEEDED, FeedbackType.FIX_FAILED}
            and self.fix_attempt_id is None
        ):
            raise ValueError("Fix outcome feedback requires a fix attempt.")
        return self


class FeedbackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investigation_id: UUID
    fix_attempt_id: UUID | None
    feedback_type: FeedbackType
    confirmed_root_cause: str | None
    time_to_resolve_minutes: int | None
    comments: str
    confirmed_by: str
    created_at: datetime


class FixWorkedRequest(BaseModel):
    submission_id: UUID
    investigation_id: UUID | None = None
    attempted_fix: str = Field(min_length=1)
    successful_resolution: str = Field(min_length=1)
    confirmed_root_cause: str = Field(min_length=1)
    time_to_resolve_minutes: int = Field(ge=0)
    engineer_notes: str = ""
    confirmed_by: str = Field(min_length=1, max_length=200)

    @field_validator(
        "attempted_fix", "successful_resolution", "confirmed_root_cause",
        "confirmed_by",
    )
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("engineer_notes", mode="before")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str:
        return value.strip() if isinstance(value, str) else ""


class FixFailedRequest(BaseModel):
    submission_id: UUID
    investigation_id: UUID | None = None
    attempted_fix: str = Field(min_length=1)
    reason_for_failure: str = Field(min_length=1)
    additional_observations: str = ""
    performed_by: str = Field(min_length=1, max_length=200)

    @field_validator("attempted_fix", "reason_for_failure", "performed_by")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("additional_observations", mode="before")
    @classmethod
    def normalize_observations(cls, value: str | None) -> str:
        return value.strip() if isinstance(value, str) else ""


class FeedbackWorkflowResponse(BaseModel):
    outcome: str
    incident_id: str
    fix_attempt_id: UUID
    feedback_id: UUID
    incident_status: IncidentStatus
    hindsight_status: str
    hindsight_error: str | None = None
    hindsight_result: dict[str, object] | None = None
    investigation: InvestigationResponse | None = None
