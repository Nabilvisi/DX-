from __future__ import annotations

from fastapi.testclient import TestClient


def test_rbac_mode_filtering_and_assumption_recalculation(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    proc_headers: dict[str, str],
) -> None:
    # 1. PM creates sample project
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Commercial Tower Development",
            "client_name": "Client Executive Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "selected_mode": "pm",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    project_id = create_resp.json()["id"]

    # 2. PM sees complete commercial & operational data
    pm_dash = client.get(f"/api/projects/{project_id}?mode=pm", headers=pm_headers)
    assert pm_dash.status_code == 200
    pm_data = pm_dash.json()
    assert pm_data["cost_restricted"] is False
    assert pm_data["cost_module"] is not None
    assert pm_data["kpis"]["preliminary_cost_millions"] is not None

    # 3. CM is blocked from PM mode (403) and gets commercial data stripped in Construction mode
    cm_forbidden = client.get(f"/api/projects/{project_id}?mode=pm", headers=cm_headers)
    assert cm_forbidden.status_code == 403

    cm_dash = client.get(f"/api/projects/{project_id}", headers=cm_headers)
    assert cm_dash.status_code == 200
    cm_data = cm_dash.json()
    assert cm_data["active_mode"] == "construction"
    assert cm_data["cost_restricted"] is True
    assert cm_data["cost_module"] is None
    assert cm_data["kpis"]["preliminary_cost_millions"] is None
    assert "unit_cost_usd_per_sqm" not in cm_data["matched_benchmarks"][0]

    # 4. Procurement Manager accesses Procurement mode (progress claims & lead times)
    proc_dash = client.get(f"/api/projects/{project_id}", headers=proc_headers)
    assert proc_dash.status_code == 200
    proc_data = proc_dash.json()
    assert proc_data["active_mode"] == "procurement"
    assert proc_data["procurement_module"] is not None
    assert len(proc_data["procurement_module"]["lead_time_schedule"]) >= 3

    # 5. Non-PM cannot modify assumptions or sign off human review
    cm_patch = client.patch(
        f"/api/projects/{project_id}/assumptions",
        headers=cm_headers,
        json={"tower_cranes_override": 3, "duration_buffer_pct": 0, "cost_contingency_pct": 10, "manpower_productivity_factor": 1.0},
    )
    assert cm_patch.status_code == 403

    # 6. PM modifies assumptions -> recalculates immediately
    pm_patch = client.patch(
        f"/api/projects/{project_id}/assumptions",
        headers=pm_headers,
        json={
            "tower_cranes_override": 3,
            "duration_buffer_pct": -10.0,
            "cost_contingency_pct": 12.0,
            "manpower_productivity_factor": 0.95,
        },
    )
    assert pm_patch.status_code == 200
    updated = pm_patch.json()
    assert updated["equipment_module"]["items"][0]["quantity"] == 3
    assert updated["manpower_module"]["peak_workers"] > pm_data["manpower_module"]["peak_workers"]
