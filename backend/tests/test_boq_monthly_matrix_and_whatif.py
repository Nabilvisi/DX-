from __future__ import annotations

import io
import json
import time

from fastapi.testclient import TestClient
from openpyxl import load_workbook

import backend.database as database_mod
from backend.models import AuditLog
from backend.services.rbac_sanitizer import contains_commercial_content


def _create_ready_project(client: TestClient, headers: dict[str, str], title: str = "Matrix WhatIf Tower") -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": "PT Matrix Test",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "true",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    project_id = resp.json()["id"]

    deadline = time.time() + 15.0
    while time.time() < deadline:
        st = client.get(f"/api/projects/{project_id}/status", headers=headers)
        assert st.status_code == 200
        if st.json()["is_ready"]:
            return project_id
        time.sleep(0.1)
    raise AssertionError("Project pipeline did not finish in time.")


def test_monthly_schedule_matrix_evaluation_and_live_excel_link(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_project(client, pm_headers, title="Monthly Matrix Tower")

    payload = {
        "expected_boq_version": 0,
        "outline_params": {
            "reporting_currency": "IDR",
            "gfa_sqm": 15000.0,
            "site_area_sqm": 5000.0,
            "footprint_sqm": 2500.0,
            "floors": 10,
            "duration_months": 6.0,
            "precon_months": 1.0,
            "excavation_start_month": 1.0,
            "excavation_end_month": 1.0,
            "substructure_start_month": 1.0,
            "substructure_end_month": 2.0,
            "superstructure_start_month": 2.0,
            "superstructure_end_month": 5.0,
            "mep_start_month": 3.0,
            "mep_end_month": 6.0,
            "finishing_start_month": 4.0,
            "finishing_end_month": 6.0,
            "workers_avg": 100.0,
            "workers_peak": 220.0,
            "facility_capacity_workers": 180.0,
            "target_prelim_pct": 10.0,
            "project_value_idr": 100_000_000_000.0,
            "budget_factor": 1.0,
            "fx_usd_idr": 16000.0,
            "fx_jpy_idr": 100.0,
            "fx_sgd_idr": 12000.0,
        },
        "items": [
            {
                "item_code": "B1-MTRX",
                "wbs_code": "B.1",
                "work_package": "Prelim: Site Expenses",
                "section_code": "B-1",
                "description": "Site Staff (Mobilization Ramp)",
                "formula_code": "PRELIM_MONTHLY_MATRIX_SUM",
                "inputs": {"matrix_sum": 0, "effective_rate": 0.8},
                "currency": "IDR",
                "unit_rate_native": 10000000,
                "monthly_allocations": {
                    "1": 2,
                    "2": 5,
                    "3": 8,
                    "4": 8,
                    "5": 5,
                    "6": 2,
                },
            }
        ],
    }

    save_resp = client.put(f"/api/projects/{project_id}/boq", headers=pm_headers, json=payload)
    assert save_resp.status_code == 200, save_resp.text
    saved = save_resp.json()
    item = saved["items"][0]

    # Sum = 2+5+8+8+5+2 = 30, Peak = 8, Qty = 30 * 0.8 = 24 man.month
    assert item["monthly_peak"] == 8.0
    assert item["monthly_total"] == 30.0
    assert item["schedule_start_month"] == 1.0
    assert item["schedule_end_month"] == 6.0
    assert item["computed_quantity"] == 24.0
    assert item["total_cost_idr"] == 240_000_000.0

    # Export Excel and confirm BOQ Calculation pulls matrix_sum live from Monthly Schedule Matrix!
    xlsx = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content), data_only=False)
    ws_mat = wb["Monthly Schedule Matrix"]
    assert ws_mat.cell(row=4, column=7).value == "=MAX(I4:N4)"
    assert ws_mat.cell(row=4, column=8).value == "=SUM(I4:N4)"
    assert ws_mat.cell(row=4, column=9).value == 2.0
    assert ws_mat.cell(row=4, column=11).value == 8.0

    ws_calc = wb["BOQ Calculation"]
    hdrs = [ws_calc.cell(row=4, column=c).value for c in range(1, ws_calc.max_column + 1)]
    msum_col = hdrs.index("In: matrix_sum") + 1
    assert ws_calc.cell(row=5, column=msum_col).value == "='Monthly Schedule Matrix'!H4"

    for sname in wb.sheetnames:
        for row in wb[sname].iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    assert "#REF!" not in val


def test_ai_boq_whatif_deterministic_pm_and_cm_safe_redaction(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_project(client, pm_headers, title="WhatIf AI Tower")

    # Seed saved Prelim item tied to superstructure_months & duration_months
    boq_resp = client.put(
        f"/api/projects/{project_id}/boq",
        headers=pm_headers,
        json={
            "expected_boq_version": 0,
            "items": [
                {
                    "item_code": "A6-SCAF",
                    "wbs_code": "A.6",
                    "work_package": "Prelim: Temp. Works",
                    "section_code": "A-6",
                    "description": "Exterior Scaffolding",
                    "formula_code": "PRELIM_SCAFFOLD_AREA_MTH",
                    "inputs": {"perimeter_m": 100, "height_m": 30, "elevation_coverage": 1.0},
                    "currency": "IDR",
                    "unit_rate_native": 10000,
                }
            ],
        },
    )
    assert boq_resp.status_code == 200, boq_resp.text

    # PM asks in Bahasa Indonesia via /chat
    pm_chat = client.post(
        f"/api/projects/{project_id}/chat",
        headers=pm_headers,
        json={
            "message": "Kalau durasi Superstructure molor 2 bulan, berapa tambahan biaya T&E preliminaries?",
            "active_mode": "pm",
        },
    )
    assert pm_chat.status_code == 200, pm_chat.text
    pm_body = pm_chat.json()
    assert pm_body["tool_invoked"] == "simulate_boq_whatif"
    pm_text = pm_body["assistant_message"]["content"]
    assert "A6-SCAF" in pm_text
    assert "IDR" in pm_text
    assert "+60,000,000 IDR" in pm_text

    # CM asks via /chat -> strictly quantity-only, ZERO commercial tokens, ZERO redaction audit alarms
    cm_chat = client.post(
        f"/api/projects/{project_id}/chat",
        headers=cm_headers,
        json={
            "message": "Simulasi what-if prelim jika Superstructure molor 2 bulan",
            "active_mode": "construction",
        },
    )
    assert cm_chat.status_code == 200, cm_chat.text
    cm_body = cm_chat.json()
    assert cm_body["tool_invoked"] == "simulate_boq_whatif"
    cm_text = cm_body["assistant_message"]["content"]
    assert "A6-SCAF" in cm_text
    assert "+6,000.00" in cm_text
    assert contains_commercial_content(cm_text) is False

    # Streaming endpoint also invokes deterministic simulate_boq_whatif
    stream_resp = client.post(
        f"/api/projects/{project_id}/chat/stream",
        headers=pm_headers,
        json={
            "message": "Simulate what-if prelim if Superstructure delays by 2 months",
            "active_mode": "pm",
        },
    )
    assert stream_resp.status_code == 200
    assert "simulate_boq_whatif" in stream_resp.text

    # Confirm zero false SECURITY_CM_OUTPUT_REDACTED alarms
    db = database_mod.SessionLocal()
    try:
        redactions = (
            db.query(AuditLog)
            .filter(
                AuditLog.project_id == project_id,
                AuditLog.action == "SECURITY_CM_OUTPUT_REDACTED",
            )
            .all()
        )
        assert len(redactions) == 0
    finally:
        db.close()
