from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from backend.config import settings
from backend.database import get_db
from backend.models import AuditLog, ProjectRun, ProjectTask, ReviewRecord
from backend.services import ai_engine
from backend.tests.test_int01_schedule_intake import SYNTHETIC_WP1_MSPDI_XML


class _FakeAzureResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


def _snapshot_counts(client: TestClient, project_id: str) -> dict[str, object]:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
        return {
            "task_version": proj.task_version if proj else None,
            "review_status": proj.review_status if proj else None,
            "task_count": db.query(ProjectTask).filter(ProjectTask.project_id == project_id).count(),
            "review_count": db.query(ReviewRecord).filter(ReviewRecord.project_id == project_id).count(),
            "audit_count": db.query(AuditLog).filter(AuditLog.project_id == project_id).count(),
        }
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_ai04_direct_tool_calling_proof_and_idor_guard(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "AI04 Tool Calling Tower",
            "client_name": "Synthetic Engineering Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "28000",
            "target_duration_months": "15",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("synthetic.xml", SYNTHETIC_WP1_MSPDI_XML, "application/xml")},
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    # Introduce 1 genuine WBS-R01 finding on A102
    tasks = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers).json()["tasks"]
    edited = []
    for t in tasks:
        edited.append(
            {
                "wbs_code": t["wbs_code"],
                "task_name": t["task_name"],
                "work_package": t["work_package"],
                "start_week": t["start_week"],
                "duration_weeks": t["duration_weeks"],
                "weight_pct": t["weight_pct"],
                "percent_complete": t["percent_complete"],
                "is_milestone": t["is_milestone"],
                "calendar_name": t["calendar_name"],
                "predecessors": [] if t["wbs_code"] == "A102" else t["predecessors"],
            }
        )
    assert client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json={"tasks": edited}).status_code == 200
    before_counts = _snapshot_counts(client, proj_id)

    monkeypatch.setattr(settings, "LLM_PROVIDER", "azure_openai")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "az-tool-secret")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-5.4-mini")

    recorded_requests: list[dict[str, Any]] = []

    def fake_azure_tool_roundtrip(
        url: str,
        headers: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> _FakeAzureResponse:
        payload = json or {}
        recorded_requests.append(payload)
        if len(recorded_requests) == 1:
            assert payload["tools"][0]["function"]["name"] == "check_wbs_draft"
            return _FakeAzureResponse(
                {
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_wbs_1",
                                        "type": "function",
                                        "function": {
                                            "name": "check_wbs_draft",
                                            "arguments": f'{{"project_id": "{proj_id}"}}',
                                        },
                                    }
                                ],
                            },
                        }
                    ]
                }
            )
        # Round 2 receives real read-only check_wbs_draft JSON result
        tool_msg = payload["messages"][-1]
        assert tool_msg["role"] == "tool"
        assert tool_msg["tool_call_id"] == "call_wbs_1"
        import json as _json

        tool_data = _json.loads(tool_msg["content"])
        assert tool_data["draft_version"] == 2
        assert tool_data["findings"][0]["rule_id"] == "WBS-R01"
        assert tool_data["findings"][0]["activity_id"] == "A102"
        return _FakeAzureResponse(
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                f"Read-only check of draft v{tool_data['draft_version']} found "
                                f"[{tool_data['findings'][0]['rule_id']}] on activity "
                                f"{tool_data['findings'][0]['activity_id']} [P1]."
                            ),
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(ai_engine.httpx, "post", fake_azure_tool_roundtrip)

    resp = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=pm_headers,
        json={"message": "Review this WBS draft for missing links."},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider_used"] == "azure_openai"
    assert body["fallback_used"] is False
    assert len(recorded_requests) == 2
    assert "draft v2" in body["assistant_message"]["content"]
    assert "WBS-R01" in body["assistant_message"]["content"]
    assert "A102" in body["assistant_message"]["content"]
    assert _snapshot_counts(client, proj_id) == before_counts

    # Cross-project IDOR attempt: LLM returns tool call targeting another project_id -> blocked & falls back cleanly
    def idor_tool_call(
        url: str,
        headers: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> _FakeAzureResponse:
        return _FakeAzureResponse(
            {
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_idor",
                                    "type": "function",
                                    "function": {
                                        "name": "check_wbs_draft",
                                        "arguments": '{"project_id": "00000000-0000-0000-0000-000000000000"}',
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        )

    monkeypatch.setattr(ai_engine.httpx, "post", idor_tool_call)
    idor_resp = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=cm_headers,
        json={"message": "Check another project's WBS", "active_mode": "construction"},
    )
    assert idor_resp.status_code == 200
    assert idor_resp.json()["provider_used"] == "rule_engine"
    assert idor_resp.json()["fallback_used"] is True
    assert "$" not in idor_resp.json()["assistant_message"]["content"]
