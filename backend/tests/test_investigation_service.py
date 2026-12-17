import json
import unittest

from sqlalchemy.orm import Session

from app.core.database import create_database_engine, init_db
from app.models.incident import EvidenceReference, Incident, Investigation
from app.schemas.incident import IncidentCreate
from app.services.hindsight_service import HindsightServiceError
from app.services.investigation_service import (
    get_investigation_result,
    investigate_incident,
)


def _incident(**overrides: object) -> IncidentCreate:
    values: dict[str, object] = {
        "incident_id": "INC-500",
        "service_name": "payments",
        "description": "Elevated payment request failures",
        "error_code": "POOL_TIMEOUT",
        "severity": "high",
        "logs": "connection pool exhausted",
        "recent_deployment": True,
    }
    values.update(overrides)
    return IncidentCreate.model_validate(values)


class InvestigationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine("sqlite://")
        init_db(self.engine)
        self.db = Session(self.engine)

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    @staticmethod
    def _recall(result: dict[str, object]):
        def recall(**_: object) -> dict[str, object]:
            return result
        return recall

    def test_empty_memory_bank_returns_baseline_with_unknown_root_cause(self) -> None:
        result = investigate_incident(
            self.db,
            _incident(),
            recall_operation=self._recall({"results": [], "source_facts": {}}),
        )

        self.assertEqual(result.root_cause, "UNKNOWN")
        self.assertEqual(result.accepted_memories, [])
        self.assertEqual(result.hindsight_status, "available")
        self.assertIn("not an LLM", result.provider_label)
        self.assertEqual(self.db.query(Incident).count(), 1)

    def test_memory_off_skips_recall_and_passes_no_history_to_provider(self) -> None:
        calls = 0

        def recall(**_: object) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return {
                "results": [
                    {
                        "id": "should-not-be-read",
                        "text": "payments DB_POOL_EXHAUSTED",
                    }
                ],
                "source_facts": {},
            }

        result = investigate_incident(
            self.db,
            _incident(),
            recall_operation=recall,
            memory_enabled=False,
        )

        self.assertEqual(calls, 0)
        self.assertEqual(result.hindsight_status, "disabled")
        self.assertEqual(result.accepted_memories, [])
        self.assertEqual(result.historical_incidents, [])
        self.assertEqual(result.successful_fixes, [])
        self.assertEqual(result.failed_fixes, [])
        self.assertEqual(self.db.query(EvidenceReference).count(), 0)

    def test_relevant_memory_and_confirmed_successful_fix_are_surfaced(self) -> None:
        retained = {
            "record_type": "engineer_confirmed_successful_fix",
            "incident": {
                "incident_id": "INC-42",
                "service_name": "payments",
                "error_code": "POOL_TIMEOUT",
            },
            "fix_attempt": {
                "status": "succeeded",
                "proposed_fix": "Increase the worker connection pool",
                "outcome": "Timeouts returned to baseline",
            },
            "engineer_confirmation": {"confirmed_by": "on-call"},
        }
        failed = {
            "record_type": "failed_troubleshooting_attempt",
            "incident": {
                "incident_id": "INC-43",
                "service_name": "payments",
                "error_code": "POOL_TIMEOUT",
            },
            "fix_attempt": {
                "status": "failed",
                "proposed_fix": "Restart the payment workers",
                "outcome": "Timeouts continued",
            },
        }
        recalled = {
            "results": [
                {
                    "id": "memory-42",
                    "text": json.dumps(retained),
                    "metadata": {"record_type": retained["record_type"]},
                },
                {
                    "id": "memory-43",
                    "text": json.dumps(failed),
                    "metadata": {"record_type": failed["record_type"]},
                },
            ],
            "source_facts": {},
        }

        result = investigate_incident(
            self.db, _incident(), recall_operation=self._recall(recalled)
        )

        self.assertEqual(len(result.accepted_memories), 2)
        self.assertEqual(result.matching_services, ["payments"])
        self.assertEqual(result.matching_error_signatures, ["POOL_TIMEOUT"])
        self.assertEqual(
            result.successful_fixes[0].description,
            "Increase the worker connection pool",
        )
        self.assertEqual(
            result.failed_fixes[0].description,
            "Restart the payment workers",
        )
        self.assertEqual(len(result.source_references), 2)

    def test_irrelevant_memory_is_rejected_and_saved_as_evidence_decision(self) -> None:
        recalled = {
            "results": [
                {
                    "id": "memory-other",
                    "text": "The catalog image renderer failed with a corrupt PNG.",
                    "metadata": {"service_name": "catalog"},
                }
            ],
            "source_facts": {},
        }

        result = investigate_incident(
            self.db, _incident(), recall_operation=self._recall(recalled)
        )

        self.assertEqual(result.accepted_memories, [])
        self.assertEqual(result.rejected_memories[0].memory_id, "memory-other")
        self.assertEqual(result.historical_incidents, [])
        self.assertEqual(self.db.query(EvidenceReference).count(), 1)

    def test_memory_without_real_identifier_is_not_cited_or_passed_to_provider(self) -> None:
        result = investigate_incident(
            self.db,
            _incident(),
            recall_operation=self._recall(
                {
                    "results": [
                        {
                            "text": "payments POOL_TIMEOUT but no source identifier",
                        }
                    ],
                    "source_facts": {},
                }
            ),
        )

        self.assertEqual(result.accepted_memories, [])
        self.assertEqual(result.historical_incidents, [])
        self.assertEqual(result.source_references, [])
        self.assertEqual(self.db.query(EvidenceReference).count(), 0)

    def test_hindsight_unavailable_returns_result_and_persists_incident(self) -> None:
        def unavailable(**_: object) -> dict[str, object]:
            raise HindsightServiceError("Hindsight is unavailable.")

        result = investigate_incident(
            self.db, _incident(), recall_operation=unavailable
        )

        self.assertEqual(result.hindsight_status, "unavailable")
        self.assertEqual(result.hindsight_error, "Hindsight is unavailable.")
        self.assertEqual(result.root_cause, "UNKNOWN")
        self.assertEqual(self.db.query(Incident).count(), 1)
        self.assertEqual(self.db.query(Investigation).count(), 1)

    def test_missing_evidence_is_explicit(self) -> None:
        result = investigate_incident(
            self.db,
            _incident(error_code=None, logs=None, recent_deployment=False),
            recall_operation=self._recall({"results": [], "source_facts": {}}),
        )

        self.assertIn(
            "No error signature (error_code) was provided.",
            result.missing_information,
        )
        self.assertIn("No logs were provided.", result.missing_information)
        self.assertIn("No relevant historical evidence was available.", result.missing_information)

    def test_successful_response_is_persisted_and_can_be_loaded(self) -> None:
        result = investigate_incident(
            self.db,
            _incident(),
            recall_operation=self._recall({"results": [], "source_facts": {}}),
        )

        persisted = get_investigation_result(self.db, result.investigation_id)

        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.investigation_id, result.investigation_id)
        self.assertEqual(persisted.incident_id, "INC-500")
        self.assertEqual(persisted.provider, "fallback")
        self.assertEqual(self.db.query(Investigation).one().ai_hypotheses, [])


if __name__ == "__main__":
    unittest.main()
