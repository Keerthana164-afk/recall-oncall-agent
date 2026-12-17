import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.core.database import create_database_engine, init_db
from app.models.incident import (
    Feedback,
    FixAttempt,
    FixAttemptStatus,
    Incident,
    IncidentStatus,
    Investigation,
    SeedMemoryReceipt,
)
from app.seed_incidents import load_dataset, seed_dataset
from app.services.hindsight_service import HindsightServiceError


class SyntheticSeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine("sqlite://")
        init_db(self.engine)
        self.db = Session(self.engine)
        self.records = load_dataset(
            Path(__file__).resolve().parents[2] / "data" / "incidents.json"
        )

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    @staticmethod
    def _retained(*_: object, **__: object) -> dict[str, object]:
        return {"success": True, "retained": True, "items_count": 1}

    def test_dataset_has_twenty_unique_marked_incidents_and_repeated_patterns(self) -> None:
        identifiers = [item["incident_id"] for item in self.records]
        services = {item["service_name"] for item in self.records}
        signatures = [item["error_signature"] for item in self.records]

        self.assertEqual(len(self.records), 20)
        self.assertEqual(len(set(identifiers)), 20)
        self.assertTrue(all(item["synthetic"] is True for item in self.records))
        self.assertTrue(all(item["description"].startswith("[SYNTHETIC]") for item in self.records))
        self.assertTrue(all(item["logs"].startswith("[SYNTHETIC]") for item in self.records))
        self.assertIn("checkout-service", services)
        self.assertIn("payment-service", services)
        self.assertIn("authentication-service", services)
        self.assertLess(len(set(signatures)), len(signatures))

    def test_seed_is_idempotent_for_sqlite_and_confirmed_hindsight_documents(self) -> None:
        attempts_count = sum(len(item["troubleshooting_attempts"]) for item in self.records)
        successful_attempts = sum(
            attempt["status"] == "succeeded"
            for item in self.records
            for attempt in item["troubleshooting_attempts"]
        )
        failed_attempts = attempts_count - successful_attempts
        retained = self._retained

        with (
            patch("app.seed_incidents.hindsight_service.retain_incident", side_effect=retained) as retain_incident,
            patch("app.seed_incidents.hindsight_service.retain_successful_fix", side_effect=retained) as retain_success,
            patch("app.seed_incidents.hindsight_service.retain_failed_fix", side_effect=retained) as retain_failed,
        ):
            first = seed_dataset(self.db, self.records)
            second = seed_dataset(self.db, self.records)

        expected_memory_records = 20 + attempts_count
        self.assertEqual(first["incidents_created"], 20)
        self.assertEqual(first["memory_records_confirmed"], expected_memory_records)
        self.assertEqual(first["failed_operations"], [])
        self.assertEqual(second["incidents_created"], 0)
        self.assertEqual(second["incidents_already_present"], 20)
        self.assertEqual(second["memory_records_already_confirmed"], expected_memory_records)
        self.assertEqual(retain_incident.call_count, 20)
        self.assertEqual(retain_success.call_count, successful_attempts)
        self.assertEqual(retain_failed.call_count, failed_attempts)
        self.assertEqual(self.db.query(Incident).count(), 20)
        self.assertEqual(self.db.query(Investigation).count(), 20)
        self.assertEqual(self.db.query(FixAttempt).count(), attempts_count)
        self.assertEqual(self.db.query(Feedback).count(), attempts_count)
        self.assertEqual(self.db.query(SeedMemoryReceipt).count(), expected_memory_records)

        unresolved = [
            item["incident_id"]
            for item in self.records
            if item["engineer_confirmed_outcome"]["status"] == "unresolved"
        ]
        for incident_id in unresolved:
            incident = self.db.query(Incident).filter_by(incident_id=incident_id).one()
            self.assertEqual(incident.status, IncidentStatus.OPEN)
            self.assertIsNone(incident.resolved_at)
        self.assertEqual(
            self.db.query(FixAttempt).filter_by(status=FixAttemptStatus.FAILED).count(),
            failed_attempts,
        )

    def test_failed_hindsight_operation_is_reported_and_retried_without_duplication(self) -> None:
        first_call = True

        def retain_incident(_: object) -> dict[str, object]:
            nonlocal first_call
            if first_call:
                first_call = False
                raise HindsightServiceError("Synthetic Hindsight failure.")
            return self._retained()

        with (
            patch("app.seed_incidents.hindsight_service.retain_incident", side_effect=retain_incident) as retain,
            patch("app.seed_incidents.hindsight_service.retain_successful_fix", side_effect=self._retained),
            patch("app.seed_incidents.hindsight_service.retain_failed_fix", side_effect=self._retained),
        ):
            first = seed_dataset(self.db, self.records)
            retry = seed_dataset(self.db, self.records)

        self.assertEqual(len(first["failed_operations"]), 1)
        self.assertEqual(first["failed_operations"][0]["error"], "Synthetic Hindsight failure.")
        self.assertEqual(retry["failed_operations"], [])
        self.assertEqual(retry["memory_records_confirmed_this_run"], 1)
        self.assertEqual(retain.call_count, 21)
        self.assertEqual(self.db.query(Incident).count(), 20)
        self.assertEqual(self.db.query(SeedMemoryReceipt).count(), 20 + sum(
            len(item["troubleshooting_attempts"]) for item in self.records
        ))


if __name__ == "__main__":
    unittest.main()
