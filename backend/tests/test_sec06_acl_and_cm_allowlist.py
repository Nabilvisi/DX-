from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pptx import Presentation
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.auth import create_access_token, hash_password
from backend.config import settings
from backend.database import get_db
from backend.models import AuditLog, User
from backend.services import ai_engine
from backend.services.rbac_sanitizer import (
    sanitize_audit_entry,
    sanitize_dashboard_payload,
    sanitize_status_payload,
)


def _create_user(client: TestClient, email: str, role: str = "pm") -> dict[str, str]:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        u = User(
            email=email,
            full_name="Synthetic Unassigned User",
            password_hash=hash_password("planie2026"),
            role=role,
            title_badge="Synthetic Reviewer",
            department="Synthetic Dept",
            auth_provider="local",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        tok = create_access_token(u, provider="local")
        return {"Authorization": f"Bearer {tok}"}
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def _make_commercial_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 11)
    c.drawString(50, 760, "Synthetic Commercial Tower Specification — GFA: 22,000 sqm, 14 floors")
    c.drawString(50, 740, "Target Preliminary Budget: USD 18,500,000 ($841/m2 unit cost baseline).")
    c.drawString(50, 720, "Gross margin assumption 8.5% with 12.5% contingency reserve.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _extract_pptx_text(pptx_bytes: bytes) -> str:
    prs = Presentation(io.BytesIO(pptx_bytes))
    chunks: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                chunks.append(shape.text_frame.text)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        chunks.append(cell.text)
    return "\n".join(chunks)


def _extract_xlsx_text(xlsx_bytes: bytes) -> tuple[list[str], str]:
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    names = list(wb.sheetnames)
    vals: list[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if v is not None:
                    vals.append(str(v))
    wb.close()
    return names, "\n".join(vals)


def test_deny_by_default_drops_unknown_and_commercial_fields() -> None:
    payload = {
        "id": "p-1",
        "title": "Test Tower",
        "cost_restricted": False,
        "secret_margin_pct": 12.4,
        "bid_markup_usd": 999999,
        "cost_module": {"total_cost_millions": 42.0},
        "procurement_module": {"progress_claims_monthly": [1, 2]},
        "assumptions": {
            "tower_cranes_override": 2,
            "duration_buffer_pct": 0.0,
            "cost_contingency_pct": 15.0,
            "manpower_productivity_factor": 1.0,
            "internal_fee_pct": 3.5,
        },
        "kpis": {
            "overall_progress_pct": 40.0,
            "peak_workers": 200,
            "preliminary_cost_millions": 42.0,
            "unit_cost_usd_per_sqm": 820.0,
            "hidden_profit": 5500000,
        },
        "matched_benchmarks": [
            {
                "project_code": "SHZ-001",
                "name": "Ref Tower",
                "similarity_pct": 91.0,
                "unit_cost_usd_per_sqm": 810.0,
                "internal_markup": 0.12,
                "defaulted_fields": ["floors_above", "unit_cost_usd_per_sqm"],
            }
        ],
        "audit_trail": [
            {
                "id": 1,
                "user_name": "PM",
                "action": "ASSUMPTIONS_UPDATED",
                "created_at": "2026-01-01T00:00:00",
                "details": {
                    "tower_cranes_override": 2,
                    "cost_contingency_pct": 15.0,
                    "secret_rebate": 10000,
                },
                "extra_audit_secret": "leak",
            }
        ],
    }

    sanitized = sanitize_dashboard_payload(payload, role="cm", active_mode="construction")
    assert sanitized["cost_restricted"] is True
    assert "secret_margin_pct" not in sanitized
    assert "bid_markup_usd" not in sanitized
    assert "cost_module" not in sanitized
    assert "procurement_module" not in sanitized
    assert sanitized["assumptions"]["cost_contingency_pct"] is None
    assert "internal_fee_pct" not in sanitized["assumptions"]
    assert sanitized["kpis"]["overall_progress_pct"] == 40.0
    assert sanitized["kpis"]["peak_workers"] == 200
    assert sanitized["kpis"]["preliminary_cost_millions"] is None
    assert sanitized["kpis"]["unit_cost_usd_per_sqm"] is None
    assert "hidden_profit" not in sanitized["kpis"]
    assert "unit_cost_usd_per_sqm" not in sanitized["matched_benchmarks"][0]
    assert "internal_markup" not in sanitized["matched_benchmarks"][0]
    assert "unit_cost_usd_per_sqm" not in sanitized["matched_benchmarks"][0]["defaulted_fields"]
    assert "secret_rebate" not in sanitized["audit_trail"][0]["details"]
    assert "cost_contingency_pct" not in sanitized["audit_trail"][0]["details"]
    assert "extra_audit_secret" not in sanitized["audit_trail"][0]

    # Status allowlist also drops unknown keys
    ms, tel = sanitize_status_payload(
        [
            {
                "stage": "REVIEW",
                "title": "Modeling",
                "detail": "Computed 24-month S-Curve, and $42.0M preliminary estimate.",
                "elapsed_seconds": 1.2,
                "data": {"peak_workers": 200, "secret_cost_estimate": 42000000},
            }
        ],
        [
            {
                "filename": "spec.pdf",
                "file_type": "specification_pdf",
                "extraction_method": "native_text",
                "pages_processed": 1,
                "notice": "Budget USD 18,500,000 noted with 12.5% contingency.",
                "detected_entities": {"gfa_sqm": 22000, "unit_cost": 841},
                "hidden_meta": "secret",
            }
        ],
        role="cm",
    )
    assert "$" not in ms[0]["detail"]
    assert "secret_cost_estimate" not in ms[0]["data"]
    assert "unit_cost" not in tel[0]["detected_entities"]
    assert "hidden_meta" not in tel[0]
    assert "18,500,000" not in tel[0]["notice"]
    assert "contingency" not in tel[0]["notice"].lower()
    assert "secret_rebate" not in sanitize_audit_entry({"secret_rebate": 9, "task_count": 5}, role="cm")


def test_cm_zero_commercial_leakage_all_surfaces_and_llm_audit(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "SEC06 Allowlist Tower",
            "client_name": "Synthetic Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "22000",
            "target_duration_months": "14",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("commercial_spec.pdf", _make_commercial_pdf(), "application/pdf")},
    )
    assert cr.status_code == 201, cr.text
    proj_id = cr.json()["id"]

    # PM updates contingency & runs commercial chat
    assert (
        client.patch(
            f"/api/projects/{proj_id}/assumptions",
            headers=pm_headers,
            json={
                "tower_cranes_override": 2,
                "duration_buffer_pct": 0.0,
                "cost_contingency_pct": 14.5,
                "manpower_productivity_factor": 1.0,
            },
        ).status_code
        == 200
    )
    pm_chat = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=pm_headers,
        json={"message": "Compare our preliminary $/m2 cost breakdown against benchmarks.", "active_mode": "pm"},
    )
    assert pm_chat.status_code == 200
    assert "$" in pm_chat.json()["assistant_message"]["content"]

    # 1. Dashboard payload (including audit_trail & document_snippets & assumptions)
    cm_dash = client.get(f"/api/projects/{proj_id}", headers=cm_headers)
    assert cm_dash.status_code == 200
    dash_body = cm_dash.json()
    assert dash_body["cost_restricted"] is True
    assert dash_body["cost_module"] is None
    assert dash_body["procurement_module"] is None
    assert dash_body["assumptions"]["cost_contingency_pct"] is None
    assert "14.5" not in json.dumps(dash_body["audit_trail"])
    assert "cost_contingency_pct" not in json.dumps(dash_body["audit_trail"])
    snip_text = json.dumps(dash_body["parsed_highlights"]["document_snippets"])
    assert "$" not in snip_text
    assert "18,500,000" not in snip_text
    assert "margin" not in snip_text.lower()
    assert "contingency" not in snip_text.lower()

    # 2. /status milestones and parsing_telemetry
    cm_status = client.get(f"/api/projects/{proj_id}/status", headers=cm_headers)
    assert cm_status.status_code == 200
    assert "$" not in cm_status.text
    assert "total_cost_millions" not in cm_status.text
    assert "18,500,000" not in cm_status.text

    # 3. /chat history
    cm_hist = client.get(f"/api/projects/{proj_id}/chat", headers=cm_headers)
    assert cm_hist.status_code == 200
    assert "$" not in cm_hist.text
    assert "margin" not in cm_hist.text.lower()
    assert "contingency" not in cm_hist.text.lower()

    # 4. LLM output guard triggers for BOTH local_llm and azure_openai and logs audit event
    for provider, target_attr in (
        ("local_llm", "_call_local_llm"),
        ("azure_openai", "_call_azure_openai"),
    ):
        monkeypatch.setattr(settings, "LLM_PROVIDER", provider)
        if provider == "local_llm":
            monkeypatch.setattr(settings, "LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
        else:
            monkeypatch.setattr(settings, "AI_POLICY_MODE", "enterprise_approved")
            monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
            monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "az-key")
            monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
        monkeypatch.setattr(
            ai_engine,
            target_attr,
            lambda sp, msg: "Estimated cost is $18.5M with 14.5% contingency and 8.5% margin.",
        )
        res = client.post(
            f"/api/projects/{proj_id}/chat",
            headers=cm_headers,
            json={"message": "Explain tower cranes.", "active_mode": "construction"},
        )
        assert res.status_code == 200, res.text
        reply = res.json()["assistant_message"]["content"]
        assert "$" not in reply
        assert "14.5%" not in reply
        assert "margin" not in reply.lower()

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        redaction_logs = (
            db.query(AuditLog)
            .filter(AuditLog.project_id == proj_id, AuditLog.action == "SECURITY_CM_OUTPUT_REDACTED")
            .all()
        )
        providers_logged = {json.loads(r.details_json)["provider_used"] for r in redaction_logs}
        assert {"local_llm", "azure_openai"}.issubset(providers_logged)
        for r in redaction_logs:
            assert "$" not in r.details_json
            assert "18.5M" not in r.details_json
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

    # 5. PPTX export for CM has zero $, margin, contingency, unit cost
    pptx_resp = client.post(
        f"/api/projects/{proj_id}/export-pptx",
        headers=cm_headers,
        json={"draft_preview": True, "active_mode": "construction", "include_wbs": True},
    )
    assert pptx_resp.status_code == 200
    pptx_text = _extract_pptx_text(pptx_resp.content)
    assert "$" not in pptx_text
    assert "unit cost" not in pptx_text.lower()
    assert "contingency" not in pptx_text.lower()
    assert "margin" not in pptx_text.lower()

    # 6. Excel export for CM has zero cost sheets and zero $, margin, contingency
    xlsx_resp = client.get(f"/api/projects/{proj_id}/export/excel?mode=construction", headers=cm_headers)
    assert xlsx_resp.status_code == 200
    sheet_names, xlsx_text = _extract_xlsx_text(xlsx_resp.content)
    assert all("cost" not in s.lower() and "cash" not in s.lower() for s in sheet_names)
    assert "$" not in xlsx_text
    assert "contingency" not in xlsx_text.lower()
    assert "margin" not in xlsx_text.lower()


