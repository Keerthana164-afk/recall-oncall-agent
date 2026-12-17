"""Persist incidents and orchestrate recall, relevance, and investigation."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.incident import (
    EvidenceReference,
    EvidenceType,
    Incident,
    Investigation,
    InvestigationStatus,
)
from app.schemas.incident import IncidentCreate, IncidentRead
from app.services import hindsight_service
from app.services.fallback_provider import get_investigation_provider
from app.services.provider_interface import (
    EvidenceSource,
    InvestigationProvider,
    InvestigationProviderError,
    InvestigationResponse,
    MemoryDecision,
)
from app.services.hindsight_service import HindsightServiceError
from app.utils.evidence import (
    evaluate_memory_relevance,
    extract_historical_evidence,
)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _memory_identifier(memory: Mapping[str, Any]) -> str | None:
    for key in ("id", "document_id", "memory_id"):
        value = memory.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def investigate_incident(
    db: Session,
    incident_data: IncidentCreate,
    *,
    provider: InvestigationProvider | None = None,
    recall_operation: Any = None,
    memory_enabled: bool = True,
) -> InvestigationResponse:
    """Create an incident record before investigating it."""
    incident = Incident(**incident_data.model_dump())
    db.add(incident)
    db.commit()
    db.refresh(incident)
    return investigate_existing_incident(
        db,
        incident,
        provider=provider,
        recall_operation=recall_operation,
        memory_enabled=memory_enabled,
    )


def investigate_existing_incident(
    db: Session,
    incident: Incident,
    *,
    provider: InvestigationProvider | None = None,
    recall_operation: Any = None,
    triggered_by_fix_attempt_id: UUID | None = None,
    memory_enabled: bool = True,
) -> InvestigationResponse:
    """Investigate a persisted incident, optionally idempotently per fix attempt."""
    if triggered_by_fix_attempt_id is not None:
        existing = db.scalar(
            select(Investigation).where(
                Investigation.triggered_by_fix_attempt_id
                == triggered_by_fix_attempt_id
            )
        )
        if existing is not None and existing.result_data is not None:
            return InvestigationResponse.model_validate(existing.result_data)

    incident_payload = IncidentRead.model_validate(incident).model_dump(mode="json")
    hindsight_status = "disabled" if not memory_enabled else "available"
    hindsight_error: str | None = None
    if memory_enabled:
        recall = recall_operation or hindsight_service.recall_incidents
        try:
            recall_result = recall(
                service_name=incident.service_name,
                symptoms=incident.description,
                error_signature=incident.error_code,
                deployment_context=(
                    "Recent deployment reported"
                    if incident.recent_deployment
                    else None
                ),
            )
        except HindsightServiceError as error:
            recall_result = {"results": [], "source_facts": {}}
            hindsight_status = "unavailable"
            hindsight_error = str(error)
    else:
        recall_result = {"results": [], "source_facts": {}}

    recall_result = _as_mapping(recall_result)
    memories = [
        _as_mapping(memory)
        for memory in (recall_result.get("results") or [])
        if isinstance(memory, Mapping) and _memory_identifier(memory) is not None
    ]
    source_facts = _as_mapping(recall_result.get("source_facts"))
    decisions: list[MemoryDecision] = [
        evaluate_memory_relevance(incident_payload, memory) for memory in memories
    ]
    accepted_memories = [
        memory
        for memory, decision in zip(memories, decisions)
        if decision.accepted
    ]

    accepted_facts: dict[str, Mapping[str, Any]] = {}
    for fact_id, raw_fact in source_facts.items():
        if not str(fact_id).strip():
            continue
        fact = _as_mapping(raw_fact)
        decision = evaluate_memory_relevance(
            incident_payload, {**fact, "id": str(fact_id)}
        )
        decisions.append(decision)
        if decision.accepted:
            accepted_facts[str(fact_id)] = fact

    relevant_evidence = extract_historical_evidence(
        accepted_memories,
        accepted_facts,
    )
    investigation_provider = provider or get_investigation_provider(
        settings.llm_provider
    )
    try:
        provider_result = investigation_provider.investigate(
            incident_payload, accepted_memories, relevant_evidence
        )
    except InvestigationProviderError:
        db.rollback()
        raise
    provider_result = InvestigationResponse.model_validate(
        provider_result.model_dump()
    )
    result_payload = provider_result.model_dump(mode="json")
    result_payload.update(
        {
            "incident_id": incident.incident_id,
            "hindsight_status": hindsight_status,
            "hindsight_error": hindsight_error,
            "rejected_memories": [
                decision.model_dump()
                for decision in decisions
                if not decision.accepted
            ],
        }
    )
    result = InvestigationResponse.model_validate(result_payload)

    investigation = Investigation(
        incident=incident,
        status=InvestigationStatus.COMPLETED,
        ai_summary=result.summary,
        ai_hypotheses=[],
        triggered_by_fix_attempt_id=triggered_by_fix_attempt_id,
    )
    db.add(investigation)
    db.flush()
    result_payload = result.model_dump(mode="json")
    result_payload["investigation_id"] = str(investigation.id)
    investigation.result_data = result_payload

    references: dict[str, EvidenceSource] = {
        reference.source_id: reference for reference in result.source_references
    }
    raw_records = {
        _memory_identifier(memory): memory
        for memory in memories
    }
    raw_records = {
        source_id: record
        for source_id, record in raw_records.items()
        if source_id is not None
    }
    raw_records.update(
        {str(fact_id): _as_mapping(fact) for fact_id, fact in source_facts.items()}
    )
    decision_by_id = {decision.memory_id: decision for decision in decisions}
    for source_id, record in raw_records.items():
        decision = decision_by_id.get(source_id)
        reference = references.get(source_id)
        title = (
            reference.title
            if reference
            else f"Hindsight memory {source_id}"
        )
        uri = (
            reference.reference
            if reference
            else str(record.get("source_uri") or "")
        )
        text = str(record.get("text") or record.get("content") or "")
        db.add(
            EvidenceReference(
                investigation_id=investigation.id,
                evidence_type=EvidenceType.OTHER,
                reference_uri=uri or None,
                title=title[:300],
                excerpt=text or None,
                relevance_reason=(
                    decision.reason
                    if decision
                    else "Retrieved from Hindsight."
                ),
            )
        )

    db.commit()
    db.refresh(investigation)
    final_payload = result.model_dump()
    final_payload["investigation_id"] = investigation.id
    return InvestigationResponse.model_validate(final_payload)


def get_investigation_result(
    db: Session, investigation_id: UUID
) -> InvestigationResponse | None:
    investigation = db.get(Investigation, investigation_id)
    if investigation is None or investigation.result_data is None:
        return None
    return InvestigationResponse.model_validate(investigation.result_data)
