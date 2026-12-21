from __future__ import annotations

import asyncio
import io
from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.config import DEFAULT_JWT_SECRET, PLANIE_ROOT, Settings, settings
from backend.main import app, lifespan
from backend.security import sanitize_spreadsheet_cell
from backend.services import ai_engine, vision_extractor


def test_public_ai_providers_blocked_in_chat_and_vision(monkeypatch) -> None:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake-openai")

    assert ai_engine.resolve_llm_provider() == "rule_engine"
    assert ai_engine._provider_candidate_order() == ["rule_engine"]

    for forced in ("gemini", "openai"):
        monkeypatch.setattr(settings, "LLM_PROVIDER", forced)
        assert ai_engine.resolve_llm_provider() == "rule_engine"
        assert ai_engine._provider_candidate_order() == ["rule_engine"]

    def forbid_call(*args, **kwargs):
        raise AssertionError("Public AI provider must never be called")

    monkeypatch.setattr(ai_engine, "_call_gemini", forbid_call)
    monkeypatch.setattr(ai_engine, "_call_openai", forbid_call)
    monkeypatch.setattr(vision_extractor, "_call_gemini_vision", forbid_call)
    monkeypatch.setattr(vision_extractor, "_call_openai_vision", forbid_call)

    res = ai_engine.run_ai_chat("Summarize cranes", {"title": "Test", "gfa_sqm": 10000}, user_role="pm")
    assert res.provider_used == "rule_engine"

    vis = vision_extractor.extract_with_vision([(b"\x89PNG\r\n\x1a\n", "image/png")], "test.png")
    assert vis is None


def test_fail_closed_auth_defaults_and_startup_guards(client: TestClient, monkeypatch) -> None:
    fresh = Settings(_env_file=None)
    assert fresh.AUTO_LOCAL_SESSION is False

    # AUTH_MODE=entra never downgrades to hybrid
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", None)
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", None)
    assert settings.effective_auth_mode == "entra"
    assert client.get("/api/auth/demo-accounts").json() == []
    assert client.post("/api/auth/login", json={"email": "pm@shimizu-dx.com", "password": "planie2026"}).status_code == 403

    # Lifespan refuses default JWT_SECRET in production or entra mode
    async def _run_lifespan():
        async with lifespan(app):
            pass

    monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "JWT_SECRET", DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        asyncio.run(_run_lifespan())

    # Lifespan refuses AUTH_MODE=entra without Entra config
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "JWT_SECRET", "non-default-test-secret-0123456789abcdef")
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    with pytest.raises(RuntimeError, match="ENTRA_TENANT_ID"):
        asyncio.run(_run_lifespan())


def test_trusted_proxy_rate_limiting(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "")

    # Spoofed X-Forwarded-For must be ignored when TRUSTED_PROXY_IPS is empty
    for idx in range(2):
        r = client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
            json={"email": "pm@shimizu-dx.com", "password": "wrong"},
        )
        assert r.status_code == 401
    blocked = client.post(
        "/api/auth/login",
        headers={"X-Forwarded-For": "203.0.113.99"},
        json={"email": "pm@shimizu-dx.com", "password": "wrong"},
    )
    assert blocked.status_code == 429

    # When TestClient host ("testclient") is trusted, distinct forwarded IPs get distinct buckets
    from backend.security import rate_limiter

    rate_limiter.reset()
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "testclient")
    for idx in range(3):
        r = client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": f"198.51.100.{idx + 10}"},
            json={"email": "pm@shimizu-dx.com", "password": "wrong"},
        )
        assert r.status_code == 401


def test_spreadsheet_formula_injection_escaping(client: TestClient, pm_headers: dict[str, str]) -> None:
    assert sanitize_spreadsheet_cell("=CMD()") == "'=CMD()"
    assert sanitize_spreadsheet_cell("+1+2") == "'+1+2"
    assert sanitize_spreadsheet_cell("-SUM(A1)") == "'-SUM(A1)"
    assert sanitize_spreadsheet_cell("@SUM(A1)") == "'@SUM(A1)"
    assert sanitize_spreadsheet_cell("\t=1") == "'\t=1"
    assert sanitize_spreadsheet_cell(123.4) == 123.4

    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "=HYPERLINK(\"http://evil.example\")",
            "client_name": "+FormulaClient",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "30000",
            "target_duration_months": "18",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201
    proj_id = create_resp.json()["id"]

    xlsx_resp = client.get(f"/api/projects/{proj_id}/export/excel?mode=pm", headers=pm_headers)
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=True)
    ws_kpi = wb["Project KPIs"]
    assert ws_kpi["B3"].value == "'=HYPERLINK(\"http://evil.example\")"
    assert ws_kpi["B4"].value == "'+FormulaClient"
    wb.close()

    # Approve and submit formula-prefixed pilot comment -> CSV export escapes it
    rev = client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Reviewer",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Verified",
            "approved": True,
        },
    )
    assert rev.status_code == 200

    fb = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=pm_headers,
        json={
            "reviewer_name": "@InjectedReviewer",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 5,
            "usability_score_1_to_5": 5,
            "comments": "=2+2",
        },
    )
    assert fb.status_code == 201

    csv_resp = client.get("/api/pilot/export-csv", headers=pm_headers)
    assert csv_resp.status_code == 200
    assert "'@InjectedReviewer" in csv_resp.text
    assert "'=2+2" in csv_resp.text


def test_inf06_dockerignore_scripts_and_ci_present() -> None:
    dockerignore = (PLANIE_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in (".env", "*.db", "backend/.venv/", "frontend/node_modules/"):
        assert pattern in dockerignore

    start_planie = (PLANIE_ROOT / "scripts" / "start_planie.ps1").read_text(encoding="utf-8")
    start_dev = (PLANIE_ROOT / "scripts" / "start_dev.ps1").read_text(encoding="utf-8")
    assert "npm.cmd run dev" in start_planie
    assert "npm.cmd run dev" in start_dev

    ci_yml = PLANIE_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_yml.exists()
    assert "pytest backend/tests" in ci_yml.read_text(encoding="utf-8")
