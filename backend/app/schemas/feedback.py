from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.incident import FeedbackType
from app.schemas.incident import require_non_blank


class FeedbackCreate(BaseModel):
    fix_attempt_id: UUID | None = None
    feedback_type: FeedbackType
    confirmed_root_cause: str | None = None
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
    comments: str
    confirmed_by: str
    created_at: datetime
