from __future__ import annotations

import time

from fastapi.testclient import TestClient

from backend.services.boq_engine import derive_outline_phases_from_tasks


def _create_ready_project(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": "Gantt Sync Test Tower",
            "client_name": "PT Sync Test",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "18",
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


def test_derive_outline_phases_from_tasks_preserves_non_schedule_params() -> None:
    current = {
        "reporting_currency": "IDR",
        "gfa_sqm": 32000.0,
        "site_area_sqm": 9000.0,
        "footprint_sqm": 4500.0,
        "floors": 15,
        "duration_months": 18.0,
        "precon_months": 3.0,
        "workers_avg": 180.0,
        "workers_peak": 400.0,
        "facility_capacity_workers": 260.0,
        "target_prelim_pct": 11.0,
        "project_value_idr": 500_000_000_000.0,
        "budget_factor": 1.0,
        "fx_usd_idr": 16200.0,
        "fx_jpy_idr": 108.0,
        "fx_sgd_idr": 12000.0,
    }
    tasks = [
        {"task_name": "Deep Excavation & Dewatering", "work_package": "Substructure", "start_week": 1, "duration_weeks": 8},
        {"task_name": "Pile Cap & Raft Foundation", "work_package": "Substructure", "start_week": 7, "duration_weeks": 8},
        {"task_name": "Tower Superstructure Frame", "work_package": "Superstructure", "start_week": 14, "duration_weeks": 26},
        {"task_name": "Curtain Wall Facade", "work_package": "Façade", "start_week": 28, "duration_weeks": 20},
        {"task_name": "MEP Core & Fit-out", "work_package": "MEP", "start_week": 26, "duration_weeks": 26},
        {"task_name": "Interior Finishing", "work_package": "Finishing", "start_week": 34, "duration_weeks": 20},
    ]

    derived = derive_outline_phases_from_tasks(tasks, current)
    # Non-schedule assumptions stay intact
    assert derived["gfa_sqm"] == 32000.0
    assert derived["fx_usd_idr"] == 16200.0
    assert derived["workers_avg"] == 180.0
    assert derived["target_prelim_pct"] == 11.0
    assert derived["reporting_currency"] == "IDR"

    # Schedule windows derived cleanly from tasks (53 total weeks -> 13 months)
    assert derived["duration_months"] == 13.0
    assert derived["excavation_start_month"] == 1.0
    assert derived["excavation_end_month"] >= derived["excavation_start_month"]
    assert derived["substructure_end_month"] >= derived["excavation_end_month"]
    assert derived["superstructure_start_month"] > 1.0
    assert derived["superstructure_end_month"] > derived["superstructure_start_month"]
    assert derived["mep_end_month"] > derived["mep_start_month"]
    assert derived["finishing_end_month"] >= derived["mep_start_month"]


def test_gantt_sync_endpoint_and_auto_recalc_on_task_patch(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_project(client, pm_headers)

    # Save Prelim items referencing 01_OUTLINE superstructure_months & duration_months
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
                    "description": "Scaffolding synced with Superstructure",
                    "formula_code": "PRELIM_SCAFFOLD_AREA_MTH",
                    "inputs": {"perimeter_m": 100, "height_m": 20, "elevation_coverage": 1.0},
                    "currency": "IDR",
                    "unit_rate_native": 10000,
                },
                {
                    "item_code": "A9-PWR",
                    "wbs_code": "A.9",
                    "work_package": "Prelim: Temp. Works",
                    "section_code": "A-9",
                    "description": "Power synced with Duration",
                    "formula_code": "PRELIM_POWER_KWH",
                    "inputs": {
                        "connected_kw": 100,
                        "load_factor": 0.5,
                        "hrs_per_day": 10,
                        "days_per_month": 26,
                        "office_kwh_per_worker": 10,
                    },
                    "currency": "IDR",
                    "unit_rate_native": 1000,
                },
            ],
        },
    )
    assert boq_resp.status_code == 200, boq_resp.text

    # RBAC: CM cannot trigger schedule sync
    assert client.post(f"/api/projects/{project_id}/boq/sync-schedule", headers=cm_headers).status_code == 403

    # Manual sync updates 01_OUTLINE from ProjectTask
    sync_resp = client.post(f"/api/projects/{project_id}/boq/sync-schedule", headers=pm_headers)
    assert sync_resp.status_code == 200, sync_resp.text
    synced = sync_resp.json()
    scaf_before = {i["item_code"]: i for i in synced["items"]}["A6-SCAF"]["computed_quantity"]
    ver_before = synced["boq_version"]

    # Fetch tasks, extend Superstructure duration significantly via PATCH /tasks
    tasks_resp = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    t_data = tasks_resp.json()
    updated_tasks = []
    for t in t_data["tasks"]:
        row = dict(t)
        if row["work_package"] == "Superstructure":
            row["duration_weeks"] = float(row["duration_weeks"]) + 16.0
        row.pop("id", None)
        updated_tasks.append(row)

    patch_resp = client.patch(
        f"/api/projects/{project_id}/tasks",
        headers=pm_headers,
        json={"expected_task_version": t_data["version"], "tasks": updated_tasks},
    )
    assert patch_resp.status_code == 200, patch_resp.text

    # Verify BOQ auto-synced and scaffolding quantity increased automatically!
    boq_after = client.get(f"/api/projects/{project_id}/boq", headers=pm_headers)
    assert boq_after.status_code == 200
    after_data = boq_after.json()
    scaf_after = {i["item_code"]: i for i in after_data["items"]}["A6-SCAF"]["computed_quantity"]
    assert after_data["boq_version"] > ver_before
    assert scaf_after > scaf_before
