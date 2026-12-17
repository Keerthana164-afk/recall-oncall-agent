import unittest
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import create_database_engine, init_db
from app.models import (
    EvidenceReference,
    EvidenceType,
    Feedback,
    FeedbackType,
    FixAttempt,
    FixAttemptStatus,
    Incident,
    IncidentSeverity,
    IncidentTimelineEvent,
    Investigation,
    TimelineActorType,
)
from app.schemas.feedback import FeedbackCreate
from app.schemas.incident import IncidentCreate, IncidentUpdate
from app.schemas.investigation import EvidenceReferenceCreate, FixAttemptCreate


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine("sqlite://")
        init_db(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def create_incident(self, incident_id: str = "INC-100") -> Incident:
        incident = Incident(
            incident_id=incident_id,
            service_name="payments",
            description="Elevated request failures",
            severity=IncidentSeverity.HIGH,
        )
        self.session.add(incident)
        self.session.flush()
        return incident

    def test_database_initialization_and_related_history(self) -> None:
        self.assertIn("incidents", inspect(self.engine).get_table_names())
        self.assertIn("fix_attempts", inspect(self.engine).get_table_names())
        self.assertIn(
            "deployment_context",
            {column["name"] for column in inspect(self.engine).get_columns("incidents")},
        )
        historical_incident = self.create_incident("INC-099")
        incident = self.create_incident()
        investigation = Investigation(
            incident=incident,
            ai_hypotheses=["A recent deployment caused the failures."],
        )
        evidence = EvidenceReference(
            investigation=investigation,
            evidence_type=EvidenceType.HISTORICAL_INCIDENT,
            source_incident=historical_incident,
            title="Similar payment incident",
        )
        attempt = FixAttempt(
            investigation=investigation,
            attempt_number=1,
            proposed_fix="Roll back deployment",
            status=FixAttemptStatus.FAILED,
            outcome="Error rate remained elevated.",
            performed_by="engineer@example.com",
            attempted_at=datetime(2026, 12, 16, 12, tzinfo=timezone.utc),
        )
        feedback = Feedback(
            investigation=investigation,
            fix_attempt=attempt,
            feedback_type=FeedbackType.FIX_FAILED,
            comments="Rollback did not resolve the incident.",
            confirmed_by="engineer@example.com",
        )
        timeline_event = IncidentTimelineEvent(
            incident=incident,
            investigation=investigation,
            event_type="hypothesis_recorded",
            actor_type=TimelineActorType.AI,
            actor="recall",
            message="Recorded a deployment-related hypothesis.",
        )
        self.session.add_all([evidence, attempt, feedback, timeline_event])
        self.session.commit()

        loaded_incident = self.session.scalar(
            select(Incident).where(Incident.incident_id == "INC-100")
        )
        self.assertIsNotNone(loaded_incident)
        self.assertEqual(len(loaded_incident.investigations), 1)
        loaded_investigation = loaded_incident.investigations[0]
        self.assertEqual(
            loaded_investigation.ai_hypotheses,
            ["A recent deployment caused the failures."],
        )
        self.assertEqual(loaded_investigation.evidence_references[0].source_incident_id,
                         historical_incident.id)
        self.assertEqual(loaded_investigation.fix_attempts[0].status,
                         FixAttemptStatus.FAILED)
        self.assertEqual(loaded_investigation.feedback[0].feedback_type,
                         FeedbackType.FIX_FAILED)
        self.assertEqual(loaded_incident.timeline_events[0].actor_type,
                         TimelineActorType.AI)
        self.assertEqual(loaded_incident.created_at.utcoffset().total_seconds(), 0)
        self.assertEqual(
            loaded_investigation.fix_attempts[0].attempted_at.utcoffset().total_seconds(),
            0,
        )

    def test_existing_sqlite_database_adds_deployment_context_columns(self) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE incidents DROP COLUMN deployment_context")
            connection.exec_driver_sql("ALTER TABLE incidents DROP COLUMN deployment_id")

        init_db(self.engine)

        columns = {column["name"] for column in inspect(self.engine).get_columns("incidents")}
        self.assertIn("deployment_id", columns)
        self.assertIn("deployment_context", columns)

    def test_failed_attempt_is_immutable_and_new_attempt_preserves_history(self) -> None:
        incident = self.create_incident()
        investigation = Investigation(incident=incident)
        first_attempt = FixAttempt(
            investigation=investigation,
            attempt_number=1,
            proposed_fix="Increase worker count",
            status=FixAttemptStatus.FAILED,
            outcome="Queue depth continued to grow.",
            performed_by="on-call",
        )
        self.session.add(first_attempt)
        self.session.commit()

        first_attempt.outcome = "This failure was overwritten."
        with self.assertRaisesRegex(ValueError, "Fix attempts are immutable"):
            self.session.commit()
        self.session.rollback()

        with self.assertRaises(IntegrityError):
            self.session.execute(
                update(FixAttempt)
                .where(FixAttempt.id == first_attempt.id)
                .values(outcome="Bulk update bypass")
            )
        self.session.rollback()

        second_attempt = FixAttempt(
            investigation_id=investigation.id,
            attempt_number=2,
            proposed_fix="Revert the worker configuration",
            status=FixAttemptStatus.SUCCEEDED,
            outcome="Queue depth returned to normal.",
            performed_by="on-call",
        )
        self.session.add(second_attempt)
        self.session.commit()

        attempts = self.session.scalars(
            select(FixAttempt).order_by(FixAttempt.attempt_number)
        ).all()
        self.assertEqual([attempt.status for attempt in attempts], [
            FixAttemptStatus.FAILED,
            FixAttemptStatus.SUCCEEDED,
        ])
        self.assertEqual(attempts[0].outcome, "Queue depth continued to grow.")

    def test_schemas_reject_invalid_or_unconfirmed_input(self) -> None:
        with self.assertRaises(ValidationError):
            IncidentCreate(
                incident_id="INC-101",
                service_name=" ",
                description="Something failed",
                severity="high",
            )

        IncidentUpdate(resolved_at=datetime(2026, 12, 16, 12))
        deployment_incident = IncidentCreate(
            incident_id="SYNTH-API-1",
            service_name="checkout",
            description="[SYNTHETIC] Deployment context test.",
            severity="medium",
            deployment_id="checkout-2026.11.14.2",
            deployment_context="A pool setting changed.",
        )
        self.assertEqual(deployment_incident.deployment_id, "checkout-2026.11.14.2")

        with self.assertRaises(ValidationError):
            EvidenceReferenceCreate(
                evidence_type=EvidenceType.HISTORICAL_INCIDENT,
                title="Unlinked historical evidence",
            )

        with self.assertRaises(ValidationError):
            FeedbackCreate(
                feedback_type=FeedbackType.ROOT_CAUSE_CONFIRMED,
                comments="The hypothesis was correct.",
                confirmed_by="on-call",
            )

        with self.assertRaises(ValidationError):
            FixAttemptCreate(
                attempt_number=0,
                proposed_fix="Restart service",
                status=FixAttemptStatus.FAILED,
                outcome="It did not work.",
                performed_by="on-call",
            )


if __name__ == "__main__":
    unittest.main()
