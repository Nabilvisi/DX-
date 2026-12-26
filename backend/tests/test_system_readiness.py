from __future__ import annotations

from fastapi.testclient import TestClient

from backend.config import settings


def test_system_readiness_hides_secrets_and_reports_5_components(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    secret_val = "super-secret-azure-key-123"
    monkeypatch.setattr(settings, "AI_POLICY_MODE", "enterprise_approved")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", secret_val)
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "blocked-gemini-key")

    resp = client.get("/api/system/readiness", headers=pm_headers)
    assert resp.status_code == 200
    assert secret_val not in resp.text

    data = resp.json()
    comps = data["components"]
    assert set(comps.keys()) == {
        "sharepoint_graph",
        "llm_provider",
        "ocr_vision",
        "auth_mode",
        "database_engine",
    }
    for c in comps.values():
        assert c["status"] in ("LIVE", "LOCAL_FALLBACK", "MISSING_CONFIG")
    assert comps["llm_provider"]["status"] == "LIVE"
    assert comps["llm_provider"]["active_provider"] == "azure_openai"
    assert comps["ocr_vision"]["status"] == "LIVE"
    assert comps["ocr_vision"]["active_provider"] == "azure_openai_vision"
    assert comps["database_engine"]["connected"] is True

    # Reset Azure -> public Gemini key must NOT activate Gemini chat or vision
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", None)
    resp_blocked = client.get("/api/system/readiness", headers=pm_headers)
    assert resp_blocked.status_code == 200
    comps_b = resp_blocked.json()["components"]
    assert comps_b["llm_provider"]["active_provider"] == "rule_engine"
    assert comps_b["ocr_vision"]["active_provider"] != "gemini_vision"

    # test-llm endpoint RBAC
    cm_test = client.post("/api/system/test-llm", headers=cm_headers)
    assert cm_test.status_code == 403

    pm_test = client.post("/api/system/test-llm", headers=pm_headers)
    assert pm_test.status_code == 200
    assert pm_test.json()["provider_used"] == "rule_engine"
    assert pm_test.json()["success"] is False
