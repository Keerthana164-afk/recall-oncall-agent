"""Hindsight Cloud integration for RECALL incident memories."""

import json
import os
import threading
from collections.abc import Mapping
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

from aiohttp import ClientError
from dotenv import load_dotenv
from hindsight_client import Hindsight
from hindsight_client_api.exceptions import ApiException

_BACKEND_ENV = Path(__file__).resolve().parents[2] / ".env"
_DEFAULT_BANK_ID = "recall-platform-oncall"
_client: Hindsight | None = None
_client_lock = threading.Lock()


class HindsightServiceError(RuntimeError):
    """Base error for failed Hindsight operations."""


class HindsightAuthenticationError(HindsightServiceError):
    """Hindsight rejected the configured credentials or permissions."""


class HindsightInsufficientCreditsError(HindsightServiceError):
    """The Hindsight account has insufficient credits for this operation."""


class HindsightInvalidBankIDError(HindsightServiceError):
    """The configured Hindsight bank does not exist or is inaccessible."""


def _load_configuration() -> None:
    load_dotenv(_BACKEND_ENV, override=False)


def _get_client() -> Hindsight:
    global _client
    _load_configuration()
    if _client is None:
        with _client_lock:
            if _client is None:
                api_key = os.getenv("HINDSIGHT_API_KEY", "").strip()
                base_url = os.getenv("HINDSIGHT_BASE_URL", "").strip()
                if not api_key or api_key.lower().startswith("replace-with-"):
                    raise HindsightServiceError(
                        "Set a valid HINDSIGHT_API_KEY in backend/.env."
                    )
                if not base_url:
                    raise HindsightServiceError(
                        "Set HINDSIGHT_BASE_URL in backend/.env."
                    )
                _client = Hindsight(base_url=base_url, api_key=api_key)
    return _client


def _get_bank_id() -> str:
    _load_configuration()
    return os.getenv("HINDSIGHT_BANK_ID", "").strip() or _DEFAULT_BANK_ID


def _error_message(error: ApiException) -> str:
    parts = (error.reason, error.body, error.data)
    return " ".join(str(part) for part in parts if part is not None).lower()


def _translate_api_error(error: ApiException, *, bank_operation: bool) -> HindsightServiceError:
    status = error.status
    message = _error_message(error)
    if status == 402 or any(
        phrase in message
        for phrase in ("insufficient credit", "not enough credits", "credit balance")
    ):
        return HindsightInsufficientCreditsError(
            "Hindsight could not complete the request because the account has "
            "insufficient credits."
        )
    if status == 404 and bank_operation or any(
        phrase in message
        for phrase in ("invalid bank id", "bank not found", "unknown bank")
    ):
        return HindsightInvalidBankIDError(
            f"Hindsight bank '{_get_bank_id()}' was not found or is inaccessible."
        )
    if status in (401, 403):
        return HindsightAuthenticationError(
            f"Hindsight rejected the configured credentials or permissions "
            f"(HTTP {status})."
        )
    detail = f"HTTP {status}" if status is not None else "an API error"
    if error.reason:
        detail += f": {error.reason}"
    return HindsightServiceError(f"Hindsight request failed ({detail}).")


def _call_sdk(method: Any, *args: Any, bank_operation: bool = False, **kwargs: Any) -> Any:
    try:
        return method(*args, **kwargs)
    except ApiException as error:
        raise _translate_api_error(error, bank_operation=bank_operation) from error
    except ClientError as error:
        raise HindsightServiceError(
            "Hindsight request failed because the service could not be reached."
        ) from error


def _value(record: Any, key: str, default: Any = None) -> Any:
    if isinstance(record, Mapping):
        return record.get(key, default)
    return getattr(record, key, default)


def _plain_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _json_default(value: Any) -> Any:
    normalized = _plain_value(value)
    if normalized is not value:
        return normalized
    raise TypeError(f"Cannot serialize {type(value).__name__} to incident memory.")


def _required_text(record: Any, key: str) -> str:
    value = _value(record, key)
    if value is None or not str(value).strip():
        raise ValueError(f"{key} must be provided.")
    return str(_plain_value(value)).strip()


def _fix_document_id(incident: Any, fix_attempt: Any, outcome: str) -> str:
    incident_id = _required_text(incident, "incident_id")
    attempt_id = _required_text(fix_attempt, "id")
    return f"{incident_id}:fix:{attempt_id}:{outcome}"


def _incident_payload(incident: Any) -> dict[str, Any]:
    fields = (
        "incident_id",
        "service_name",
        "description",
        "error_code",
        "severity",
        "logs",
        "recent_deployment",
        "deployment_id",
        "deployment_context",
        "status",
        "created_at",
        "resolved_at",
        "actual_root_cause",
    )
    return {
        key: _plain_value(value)
        for key in fields
        if (value := _value(incident, key)) is not None
    }


def _retain_result(response: Any) -> dict[str, Any]:
    return {
        "retained": bool(response.success and response.items_count > 0),
        "success": response.success,
        "bank_id": response.bank_id,
        "items_count": response.items_count,
        "operation_id": response.operation_id,
        "operation_ids": response.operation_ids,
    }


