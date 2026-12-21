from __future__ import annotations

import json
from fastapi.testclient import TestClient

from backend.database import get_db
from backend.models import AuditLog, ProjectRun, ProjectTask, ReviewRecord
from backend.services.wbs_checker import WBS_CHECK_TOOL_SCHEMA, dispatch_wbs_tool_call
from backend.tests.test_int01_schedule_intake import SYNTHETIC_WP1_MSPDI_XML
from backend.tests.test_sec06_acl_and_redaction import _create_unassigned_user


def _snapshot_counts(client: TestClient, project_id: str) -> dict[str, object]:
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        proj = db.query(ProjectRun).filter(ProjectRun.id == project_id).first()
        return {
            "task_version": proj.task_version if proj else None,
            "review_status": proj.review_status if proj else None,
            "task_count": db.query(ProjectTask).filter(ProjectTask.project_id == project_id).count(),
            "review_count": db.query(ReviewRecord).filter(ReviewRecord.project_id == project_id).count(),
            "audit_count": db.query(AuditLog).filter(AuditLog.project_id == project_id).count(),
        }
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_wp2_read_only_wbs_checker_5_cases_and_mocked_tool_dispatch(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    # Create synthetic project with valid links + intentional start activity A100
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "WP2 WBS Checker Annex",
            "client_name": "Synthetic Tender Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("wp1_synthetic_schedule.xml", SYNTHETIC_WP1_MSPDI_XML, "application/xml")},
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    before_valid = _snapshot_counts(client, proj_id)

    # Case 1 & 3: Valid links + intentional start exception (A100 starts Week 1 with no predecessor)
    r_valid = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers)
    assert r_valid.status_code == 200
    valid_body = r_valid.json()
    assert valid_body["draft_version"] == 1
    assert valid_body["assessment_status"] == "pass"
    assert valid_body["rule_catalog_status"] == "proposed_pending_engineering_signoff"
    assert valid_body["rules_evaluated"] == ["WBS-R01", "WBS-R02", "WBS-R03"]
    assert valid_body["findings"] == []
    assert valid_body["read_only"] is True
    assert _snapshot_counts(client, proj_id) == before_valid

    # Case 5: Synthetic user without project access -> 403
    outsider_headers = _create_unassigned_user(client, "wp2.outsider@shimizu-dx.com", role="pm")
    r_denied = client.get(f"/api/projects/{proj_id}/wbs-check", headers=outsider_headers)
    assert r_denied.status_code == 403
    assert _snapshot_counts(client, proj_id) == before_valid

    # Case 2: Genuine missing link (remove predecessor from A102 starting Week 8)
    tasks = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers).json()["tasks"]
    edited = []
    for t in tasks:
        row = {
            "wbs_code": t["wbs_code"],
            "task_name": t["task_name"],
            "work_package": t["work_package"],
            "start_week": t["start_week"],
            "duration_weeks": t["duration_weeks"],
            "weight_pct": t["weight_pct"],
            "percent_complete": t["percent_complete"],
            "is_milestone": t["is_milestone"],
            "calendar_name": t["calendar_name"],
            "predecessors": [] if t["wbs_code"] == "A102" else t["predecessors"],
        }
        edited.append(row)

    assert client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json={"tasks": edited}).status_code == 200
    before_missing = _snapshot_counts(client, proj_id)

    r_missing = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers)
    assert r_missing.status_code == 200
    missing_body = r_missing.json()
    assert missing_body["draft_version"] == 2
    assert missing_body["assessment_status"] == "findings_detected"
    assert len(missing_body["findings"]) == 1
    assert missing_body["findings"][0]["rule_id"] == "WBS-R01"
    assert missing_body["findings"][0]["activity_id"] == "A102"
    assert "Week 8" in missing_body["findings"][0]["explanation"]
    assert _snapshot_counts(client, proj_id) == before_missing

    # Mocked AI04 tool-call dispatch check (mocked, local only)
    assert WBS_CHECK_TOOL_SCHEMA["function"]["name"] == "check_wbs_draft"
    mock_llm_tool_call = {
        "name": "check_wbs_draft",
        "arguments": json.dumps({"project_id": proj_id}),
    }
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        from backend.models import User

        pm_user = db.query(User).filter(User.email == "pm@shimizu-dx.com").first()
        dispatched = dispatch_wbs_tool_call(
            mock_llm_tool_call["name"],
            mock_llm_tool_call["arguments"],
            db=db,
            current_user=pm_user,
        )
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

    assert dispatched["mode"] == "mocked, local only"
    assert dispatched["tool_result"]["draft_version"] == 2
    assert dispatched["tool_result"]["findings"][0]["activity_id"] == "A102"
    assert "Mocked, local only" in dispatched["display_text"]
    assert "WBS-R01" in dispatched["display_text"]
    assert "A102" in dispatched["display_text"]
    assert "draft v2" in dispatched["display_text"]
    assert _snapshot_counts(client, proj_id) == before_missing

    # Case 4a: Incomplete data — dangling predecessor reference -> unable_to_assess
    dangling = [dict(r) for r in edited]
    dangling[2]["predecessors"] = [{"predecessor_wbs": "MISSING-999", "link_type": "FS", "lag_days": 0.0}]
    assert client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json={"tasks": dangling}).status_code == 200
    r_dangling = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers)
    assert r_dangling.status_code == 200
    assert r_dangling.json()["assessment_status"] == "unable_to_assess"
    assert "MISSING-999" in r_dangling.json()["unable_to_assess_reasons"][0]

    # Case 4b: Incomplete data — benchmark_template without schedule predecessors -> unable_to_assess
    cr_tpl = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Template Only Project",
            "client_name": "Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "25000",
            "target_duration_months": "15",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
    )
    assert cr_tpl.status_code == 201
    tpl_id = cr_tpl.json()["id"]
    r_tpl = client.get(f"/api/projects/{tpl_id}/wbs-check", headers=pm_headers)
    assert r_tpl.status_code == 200
    assert r_tpl.json()["assessment_status"] == "unable_to_assess"
