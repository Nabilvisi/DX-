from __future__ import annotations

from fastapi.testclient import TestClient

from backend.config import settings


def test_system_readiness_hides_secrets_and_reports_5_components(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    secret_val = "super-secret-key-123"
    # Test with Gemini key mocked via settings
    orig_key = settings.GEMINI_API_KEY
    settings.GEMINI_API_KEY = secret_val
    try:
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
        assert comps["llm_provider"]["active_provider"] == "gemini"
        assert comps["ocr_vision"]["status"] == "LIVE"
        assert comps["database_engine"]["connected"] is True
    finally:
        settings.GEMINI_API_KEY = orig_key

    # test-llm endpoint RBAC
    cm_test = client.post("/api/system/test-llm", headers=cm_headers)
    assert cm_test.status_code == 403

    pm_test = client.post("/api/system/test-llm", headers=pm_headers)
    assert pm_test.status_code == 200
    assert pm_test.json()["provider_used"] == "rule_engine"
    assert pm_test.json()["success"] is False