def _serialize_model(model: Any) -> dict[str, Any]:
    return model.model_dump(by_alias=True, exclude_none=True)


def _serialize_recall(response: Any) -> dict[str, Any]:
    return {
        "results": [_serialize_model(result) for result in (response.results or [])],
        "source_facts": {
            fact_id: _serialize_model(fact)
            for fact_id, fact in (response.source_facts or {}).items()
        },
        "source_facts_truncated": response.source_facts_truncated,
    }


def _incident_query(
    *,
    service_name: str | None,
    symptoms: str | None,
    error_signature: str | None,
    deployment_context: str | None,
) -> str:
    parts = [
        ("Service", service_name),
        ("Symptoms", symptoms),
        ("Error signature", error_signature),
        ("Deployment context", deployment_context),
    ]
    query = "\n".join(
        f"{label}: {value.strip()}"
        for label, value in parts
        if value and value.strip()
    )
    return query or "Historical production incidents, their symptoms, technical evidence, and resolutions."


def health_check() -> dict[str, Any]:
    """Verify connectivity and credentials using the SDK's version endpoint."""
    response = _call_sdk(_get_client().get_version)
    return {
        "healthy": True,
        "api_version": response.api_version,
        "features": response.features,
    }


def retain_incident(incident: Any) -> dict[str, Any]:
    """Retain an incident record and technical evidence without AI hypotheses."""
    incident_id = _required_text(incident, "incident_id")
    service_name = _required_text(incident, "service_name")
    content = json.dumps(_incident_payload(incident), sort_keys=True, default=_json_default)
    synthetic = str(_value(incident, "description") or "").startswith("[SYNTHETIC]")
    response = _call_sdk(
        _get_client().retain,
        bank_id=_get_bank_id(),
        content=content,
        context=(
            f"Synthetic demonstration incident record for service {service_name}."
            if synthetic
            else f"Production incident record for service {service_name}."
        ),
        document_id=incident_id,
        metadata={
            "incident_id": incident_id,
            "service_name": service_name,
            "record_type": "incident",
            "synthetic": str(synthetic).lower(),
        },
        tags=["recall", "incident", *(["synthetic"] if synthetic else [])],
        update_mode="replace",
        bank_operation=True,
    )
    return _retain_result(response)


def retain_successful_fix(
    incident: Any,
    fix_attempt: Any,
    engineer_feedback: Any,
) -> dict[str, Any]:
    """Retain a successful resolution only after engineer confirmation."""
    from app.models.incident import FeedbackType, FixAttemptStatus

    if _plain_value(_value(fix_attempt, "status")) != FixAttemptStatus.SUCCEEDED.value:
        raise ValueError("Only a succeeded fix attempt can be retained as successful.")
    if _plain_value(_value(engineer_feedback, "feedback_type")) != FeedbackType.FIX_SUCCEEDED.value:
        raise ValueError("Engineer feedback must confirm that this fix succeeded.")
    confirmed_by = _required_text(engineer_feedback, "confirmed_by")
    confirmed_root_cause = _required_text(
        engineer_feedback, "confirmed_root_cause"
    )
    _required_text(fix_attempt, "outcome")
    time_to_resolve_minutes = _value(
        engineer_feedback, "time_to_resolve_minutes"
    )
    if (
        not isinstance(time_to_resolve_minutes, int)
        or isinstance(time_to_resolve_minutes, bool)
        or time_to_resolve_minutes < 0
    ):
        raise ValueError("A non-negative time to resolve is required.")
    fix_attempt_id = _value(fix_attempt, "id")
    feedback_attempt_id = _value(engineer_feedback, "fix_attempt_id")
    if (
        fix_attempt_id is not None
        and feedback_attempt_id is not None
        and str(fix_attempt_id) != str(feedback_attempt_id)
    ):
        raise ValueError("Engineer feedback must refer to the supplied fix attempt.")

    incident_id = _required_text(incident, "incident_id")
    service_name = _required_text(incident, "service_name")
    synthetic = str(_value(incident, "description") or "").startswith("[SYNTHETIC]")
    payload = {
        "record_type": "engineer_confirmed_successful_fix",
        "incident": _incident_payload(incident),
        "fix_attempt": {
            key: _plain_value(_value(fix_attempt, key))
            for key in ("id", "attempt_number", "proposed_fix", "status", "outcome", "performed_by", "attempted_at")
            if _value(fix_attempt, key) is not None
        },
        "engineer_confirmation": {
            "confirmed_by": confirmed_by,
            "comments": _value(engineer_feedback, "comments"),
            "confirmed_root_cause": confirmed_root_cause,
            "time_to_resolve_minutes": time_to_resolve_minutes,
        },
    }
    response = _call_sdk(
        _get_client().retain,
        bank_id=_get_bank_id(),
        content=json.dumps(payload, sort_keys=True, default=_json_default),
        context=(
            f"Synthetic engineer-confirmed successful resolution for service {service_name}."
            if synthetic
            else f"Engineer-confirmed successful resolution for service {service_name}."
        ),
        document_id=_fix_document_id(incident, fix_attempt, "succeeded"),
        metadata={
            "incident_id": incident_id,
            "service_name": service_name,
            "record_type": "successful_fix",
            "confirmed_by": confirmed_by,
            "fix_attempt_id": str(fix_attempt_id),
            "synthetic": str(synthetic).lower(),
        },
        tags=[
            "recall",
            "incident",
            "successful-fix",
            "engineer-confirmed",
            *(["synthetic"] if synthetic else []),
        ],
        update_mode="replace",
        bank_operation=True,
    )
    return _retain_result(response)


