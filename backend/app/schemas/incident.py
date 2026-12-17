from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.incident import IncidentSeverity, IncidentStatus


def normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def require_non_blank(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Value must not be blank.")
    return value


class IncidentCreate(BaseModel):
    incident_id: str = Field(min_length=1, max_length=128)
    service_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    error_code: str | None = Field(default=None, max_length=128)
    severity: IncidentSeverity
    logs: str | None = None
    recent_deployment: bool = False
    deployment_id: str | None = Field(default=None, max_length=200)
    deployment_context: str | None = None
    status: IncidentStatus = IncidentStatus.OPEN
    resolved_at: datetime | None = None
    actual_root_cause: str | None = Field(
        default=None,
        description="Engineer-confirmed root cause; AI hypotheses belong on an investigation.",
    )

    @field_validator("incident_id", "service_name", "description", mode="before")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator(
        "error_code", "actual_root_cause", "deployment_id", "deployment_context",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("resolved_at")
    @classmethod
    def normalize_resolved_at(cls, value: datetime | None) -> datetime | None:
        return normalize_datetime(value)

    @model_validator(mode="after")
    def validate_resolution(self) -> "IncidentCreate":
        if self.resolved_at is not None and self.status not in {
            IncidentStatus.RESOLVED,
            IncidentStatus.CLOSED,
        }:
            raise ValueError("resolved_at requires resolved or closed status.")
        return self


class IncidentUpdate(BaseModel):
    service_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    error_code: str | None = Field(default=None, max_length=128)
    severity: IncidentSeverity | None = None
    logs: str | None = None
    recent_deployment: bool | None = None
    deployment_id: str | None = Field(default=None, max_length=200)
    deployment_context: str | None = None
    status: IncidentStatus | None = None
    resolved_at: datetime | None = None
    actual_root_cause: str | None = Field(
        default=None,
        description="Engineer-confirmed root cause; AI hypotheses belong on an investigation.",
    )

    @field_validator("service_name", "description", mode="before")
    @classmethod
    def validate_optional_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return require_non_blank(value)

    @field_validator(
        "error_code", "actual_root_cause", "deployment_id", "deployment_context",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("resolved_at")
    @classmethod
    def normalize_resolved_at(cls, value: datetime | None) -> datetime | None:
        return normalize_datetime(value)

    @model_validator(mode="after")
    def validate_resolution(self) -> "IncidentUpdate":
        if self.resolved_at is not None and self.status is not None and self.status not in {
            IncidentStatus.RESOLVED,
            IncidentStatus.CLOSED,
        }:
            raise ValueError("resolved_at requires resolved or closed status.")
        return self


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    incident_id: str
    service_name: str
    description: str
    error_code: str | None
    severity: IncidentSeverity
    logs: str | None
    recent_deployment: bool
    deployment_id: str | None
    deployment_context: str | None
    status: IncidentStatus
    created_at: datetime
    resolved_at: datetime | None
    actual_root_cause: str | None
