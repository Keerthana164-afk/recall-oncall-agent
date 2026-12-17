import json
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from dotenv import load_dotenv
from hindsight_client import (
    ListMemoryUnitsResponse,
    RecallResponse,
    RecallResult,
    ReflectResponse,
    RetainResponse,
    VersionResponse,
)
from hindsight_client_api.exceptions import ApiException

from app.models.incident import FeedbackType, FixAttemptStatus
from app.services import hindsight_service as service

_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(_BACKEND_ENV, override=False)


def _valid_integration_credentials() -> bool:
    key = os.getenv("HINDSIGHT_API_KEY", "").strip().lower()
    return bool(
        key
        and not key.startswith("replace-with-")
        and os.getenv("HINDSIGHT_BASE_URL", "").strip()
        and os.getenv("HINDSIGHT_BANK_ID", "").strip()
    )


class HindsightServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.client.get_version.return_value = VersionResponse(
            api_version="1.3.2",
            features={
                field: False
                for field in VersionResponse.model_fields["features"].annotation.model_fields
            },
        )
        self.client.retain.return_value = RetainResponse(
            success=True,
            bank_id="recall-platform-oncall",
            items_count=1,
            var_async=False,
        )
        self.client.recall.return_value = RecallResponse(
            results=[
                RecallResult(
                    id="memory-1",
                    text="A pool timeout followed a worker saturation event.",
                    type="world",
                    document_id="INC-42",
                    metadata={"incident_id": "INC-42"},
                )
            ],
            source_facts={},
            source_facts_truncated=False,
        )
        self.client.reflect.return_value = ReflectResponse(
            text="The retained incidents share a worker saturation pattern.",
        )
        self.client.list_memories.return_value = ListMemoryUnitsResponse(
            items=[],
            total=0,
            limit=10,
            offset=0,
        )
        self.client_factory = patch.object(service, "_get_client", return_value=self.client)
        self.client_factory.start()
        self.addCleanup(self.client_factory.stop)
        self.bank = patch.dict(os.environ, {"HINDSIGHT_BANK_ID": "recall-platform-oncall"})
        self.bank.start()
        self.addCleanup(self.bank.stop)

    def test_health_check_uses_sdk_version_endpoint(self) -> None:
        result = service.health_check()

        self.assertEqual(result["api_version"], "1.3.2")
        self.assertTrue(result["healthy"])
        self.client.get_version.assert_called_once_with()

    def test_retain_incident_preserves_identity_and_technical_evidence(self) -> None:
        incident = {
            "incident_id": "INC-42",
            "service_name": "payments",
            "description": "[SYNTHETIC] Elevated request failures",
            "error_code": "POOL_TIMEOUT",
            "logs": "connection pool exhausted",
            "deployment_id": "payments-2026.11.18.3",
            "deployment_context": "Worker concurrency increased.",
            "actual_root_cause": "worker saturation confirmed by on-call",
            "ai_hypotheses": ["Unverified hypothesis"],
        }

        result = service.retain_incident(incident)

        self.assertTrue(result["retained"])
        call = self.client.retain.call_args.kwargs
        self.assertEqual(call["bank_id"], "recall-platform-oncall")
        self.assertEqual(call["document_id"], "INC-42")
        self.assertEqual(call["metadata"]["synthetic"], "true")
        content = json.loads(call["content"])
        self.assertEqual(content["incident_id"], "INC-42")
        self.assertEqual(content["logs"], "connection pool exhausted")
        self.assertEqual(content["deployment_id"], "payments-2026.11.18.3")
        self.assertEqual(content["deployment_context"], "Worker concurrency increased.")
        self.assertEqual(call["update_mode"], "replace")
        self.assertNotIn("ai_hypotheses", content)

    def test_successful_fix_requires_engineer_confirmation_and_success_status(self) -> None:
        incident = {"incident_id": "INC-42", "service_name": "payments"}
        attempt = {
            "id": "attempt-7",
            "status": FixAttemptStatus.SUCCEEDED,
            "proposed_fix": "Increase the connection pool limit",
            "outcome": "Timeout rate returned to baseline",
        }
        confirmation = {
            "feedback_type": FeedbackType.FIX_SUCCEEDED,
            "confirmed_by": "on-call",
            "comments": "Verified metrics after deployment.",
            "confirmed_root_cause": "Worker saturation",
            "time_to_resolve_minutes": 27,
            "fix_attempt_id": "attempt-7",
        }

        result = service.retain_successful_fix(incident, attempt, confirmation)

        self.assertTrue(result["retained"])
        self.assertIn("engineer-confirmed", self.client.retain.call_args.kwargs["tags"])
        self.assertEqual(
            self.client.retain.call_args.kwargs["document_id"],
            "INC-42:fix:attempt-7:succeeded",
        )
        self.assertEqual(
            self.client.retain.call_args.kwargs["update_mode"], "replace"
        )
        attempt["status"] = FixAttemptStatus.INCONCLUSIVE
        with self.assertRaisesRegex(ValueError, "Only a succeeded"):
            service.retain_successful_fix(incident, attempt, confirmation)

    def test_successful_fix_rejects_unconfirmed_or_mismatched_feedback(self) -> None:
        incident = {"incident_id": "INC-42", "service_name": "payments"}
        attempt = {"id": "attempt-7", "status": "succeeded", "outcome": "fixed"}
        with self.assertRaisesRegex(ValueError, "must confirm"):
            service.retain_successful_fix(
                incident,
                attempt,
                {"feedback_type": "other", "confirmed_by": "on-call"},
            )
        with self.assertRaisesRegex(ValueError, "refer to the supplied"):
            service.retain_successful_fix(
                incident,
                attempt,
                {
                    "feedback_type": "fix_succeeded",
                    "confirmed_by": "on-call",
                    "confirmed_root_cause": "Worker saturation",
                    "time_to_resolve_minutes": 27,
                    "fix_attempt_id": "different-attempt",
                },
            )
        self.client.retain.assert_not_called()

    def test_failed_fix_requires_failure_reason(self) -> None:
        result = service.retain_failed_fix(
            {"incident_id": "INC-42", "service_name": "payments"},
            {
                "id": "attempt-failed",
                "status": FixAttemptStatus.FAILED,
                "proposed_fix": "Roll back deployment",
                "outcome": "Error rate remained elevated.",
            },
            {
                "feedback_type": FeedbackType.FIX_FAILED,
                "confirmed_by": "on-call",
                "comments": "Queue depth continued rising.",
            },
        )

        self.assertTrue(result["retained"])
        payload = json.loads(self.client.retain.call_args.kwargs["content"])
        self.assertEqual(payload["why_it_failed"], "Error rate remained elevated.")
        self.assertEqual(
            payload["engineer_observations"]["comments"],
            "Queue depth continued rising.",
        )
        self.assertEqual(
            self.client.retain.call_args.kwargs["document_id"],
            "INC-42:fix:attempt-failed:failed",
        )
        self.assertEqual(
            self.client.retain.call_args.kwargs["update_mode"], "replace"
        )
        with self.assertRaisesRegex(ValueError, "Only a failed"):
            service.retain_failed_fix(
                {"incident_id": "INC-42", "service_name": "payments"},
                {"status": "succeeded", "outcome": "resolved"},
            )

    def test_failed_fix_serializes_uuid_identifiers(self) -> None:
        attempt_id = uuid4()
        service.retain_failed_fix(
            {"incident_id": "INC-42", "service_name": "payments"},
            {
                "id": attempt_id,
                "status": FixAttemptStatus.FAILED,
                "proposed_fix": "Roll back deployment",
                "outcome": "Error rate remained elevated.",
            },
        )

        payload = json.loads(self.client.retain.call_args.kwargs["content"])
        self.assertEqual(payload["fix_attempt"]["id"], str(attempt_id))

    def test_recall_returns_only_sdk_memories_and_source_metadata(self) -> None:
        result = service.recall_incidents(
            service_name="payments",
            symptoms="timeouts",
            error_signature="POOL_TIMEOUT",
            deployment_context="worker release",
        )

        self.assertEqual(len(result["results"]), 1)
        memory = result["results"][0]
        self.assertEqual(memory["id"], "memory-1")
        self.assertEqual(memory["document_id"], "INC-42")
        self.assertEqual(memory["metadata"]["incident_id"], "INC-42")
        self.assertEqual(result["source_facts"], {})
        query = self.client.recall.call_args.kwargs["query"]
        self.assertIn("Service: payments", query)
        self.assertIn("Error signature: POOL_TIMEOUT", query)
        self.assertTrue(self.client.recall.call_args.kwargs["include_source_facts"])

    def test_recall_and_list_memories_handle_empty_sdk_results(self) -> None:
        self.client.recall.return_value = RecallResponse(
            results=[],
            source_facts={},
            source_facts_truncated=False,
        )

        recalled = service.recall_incidents(service_name="payments")
        listed = service.list_memories(limit=10)

        self.assertEqual(recalled["results"], [])
        self.assertEqual(recalled["source_facts"], {})
        self.assertEqual(listed, {"items": [], "total": 0, "limit": 10, "offset": 0})

    def test_reflection_returns_sdk_answer_and_provenance(self) -> None:
        result = service.reflect_incidents(service_name="payments")

        self.assertEqual(
            result["text"],
            "The retained incidents share a worker saturation pattern.",
        )
        self.assertIsNone(result["based_on"])
        self.assertTrue(self.client.reflect.call_args.kwargs["include_facts"])

    def test_api_errors_are_translated_by_category(self) -> None:
        self.client.get_version.side_effect = ApiException(status=401, reason="Unauthorized")
        with self.assertRaises(service.HindsightAuthenticationError):
            service.health_check()

        self.client.recall.side_effect = ApiException(status=402, reason="Payment Required")
        with self.assertRaises(service.HindsightInsufficientCreditsError):
            service.recall_incidents()

        self.client.recall.side_effect = ApiException(status=404, reason="Not Found")
        with self.assertRaises(service.HindsightInvalidBankIDError):
            service.recall_incidents()


@unittest.skipUnless(
    _valid_integration_credentials(),
    "Hindsight Cloud credentials are not configured.",
)
class HindsightCloudIntegrationTests(unittest.TestCase):
    def test_real_cloud_health_check(self) -> None:
        result = service.health_check()
        self.assertTrue(result["healthy"])
        self.assertTrue(result["api_version"])


if __name__ == "__main__":
    unittest.main()
