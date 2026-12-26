from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from backend.config import settings
from backend.database import get_db
from backend.main import mount_frontend_dist
from backend.models import AuditLog, User
from backend.auth import hash_password


def _create_project(client: TestClient, headers: dict[str, str], title: str = "Executive One-Pager Tower") -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": "Synthetic Client Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "48000",
            "target_duration_months": "22",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _extract_pdf_text(pdf_bytes: bytes) -> tuple[int, str]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    return len(reader.pages), text


def test_onepager_pdf_draft_gate_watermark_and_approved_final(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    proj_id = _create_project(client, pm_headers, "One-Pager Gate Tower")

    # 1. Unapproved project blocks finalized (unwatermarked) export
    blocked = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=pm_headers,
        json={"draft_preview": False, "active_mode": "pm"},
    )
    assert blocked.status_code == 403
    assert "sign-off" in blocked.json()["detail"].lower()

    # 2. Unapproved draft preview succeeds, strictly 1 page A4, carries DRAFT watermark & audit row
    draft_resp = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=pm_headers,
        json={"draft_preview": True, "active_mode": "pm"},
    )
    assert draft_resp.status_code == 200, draft_resp.text
    assert "application/pdf" in draft_resp.headers.get("content-type", "")
    assert "DRAFT_PREVIEW" in draft_resp.headers.get("content-disposition", "")
    assert draft_resp.content.startswith(b"%PDF")

    page_count, draft_text = _extract_pdf_text(draft_resp.content)
    assert page_count == 1
    assert "DRAFT" in draft_text
    assert "INTERNAL REVIEW ONLY" in draft_text
    assert "WIB" in draft_text
    assert "Estimate Version ID" in draft_text
    assert proj_id in draft_text

    # 3. Complete PM Human Review Sign-Off -> Final export unlocked without DRAFT watermark
    rev = client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Lead Project Manager",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Verified baseline schedule and benchmarks.",
            "approved": True,
        },
    )
    assert rev.status_code == 200, rev.text

    final_resp = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=pm_headers,
        json={"draft_preview": False, "active_mode": "pm"},
    )
    assert final_resp.status_code == 200, final_resp.text
    assert "APPROVED_FINAL" in final_resp.headers.get("content-disposition", "")
    assert final_resp.content.startswith(b"%PDF")

    final_pages, final_text = _extract_pdf_text(final_resp.content)
    assert final_pages == 1
    assert "FOR INTERNAL REVIEW ONLY" not in final_text
    assert "APPROVED FOR RELEASE" in final_text
    assert "Lead Project Manager" in final_text
    assert "WIB" in final_text

    # Verify ONEPAGER_PDF_EXPORTED audit events recorded
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        audits = (
            db.query(AuditLog)
            .filter(AuditLog.project_id == proj_id, AuditLog.action == "ONEPAGER_PDF_EXPORTED")
            .all()
        )
        assert len(audits) == 2
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_onepager_pdf_cm_mode_zero_commercial_leakage_and_acl(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    proj_id = _create_project(client, pm_headers, "CM Safe One-Pager Tower")

    # Approve project so we confirm CM still cannot publish unwatermarked final PDF
    rev = client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Lead Project Manager",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Approved for internal test with $99M note redacted for CM.",
            "approved": True,
        },
    )
    assert rev.status_code == 200

    cm_final_blocked = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=cm_headers,
        json={"draft_preview": False, "active_mode": "construction"},
    )
    assert cm_final_blocked.status_code == 403

    cm_resp = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=cm_headers,
        json={"draft_preview": True, "active_mode": "construction"},
    )
    assert cm_resp.status_code == 200, cm_resp.text
    assert cm_resp.content.startswith(b"%PDF")

    page_count, cm_text = _extract_pdf_text(cm_resp.content)
    assert page_count == 1
    lowered = cm_text.lower()
    for forbidden in ("$", "usd", "unit cost", "unit rate", "margin", "contingency", "cash flow", "budget"):
        assert forbidden not in lowered, f"Forbidden commercial token '{forbidden}' leaked into CM PDF!"
    assert "SITE LOGISTICS & CYCLE" in cm_text

    # Cross-project ACL check: unauthorized user receives 403
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        outsider = User(
            email="outsider-pdf@shimizu-dx.com",
            password_hash=hash_password("planie2026"),
            full_name="External Reviewer",
            role="pm",
            title_badge="Project Manager",
            department="External",
            auth_provider="local",
        )
        db.add(outsider)
        db.commit()
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

    login = client.post(
        "/api/auth/login",
        json={"email": "outsider-pdf@shimizu-dx.com", "password": "planie2026"},
    )
    assert login.status_code == 200
    outsider_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    acl_resp = client.post(
        f"/api/projects/{proj_id}/export/onepager-pdf",
        headers=outsider_headers,
        json={"draft_preview": True, "active_mode": "pm"},
    )
    assert acl_resp.status_code == 403


def test_serve_frontend_dist_spa_fallback_and_api_404(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>PLANIE_SPA_INDEX</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('planie');", encoding="utf-8")

    monkeypatch.setattr(settings, "SERVE_FRONTEND_DIST", True)
    test_app = FastAPI()

    @test_app.get("/api/health")
    def _health() -> dict[str, str]:
        return {"status": "ok"}

    assert mount_frontend_dist(test_app, dist_dir=dist_dir) is True

    tc = TestClient(test_app)
    assert tc.get("/api/health").json() == {"status": "ok"}
    assert tc.get("/api/does-not-exist").status_code == 404
    assert tc.get("/assets/app.js").status_code == 200
    spa_resp = tc.get("/projects/abc-123/dashboard")
    assert spa_resp.status_code == 200
    assert "PLANIE_SPA_INDEX" in spa_resp.text
