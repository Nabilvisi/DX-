from __future__ import annotations

import io
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.auth import create_access_token, hash_password
from backend.config import settings
from backend.database import get_db
from backend.models import User
from backend.services import ai_engine


def _create_unassigned_user(client: TestClient, email: str, role: str = "pm") -> dict[str, str]:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        u = User(
            email=email,
            full_name="Synthetic Unassigned User",
            password_hash=hash_password("planie2026"),
            role=role,
            title_badge="External Reviewer",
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


def _make_commercial_spec_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 11)
    c.drawString(50, 760, "Synthetic Commercial Tower Specification — GFA: 20,000 sqm, 12 floors")
    c.drawString(50, 740, "Target Preliminary Budget: USD 16,000,000 ($800/m2 unit cost baseline).")
    c.showPage()
    c.save()
    return buf.getvalue()


def test_sec06_project_level_acl_blocks_unassigned_users(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "ACL Protected Tower",
            "client_name": "Synthetic Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "35000",
            "target_duration_months": "18",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    outsider_headers = _create_unassigned_user(client, "outsider.pm@shimizu-dx.com", role="pm")

    # Excluded from project list
    list_resp = client.get("/api/projects", headers=outsider_headers)
    assert list_resp.status_code == 200
    assert all(item["id"] != proj_id for item in list_resp.json())

    # Denied across all project & chat routes
    for method, path, kwargs in (
        ("GET", f"/api/projects/{proj_id}", {}),
        ("GET", f"/api/projects/{proj_id}/status", {}),
        ("GET", f"/api/projects/{proj_id}/tasks", {}),
        ("GET", f"/api/projects/{proj_id}/wbs-check", {}),
        ("GET", f"/api/projects/{proj_id}/export/excel", {}),
        ("GET", f"/api/projects/{proj_id}/export/mspdi-xml", {}),
        ("POST", f"/api/projects/{proj_id}/export-pptx", {"json": {"draft_preview": True}}),
        ("GET", f"/api/projects/{proj_id}/chat", {}),
        ("POST", f"/api/projects/{proj_id}/chat", {"json": {"message": "Hello"}}),
    ):
        resp = client.request(method, path, headers=outsider_headers, **kwargs)
        assert resp.status_code == 403, f"Expected 403 for {method} {path}, got {resp.status_code}"


def test_sec06_cm_redaction_across_status_chat_audit_snippets_and_llm_guard(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    monkeypatch,
) -> None:
    pdf_bytes = _make_commercial_spec_pdf()
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "CM Redaction Tower",
            "client_name": "Synthetic Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("commercial_spec.pdf", pdf_bytes, "application/pdf")},
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    # PM updates assumptions (creates ASSUMPTIONS_UPDATED audit log with cost_contingency_pct)
    assump_resp = client.patch(
        f"/api/projects/{proj_id}/assumptions",
        headers=pm_headers,
        json={"tower_cranes_override": 2, "duration_buffer_pct": 0.0, "cost_contingency_pct": 14.5, "manpower_productivity_factor": 1.0},
    )
    assert assump_resp.status_code == 200

    # PM runs a commercial cost chat message
    pm_chat = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=pm_headers,
        json={"message": "Compare our preliminary $/m2 cost breakdown against benchmarks.", "active_mode": "pm"},
    )
    assert pm_chat.status_code == 200
    assert "$" in pm_chat.json()["assistant_message"]["content"]

    # 1. /status leaks fixed for CM
    cm_status = client.get(f"/api/projects/{proj_id}/status", headers=cm_headers)
    assert cm_status.status_code == 200
    assert "$" not in cm_status.text
    assert "total_cost_millions" not in cm_status.text

    # 2. /chat history leaks fixed for CM
    cm_hist = client.get(f"/api/projects/{proj_id}/chat", headers=cm_headers)
    assert cm_hist.status_code == 200
    assert "$" not in cm_hist.text
    for msg in cm_hist.json()["messages"]:
        assert all(c.get("id") != "P3" for c in msg.get("citations", []))

    # 3 & 4. audit_trail & document_snippets leaks fixed for CM
    cm_dash = client.get(f"/api/projects/{proj_id}", headers=cm_headers)
    assert cm_dash.status_code == 200
    cm_body = cm_dash.json()
    assert "cost_contingency_pct" not in str(cm_body["audit_trail"])
    assert "$" not in str(cm_body["parsed_highlights"]["document_snippets"])
    assert "16,000,000" not in str(cm_body["parsed_highlights"]["document_snippets"])

    # 5. "$" guard enforced on Azure OpenAI responses too
    monkeypatch.setattr(settings, "LLM_PROVIDER", "azure_openai")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "az-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4o-planie")
    monkeypatch.setattr(ai_engine, "_call_azure_openai", lambda sp, msg: "Total cost is $16.0M at $800/m2.")

    cm_live_chat = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=cm_headers,
        json={"message": "Explain tower cranes.", "active_mode": "construction"},
    )
    assert cm_live_chat.status_code == 200
    assert "$" not in cm_live_chat.json()["assistant_message"]["content"]

    # 6. Non-PM cannot spoof reviewer_role on /pilot-feedback
    assert client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "PM Reviewer",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Approved",
            "approved": True,
        },
    ).status_code == 200

    cm_fb = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=cm_headers,
        json={
            "reviewer_name": "CM User",
            "reviewer_role": "ied",
            "accuracy_score_1_to_5": 5,
            "usability_score_1_to_5": 5,
            "comments": "Spoof attempt",
        },
    )
    assert cm_fb.status_code == 403