def test_unauthorized_cross_project_access_and_reviewer_spoof_blocked(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Private ACL Project",
            "client_name": "Private Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "30000",
            "target_duration_months": "18",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    outsider_headers = _create_user(client, "unassigned.user@shimizu-dx.com", role="pm")
    for method, path, kwargs in (
        ("GET", f"/api/projects/{proj_id}", {}),
        ("GET", f"/api/projects/{proj_id}/status", {}),
        ("GET", f"/api/projects/{proj_id}/tasks", {}),
        ("GET", f"/api/projects/{proj_id}/wbs-check", {}),
        ("GET", f"/api/projects/{proj_id}/chat", {}),
        ("POST", f"/api/projects/{proj_id}/chat", {"json": {"message": "Status?"}}),
        ("GET", f"/api/projects/{proj_id}/export/excel", {}),
        ("GET", f"/api/projects/{proj_id}/export/mspdi-xml", {}),
        ("POST", f"/api/projects/{proj_id}/export-pptx", {"json": {"draft_preview": True}}),
    ):
        resp = client.request(method, path, headers=outsider_headers, **kwargs)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}"

    # Approve project and verify CM cannot spoof ied/pm role on pilot-feedback
    assert (
        client.post(
            f"/api/projects/{proj_id}/review",
            headers=pm_headers,
            json={
                "reviewer_name": "PM",
                "checklist": {
                    "substructure_duration_verified": True,
                    "equipment_quantities_confirmed": True,
                    "manpower_histogram_checked": True,
                    "cost_contingency_reviewed": True,
                },
                "notes": "Approved",
                "approved": True,
            },
        ).status_code
        == 200
    )
    for spoofed in ("ied", "pm", "tender_pm"):
        fb = client.post(
            f"/api/projects/{proj_id}/pilot-feedback",
            headers=cm_headers,
            json={
                "reviewer_name": "CM",
                "reviewer_role": spoofed,
                "accuracy_score_1_to_5": 5,
                "usability_score_1_to_5": 5,
                "comments": "Spoof attempt",
            },
        )
        assert fb.status_code == 403
