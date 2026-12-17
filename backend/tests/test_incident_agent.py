import unittest
from uuid import UUID
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import create_database_engine, init_db
from app.models.incident import (
    Feedback,
    FeedbackType,
    FixAttempt,
    FixAttemptStatus,
    HindsightSubmission,
    Incident,
    IncidentSeverity,
    IncidentStatus,
    IncidentTimelineEvent,
    Investigation,
)
from app.schemas.feedback import FixFailedRequest, FixWorkedRequest
from app.services.hindsight_service import HindsightServiceError
from app.services.incident_agent import record_fix_failed, record_fix_worked


class IncidentAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine("sqlite://")
        init_db(self.engine)
        self.db = Session(self.engine)
        self.incident = Incident(
            incident_id="INC-FEEDBACK-1",
            service_name="payments",
            description="Elevated payment timeouts",
            error_code="POOL_TIMEOUT",
            severity=IncidentSeverity.HIGH,
            status=IncidentStatus.INVESTIGATING,
        )
        self.investigation = Investigation(incident=self.incident)
        self.db.add(self.investigation)
        self.db.commit()
        self.db.refresh(self.incident)
        self.db.refresh(self.investigation)

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def test_fix_worked_saves_confirmation_resolves_and_retains_once(self) -> None:
        request = FixWorkedRequest(
            submission_id=UUID("00000000-0000-0000-0000-000000000101"),
            investigation_id=self.investigation.id,
            attempted_fix="Increase worker connection pool",
            successful_resolution="Timeouts returned to baseline",
            confirmed_root_cause="Pool saturation after traffic spike",
            time_to_resolve_minutes=27,
            engineer_notes="Verified error rate and queue depth.",
            confirmed_by="on-call",
        )
        retained = {
            "success": True,
            "retained": True,
            "items_count": 1,
            "operation_id": "op-success",
        }
        def verify_before_resolving(
            incident: Incident, attempt: FixAttempt, feedback: Feedback
        ) -> dict[str, object]:
            self.assertEqual(incident.status, IncidentStatus.INVESTIGATING)
            self.assertEqual(attempt.status, FixAttemptStatus.SUCCEEDED)
            self.assertEqual(feedback.confirmed_root_cause, request.confirmed_root_cause)
            return retained

        with patch(
            "app.services.incident_agent.hindsight_service.retain_successful_fix",
            side_effect=verify_before_resolving,
        ) as retain, patch(
            "app.services.incident_agent.hindsight_service.recall_incidents",
            return_value={"results": [], "source_facts": {}},
        ):
            result = record_fix_worked(self.db, self.incident.incident_id, request)
            retry = record_fix_worked(self.db, self.incident.incident_id, request)

        self.assertEqual(result.incident_status, IncidentStatus.RESOLVED)
        self.assertEqual(result.hindsight_status, "retained")
        self.assertEqual(retry.hindsight_status, "already_retained")
        self.assertEqual(result.fix_attempt_id, retry.fix_attempt_id)
        self.assertEqual(self.incident.actual_root_cause, request.confirmed_root_cause)
        self.assertIsNotNone(self.incident.resolved_at)
        self.assertEqual(
            self.db.scalar(select(FixAttempt).where(FixAttempt.id == request.submission_id)).status,
            FixAttemptStatus.SUCCEEDED,
        )
        feedback = self.db.scalar(
            select(Feedback).where(Feedback.fix_attempt_id == request.submission_id)
        )
        self.assertEqual(feedback.feedback_type, FeedbackType.FIX_SUCCEEDED)
        self.assertEqual(feedback.time_to_resolve_minutes, 27)
        self.assertEqual(self.db.query(IncidentTimelineEvent).count(), 1)
        self.assertEqual(retain.call_count, 1)

    def test_fix_failed_keeps_incident_open_and_reinvestigates_once(self) -> None:
        request = FixFailedRequest(
            submission_id=UUID("00000000-0000-0000-0000-000000000102"),
            investigation_id=self.investigation.id,
            attempted_fix="Restart payment workers",
            reason_for_failure="Timeout rate remained elevated",
            additional_observations="Queue depth continued rising.",
            performed_by="on-call",
        )
        retained = {
            "success": True,
            "retained": True,
            "items_count": 1,
            "operation_id": "op-failed",
        }
        def verify_before_reopening(
            incident: Incident, attempt: FixAttempt, feedback: Feedback
        ) -> dict[str, object]:
            self.assertEqual(incident.status, IncidentStatus.INVESTIGATING)
            self.assertEqual(attempt.status, FixAttemptStatus.FAILED)
            self.assertEqual(feedback.comments, request.additional_observations)
            return retained

        with patch(
            "app.services.incident_agent.hindsight_service.retain_failed_fix",
            side_effect=verify_before_reopening,
        ) as retain, patch(
            "app.services.investigation_service.hindsight_service.recall_incidents",
            return_value={"results": [], "source_facts": {}},
        ) as recall:
            result = record_fix_failed(self.db, self.incident.incident_id, request)
            retry = record_fix_failed(self.db, self.incident.incident_id, request)

        self.assertEqual(result.incident_status, IncidentStatus.OPEN)
        self.assertEqual(retry.incident_status, IncidentStatus.OPEN)
        self.assertEqual(result.hindsight_status, "retained")
        self.assertIsNotNone(result.investigation)
        self.assertEqual(
            result.investigation.investigation_id,
            retry.investigation.investigation_id,
        )
        self.assertEqual(
            self.db.scalar(
                select(FixAttempt).where(FixAttempt.id == request.submission_id)
            ).status,
            FixAttemptStatus.FAILED,
        )
        self.assertEqual(self.db.query(FixAttempt).count(), 1)
        self.assertEqual(self.db.query(IncidentTimelineEvent).count(), 1)
        self.assertEqual(retain.call_count, 1)
        self.assertEqual(recall.call_count, 1)

    def test_hindsight_failure_is_reported_and_same_submission_can_retry(self) -> None:
        request = FixWorkedRequest(
            submission_id=UUID("00000000-0000-0000-0000-000000000103"),
            investigation_id=self.investigation.id,
            attempted_fix="Increase worker pool",
            successful_resolution="Timeouts cleared",
            confirmed_root_cause="Worker saturation",
            time_to_resolve_minutes=12,
            confirmed_by="on-call",
        )
        with patch(
            "app.services.incident_agent.hindsight_service.retain_successful_fix",
            side_effect=[
                HindsightServiceError("Hindsight authentication failed."),
                {"success": True, "retained": True, "items_count": 1},
            ],
        ) as retain:
            first = record_fix_worked(self.db, self.incident.incident_id, request)
            second = record_fix_worked(self.db, self.incident.incident_id, request)

        self.assertEqual(first.hindsight_status, "failed")
        self.assertEqual(first.hindsight_error, "Hindsight authentication failed.")
        self.assertEqual(second.hindsight_status, "retained")
        self.assertEqual(self.db.query(FixAttempt).count(), 1)
        self.assertEqual(self.db.query(Feedback).count(), 1)
        submission = self.db.get(HindsightSubmission, request.submission_id)
        self.assertEqual(submission.retention_status, "retained")
        self.assertEqual(retain.call_count, 2)


if __name__ == "__main__":
    unittest.main()
