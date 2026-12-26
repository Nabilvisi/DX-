from __future__ import annotations

import asyncio
import csv
import io
import logging
import sys

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest
from starlette.requests import Request

from backend.config import DEFAULT_JWT_SECRET, settings
from backend.main import app, lifespan
from backend.security import _extract_client_key, escape_spreadsheet_formula
from backend.services import ai_engine, vision_extractor


def _make_request(client_host: str, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/test",
        "headers": raw_headers,
        "client": (client_host, 12345),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    }
    return Request(scope)


def test_public_ai_keys_ignored_in_chat_and_vision(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "AI_POLICY_MODE", "local_only")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", None)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-public-gemini-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake-public-openai-key")

    assert not hasattr(ai_engine, "_call_gemini")
    assert not hasattr(ai_engine, "_call_openai")
    assert not hasattr(vision_extractor, "_call_gemini_vision")
    assert not hasattr(vision_extractor, "_call_openai_vision")

    with caplog.at_level(logging.WARNING):
        assert ai_engine.resolve_llm_provider() == "rule_engine"
        assert ai_engine._provider_candidate_order() == ["rule_engine"]
        vision_result = vision_extractor.extract_with_vision(
            [(b"\x89PNG\r\n\x1a\n", "image/png")], "plan.png"
        )

    assert vision_result is None
    assert "public_llm_api_key_ignored" in caplog.text
    assert "public_vision_provider_blocked" in caplog.text
    assert "google.genai" not in sys.modules


def test_entra_mode_fails_closed_without_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "JWT_SECRET", "x" * 48)
    monkeypatch.setattr(settings, "AUTH_MODE", "entra")
    monkeypatch.setattr(settings, "ENTRA_TENANT_ID", None)
    monkeypatch.setattr(settings, "ENTRA_CLIENT_ID", None)

    async def _run() -> None:
        async with lifespan(app):
            pass

    with pytest.raises(RuntimeError, match="AUTH_MODE=entra requires"):
        asyncio.run(_run())


@pytest.mark.parametrize("bad_secret", [DEFAULT_JWT_SECRET, "short-secret-123"])
def test_production_rejects_default_or_short_jwt_secret(
    monkeypatch: pytest.MonkeyPatch, bad_secret: str
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "AUTH_MODE", "local")
    monkeypatch.setattr(settings, "JWT_SECRET", bad_secret)

    async def _run() -> None:
        async with lifespan(app):
            pass

    with pytest.raises(
        RuntimeError, match="JWT_SECRET must be non-default and at least 32 characters"
    ):
        asyncio.run(_run())


def test_x_forwarded_for_ignored_from_untrusted_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")

    untrusted_req = _make_request("203.0.113.99", {"X-Forwarded-For": "1.2.3.4"})
    assert _extract_client_key(untrusted_req).startswith("203.0.113.99:")

    trusted_req = _make_request("10.0.0.5", {"X-Forwarded-For": "198.51.100.7, 10.0.0.5"})
    assert _extract_client_key(trusted_req).startswith("198.51.100.7:")


@pytest.mark.parametrize(
    "payload",
    ["=CMD()", "+1+1", "-2", "@SUM(A1:A2)", "\t=1", "\r+1"],
)
def test_escape_spreadsheet_formula_prefixes_single_quote(payload: str) -> None:
    assert escape_spreadsheet_formula(payload) == "'" + payload


def test_formula_injection_escaped_in_excel_and_csv_exports(
    client: TestClient, pm_headers: dict[str, str]
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": '=HYPERLINK("http://evil.example")',
            "client_name": "@CORP",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "30000",
            "target_duration_months": "18",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    proj_id = create_resp.json()["id"]

    xlsx_resp = client.get(f"/api/projects/{proj_id}/export/excel?mode=pm", headers=pm_headers)
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=True)
    ws_kpi = wb["Project KPIs"]
    assert ws_kpi["B3"].value == "'=HYPERLINK(\"http://evil.example\")"
    assert ws_kpi["B4"].value == "'@CORP"
    wb.close()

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
    assert rev.status_code == 200, rev.text

    fb = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=pm_headers,
        json={
            "reviewer_name": "=EVIL",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 5,
            "usability_score_1_to_5": 5,
            "comments": "@IMPORTXML()",
        },
    )
    assert fb.status_code == 201, fb.text

    csv_resp = client.get("/api/pilot/export-csv", headers=pm_headers)
    assert csv_resp.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    flat = [cell for row in rows for cell in row]
    assert "'=EVIL" in flat
    assert "'@IMPORTXML()" in flat
