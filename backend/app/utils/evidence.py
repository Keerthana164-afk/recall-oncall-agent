"""Deterministic relevance checks and extraction for incident evidence."""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.provider_interface import (
    HistoricalEvidence,
    HistoricalFix,
    MemoryDecision,
)

_STOP_WORDS = {
    "about", "after", "again", "been", "before", "being", "from", "have",
    "into", "more", "most", "only", "other", "over", "same", "that",
    "their", "there", "these", "this", "those", "through", "under", "were",
    "when", "where", "which", "with", "would",
}


def _record_text(memory: Mapping[str, Any]) -> str:
    parts = [str(memory.get("text") or memory.get("content") or "")]
    metadata = memory.get("metadata")
    if isinstance(metadata, Mapping):
        parts.extend(str(value) for value in metadata.values() if value is not None)
    return " ".join(parts)


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9_]+", text.casefold())
        if len(token) >= 3 and token not in _STOP_WORDS
    }


def _contains_exact_phrase(text: str, phrase: str) -> bool:
    return re.search(
        rf"(?<![\w]){re.escape(phrase)}(?![\w])", text, flags=re.IGNORECASE
    ) is not None


def evaluate_memory_relevance(
    incident: Mapping[str, Any], memory: Mapping[str, Any]
) -> MemoryDecision:
    """Accept memories with an exact service/error match or strong term overlap."""
    memory_id = str(
        memory.get("id")
        or memory.get("document_id")
        or memory.get("memory_id")
        or "unknown"
    )
    content = _record_text(memory)
    service_name = str(incident.get("service_name") or "").strip()
    error_signature = str(incident.get("error_code") or "").strip()

    if service_name and _contains_exact_phrase(content, service_name):
        return MemoryDecision(
            memory_id=memory_id,
            accepted=True,
            reason=f"Exact service match: {service_name}.",
        )
    if error_signature and _contains_exact_phrase(content, error_signature):
        return MemoryDecision(
            memory_id=memory_id,
            accepted=True,
            reason=f"Exact error-signature match: {error_signature}.",
        )

    incident_context = " ".join(
        str(incident.get(key) or "")
        for key in ("description", "logs", "error_code")
    )
    shared_terms = _tokens(incident_context) & _tokens(content)
    if len(shared_terms) >= 2:
        terms = ", ".join(sorted(shared_terms))
        return MemoryDecision(
            memory_id=memory_id,
            accepted=True,
            reason=f"Shared incident terms: {terms}.",
        )
    return MemoryDecision(
        memory_id=memory_id,
        accepted=False,
        reason="No matching service, error signature, or sufficient symptom overlap.",
    )


def _decode_payload(memory: Mapping[str, Any]) -> dict[str, Any]:
    content = memory.get("content") or memory.get("text")
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, str):
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}
    return {}


def _fix_from_payload(
    payload: Mapping[str, Any], source_id: str, record_type: str | None
) -> tuple[list[HistoricalFix], list[HistoricalFix]]:
    attempt = payload.get("fix_attempt")
    if not isinstance(attempt, Mapping):
        return [], []
    status = str(attempt.get("status") or "").casefold()
    description = str(attempt.get("proposed_fix") or "").strip()
    if not description:
        return [], []
    outcome = str(attempt.get("outcome") or "").strip() or None

    if status == "succeeded" and (
        record_type == "engineer_confirmed_successful_fix"
        or isinstance(payload.get("engineer_confirmation"), Mapping)
    ):
        return [HistoricalFix(
            source_id=source_id, description=description, outcome=outcome
        )], []
    if status == "failed":
        return [], [HistoricalFix(
            source_id=source_id, description=description, outcome=outcome
        )]
    return [], []


def extract_historical_evidence(
    memories: Sequence[Mapping[str, Any]],
    source_facts: Mapping[str, Any] | None = None,
) -> list[HistoricalEvidence]:
    """Convert accepted Hindsight memories and source facts to evidence records."""
    records: list[tuple[str, Mapping[str, Any]]] = []
    for memory in memories:
        memory_id = next(
            (
                str(memory[key]).strip()
                for key in ("id", "document_id", "memory_id")
                if memory.get(key) is not None and str(memory[key]).strip()
            ),
            "",
        )
        if not memory_id:
            continue
        records.append((memory_id, memory))
    for fact_id, fact in (source_facts or {}).items():
        if isinstance(fact, Mapping):
            records.append((str(fact_id), fact))

    evidence: list[HistoricalEvidence] = []
    seen_sources: set[str] = set()
    for source_id, record in records:
        if source_id in seen_sources:
            continue
        seen_sources.add(source_id)
        payload = _decode_payload(record)
        metadata = record.get("metadata")
        metadata = metadata if isinstance(metadata, Mapping) else {}
        source_uri = record.get("source_uri") or record.get("source_reference")
        if not isinstance(source_uri, str):
            source_uri = metadata.get("source_uri")
        if not isinstance(source_uri, str):
            source_uri = ""
        record_type = str(
            payload.get("record_type")
            or metadata.get("record_type")
            or ""
        ) or None
        text = str(record.get("text") or record.get("content") or "")
        incident_payload = payload.get("incident")
        incident_payload = (
            incident_payload if isinstance(incident_payload, Mapping) else payload
        )
        service_name = incident_payload.get("service_name") or metadata.get("service_name")
        error_signature = incident_payload.get("error_code")
        successful_fixes, failed_fixes = _fix_from_payload(
            payload, source_id, record_type
        )
        title = (
            f"Historical incident {incident_payload.get('incident_id')}"
            if incident_payload.get("incident_id")
            else f"Hindsight memory {source_id}"
        )
        evidence.append(
            HistoricalEvidence(
                source_id=source_id,
                source_uri=source_uri,
                title=title,
                text=text,
                service_name=str(service_name) if service_name else None,
                error_signature=str(error_signature) if error_signature else None,
                record_type=record_type,
                successful_fixes=successful_fixes,
                failed_fixes=failed_fixes,
            )
        )
    return evidence


def missing_incident_information(incident: Mapping[str, Any]) -> list[str]:
    missing: list[str] = []
    if not incident.get("error_code"):
        missing.append("No error signature (error_code) was provided.")
    if not incident.get("logs"):
        missing.append("No logs were provided.")
    if not incident.get("recent_deployment"):
        missing.append("No recent deployment was reported.")
    return missing


