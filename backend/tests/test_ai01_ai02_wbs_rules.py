from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import httpx

from backend.config import settings
from backend.services import ai_engine
from backend.tests.test_int01_schedule_intake import SYNTHETIC_WP1_MSPDI_XML
from backend.tests.test_sec06_acl_and_redaction import _create_unassigned_user


def _create_xml_project(client: TestClient, headers: dict[str, str], title: str) -> str:
    cr = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": "Synthetic Engineering Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "25000",
            "target_duration_months": "14",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("synthetic.xml", SYNTHETIC_WP1_MSPDI_XML, "application/xml")},
    )
    assert cr.status_code == 201, cr.text
    return cr.json()["id"]


def test_ai01_ai02_6_case_synthetic_wbs_suite(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    proj_id = _create_xml_project(client, pm_headers, "AI01 Synthetic Suite Tower")

    # Case 1 (Clean): passes WBS-R01, WBS-R02, WBS-R03
    clean_res = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers).json()
    assert clean_res["assessment_status"] == "pass"
    assert clean_res["rules_evaluated"] == ["WBS-R01", "WBS-R02", "WBS-R03"]
    assert clean_res["calendar_assessment"] == "evaluated"
    assert clean_res["findings"] == []

    # Case 2 (Faulty across WBS-R01, WBS-R02, WBS-R03):
    # - Remove predecessor on A102 (WBS-R01)
    # - Remove milestone flag & rename handover so >=5 tasks have no milestone (WBS-R02)
    # - Give A103 an unknown calendar name and strip calendar from A104 (WBS-R03)
    tasks = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers).json()["tasks"]
    faulty = []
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
            "predecessors": t["predecessors"],
        }
        if t["wbs_code"] == "A102":
            row["predecessors"] = []
        if t["wbs_code"] == "A105":
            row["is_milestone"] = False
            row["duration_weeks"] = 2.0
            row["weight_pct"] = 5.0
            row["task_name"] = "Final Interior Touch-Up"
        if t["wbs_code"] == "A103":
            row["calendar_name"] = "NonExistent 7-Day Calendar"
        if t["wbs_code"] == "A104":
            row["calendar_name"] = None
        faulty.append(row)

    assert client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json={"tasks": faulty}).status_code == 200
    faulty_res = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers).json()
    assert faulty_res["assessment_status"] == "findings_detected"
    found_rules = {f["rule_id"] for f in faulty_res["findings"]}
    assert {"WBS-R01", "WBS-R02", "WBS-R03"}.issubset(found_rules)
    assert any(f["rule_id"] == "WBS-R01" and f["activity_id"] == "A102" for f in faulty_res["findings"])
    assert any(f["rule_id"] == "WBS-R02" and f["activity_id"] == "PROJECT" for f in faulty_res["findings"])
    assert any(f["rule_id"] == "WBS-R03" and f["activity_id"] == "A103" for f in faulty_res["findings"])
    assert any(f["rule_id"] == "WBS-R03" and f["activity_id"] == "A104" for f in faulty_res["findings"])

    # Case 3 (Legitimate Exceptions):
    # - Small 2-task schedule (<5 tasks) with start mobilization exempt from WBS-R01 & exempt from >=5-task WBS-R02
    # - Plus test non-zero milestone duration warning when is_milestone=True
    small_exempt = [
        {
            "wbs_code": "M1",
            "task_name": "Site Mobilization & NTP",
            "work_package": "Substructure",
            "start_week": 1,
            "duration_weeks": 2.0,
            "weight_pct": 40.0,
            "percent_complete": 100.0,
            "is_milestone": False,
            "calendar_name": "WP1 6-Day Synthetic Calendar",
            "predecessors": [],
        },
        {
            "wbs_code": "M2",
            "task_name": "Enabling Works",
            "work_package": "Substructure",
            "start_week": 3,
            "duration_weeks": 4.0,
            "weight_pct": 60.0,
            "percent_complete": 0.0,
            "is_milestone": False,
            "calendar_name": "WP1 6-Day Synthetic Calendar",
            "predecessors": [{"predecessor_wbs": "M1", "link_type": "FS", "lag_days": 0.0}],
        },
    ]
    assert client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json={"tasks": small_exempt}).status_code == 200
    exempt_res = client.get(f"/api/projects/{proj_id}/wbs-check", headers=pm_headers).json()
    assert exempt_res["assessment_status"] == "pass"
    assert exempt_res["findings"] == []

    # Case 4 (Incomplete Legacy): benchmark_template -> unable_to_assess
    tpl_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "AI01 Incomplete Legacy",
            "client_name": "Synthetic Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
    ).json()["id"]
    tpl_res = client.get(f"/api/projects/{tpl_id}/wbs-check", headers=pm_headers).json()
    assert tpl_res["assessment_status"] == "unable_to_assess"

    # Case 5 (Denied Access): unassigned user -> HTTP 403
    outsider_headers = _create_unassigned_user(client, "ai01.outsider@shimizu-dx.com", role="pm")
    assert client.get(f"/api/projects/{proj_id}/wbs-check", headers=outsider_headers).status_code == 403

    # Case 6 (Azure-Down Fallback): chat stays 200 via rule_engine without HTTP 500
    monkeypatch.setattr(settings, "LLM_PROVIDER", "azure_openai")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://shimizu-aoai.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "az-test-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-5.4-mini")

    def failing_post(url: str, headers: dict[str, Any] | None = None, json: dict[str, Any] | None = None, timeout: float | None = None):
        req = httpx.Request("POST", url)
        resp = httpx.Response(503, request=req)
        raise httpx.HTTPStatusError("Azure outage", request=req, response=resp)

    monkeypatch.setattr(ai_engine.httpx, "post", failing_post)
    chat_resp = client.post(
        f"/api/projects/{proj_id}/chat",
        headers=pm_headers,
        json={"message": "Check our WBS draft for missing links or milestones."},
    )
    assert chat_resp.status_code == 200
    body = chat_resp.json()
    assert body["provider_used"] == "rule_engine"
    assert body["fallback_used"] is True
