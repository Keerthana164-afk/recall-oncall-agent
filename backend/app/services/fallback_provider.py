"""Temporary evidence-based baseline; this provider is not an LLM."""

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.provider_interface import (
    DisplayedMemory,
    EvidenceSource,
    HistoricalEvidence,
    InvestigationResponse,
    InvestigationProvider,
)
from app.utils.evidence import missing_incident_information


class FallbackInvestigationProvider(InvestigationProvider):
    """Render incident facts and relevant history without causal speculation."""

    def investigate(
        self,
        incident: Mapping[str, Any],
        retrieved_memories: Sequence[Mapping[str, Any]],
        relevant_evidence: Sequence[HistoricalEvidence],
    ) -> InvestigationResponse:
        incident_id = str(incident.get("incident_id") or "")
        incident_service = str(incident.get("service_name") or "").strip()
        incident_error = str(incident.get("error_code") or "").strip()
        matching_services = sorted(
            {
                evidence.service_name
                for evidence in relevant_evidence
                if evidence.service_name
                and evidence.service_name.casefold() == incident_service.casefold()
            }
        )
        matching_errors = sorted(
            {
                evidence.error_signature
                for evidence in relevant_evidence
                if evidence.error_signature
                and incident_error
                and evidence.error_signature.casefold() == incident_error.casefold()
            }
        )
        source_references = [
            EvidenceSource(
                source_id=evidence.source_id,
                title=evidence.title,
                reference=evidence.source_uri,
                excerpt=evidence.text or None,
                relevance_reason="Retrieved by Hindsight and accepted as relevant.",
            )
            for evidence in relevant_evidence
        ]
        successful_fixes = [
            fix for evidence in relevant_evidence for fix in evidence.successful_fixes
        ]
        failed_fixes = [
            fix for evidence in relevant_evidence for fix in evidence.failed_fixes
        ]
        historical_incidents = [
            evidence
            for evidence in relevant_evidence
            if evidence.record_type in (None, "incident")
        ]
        accepted_memories = []
        for memory in retrieved_memories:
            memory_id = next(
                (
                    str(memory[key]).strip()
                    for key in ("id", "document_id", "memory_id")
                    if memory.get(key) is not None and str(memory[key]).strip()
                ),
                None,
            )
            if memory_id is None:
                continue
            metadata = memory.get("metadata")
            metadata = metadata if isinstance(metadata, Mapping) else {}
            source_reference = (
                memory.get("source_uri")
                or memory.get("source_reference")
                or metadata.get("source_uri")
                or ""
            )
            accepted_memories.append(
                DisplayedMemory(
                    memory_id=memory_id,
                    text=str(memory.get("text") or memory.get("content") or ""),
                    source_reference=str(source_reference),
                )
            )
        missing = missing_incident_information(incident)
        if not relevant_evidence:
            missing.append("No relevant historical evidence was available.")

        return InvestigationResponse(
            incident_id=incident_id,
            provider="fallback",
            provider_label="Evidence-based baseline (temporary; not an LLM)",
            incident=dict(incident),
            root_cause="UNKNOWN",
            summary=(
                "Evidence-based baseline only. Root cause is UNKNOWN; "
                "no root cause is inferred from the available evidence."
            ),
            matching_services=matching_services,
            matching_error_signatures=matching_errors,
            historical_incidents=historical_incidents,
            successful_fixes=successful_fixes,
            failed_fixes=failed_fixes,
            missing_information=missing,
            source_references=source_references,
            accepted_memories=accepted_memories,
        )


def get_investigation_provider(provider_name: str) -> InvestigationProvider:
    normalized = provider_name.strip().casefold()
    if normalized == "fallback":
        return FallbackInvestigationProvider()
    if normalized == "groq":
        from app.services.groq_provider import GroqInvestigationProvider

        from app.core.config import settings

        api_key = (
            settings.groq_api_key.get_secret_value()
            if settings.groq_api_key is not None
            else ""
        )
        return GroqInvestigationProvider(
            api_key=api_key,
            primary_model=settings.groq_primary_model,
            fallback_model=settings.groq_fallback_model,
        )
    raise ValueError(
        f"Unsupported investigation provider '{provider_name}'. "
        "Supported providers are fallback and groq."
    )
