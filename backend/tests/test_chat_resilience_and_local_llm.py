from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient
import httpx

from backend.config import settings
from backend.services import ai_engine


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, *, bad_json: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._bad_json = bad_json

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            req = httpx.Request("POST", "http://127.0.0.1:5272/v1/chat/completions")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=req, response=resp)

    def json(self) -> Any:
        if self._bad_json:
            raise ValueError("Invalid JSON payload")
        return self._payload


def _create_sample_project(client: TestClient, pm_headers: dict[str, str], title: str = "Resilience Tower") -> str:
    resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": title,
            "client_name": "Client Executive Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_chat_never_500_on_llm_failures_and_falls_back_to_rule_engine(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    project_id = _create_sample_project(client, pm_headers, "Anti-500 Resilience Tower")

    # 1. Timeout must NOT block on ThreadPoolExecutor shutdown and must fall back cleanly to 200
    monkeypatch.setattr(settings, "LLM_PROVIDER", "azure_openai")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "fake-azure-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 0.2)

    def slow_azure(system_prompt: str, message: str) -> str:
        time.sleep(5.0)
        return "too late"

    monkeypatch.setattr(ai_engine, "_call_azure_openai", slow_azure)
    t0 = time.perf_counter()
    r_timeout = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={"message": "Why are 2 Tower Cranes recommended?", "active_mode": "pm"},
    )
    elapsed = time.perf_counter() - t0
    assert r_timeout.status_code == 200
    assert elapsed < 4.5
    body_timeout = r_timeout.json()
    assert body_timeout["provider_used"] == "rule_engine"
    assert body_timeout["fallback_used"] is True
    assert body_timeout["assistant_message"]["content"]

    # 2. SSL / ConnectError, HTTP 429, HTTP 500, and malformed JSON -> all return 200 via rule_engine
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:5272/v1")
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 5.0)

    def raise_ssl(*args: Any, **kwargs: Any) -> Any:
        raise httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED")

    monkeypatch.setattr(ai_engine.httpx, "post", raise_ssl)
    r_ssl = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={"message": "Summarize crane utilization.", "active_mode": "pm"},
    )
    assert r_ssl.status_code == 200
    assert r_ssl.json()["provider_used"] == "rule_engine"
    assert r_ssl.json()["fallback_used"] is True

    for status_code in (429, 500):
        monkeypatch.setattr(
            ai_engine.httpx,
            "post",
            lambda *a, sc=status_code, **kw: _FakeResponse(sc, {}),
        )
        r_http = client.post(
            f"/api/projects/{project_id}/chat",
            headers=pm_headers,
            json={"message": "Explain schedule risks.", "active_mode": "pm"},
        )
        assert r_http.status_code == 200
        assert r_http.json()["provider_used"] == "rule_engine"
        assert r_http.json()["fallback_used"] is True

    # Malformed structure and invalid JSON
    for bad_resp in (_FakeResponse(200, {"unexpected": 123}), _FakeResponse(200, bad_json=True)):
        monkeypatch.setattr(ai_engine.httpx, "post", lambda *a, br=bad_resp, **kw: br)
        r_bad = client.post(
            f"/api/projects/{project_id}/chat",
            headers=pm_headers,
            json={"message": "What happens if we compress Superstructure?", "active_mode": "pm"},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["provider_used"] == "rule_engine"
        assert r_bad.json()["fallback_used"] is True


def test_local_llm_openai_compatible_response_and_citations(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    project_id = _create_sample_project(client, pm_headers, "Foundry Local Tower")
    local_secret = "local-secret-do-not-leak"

    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:5272/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "phi-4-mini")
    monkeypatch.setattr(settings, "LOCAL_LLM_API_KEY", local_secret)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake-openai")

    assert ai_engine.resolve_llm_provider() == "local_llm"
    assert ai_engine._provider_candidate_order() == ["local_llm", "rule_engine"]

    # Readiness reports local_llm as LIVE without leaking API key
    readiness = client.get("/api/system/readiness", headers=pm_headers)
    assert readiness.status_code == 200
    assert local_secret not in readiness.text
    llm_comp = readiness.json()["components"]["llm_provider"]
    assert llm_comp["status"] == "LIVE"
    assert llm_comp["active_provider"] == "local_llm"
    assert "phi-4-mini" in llm_comp["detail"]

    captured: list[dict[str, Any]] = []

    def fake_local_post(url: str, headers: dict[str, Any] | None = None, json: dict[str, Any] | None = None, timeout: float | None = None):
        captured.append({"url": url, "headers": headers or {}, "json": json or {}, "timeout": timeout})
        return _FakeResponse(
            200,
            {"choices": [{"message": {"content": "Phi-4 verified 2 Tower Cranes [P2][B1][B2][B3]."}}]},
        )

    monkeypatch.setattr(ai_engine.httpx, "post", fake_local_post)

    # Probe endpoint works with local_llm
    probe = client.post("/api/system/test-llm", headers=pm_headers)
    assert probe.status_code == 200
    assert probe.json()["provider_used"] == "local_llm"
    assert probe.json()["success"] is True

    # Chat endpoint routes to local_llm and returns B1-B3 citations
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    chat_resp = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={"message": "Why are 2 Tower Cranes recommended?", "active_mode": "pm"},
    )
    assert chat_resp.status_code == 200
    body = chat_resp.json()
    assert body["provider_used"] == "local_llm"
    assert body["fallback_used"] is False
    assert "Phi-4 verified" in body["assistant_message"]["content"]
    b_ids = [c["id"] for c in body["citations"] if c["id"].startswith("B")]
    assert b_ids == ["B1", "B2", "B3"]
    assert captured[-1]["url"] == "http://127.0.0.1:5272/v1/chat/completions"
    assert captured[-1]["json"]["model"] == "phi-4-mini"
    assert captured[-1]["headers"]["Authorization"] == f"Bearer {local_secret}"


