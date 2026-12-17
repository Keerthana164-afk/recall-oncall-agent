from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Enum as SqlEnum,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UTCDateTime


def enum_column(enum_type: type[Enum], name: str) -> SqlEnum:
    return SqlEnum(
        enum_type,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda members: [member.value for member in members],
        length=32,
    )


class IncidentSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class IncidentStatus(str, Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    CLOSED = "closed"


class InvestigationStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class FixAttemptStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class EvidenceType(str, Enum):
    HISTORICAL_INCIDENT = "historical_incident"
    LOG = "log"
    DEPLOYMENT = "deployment"
    RUNBOOK = "runbook"
    METRIC = "metric"
    OTHER = "other"


class FeedbackType(str, Enum):
    ROOT_CAUSE_CONFIRMED = "root_cause_confirmed"
    HYPOTHESIS_REJECTED = "hypothesis_rejected"
    FIX_SUCCEEDED = "fix_succeeded"
    FIX_FAILED = "fix_failed"
    OTHER = "other"


class TimelineActorType(str, Enum):
    AI = "ai"
    ENGINEER = "engineer"
    SYSTEM = "system"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(128))
    severity: Mapped[IncidentSeverity] = mapped_column(
        enum_column(IncidentSeverity, "incident_severity"), nullable=False
    )
    logs: Mapped[str | None] = mapped_column(Text)
    recent_deployment: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    deployment_id: Mapped[str | None] = mapped_column(String(200))
    deployment_context: Mapped[str | None] = mapped_column(Text)
    status: Mapped[IncidentStatus] = mapped_column(
        enum_column(IncidentStatus, "incident_status"),
        nullable=False,
        default=IncidentStatus.OPEN,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    actual_root_cause: Mapped[str | None] = mapped_column(Text)

    investigations: Mapped[list["Investigation"]] = relationship(
        back_populates="incident",
        order_by="Investigation.created_at",
        cascade="save-update, merge",
    )
    timeline_events: Mapped[list["IncidentTimelineEvent"]] = relationship(
        back_populates="incident",
        order_by="IncidentTimelineEvent.created_at",
        cascade="save-update, merge",
    )


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        Index("ix_investigations_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[InvestigationStatus] = mapped_column(
        enum_column(InvestigationStatus, "investigation_status"),
        nullable=False,
        default=InvestigationStatus.ACTIVE,
    )
    ai_summary: Mapped[str | None] = mapped_column(Text)
    ai_hypotheses: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    result_data: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    triggered_by_fix_attempt_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    incident: Mapped[Incident] = relationship(back_populates="investigations")
    evidence_references: Mapped[list["EvidenceReference"]] = relationship(
        back_populates="investigation",
        order_by="EvidenceReference.created_at",
        cascade="save-update, merge",
    )
    fix_attempts: Mapped[list["FixAttempt"]] = relationship(
        back_populates="investigation",
        order_by="FixAttempt.attempted_at",
        cascade="save-update, merge",
    )
    feedback: Mapped[list["Feedback"]] = relationship(
        back_populates="investigation",
        order_by="Feedback.created_at",
        cascade="save-update, merge",
    )
    timeline_events: Mapped[list["IncidentTimelineEvent"]] = relationship(
        back_populates="investigation",
        order_by="IncidentTimelineEvent.created_at",
        cascade="save-update, merge",
    )


class EvidenceReference(Base):
    __tablename__ = "evidence_references"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    evidence_type: Mapped[EvidenceType] = mapped_column(
        enum_column(EvidenceType, "evidence_type"), nullable=False
    )
    source_incident_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="RESTRICT"), index=True
    )
    reference_uri: Mapped[str | None] = mapped_column(String(2048))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text)
    relevance_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    investigation: Mapped[Investigation] = relationship(
        back_populates="evidence_references"
    )
    source_incident: Mapped[Incident | None] = relationship(
        foreign_keys=[source_incident_id]
    )


class FixAttempt(Base):
    __tablename__ = "fix_attempts"
    __table_args__ = (
        Index("ix_fix_attempts_investigation_attempted", "investigation_id", "attempted_at"),
        UniqueConstraint(
            "investigation_id",
            "attempt_number",
            name="uq_fix_attempts_investigation_attempt_number",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(nullable=False)
    proposed_fix: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[FixAttemptStatus] = mapped_column(
        enum_column(FixAttemptStatus, "fix_attempt_status"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    performed_by: Mapped[str] = mapped_column(String(200), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, index=True
    )

    investigation: Mapped[Investigation] = relationship(back_populates="fix_attempts")
    feedback: Mapped[list["Feedback"]] = relationship(
        back_populates="fix_attempt",
        cascade="save-update, merge",
    )


class Feedback(Base):
    __tablename__ = "engineer_feedback"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    fix_attempt_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("fix_attempts.id", ondelete="RESTRICT"), index=True
    )
    feedback_type: Mapped[FeedbackType] = mapped_column(
        enum_column(FeedbackType, "feedback_type"), nullable=False
    )
    confirmed_root_cause: Mapped[str | None] = mapped_column(Text)
    time_to_resolve_minutes: Mapped[int | None] = mapped_column()
    comments: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, index=True
    )

    investigation: Mapped[Investigation] = relationship(back_populates="feedback")
    fix_attempt: Mapped[FixAttempt | None] = relationship(back_populates="feedback")


class HindsightSubmission(Base):
    __tablename__ = "hindsight_submissions"

    fix_attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("fix_attempts.id", ondelete="RESTRICT"), primary_key=True
    )
    retention_status: Mapped[str] = mapped_column(String(32), nullable=False)
    retention_error: Mapped[str | None] = mapped_column(Text)
    retention_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    followup_investigation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT")
    )


class SeedMemoryReceipt(Base):
    __tablename__ = "seed_memory_receipts"

    document_id: Mapped[str] = mapped_column(String(300), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    memory_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    retention_status: Mapped[str] = mapped_column(String(32), nullable=False)
    retention_error: Mapped[str | None] = mapped_column(Text)
    retention_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class IncidentTimelineEvent(Base):
    __tablename__ = "incident_timeline_events"
    __table_args__ = (
        Index("ix_timeline_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    investigation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_type: Mapped[TimelineActorType] = mapped_column(
        enum_column(TimelineActorType, "timeline_actor_type"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    event_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, index=True
    )

    incident: Mapped[Incident] = relationship(back_populates="timeline_events")
    investigation: Mapped[Investigation | None] = relationship(
        back_populates="timeline_events"
    )


def _prevent_fix_attempt_mutation(
    mapper: Any, connection: Any, target: FixAttempt
) -> None:
    raise ValueError("Fix attempts are immutable; record a new attempt instead.")


event.listen(FixAttempt, "before_update", _prevent_fix_attempt_mutation)
event.listen(FixAttempt, "before_delete", _prevent_fix_attempt_mutation)
event.listen(Feedback, "before_update", _prevent_fix_attempt_mutation)
event.listen(Feedback, "before_delete", _prevent_fix_attempt_mutation)
