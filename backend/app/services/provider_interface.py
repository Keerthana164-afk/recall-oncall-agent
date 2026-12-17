"""Provider contract and validated investigation output models."""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HistoricalFix(BaseModel):
    source_id: str
    description: str
    outcome: str | None = None


class HistoricalEvidence(BaseModel):
    source_id: str
    source_uri: str
    title: str
    text: str
    service_name: str | None = None
    error_signature: str | None = None
    record_type: str | None = None
    successful_fixes: list[HistoricalFix] = Field(default_factory=list)
    failed_fixes: list[HistoricalFix] = Field(default_factory=list)


class MemoryDecision(BaseModel):
    memory_id: str
    accepted: bool
    reason: str


class DisplayedMemory(BaseModel):
    memory_id: str
    text: str
    source_reference: str


class EvidenceSource(BaseModel):
    source_id: str
    title: str
    reference: str
    excerpt: str | None = None
    relevance_reason: str


class InvestigationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: UUID | None = None
    incident_id: str
    provider: str
    provider_label: str
    incident: dict[str, Any]
    root_cause: str
    summary: str
    matching_services: list[str] = Field(default_factory=list)
    matching_error_signatures: list[str] = Field(default_factory=list)
    historical_incidents: list[HistoricalEvidence] = Field(default_factory=list)
    successful_fixes: list[HistoricalFix] = Field(default_factory=list)
    failed_fixes: list[HistoricalFix] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    source_references: list[EvidenceSource] = Field(default_factory=list)
    accepted_memories: list[DisplayedMemory] = Field(default_factory=list)
    rejected_memories: list[MemoryDecision] = Field(default_factory=list)
    hindsight_status: str = "available"
    hindsight_error: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("root_cause", "summary", "provider", "provider_label")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Value must not be blank.")
        return normalized


class InvestigationProvider(Protocol):
    """Contract implemented by investigation providers."""

    def investigate(
        self,
        incident: Mapping[str, Any],
        retrieved_memories: Sequence[Mapping[str, Any]],
        relevant_evidence: Sequence[HistoricalEvidence],
    ) -> InvestigationResponse:
        """Return a schema-validated investigation based on supplied evidence."""


class InvestigationProviderError(RuntimeError):
    """A configured investigation provider could not produce a valid result."""