def retain_failed_fix(
    incident: Any,
    fix_attempt: Any,
    engineer_feedback: Any | None = None,
) -> dict[str, Any]:
    """Retain a failed troubleshooting attempt and its observed failure reason."""
    from app.models.incident import FixAttemptStatus

    if _plain_value(_value(fix_attempt, "status")) != FixAttemptStatus.FAILED.value:
        raise ValueError("Only a failed fix attempt can be retained as unsuccessful.")
    failure_reason = _required_text(fix_attempt, "outcome")
    incident_id = _required_text(incident, "incident_id")
    service_name = _required_text(incident, "service_name")
    synthetic = str(_value(incident, "description") or "").startswith("[SYNTHETIC]")
    if engineer_feedback is not None and (
        _plain_value(_value(engineer_feedback, "feedback_type"))
        != "fix_failed"
    ):
        raise ValueError("Engineer feedback must confirm that this fix failed.")
    payload = {
        "record_type": "failed_troubleshooting_attempt",
        "incident": _incident_payload(incident),
        "fix_attempt": {
            key: _plain_value(_value(fix_attempt, key))
            for key in ("id", "attempt_number", "proposed_fix", "status", "outcome", "performed_by", "attempted_at")
            if _value(fix_attempt, key) is not None
        },
        "why_it_failed": failure_reason,
    }
    if engineer_feedback is not None:
        payload["engineer_observations"] = {
            "comments": _value(engineer_feedback, "comments"),
            "reported_by": _value(engineer_feedback, "confirmed_by"),
        }
    response = _call_sdk(
        _get_client().retain,
        bank_id=_get_bank_id(),
        content=json.dumps(payload, sort_keys=True, default=_json_default),
        context=(
            f"Synthetic unsuccessful troubleshooting attempt for service {service_name}."
            if synthetic
            else f"Unsuccessful troubleshooting attempt for service {service_name}."
        ),
        document_id=_fix_document_id(incident, fix_attempt, "failed"),
        metadata={
            "incident_id": incident_id,
            "service_name": service_name,
            "record_type": "failed_fix",
            "fix_attempt_id": str(_value(fix_attempt, "id")),
            "synthetic": str(synthetic).lower(),
        },
        tags=["recall", "incident", "failed-fix", *(["synthetic"] if synthetic else [])],
        update_mode="replace",
        bank_operation=True,
    )
    return _retain_result(response)


def recall_incidents(
    *,
    service_name: str | None = None,
    symptoms: str | None = None,
    error_signature: str | None = None,
    deployment_context: str | None = None,
    max_tokens: int = 4096,
) -> dict[str, Any]:
    """Retrieve actual Hindsight memories relevant to incident context."""
    response = _call_sdk(
        _get_client().recall,
        bank_id=_get_bank_id(),
        query=_incident_query(
            service_name=service_name,
            symptoms=symptoms,
            error_signature=error_signature,
            deployment_context=deployment_context,
        ),
        max_tokens=max_tokens,
        include_source_facts=True,
        bank_operation=True,
    )
    return _serialize_recall(response)


def reflect_incidents(
    *,
    service_name: str | None = None,
    symptoms: str | None = None,
    error_signature: str | None = None,
    deployment_context: str | None = None,
) -> dict[str, Any]:
    """Ask Hindsight to summarize recurring patterns, causes, and lessons."""
    query = _incident_query(
        service_name=service_name,
        symptoms=symptoms,
        error_signature=error_signature,
        deployment_context=deployment_context,
    )
    response = _call_sdk(
        _get_client().reflect,
        bank_id=_get_bank_id(),
        query=(
            "Based only on relevant retained incident memories, identify recurring "
            "incident patterns, common root causes, and lessons learned. Distinguish "
            "confirmed facts from uncertainty, and state when there is insufficient "
            f"memory evidence. Context:\n{query}"
        ),
        include_facts=True,
        bank_operation=True,
    )
    based_on = response.based_on
    return {
        "text": response.text,
        "based_on": _serialize_model(based_on) if based_on is not None else None,
        "structured_output": response.structured_output,
    }


def list_memories(
    *,
    limit: int = 100,
    offset: int = 0,
    search_query: str | None = None,
) -> dict[str, Any]:
    """Return actual Hindsight memory records for inspection."""
    response = _call_sdk(
        _get_client().list_memories,
        bank_id=_get_bank_id(),
        limit=limit,
        offset=offset,
        search_query=search_query,
        bank_operation=True,
    )
    return {
        "items": [_serialize_model(item) for item in (response.items or [])],
        "total": response.total,
        "limit": response.limit,
        "offset": response.offset,
    }
