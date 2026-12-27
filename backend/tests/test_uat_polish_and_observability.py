from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

import backend.database as database_mod
from backend.auth import create_access_token, hash_password
from backend.models import AuditLog, ChatMessage, User
from backend.services.wbs_checker import check_wbs_draft


def _create_temp_user(email: str, password: str, role: str = "cm", auth_provider: str = "local") -> tuple[int, dict[str, str]]:
    db = database_mod.SessionLocal()
    try:
        existing = db.query(User).filter(User.email == email).first()
        if existing:
            db.delete(existing)
            db.commit()
        user = User(
            email=email,
            full_name=f"UAT {role.upper()} Tester",
            password_hash=hash_password(password),
            role=role,
            title_badge=role.upper(),
            department="UAT Engineering",
            auth_provider=auth_provider,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = create_access_token(user, provider=auth_provider)
        return user.id, {"Authorization": f"Bearer {token}"}
    finally:
        db.close()


def test_change_password_lifecycle_and_audit(client: TestClient) -> None:
    email = "uat.rotate@shimizu-dx.com"
    initial_pw = "TempInit1234"
    new_pw = "StrongPass2026"
    _, headers = _create_temp_user(email, initial_pw, role="pm")

    # Wrong current password -> 401
    bad_cur = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "WrongPassword1", "new_password": new_pw},
    )
    assert bad_cur.status_code == 401

    # Weak new password (no digit) -> 400
    weak_pw = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": initial_pw, "new_password": "OnlyLettersPassword"},
    )
    assert weak_pw.status_code == 400

    # Same as current -> 400
    same_pw = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": initial_pw, "new_password": initial_pw},
    )
    assert same_pw.status_code == 400

    # Valid password change -> 200 + refreshed JWT + audit log
    ok = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": initial_pw, "new_password": new_pw},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "ok"
    assert ok.json()["access_token"]

    # Old password fails, new password succeeds
    old_login = client.post("/api/auth/login", json={"email": email, "password": initial_pw})
    assert old_login.status_code == 401
    new_login = client.post("/api/auth/login", json={"email": email, "password": new_pw})
    assert new_login.status_code == 200

    # Audit log recorded
    db = database_mod.SessionLocal()
    try:
        ev = db.query(AuditLog).filter(AuditLog.action == "PASSWORD_CHANGED").first()
        assert ev is not None
    finally:
        db.close()


def test_change_password_blocked_for_entra_account(client: TestClient) -> None:
    _, entra_headers = _create_temp_user(
        "uat.entra@shimizu-dx.com",
        "UnusedEntra1234",
        role="pm",
        auth_provider="entra",
    )
    resp = client.post(
        "/api/auth/change-password",
        headers=entra_headers,
        json={"current_password": "UnusedEntra1234", "new_password": "NewEntraPass999"},
    )
    assert resp.status_code == 403