def test_unreachable_local_llm_falls_back_gracefully_to_rule_engine(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    project_id = _create_sample_project(client, pm_headers, "Unreachable SLM Tower")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:59999/v1")

    def refuse_conn(*args: Any, **kwargs: Any) -> Any:
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(ai_engine.httpx, "post", refuse_conn)
    resp = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={"message": "Explain Tower Crane allocation.", "active_mode": "pm"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider_used"] == "rule_engine"
    assert body["fallback_used"] is True
    assert "Tower Crane" in body["assistant_message"]["content"]


def test_local_llm_enforces_cm_rbac_redaction(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    project_id = _create_sample_project(client, pm_headers, "CM Redaction SLM Tower")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "local_llm")
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:5272/v1")
    monkeypatch.setattr(settings, "LOCAL_LLM_MODEL", "phi-4-mini")

    outbound_payloads: list[dict[str, Any]] = []

    def capture_local_post(url: str, headers: dict[str, Any] | None = None, json: dict[str, Any] | None = None, timeout: float | None = None):
        outbound_payloads.append(json or {})
        return _FakeResponse(
            200,
            {"choices": [{"message": {"content": "Operational crane & manpower summary [P1][P2][B1]."}}]},
        )

    monkeypatch.setattr(ai_engine.httpx, "post", capture_local_post)

    cm_resp = client.post(
        f"/api/projects/{project_id}/chat",
        headers=cm_headers,
        json={"message": "Summarize cranes and project cost.", "active_mode": "construction"},
    )
    assert cm_resp.status_code == 200
    cm_body = cm_resp.json()
    assert cm_body["provider_used"] == "local_llm"
    assert len(outbound_payloads) == 1

    sys_prompt = outbound_payloads[0]["messages"][0]["content"]
    assert "cost_module" not in sys_prompt
    assert "procurement_module" not in sys_prompt
    assert "unit_cost_usd_per_sqm" not in sys_prompt
    assert "total_cost_millions" not in sys_prompt

    cit_ids = [c["id"] for c in cm_body["citations"]]
    assert "P3" not in cit_ids
    for c in cm_body["citations"]:
        assert "$" not in c["label"] and "$" not in c["detail"]


def test_auth_config_auto_local_session_fail_closed_for_entra(
    client: TestClient,
    monkeypatch,
) -> None:
    # Hybrid mode with AUTO_LOCAL_SESSION=True -> auto_local_session=True
    monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(settings, "AUTO_LOCAL_SESSION", True)
    r_hybrid = client.get("/api/auth/config")
    assert r_hybrid.status_code == 200
    assert r_hybrid.json()["auto_local_session"] is True

    # AUTH_MODE="entra" without tenant/client configured -> STILL fail-closed (auto_local_session=False)
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", None)
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", None)
    r_entra_unconfigured = client.get("/api/auth/config")
    assert r_entra_unconfigured.status_code == 200
    assert r_entra_unconfigured.json()["auto_local_session"] is False

    # AUTH_MODE="entra" with tenant/client configured -> auto_local_session=False
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", "shimizu-tenant")
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", "planie-client")
    r_entra_full = client.get("/api/auth/config")
    assert r_entra_full.status_code == 200
    assert r_entra_full.json()["auto_local_session"] is False
    assert r_entra_full.json()["entra_enabled"] is True

    # Demo accounts contain neutral role titles and zero personal names
    monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
    accts = client.get("/api/auth/demo-accounts")
    assert accts.status_code == 200
    full_names = [item["full_name"] for item in accts.json()]
    assert full_names == ["Project Manager", "Construction Manager", "Procurement Lead"]
