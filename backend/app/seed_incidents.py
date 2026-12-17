"""Seed the explicitly synthetic RECALL demonstration incidents."""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, init_db
from app.models.incident import (
    Feedback,
    FeedbackType,
    FixAttempt,
    FixAttemptStatus,
    Incident,
    IncidentSeverity,
    IncidentStatus,
    IncidentTimelineEvent,
    Investigation,
    InvestigationStatus,
    SeedMemoryReceipt,
    TimelineActorType,
)
from app.schemas.incident import IncidentCreate
from app.services import hindsight_service
from app.services.hindsight_service import HindsightServiceError

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = ROOT / "data" / "incidents.json"
SYNTHETIC_PREFIX = "[SYNTHETIC]"


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def load_dataset(path: Path = DEFAULT_DATASET) -> list[dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("synthetic") is not True:
        raise ValueError("The incident dataset must be explicitly marked synthetic.")
    incidents = document.get("incidents")
    if not isinstance(incidents, list) or len(incidents) != 20:
        raise ValueError("The synthetic dataset must contain exactly 20 incidents.")

    seen_ids: set[str] = set()
    for item in incidents:
        if not isinstance(item, dict) or item.get("synthetic") is not True:
            raise ValueError("Every incident must be explicitly marked synthetic.")
        incident_id = str(item.get("incident_id") or "").strip()
        if not incident_id or incident_id in seen_ids:
            raise ValueError(f"Missing or duplicate synthetic incident ID: {incident_id!r}.")
        seen_ids.add(incident_id)
        if not str(item.get("description") or "").startswith(SYNTHETIC_PREFIX):
            raise ValueError(f"{incident_id} description is not labeled synthetic.")
        if not str(item.get("logs") or "").startswith(SYNTHETIC_PREFIX):
            raise ValueError(f"{incident_id} logs are not labeled synthetic.")

        outcome = item.get("engineer_confirmed_outcome")
        attempts = item.get("troubleshooting_attempts")
        deployment_context = item.get("deployment_context")
        if not isinstance(deployment_context, dict):
            raise ValueError(f"{incident_id} must have deployment context details.")
        if not isinstance(outcome, dict):
            raise ValueError(f"{incident_id} must have engineer-confirmed outcome details.")
        if outcome.get("status") not in {"resolved", "unresolved"}:
            raise ValueError(f"{incident_id} has an invalid engineer-confirmed outcome status.")
        if not str(outcome.get("confirmed_by") or "").strip():
            raise ValueError(f"{incident_id} must have engineer-confirmed outcome details.")
        if not isinstance(item.get("confirmed_root_cause"), str) or not item["confirmed_root_cause"].strip():
            raise ValueError(f"{incident_id} must have a confirmed root cause.")
        if not isinstance(attempts, list) or not attempts:
            raise ValueError(f"{incident_id} must include at least one troubleshooting attempt.")
        _timestamp(str(item.get("occurred_at") or ""))
        for attempt in attempts:
            if not isinstance(attempt, dict):
                raise ValueError(f"{incident_id} contains an invalid troubleshooting attempt.")
            if attempt.get("status") not in {"succeeded", "failed"}:
                raise ValueError(f"{incident_id} attempts must be succeeded or failed.")
            for key in ("fix", "outcome", "performed_by", "attempted_at"):
                if not str(attempt.get(key) or "").strip():
                    raise ValueError(f"{incident_id} attempt is missing {key}.")
            _timestamp(str(attempt["attempted_at"]))
            if attempt["status"] == "succeeded" and not isinstance(
                attempt.get("time_to_resolve_minutes"), int
            ):
                raise ValueError(f"{incident_id} successful attempts need a resolution time.")

        is_resolved = outcome.get("status") == "resolved"
        has_success = any(attempt["status"] == "succeeded" for attempt in attempts)
        if is_resolved != has_success:
            raise ValueError(f"{incident_id} resolution status conflicts with its fix attempts.")
        if is_resolved and (
            not str(item.get("successful_resolution") or "").strip()
            or not isinstance(item.get("resolution_time_minutes"), int)
        ):
            raise ValueError(f"{incident_id} resolved outcome is missing confirmed resolution details.")
        if is_resolved:
            _timestamp(str(item.get("resolved_at") or ""))
        elif item.get("resolved_at") is not None:
            raise ValueError(f"{incident_id} unresolved outcome cannot have a resolved timestamp.")

        payload = {
            "incident_id": incident_id,
            "service_name": item.get("service_name"),
            "description": item.get("description"),
            "error_code": item.get("error_signature"),
            "severity": item.get("severity"),
            "logs": item.get("logs"),
            "recent_deployment": bool(deployment_context.get("recent_change")),
            "deployment_id": deployment_context.get("deployment_id"),
            "deployment_context": deployment_context.get("details"),
            "status": IncidentStatus.RESOLVED.value if is_resolved else IncidentStatus.OPEN.value,
            "resolved_at": item.get("resolved_at"),
            "actual_root_cause": item.get("confirmed_root_cause"),
        }
        IncidentCreate.model_validate(payload)

    return incidents


def _stable_uuid(value: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"recall-synthetic:{value}")


def _make_feedback(
    *,
    incident_id: str,
    investigation: Investigation,
    attempt: FixAttempt,
    attempt_data: Mapping[str, Any],
    root_cause: str,
) -> Feedback:
    succeeded = attempt.status == FixAttemptStatus.SUCCEEDED
    return Feedback(
        id=_stable_uuid(f"{incident_id}:feedback:{attempt.attempt_number}"),
        investigation_id=investigation.id,
        fix_attempt_id=attempt.id,
        feedback_type=FeedbackType.FIX_SUCCEEDED if succeeded else FeedbackType.FIX_FAILED,
        confirmed_root_cause=root_cause if succeeded else None,
        time_to_resolve_minutes=attempt_data.get("time_to_resolve_minutes") if succeeded else None,
        comments=str(attempt_data["outcome"]),
        confirmed_by=str(attempt_data["performed_by"]),
        created_at=_timestamp(str(attempt_data["attempted_at"])),
    )


def _seed_sqlite_incident(
    db: Session,
    data: Mapping[str, Any],
) -> tuple[Incident | None, bool, list[tuple[FixAttempt, Feedback]]]:
    incident_id = str(data["incident_id"])
    existing = db.scalar(select(Incident).where(Incident.incident_id == incident_id))
    description = str(data["description"])
    if existing is not None and not existing.description.startswith(SYNTHETIC_PREFIX):
        return None, False, []

    outcome = data["engineer_confirmed_outcome"]
    is_resolved = outcome["status"] == "resolved"
    created = existing is None
    if existing is None:
        incident = Incident(
            id=_stable_uuid(f"{incident_id}:incident"),
            incident_id=incident_id,
            service_name=str(data["service_name"]),
            description=description,
            error_code=str(data["error_signature"]),
            severity=IncidentSeverity(str(data["severity"])),
            logs=str(data["logs"]),
            recent_deployment=bool(data["deployment_context"]["recent_change"]),
            deployment_id=data["deployment_context"].get("deployment_id"),
            deployment_context=data["deployment_context"].get("details"),
            status=IncidentStatus.RESOLVED if is_resolved else IncidentStatus.OPEN,
            created_at=_timestamp(str(data["occurred_at"])),
            resolved_at=_parse_datetime(data.get("resolved_at")),
            actual_root_cause=str(data["confirmed_root_cause"]),
        )
        db.add(incident)
        db.flush()
    else:
        incident = existing

    investigation_id = _stable_uuid(f"{incident_id}:investigation")
    investigation = db.get(Investigation, investigation_id)
    if investigation is None:
        investigation = Investigation(
            id=investigation_id,
            incident_id=incident.id,
            status=InvestigationStatus.COMPLETED,
            ai_summary=None,
            ai_hypotheses=[],
            created_at=_timestamp(str(data["occurred_at"])),
            completed_at=_parse_datetime(data.get("resolved_at")),
        )
        db.add(investigation)
        db.flush()

    attempts_and_feedback: list[tuple[FixAttempt, Feedback]] = []
    for index, attempt_data in enumerate(data["troubleshooting_attempts"], start=1):
        attempt_id = _stable_uuid(f"{incident_id}:attempt:{index}")
        attempt = db.get(FixAttempt, attempt_id)
        if attempt is None:
            attempt = FixAttempt(
                id=attempt_id,
                investigation_id=investigation.id,
                attempt_number=index,
                proposed_fix=str(attempt_data["fix"]),
                status=FixAttemptStatus(str(attempt_data["status"])),
                outcome=str(attempt_data["outcome"]),
                performed_by=str(attempt_data["performed_by"]),
                attempted_at=_timestamp(str(attempt_data["attempted_at"])),
            )
            db.add(attempt)
            db.flush()

        feedback = db.scalar(
            select(Feedback).where(Feedback.fix_attempt_id == attempt.id)
        )
        if feedback is None:
            feedback = _make_feedback(
                incident_id=incident_id,
                investigation=investigation,
                attempt=attempt,
                attempt_data=attempt_data,
                root_cause=str(data["confirmed_root_cause"]),
            )
            db.add(feedback)
            db.flush()
        attempts_and_feedback.append((attempt, feedback))

    seed_event_id = _stable_uuid(f"{incident_id}:timeline:seeded")
    if db.get(IncidentTimelineEvent, seed_event_id) is None:
        db.add(
            IncidentTimelineEvent(
                id=seed_event_id,
                incident_id=incident.id,
                investigation_id=investigation.id,
                event_type="synthetic_incident_seeded",
                actor_type=TimelineActorType.SYSTEM,
                actor="synthetic-data-seeder",
                message="Synthetic incident record and engineer-confirmed evidence seeded.",
                event_data={
                    "synthetic": True,
                    "engineer_confirmed_outcome": dict(outcome),
                },
                created_at=_timestamp(str(data["occurred_at"])),
            )
        )

    for index, (attempt, feedback) in enumerate(attempts_and_feedback, start=1):
        event_id = _stable_uuid(f"{incident_id}:timeline:attempt:{index}")
        if db.get(IncidentTimelineEvent, event_id) is not None:
            continue
        succeeded = attempt.status == FixAttemptStatus.SUCCEEDED
        db.add(
            IncidentTimelineEvent(
                id=event_id,
                incident_id=incident.id,
                investigation_id=investigation.id,
                event_type="synthetic_fix_confirmed_succeeded" if succeeded else "synthetic_fix_confirmed_failed",
                actor_type=TimelineActorType.ENGINEER,
                actor=feedback.confirmed_by,
                message=f"Synthetic engineer-confirmed {'successful' if succeeded else 'failed'} attempt: {attempt.proposed_fix}. {attempt.outcome}",
                event_data={
                    "synthetic": True,
                    "fix_attempt_id": str(attempt.id),
                    "feedback_id": str(feedback.id),
                },
                created_at=attempt.attempted_at,
            )
        )

    db.commit()
    return incident, created, attempts_and_feedback


def _retain_once(
    db: Session,
    *,
    incident_id: str,
    document_id: str,
    memory_kind: str,
    operation: Callable[[], dict[str, Any]],
    summary: dict[str, Any],
) -> None:
    receipt = db.get(SeedMemoryReceipt, document_id)
    if receipt is not None and receipt.retention_status == "retained":
        summary["memory_records_already_confirmed"] += 1
        return
    if receipt is None:
        receipt = SeedMemoryReceipt(
            document_id=document_id,
            incident_id=incident_id,
            memory_kind=memory_kind,
            retention_status="pending",
        )
        db.add(receipt)
    else:
        receipt.retention_status = "pending"
        receipt.retention_error = None
    db.commit()

    try:
        result = operation()
    except (HindsightServiceError, ValueError) as error:
        receipt.retention_status = "failed"
        receipt.retention_error = str(error)
        receipt.retention_result = None
        db.commit()
        summary["failed_operations"].append(
            {
                "incident_id": incident_id,
                "memory_kind": memory_kind,
                "document_id": document_id,
                "error": str(error),
            }
        )
        return

    if result.get("success") is True and result.get("retained") is True:
        receipt.retention_status = "retained"
        receipt.retention_error = None
        receipt.retention_result = result
        summary["memory_records_confirmed_this_run"] += 1
    else:
        message = "Hindsight did not confirm storage of this memory."
        receipt.retention_status = "failed"
        receipt.retention_error = message
        receipt.retention_result = result
        summary["failed_operations"].append(
            {
                "incident_id": incident_id,
                "memory_kind": memory_kind,
                "document_id": document_id,
                "error": message,
                "result": result,
            }
        )
    db.commit()


def seed_dataset(
    db: Session,
    incidents: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "synthetic": True,
        "incidents_created": 0,
        "incidents_already_present": 0,
        "memory_records_confirmed_this_run": 0,
        "memory_records_already_confirmed": 0,
        "failed_operations": [],
    }

    for data in incidents:
        incident_id = str(data["incident_id"])
        incident, created, attempts = _seed_sqlite_incident(db, data)
        if incident is None:
            summary["failed_operations"].append(
                {
                    "incident_id": incident_id,
                    "operation": "sqlite_seed",
                    "error": "Incident ID already belongs to a non-synthetic record; no data was changed.",
                }
            )
            continue
        if created:
            summary["incidents_created"] += 1
        else:
            summary["incidents_already_present"] += 1

        _retain_once(
            db,
            incident_id=incident_id,
            document_id=incident_id,
            memory_kind="incident",
            operation=lambda incident=incident: hindsight_service.retain_incident(incident),
            summary=summary,
        )
        for attempt, feedback in attempts:
            successful = attempt.status == FixAttemptStatus.SUCCEEDED
            memory_kind = "successful_fix" if successful else "failed_fix"
            document_id = f"{incident_id}:fix:{attempt.id}:{'succeeded' if successful else 'failed'}"
            if successful:
                operation = (
                    lambda incident=incident, attempt=attempt, feedback=feedback: hindsight_service.retain_successful_fix(
                        incident, attempt, feedback
                    )
                )
            else:
                operation = (
                    lambda incident=incident, attempt=attempt, feedback=feedback: hindsight_service.retain_failed_fix(
                        incident, attempt, feedback
                    )
                )
            _retain_once(
                db,
                incident_id=incident_id,
                document_id=document_id,
                memory_kind=memory_kind,
                operation=operation,
                summary=summary,
            )

    summary["memory_records_confirmed"] = (
        summary["memory_records_confirmed_this_run"]
        + summary["memory_records_already_confirmed"]
    )
    summary["incidents_requested"] = len(incidents)
    return summary


def main() -> int:
    records = load_dataset()
    init_db()
    with SessionLocal() as db:
        summary = seed_dataset(db, records)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 1 if summary["failed_operations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
