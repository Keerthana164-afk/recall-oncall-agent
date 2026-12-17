import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from groq import APIStatusError
from pydantic import SecretStr

from app.services.fallback_provider import (
    FallbackInvestigationProvider,
    get_investigation_provider,
)
from app.services.groq_provider import (
    GroqInvestigationProvider,
    GroqProviderError,
)
from app.services.provider_interface import HistoricalEvidence, HistoricalFix


def _completion(content: str) -> dict[str, object]:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": content,
                }
            }
        ]
    }


def _analysis(**overrides: object) -> str:
    data: dict[str, object] = {
        "likely_root_cause": "Worker saturation after a concurrency change",
        "root_cause_status": "hypothesis",
        "recommended_actions": ["Compare worker utilization before and after the change."],
        "missing_information": ["Worker utilization graphs are missing."],
        "confidence": 0.78,
        "explanation": "The current logs and accepted memory share a timeout pattern.",
    }
    data.update(overrides)
    return json.dumps(data)


def _historical_evidence() -> HistoricalEvidence:
    return HistoricalEvidence(
        source_id="mem-actual-42",
        source_uri="https://hindsight.example/source/42",
        title="Historical payment incident INC-42",
        text="Payment worker pool timed out.",
        service_name="payments",
        error_signature="POOL_TIMEOUT",
        record_type="failed_fix",
        successful_fixes=[
            HistoricalFix(
                source_id="fix-actual-42",
                description="Reduce worker concurrency",
                outcome="Confirmed stable after the rollback.",
            )
        ],
        failed_fixes=[
            HistoricalFix(
                source_id="fix-actual-43",
                description="Restart workers",
                outcome="Timeouts continued.",
            )
        ],
    )


class GroqInvestigationProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.provider = GroqInvestigationProvider(
            api_key="test-key-not-for-logs",
            primary_model="openai/gpt-oss-120b",
            fallback_model="openai/gpt-oss-20b",
            client=self.client,
            sleep=Mock(),
        )
        self.incident = {
            "incident_id": "INC-CURRENT-1",
            "service_name": "payments",
            "description": "Elevated payment timeouts",
            "error_code": "POOL_TIMEOUT",
            "severity": "high",
            "logs": "connection pool exhausted",
            "recent_deployment": True,
            "deployment_id": "payments-2026.12.17.2",
            "deployment_context": "Worker concurrency changed.",
        }

    def test_provider_factory_keeps_baseline_and_selects_groq_explicitly(self) -> None:
        self.assertIsInstance(
            get_investigation_provider("fallback"),
            FallbackInvestigationProvider,
        )
        with patch(
            "app.core.config.settings",
            SimpleNamespace(
                groq_api_key=SecretStr("configured-test-key"),
                groq_primary_model="openai/gpt-oss-120b",
                groq_fallback_model="openai/gpt-oss-20b",
            ),
        ):
            provider = get_investigation_provider("groq")

        self.assertIsInstance(provider, GroqInvestigationProvider)
        self.assertEqual(provider.primary_model, "openai/gpt-oss-120b")
        self.assertEqual(provider.fallback_model, "openai/gpt-oss-20b")

    def test_successful_response_is_validated_and_evidence_is_source_grounded(self) -> None:
        self.client.chat.completions.create.return_value = _completion(_analysis())

        result = self.provider.investigate(
            self.incident,
            [{"id": "mem-actual-42", "text": "Accepted Hindsight memory"}],
            [_historical_evidence()],
        )

        self.assertEqual(result.provider, "groq")
        self.assertEqual(result.confidence, 0.78)
        self.assertEqual(
            result.root_cause,
            "HYPOTHESIS: Worker saturation after a concurrency change",
        )
        self.assertIn("Recommended actions (not executed)", result.summary)
        self.assertIn("Restart workers", result.summary)
        self.assertEqual(
            [reference.source_id for reference in result.source_references],
            ["mem-actual-42"],
        )
        self.assertEqual(
            [fix.source_id for fix in result.failed_fixes],
            ["fix-actual-43"],
        )
        self.assertEqual(
            self.client.chat.completions.create.call_args.kwargs["response_format"][
                "json_schema"
            ]["strict"],
            True,
        )

    def test_transient_primary_failures_retry_then_switch_to_fallback(self) -> None:
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        unavailable = APIStatusError(
            "service unavailable",
            response=httpx.Response(503, request=request),
            body=None,
        )
        self.client.chat.completions.create.side_effect = [
            unavailable,
            unavailable,
            _completion(_analysis()),
        ]

        result = self.provider.investigate(self.incident, [], [])

        self.assertEqual(result.provider_label, "Groq · openai/gpt-oss-20b")
        calls = self.client.chat.completions.create.call_args_list
        self.assertEqual(
            [call.kwargs["model"] for call in calls],
            [
                "openai/gpt-oss-120b",
                "openai/gpt-oss-120b",
                "openai/gpt-oss-20b",
            ],
        )

    def test_invalid_primary_output_switches_to_validated_fallback(self) -> None:
        self.client.chat.completions.create.side_effect = [
            _completion('{"root_cause": "unvalidated"}'),
            _completion(_analysis(root_cause_status="insufficient_evidence")),
        ]

        result = self.provider.investigate(self.incident, [], [])

        self.assertEqual(result.provider_label, "Groq · openai/gpt-oss-20b")
        self.assertEqual(result.root_cause, "UNKNOWN")
        self.assertEqual(
            self.client.chat.completions.create.call_args_list[0].kwargs["model"],
            "openai/gpt-oss-120b",
        )

    def test_invalid_tool_arguments_are_rejected_without_accessing_other_records(self) -> None:
        self.client.chat.completions.create.side_effect = [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call-malformed",
                                    "type": "function",
                                    "function": {
                                        "name": "inspect_historical_evidence",
                                        "arguments": "not-json",
                                    },
                                },
                                {
                                    "id": "call-unknown",
                                    "type": "function",
                                    "function": {
                                        "name": "inspect_historical_evidence",
                                        "arguments": '{"source_id":"invented-id"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            },
            _completion(_analysis()),
        ]

        self.provider.investigate(
            self.incident,
            [],
            [_historical_evidence()],
        )

        follow_up = self.client.chat.completions.create.call_args_list[1].kwargs
        tool_results = [
            message for message in follow_up["messages"] if message["role"] == "tool"
        ]
        self.assertEqual(len(tool_results), 2)
        self.assertTrue(
            all(
                "Invalid arguments" in message["content"]
                for message in tool_results
            )
        )
        self.assertNotIn("invented-id", str(tool_results))

    def test_valid_tool_call_reads_only_the_requested_supplied_evidence(self) -> None:
        self.client.chat.completions.create.side_effect = [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call-valid",
                                    "type": "function",
                                    "function": {
                                        "name": "inspect_historical_evidence",
                                        "arguments": '{"source_id":"mem-actual-42"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            _completion(_analysis()),
        ]

        self.provider.investigate(
            self.incident,
            [],
            [_historical_evidence()],
        )

        follow_up = self.client.chat.completions.create.call_args_list[1].kwargs
        tool_result = next(
            message for message in follow_up["messages"] if message["role"] == "tool"
        )
        returned_evidence = json.loads(tool_result["content"])
        self.assertEqual(returned_evidence["source_id"], "mem-actual-42")
        self.assertEqual(
            returned_evidence["source_uri"],
            "https://hindsight.example/source/42",
        )
        self.assertEqual(tool_result["tool_call_id"], "call-valid")

    def test_both_model_failures_raise_clear_error_without_exposing_api_key(self) -> None:
        self.client.chat.completions.create.side_effect = [
            _completion("not json"),
            _completion("not json"),
        ]

        with self.assertRaises(GroqProviderError) as raised:
            self.provider.investigate(self.incident, [], [])

        message = str(raised.exception)
        self.assertIn("openai/gpt-oss-120b", message)
        self.assertIn("openai/gpt-oss-20b", message)
        self.assertIn("invalid or malformed structured response", message)
        self.assertNotIn("test-key-not-for-logs", message)


if __name__ == "__main__":
    unittest.main()