def test_role_safe_uat_draft_feedback_and_cm_redaction(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    proc_headers: dict[str, str],
) -> None:
    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "UAT Draft Feedback Tower",
            "client_name": "Synthetic Client",
            "use_sample": "true",
            "sample_preset": "commercial_tower",
            "sync_pipeline": "true",
        },
    ).json()["id"]

    # Formal Pilot feedback (is_uat_draft=False) on draft remains rejected (400)
    formal_draft = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=pm_headers,
        json={
            "reviewer_name": "PM Tester",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 4,
            "usability_score_1_to_5": 5,
            "baseline_manual_hours": 32.0,
            "comments": "Should fail without approval",
            "is_uat_draft": False,
        },
    )
    assert formal_draft.status_code == 400

    # UAT draft feedback succeeds for CM, strips cost variance, prefixes [UAT-DRAFT]
    cm_draft = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=cm_headers,
        json={
            "reviewer_name": "CM Tester",
            "reviewer_role": "cm",
            "accuracy_score_1_to_5": 5,
            "usability_score_1_to_5": 4,
            "baseline_manual_hours": 24.0,
            "estimated_cost_variance_pct": 12.5,
            "comments": "Gantt reads cleanly on tablet.",
            "is_uat_draft": True,
        },
    )
    assert cm_draft.status_code == 201, cm_draft.text
    cm_body = cm_draft.json()
    assert cm_body["estimated_cost_variance_pct"] is None
    assert cm_body["comments"].startswith("[UAT-DRAFT]")

    # CM still cannot spoof PM / IED / Tender PM even with is_uat_draft=True
    for spoof in ("pm", "ied", "tender_pm", "procurement"):
        spoof_resp = client.post(
            f"/api/projects/{proj_id}/pilot-feedback",
            headers=cm_headers,
            json={
                "reviewer_name": "CM Tester",
                "reviewer_role": spoof,
                "accuracy_score_1_to_5": 5,
                "usability_score_1_to_5": 5,
                "baseline_manual_hours": 10.0,
                "comments": "Spoof attempt",
                "is_uat_draft": True,
            },
        )
        assert spoof_resp.status_code == 403

    # Procurement draft feedback succeeds for procurement role and blocks pm spoof
    proc_ok = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=proc_headers,
        json={
            "reviewer_name": "Procurement Tester",
            "reviewer_role": "procurement",
            "accuracy_score_1_to_5": 4,
            "usability_score_1_to_5": 4,
            "baseline_manual_hours": 20.0,
            "comments": "Long-lead procurement items clear.",
            "is_uat_draft": True,
        },
    )
    assert proc_ok.status_code == 201, proc_ok.text
    proc_spoof = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=proc_headers,
        json={
            "reviewer_name": "Procurement Tester",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 4,
            "usability_score_1_to_5": 4,
            "baseline_manual_hours": 20.0,
            "comments": "Spoof attempt",
            "is_uat_draft": True,
        },
    )
    assert proc_spoof.status_code == 403


def test_system_metrics_pm_only_and_accurate(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Telemetry Tower",
            "client_name": "Metrics Client",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    ).json()["id"]

    # Seed assistant chat telemetry records
    db = database_mod.SessionLocal()
    try:
        db.add_all(
            [
                ChatMessage(
                    project_id=proj_id,
                    sender="assistant",
                    content="Local LLM response",
                    provider_used="local_llm",
                    model_name="qwen2.5:7b",
                    tool_invoked="check_wbs_draft",
                    latency_ms=1200,
                ),
                ChatMessage(
                    project_id=proj_id,
                    sender="assistant",
                    content="Rule engine fallback response",
                    provider_used="rule_engine",
                    latency_ms=80,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    # CM forbidden
    assert client.get("/api/system/metrics", headers=cm_headers).status_code == 403

    resp = client.get("/api/system/metrics?window_hours=24", headers=pm_headers)
    assert resp.status_code == 200, resp.text
    m = resp.json()
    assert m["projects_total"] >= 1
    assert m["projects_window"] >= 1
    assert m["chat_turns_window"] >= 2
    assert m["chat_by_provider"].get("local_llm", 0) >= 1
    assert m["chat_by_provider"].get("rule_engine", 0) >= 1
    assert m["wbs_tool_invocations_window"] >= 1
    assert m["avg_chat_latency_ms"] is not None
    assert m["p95_chat_latency_ms"] is not None and m["p95_chat_latency_ms"] >= 1200
    assert "QUEUED" in m["outbox_counts"] and "DEAD" in m["outbox_counts"]


@pytest.mark.parametrize(
    "preset_key",
    ["commercial_tower", "industrial_plant", "mixed_use_complex"],
)
def test_all_sample_presets_pass_wbs_r01_r02_r03_cleanly(
    client: TestClient,
    pm_headers: dict[str, str],
    preset_key: str,
) -> None:
    resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "use_sample": "true",
            "sample_preset": preset_key,
            "sync_pipeline": "true",
        },
    )
    assert resp.status_code == 201, resp.text
    proj_id = resp.json()["id"]

    db = database_mod.SessionLocal()
    try:
        pm_user = db.query(User).filter(User.role == "pm").first()
        assert pm_user is not None
        report = check_wbs_draft(proj_id, db=db, current_user=pm_user, mode="pm")
        assert report.assessment_status == "pass", report.model_dump()
        assert report.calendar_assessment == "evaluated", report.model_dump()
        assert report.findings == [], report.model_dump()
        assert report.missing_data_warnings == [], report.model_dump()
    finally:
        db.close()
