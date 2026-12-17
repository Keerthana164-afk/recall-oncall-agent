import asyncio
import json
from urllib.parse import urlsplit
import unittest
from uuid import uuid4
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.core.database import create_database_engine, get_db, init_db
from app.main import app
from app.services.hindsight_service import HindsightServiceError
from app.services.provider_interface import InvestigationProviderError


async def _request(
    method: str,
    target: str,
    payload: dict[str, object] | None = None,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, object], list[tuple[bytes, bytes]]]:
    parsed = urlsplit(target)
    body = json.dumps(payload).encode() if payload is not None else b""
    request_sent = False
    response_start: dict[str, object] = {}
    response_body = bytearray()

    async def receive() -> dict[str, object]:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        if message["type"] == "http.response.start":
            response_start.update(message)
        elif message["type"] == "http.response.body":
            response_body.extend(message.get("body", b""))

    request_headers = [(b"host", b"testserver")]
    if payload is not None:
        request_headers.extend(
            [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
        )
    request_headers.extend(headers or [])
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode(),
        "query_string": parsed.query.encode(),
        "root_path": "",
        "headers": request_headers,
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    await app(scope, receive, send)
    return (
        int(response_start["status"]),
        json.loads(response_body or b"{}"),
        response_start.get("headers", []),
    )


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_database_engine("sqlite://")
        init_db(self.engine)

        def override_db():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_db] = override_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()

    def request(
        self,
        method: str,
        target: str,
        payload: dict[str, object] | None = None,
        headers: list[tuple[bytes, bytes]] | None = None,
    ):
        return asyncio.run(_request(method, target, payload, headers))

    def test_incident_crud_timeline_history_and_investigation_routes(self) -> None:
        with patch(
            "app.api.incidents.retain_incident",
            return_value={"success": True, "retained": True, "items_count": 1},
        ) as retain, patch(
            "app.services.investigation_service.hindsight_service.recall_incidents",
            return_value={"results": [], "source_facts": {}},
        ):
            status, created, _ = self.request(
                "POST",
                "/api/incidents",
                {
                    "incident_id": "API-100",
                    "service_name": "payments",
                    "description": "Elevated payment timeouts",
                    "severity": "high",
                },
            )
            self.assertEqual(status, 201)
            self.assertIsNone(created["error"])
            self.assertEqual(created["data"]["incident"]["incident_id"], "API-100")
            retain.assert_called_once()

            status, listed, _ = self.request("GET", "/api/incidents?limit=10")
            self.assertEqual(status, 200)
            self.assertEqual(listed["data"]["total"], 1)

            status, detail, _ = self.request("GET", "/api/incidents/API-100")
            self.assertEqual(status, 200)
            self.assertEqual(detail["data"]["incident"]["service_name"], "payments")

            status, timeline, _ = self.request(
                "GET", "/api/incidents/API-100/timeline"
            )
            self.assertEqual(status, 200)
            self.assertEqual(timeline["data"], [])

            status, history, _ = self.request("GET", "/api/history")
            self.assertEqual(status, 200)
            self.assertEqual(history["data"]["items"][0]["incident"]["incident_id"], "API-100")

            status, investigated, _ = self.request(
                "POST", "/api/incidents/API-100/investigate"
            )
            self.assertEqual(status, 201)
            self.assertEqual(investigated["data"]["root_cause"], "UNKNOWN")
            status, detail, _ = self.request("GET", "/api/incidents/API-100")
            self.assertEqual(status, 200)
            self.assertEqual(len(detail["data"]["investigations"]), 1)

            status, health, _ = self.request("GET", "/api/health")
            self.assertEqual(status, 200)
            self.assertEqual(health["data"]["database"], "connected")

    def test_resolve_and_fail_routes_keep_outcomes_and_statuses_correct(self) -> None:
        with patch(
            "app.api.incidents.retain_incident",
            return_value={"success": True, "retained": True, "items_count": 1},
        ), patch(
            "app.services.investigation_service.hindsight_service.recall_incidents",
            return_value={"results": [], "source_facts": {}},
        ), patch(
            "app.services.incident_agent.hindsight_service.retain_successful_fix",
            return_value={"success": True, "retained": True, "items_count": 1},
        ), patch(
            "app.services.incident_agent.hindsight_service.retain_failed_fix",
            return_value={"success": True, "retained": True, "items_count": 1},
        ):
            self.request(
                "POST",
                "/api/incidents",
                {
                    "incident_id": "API-200",
                    "service_name": "payments",
                    "description": "Timeouts",
                    "severity": "high",
                },
            )
            self.request("POST", "/api/incidents/API-200/investigate")

            status, resolved, _ = self.request(
                "POST",
                "/api/incidents/API-200/resolve",
                {
                    "submission_id": str(uuid4()),
                    "attempted_fix": "Increase pool capacity",
                    "successful_resolution": "Timeouts cleared",
                    "confirmed_root_cause": "Pool saturation",
                    "time_to_resolve_minutes": 14,
                    "engineer_notes": "Verified metrics.",
                    "confirmed_by": "on-call",
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(resolved["data"]["incident_status"], "resolved")

            status, failed, _ = self.request(
                "POST",
                "/api/incidents/API-200/fail",
                {
                    "submission_id": str(uuid4()),
                    "attempted_fix": "Restart workers",
                    "reason_for_failure": "Timeouts continued",
                    "additional_observations": "Queue depth grew.",
                    "performed_by": "on-call",
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(failed["data"]["incident_status"], "open")
            self.assertIsNotNone(failed["data"]["investigation"])

            status, timeline, _ = self.request(
                "GET", "/api/incidents/API-200/timeline"
            )
            self.assertEqual(status, 200)
            self.assertEqual(len(timeline["data"]), 2)

    def test_memory_endpoints_use_mocked_hindsight_operations(self) -> None:
        with patch(
            "app.api.memory.health_check",
            return_value={
                "healthy": True,
                "api_version": "1.3.2",
                "features": {"recall": True},
            },
        ) as health, patch(
            "app.api.memory.list_memories",
            return_value={"items": [{"id": "m-1"}], "total": 1, "limit": 10, "offset": 0},
        ) as records, patch(
            "app.api.memory.reflect_incidents",
            return_value={"text": "No recurring pattern.", "based_on": None},
        ) as insights:
            status, memory_status, _ = self.request("GET", "/api/memory/status")
            self.assertEqual(status, 200)
            self.assertTrue(memory_status["data"]["connected"])
            self.assertNotIn("api_key", str(memory_status).casefold())

            status, memory_records, _ = self.request(
                "GET", "/api/memory/records?limit=10&search_query=payments"
            )
            self.assertEqual(status, 200)
            self.assertEqual(memory_records["data"]["total"], 1)
            records.assert_called_once_with(
                limit=10, offset=0, search_query="payments"
            )

            status, memory_insights, _ = self.request(
                "GET", "/api/memory/insights?service_name=payments"
            )
            self.assertEqual(status, 200)
            self.assertEqual(memory_insights["data"]["text"], "No recurring pattern.")
            insights.assert_called_once()
            health.assert_called_once()

    def test_unavailable_hindsight_and_validation_return_consistent_errors(self) -> None:
        with patch(
            "app.api.memory.health_check",
            side_effect=HindsightServiceError("Hindsight is unavailable."),
        ):
            status, result, _ = self.request("GET", "/api/memory/status")
        self.assertEqual(status, 200)
        self.assertFalse(result["data"]["connected"])
        self.assertEqual(result["data"]["error"], "Hindsight is unavailable.")

        status, invalid, _ = self.request(
            "POST",
            "/api/incidents",
            {"incident_id": " ", "service_name": "payments"},
        )
        self.assertEqual(status, 422)
        self.assertEqual(invalid["error"]["code"], "VALIDATION_ERROR")

    def test_memory_off_investigation_does_not_call_hindsight_recall(self) -> None:
        with patch(
            "app.api.incidents.retain_incident",
            return_value={"success": True, "retained": True, "items_count": 1},
        ):
            status, created, _ = self.request(
                "POST",
                "/api/incidents",
                {
                    "incident_id": "API-MEMORY-OFF",
                    "service_name": "payments",
                    "description": "Synthetic test incident",
                    "severity": "high",
                },
            )
        self.assertEqual(status, 201)
        with patch(
            "app.services.investigation_service.hindsight_service.recall_incidents"
        ) as recall:
            status, result, _ = self.request(
                "POST",
                "/api/incidents/API-MEMORY-OFF/investigate?memory_enabled=false",
            )

        self.assertEqual(status, 201)
        self.assertEqual(result["data"]["hindsight_status"], "disabled")
        self.assertEqual(result["data"]["accepted_memories"], [])
        self.assertEqual(result["data"]["source_references"], [])
        recall.assert_not_called()

    def test_groq_provider_failure_returns_clear_gateway_error(self) -> None:
        with patch(
            "app.api.incidents.retain_incident",
            return_value={"success": True, "retained": True, "items_count": 1},
        ):
            status, _, _ = self.request(
                "POST",
                "/api/incidents",
                {
                    "incident_id": "API-GROQ-ERROR",
                    "service_name": "payments",
                    "description": "Synthetic provider error test",
                    "severity": "high",
                },
            )
        self.assertEqual(status, 201)

        with patch(
            "app.services.investigation_service.get_investigation_provider",
            side_effect=InvestigationProviderError(
                "Groq investigation failed for all configured models."
            ),
        ):
            status, result, _ = self.request(
                "POST",
                "/api/incidents/API-GROQ-ERROR/investigate?memory_enabled=false",
            )

        self.assertEqual(status, 502)
        self.assertIn(
            "Groq investigation failed for all configured models.",
            result["error"]["message"],
        )


if __name__ == "__main__":
    unittest.main()
