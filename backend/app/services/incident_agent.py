"""Engineer-confirmed feedback, append-only fix history, and learning."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.incident import (
    Feedback,
    FeedbackType,
    FixAttempt,
    FixAttemptStatus,
    HindsightSubmission,
    Incident,
    IncidentStatus,
    IncidentTimelineEvent,
    Investigation,
    TimelineActorType,
    utc_now,
)
from app.schemas.feedback import (
    FeedbackWorkflowResponse,
    FixFailedRequest,
    FixWorkedRequest,
)
from app.services import hindsight_service
from app.services.hindsight_service import HindsightServiceError
from app.services.investigation_service import (
    get_investigation_result,
    investigate_existing_incident,
)


def _find_incident(db: Session, incident_id: str) -> Incident:
    incident = db.scalar(
        select(Incident).where(Incident.incident_id == incident_id)
    )
    if incident is None:
        raise LookupError(f"Incident '{incident_id}' was not found.")
    return incident


def _find_investigation(
    db: Session,
    incident: Incident,
    requested_id: UUID | None,
    existing_attempt: FixAttempt | None,
) -> Investigation:
    investigation_id = (
        existing_attempt.investigation_id
        if existing_attempt is not None
        else requested_id
    )
    if investigation_id is not None:
        if (
            existing_attempt is not None
            and requested_id is not None
            and requested_id != existing_attempt.investigation_id
        ):
            raise LookupError("submission_id is already linked to another investigation.")
        investigation = db.get(Investigation, investigation_id)
        if investigation is None or investigation.incident_id != incident.id:
            raise LookupError("Investigation does not belong to this incident.")
        return investigation
    investigation = db.scalar(
        select(Investigation)
        .where(Investigation.incident_id == incident.id)
        .order_by(Investigation.created_at.desc())
    )
    if investigation is None:
        raise LookupError("No investigation exists for this incident.")
    return investigation


def _feedback_for_attempt(
    db: Session, attempt_id: UUID, feedback_type: FeedbackType
) -> Feedback | None:
    return db.scalar(
        select(Feedback).where(
            Feedback.fix_attempt_id == attempt_id,
            Feedback.feedback_type == feedback_type,
        )
    )


def _submission_for_attempt(
    db: Session, attempt_id: UUID
) -> HindsightSubmission:
    submission = db.get(HindsightSubmission, attempt_id)
    if submission is None:
        submission = HindsightSubmission(
            fix_attempt_id=attempt_id,
            retention_status="pending",
        )
        db.add(submission)
        db.flush()
    return submission


def _retain_outcome(
    db: Session,
    incident: Incident,
    attempt: FixAttempt,
    feedback: Feedback,
    submission: HindsightSubmission,
    *,
    succeeded: bool,
) -> tuple[str, str | None, dict[str, Any] | None]:
    if submission.retention_status == "retained":
        return "already_retained", None, submission.retention_result
    try:
        result = (
            hindsight_service.retain_successful_fix(incident, attempt, feedback)
            if succeeded
            else hindsight_service.retain_failed_fix(incident, attempt, feedback)
        )
    except HindsightServiceError as error:
        submission.retention_status = "failed"
        submission.retention_error = str(error)
        submission.retention_result = None
        db.commit()
        return "failed", str(error), None

    succeeded_by_service = result.get("success") is True
    submission.retention_status = "retained" if succeeded_by_service else "failed"
    submission.retention_error = (
        None
        if succeeded_by_service
        else "Hindsight did not confirm retention."
    )
    submission.retention_result = dict(result)
    db.commit()
    return (
        submission.retention_status,
        submission.retention_error,
        submission.retention_result,
    )


def _validate_reused_attempt(
    attempt: FixAttempt,
    *,
    investigation: Investigation,
    proposed_fix: str,
    outcome: str,
    status: FixAttemptStatus,
    performed_by: str,
) -> None:
    if (
        attempt.investigation_id != investigation.id
        or attempt.proposed_fix != proposed_fix
        or attempt.outcome != outcome
        or attempt.status != status
        or attempt.performed_by != performed_by
    ):
        raise ValueError(
            "submission_id was already used for a different fix attempt."
        )


def _create_or_reuse_feedback(
    db: Session,
    *,
    investigation: Investigation,
    submission_id: UUID,
    proposed_fix: str,
    outcome: str,
    status: FixAttemptStatus,
    feedback_type: FeedbackType,
    confirmed_by: str,
    comments: str,
    confirmed_root_cause: str | None = None,
    time_to_resolve_minutes: int | None = None,
) -> tuple[FixAttempt, Feedback, HindsightSubmission]:
    attempt = db.get(FixAttempt, submission_id)
    if attempt is not None:
        _validate_reused_attempt(
            attempt,
            investigation=investigation,
            proposed_fix=proposed_fix,
            outcome=outcome,
            status=status,
            performed_by=confirmed_by,
        )
        feedback = _feedback_for_attempt(db, attempt.id, feedback_type)
        if feedback is None:
            raise ValueError("The saved fix attempt has no matching engineer feedback.")
        if (
            feedback.confirmed_root_cause != confirmed_root_cause
            or feedback.time_to_resolve_minutes != time_to_resolve_minutes
            or feedback.comments != comments
            or feedback.confirmed_by != confirmed_by
        ):
            raise ValueError(
                "submission_id was already used for different engineer feedback."
            )
        submission = _submission_for_attempt(db, attempt.id)
        return attempt, feedback, submission

    last_attempt_number = db.scalar(
        select(func.max(FixAttempt.attempt_number)).where(
            FixAttempt.investigation_id == investigation.id
        )
    )
    attempt = FixAttempt(
        id=submission_id,
        investigation_id=investigation.id,
        attempt_number=(last_attempt_number or 0) + 1,
        proposed_fix=proposed_fix,
        status=status,
        outcome=outcome,
        performed_by=confirmed_by,
    )
    feedback = Feedback(
        investigation_id=investigation.id,
        fix_attempt=attempt,
        feedback_type=feedback_type,
        confirmed_root_cause=confirmed_root_cause,
        time_to_resolve_minutes=time_to_resolve_minutes,
        comments=comments,
        confirmed_by=confirmed_by,
    )
    submission = HindsightSubmission(
        fix_attempt_id=submission_id,
        retention_status="pending",
    )
    db.add_all([attempt, feedback, submission])
    db.commit()
    return attempt, feedback, submission


def _apply_outcome_state(
    db: Session,
    incident: Incident,
    investigation: Investigation,
    attempt: FixAttempt,
    feedback: Feedback,
    *,
    succeeded: bool,
) -> None:
    if succeeded:
        incident.status = IncidentStatus.RESOLVED
        incident.resolved_at = incident.resolved_at or utc_now()
        incident.actual_root_cause = feedback.confirmed_root_cause
        event_type = "fix_confirmed_succeeded"
        message = f"Engineer {feedback.confirmed_by} confirmed the fix succeeded."
    else:
        incident.status = IncidentStatus.OPEN
        incident.resolved_at = None
        event_type = "fix_confirmed_failed"
        message = f"Engineer {feedback.confirmed_by} reported that the fix failed."

    existing_events = db.scalars(
        select(IncidentTimelineEvent).where(
            IncidentTimelineEvent.incident_id == incident.id,
            IncidentTimelineEvent.event_type == event_type,
        )
    ).all()
    has_timeline_event = any(
        event.event_data.get("submission_id") == str(attempt.id)
        for event in existing_events
    )
    if not has_timeline_event:
        db.add(
            IncidentTimelineEvent(
                incident=incident,
                investigation_id=investigation.id,
                event_type=event_type,
                actor_type=TimelineActorType.ENGINEER,
                actor=feedback.confirmed_by,
                message=message,
                event_data={
                    "fix_attempt_id": str(attempt.id),
                    "feedback_id": str(feedback.id),
                    "submission_id": str(attempt.id),
                },
            )
        )
    db.commit()


def record_fix_worked(
    db: Session,
    incident_id: str,
    request: FixWorkedRequest,
) -> FeedbackWorkflowResponse:
    """Persist an engineer-confirmed successful resolution and learn from it."""
    incident = _find_incident(db, incident_id)
    existing_attempt = db.get(FixAttempt, request.submission_id)
    investigation = _find_investigation(
        db, incident, request.investigation_id, existing_attempt
    )
    attempt, feedback, submission = _create_or_reuse_feedback(
        db,
        investigation=investigation,
        submission_id=request.submission_id,
        proposed_fix=request.attempted_fix,
        outcome=request.successful_resolution,
        status=FixAttemptStatus.SUCCEEDED,
        feedback_type=FeedbackType.FIX_SUCCEEDED,
        confirmed_by=request.confirmed_by,
        comments=request.engineer_notes,
        confirmed_root_cause=request.confirmed_root_cause,
        time_to_resolve_minutes=request.time_to_resolve_minutes,
    )
    hindsight_status, hindsight_error, hindsight_result = _retain_outcome(
        db, incident, attempt, feedback, submission, succeeded=True
    )
    _apply_outcome_state(
        db, incident, investigation, attempt, feedback, succeeded=True
    )
    return FeedbackWorkflowResponse(
        outcome="fix_worked",
        incident_id=incident.incident_id,
        fix_attempt_id=attempt.id,
        feedback_id=feedback.id,
        incident_status=incident.status,
        hindsight_status=hindsight_status,
        hindsight_error=hindsight_error,
        hindsight_result=hindsight_result,
    )


def record_fix_failed(
    db: Session,
    incident_id: str,
    request: FixFailedRequest,
) -> FeedbackWorkflowResponse:
    """Persist a failed attempt, retain it, and trigger one fresh investigation."""
    incident = _find_incident(db, incident_id)
    existing_attempt = db.get(FixAttempt, request.submission_id)
    investigation = _find_investigation(
        db, incident, request.investigation_id, existing_attempt
    )
    attempt, feedback, submission = _create_or_reuse_feedback(
        db,
        investigation=investigation,
        submission_id=request.submission_id,
        proposed_fix=request.attempted_fix,
        outcome=request.reason_for_failure,
        status=FixAttemptStatus.FAILED,
        feedback_type=FeedbackType.FIX_FAILED,
        confirmed_by=request.performed_by,
        comments=request.additional_observations,
    )
    hindsight_status, hindsight_error, hindsight_result = _retain_outcome(
        db, incident, attempt, feedback, submission, succeeded=False
    )
    _apply_outcome_state(
        db, incident, investigation, attempt, feedback, succeeded=False
    )

    if submission.followup_investigation_id is not None:
        followup = get_investigation_result(
            db, submission.followup_investigation_id
        )
    else:
        followup = investigate_existing_incident(
            db,
            incident,
            triggered_by_fix_attempt_id=attempt.id,
        )
        submission.followup_investigation_id = followup.investigation_id
        db.commit()

    return FeedbackWorkflowResponse(
        outcome="fix_failed",
        incident_id=incident.incident_id,
        fix_attempt_id=attempt.id,
        feedback_id=feedback.id,
        incident_status=incident.status,
        hindsight_status=hindsight_status,
        hindsight_error=hindsight_error,
        hindsight_result=hindsight_result,
        investigation=followup,
    )
