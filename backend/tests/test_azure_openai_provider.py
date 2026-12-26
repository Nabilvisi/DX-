from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import httpx

from backend.config import settings
from backend.services import ai_engine, vision_extractor


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            req = httpx.Request("POST", "https://azure.example/openai")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("mock error", request=req, response=resp)

    def json(self) -> dict[str, Any]:
        return self._payload


def test_azure_openai_auto_priority_and_explicit_mode(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    azure_secret = "az-secret-never-leak-999"
    monkeypatch.setattr(settings, "AI_POLICY_MODE", "enterprise_approved")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com/")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", azure_secret)
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_VERSION", "2024-10-21")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake-openai")

    assert ai_engine.resolve_llm_provider() == "azure_openai"
    assert ai_engine._provider_candidate_order() == ["azure_openai", "rule_engine"]

    # Readiness reports azure_openai as LIVE for both LLM and Vision without leaking key
    readiness_resp = client.get("/api/system/readiness", headers=pm_headers)
    assert readiness_resp.status_code == 200
    assert azure_secret not in readiness_resp.text
    comps = readiness_resp.json()["components"]
    assert comps["llm_provider"]["status"] == "LIVE"
    assert comps["llm_provider"]["active_provider"] == "azure_openai"
    assert "gpt-4o-planie" in comps["llm_provider"]["detail"]
    assert comps["ocr_vision"]["status"] == "LIVE"
    assert comps["ocr_vision"]["active_provider"] == "azure_openai_vision"

    # Mocked HTTP transport checks exact URL, api-key header, and payload
    captured_calls: list[dict[str, Any]] = []

    def fake_httpx_post(url: str, headers: dict[str, Any] | None = None, json: dict[str, Any] | None = None, timeout: float | None = None):
        captured_calls.append({"url": url, "headers": headers or {}, "json": json or {}, "timeout": timeout})
        return _FakeResponse(
            200,
            {"choices": [{"message": {"content": "Azure OpenAI validated tower crane recommendation [P2][B1]."}}]},
        )

    monkeypatch.setattr(ai_engine.httpx, "post", fake_httpx_post)

    # Probe endpoint routes to azure_openai
    test_resp = client.post("/api/system/test-llm", headers=pm_headers)
    assert test_resp.status_code == 200
    test_body = test_resp.json()
    assert test_body["provider_used"] == "azure_openai"
    assert test_body["success"] is True
    assert captured_calls[-1]["url"] == (
        "https://shimizu-aoai.openai.azure.com/openai/deployments/gpt-4o-planie/chat/completions?api-version=2024-10-21"
    )
    assert captured_calls[-1]["headers"]["api-key"] == azure_secret

    # Explicit LLM_PROVIDER="azure_openai" + project chat + CM RBAC stripping
    monkeypatch.setattr(settings, "LLM_PROVIDER", "azure_openai")
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "AOAI Pilot Tower",
            "client_name": "Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]

    cm_chat = client.post(
        f"/api/projects/{project_id}/chat",
        headers=cm_headers,
        json={"message": "Explain tower cranes", "active_mode": "construction"},
    )
    assert cm_chat.status_code == 200
    assert cm_chat.json()["provider_used"] == "azure_openai"
    cm_sys_prompt = captured_calls[-1]["json"]["messages"][0]["content"]
    assert "cost_module" not in cm_sys_prompt
    assert "total_cost_millions" not in cm_sys_prompt


def test_azure_openai_graceful_fallback_and_vision(monkeypatch) -> None:
    monkeypatch.setattr(settings, "AI_POLICY_MODE", "enterprise_approved")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "az-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini")

    def failing_azure(*args, **kwargs):
        return _FakeResponse(503, {})

    monkeypatch.setattr(ai_engine.httpx, "post", failing_azure)
    assert not hasattr(ai_engine, "_call_gemini")

    ctx = {
        "title": "Fallback Tower",
        "client_name": "Client",
        "gfa_sqm": 45000,
        "effective_duration_months": 18,
        "kpis": {"overall_progress_pct": 25, "schedule_variance_days": 0},
        "equipment_module": {"items": [], "site_logistics": {}},
        "manpower_module": {"peak_workers": 180},
        "matched_benchmarks": [],
    }
    res = ai_engine.run_ai_chat("Why 2 cranes?", ctx, user_role="pm")
    assert res.provider_used == "rule_engine"
    assert res.fallback_used is True

    # Vision extraction uses Azure OpenAI when configured
    def ok_vision_post(url: str, headers: dict[str, Any] | None = None, json: dict[str, Any] | None = None, timeout: float | None = None):
        assert "/openai/deployments/gpt-4o-planie/chat/completions" in url
        assert headers["api-key"] == "az-key"
        return _FakeResponse(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": '{"project_title":"Scanned Spec","gfa_sqm":58000,"floors_above":20,"basements":2,"structural_system":"RC Core","key_milestones":[],"equipment_hints":[],"long_lead_items":[],"schedule_notes":[],"confidence_0_to_100":91}'
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(vision_extractor.httpx, "post", ok_vision_post)
    extracted = vision_extractor.extract_with_vision([(b"fake-png-bytes", "image/png")], "spec.png")
    assert extracted is not None
    assert extracted["gfa_sqm"] == 58000
    assert extracted["confidence_0_to_100"] == 91
