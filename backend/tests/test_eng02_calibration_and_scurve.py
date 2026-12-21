from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from backend.schemas import AssumptionsModel
from backend.services.estimation_engine import (
    CALIBRATION_DEFAULTS,
    evaluate_estimation_snapshot,
    generate_project_estimation,
)
from backend.services.sharepoint_provider import get_sharepoint_provider


def test_eng02_no_synthetic_scurve_lag_when_no_progress_reported() -> None:
    provider = get_sharepoint_provider()
    matches = provider.match_benchmarks("high_rise_commercial", 62000.0, 24)

    # 1. Benchmark template (no schedule tasks) must not fabricate -1.25*sin(pi*t) lag
    est_tpl = generate_project_estimation(
        title="Template Baseline",
        client_name="Synthetic Board",
        project_type="high_rise_commercial",
        gfa_sqm=62000.0,
        target_duration_months=24,
        matched_benchmarks=matches,
        parsed_files=[],
        assumptions=AssumptionsModel(),
        schedule_tasks=None,
    )
    assert est_tpl["has_reported_progress"] is False
    assert est_tpl["calibration_metadata"]["scurve_mode"] == "planned_baseline_no_synthetic_lag"
    for pt in est_tpl["scurve_points"]:
        assert pt["projected_pct"] == pt["planned_pct"]

    snap_tpl = evaluate_estimation_snapshot(est_tpl, gfa_sqm=62000.0)
    assert snap_tpl["kpis"]["schedule_variance_days"] == 0
    assert all(pt["actual_pct"] is None for pt in snap_tpl["schedule_module"]["scurve"])

    # 2. Custom tasks with all 0% progress must also produce zero fabricated lag
    zero_tasks = [
        {"wbs_code": "1.1", "task_name": "Substructure", "work_package": "Substructure", "start_week": 1, "duration_weeks": 20, "weight_pct": 40.0, "percent_complete": 0.0},
        {"wbs_code": "1.2", "task_name": "Superstructure", "work_package": "Superstructure", "start_week": 21, "duration_weeks": 32, "weight_pct": 60.0, "percent_complete": 0.0},
    ]
    est_zero = generate_project_estimation(
        title="Zero Progress Tender",
        client_name="Synthetic Board",
        project_type="high_rise_commercial",
        gfa_sqm=62000.0,
        target_duration_months=12,
        matched_benchmarks=matches,
        parsed_files=[],
        assumptions=AssumptionsModel(),
        schedule_tasks=zero_tasks,
    )
    assert est_zero["earned_progress_pct"] == 0.0
    assert est_zero["has_reported_progress"] is False
    snap_zero = evaluate_estimation_snapshot(est_zero, gfa_sqm=62000.0)
    assert snap_zero["kpis"]["schedule_variance_days"] == 0
    assert all(pt["actual_pct"] is None for pt in snap_zero["schedule_module"]["scurve"])


def test_eng02_earned_progress_anchors_scurve_and_schedule_variance(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "ENG02 Earned Progress Tower",
            "client_name": "Synthetic QA Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201
    proj_id = cr.json()["id"]

    tasks_body = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers).json()
    tasks = tasks_body["tasks"]

    # Scenario A: Ahead of plan (set all tasks to 85% complete)
    ahead_tasks = [{**t, "percent_complete": 85.0} for t in tasks]
    ahead_dash = client.patch(
        f"/api/projects/{proj_id}/tasks",
        headers=pm_headers,
        json={"tasks": ahead_tasks, "expected_version": tasks_body["version"]},
    ).json()
    assert ahead_dash["kpis"]["overall_progress_pct"] == 85
    assert ahead_dash["kpis"]["schedule_variance_days"] > 0
    ahead_today = ahead_dash["schedule_module"]["today_month_index"]
    ahead_pt = ahead_dash["schedule_module"]["scurve"][ahead_today - 1]
    assert ahead_pt["actual_pct"] == pytest.approx(85.0, abs=0.2)
    assert ahead_dash["schedule_module"]["scurve"][-1]["projected_pct"] == 100.0

    # Scenario B: Behind plan (set all tasks to 10% complete)
    behind_tasks = [{**t, "percent_complete": 10.0} for t in tasks]
    behind_dash = client.patch(
        f"/api/projects/{proj_id}/tasks",
        headers=pm_headers,
        json={"tasks": behind_tasks, "expected_version": ahead_dash["task_version"]},
    ).json()
    assert behind_dash["kpis"]["overall_progress_pct"] == 10
    assert behind_dash["kpis"]["schedule_variance_days"] < 0
    behind_today = behind_dash["schedule_module"]["today_month_index"]
    behind_pt = behind_dash["schedule_module"]["scurve"][behind_today - 1]
    assert behind_pt["actual_pct"] == pytest.approx(10.0, abs=0.2)
    assert behind_dash["schedule_module"]["scurve"][-1]["projected_pct"] == 100.0


@pytest.mark.parametrize(
    "project_type",
    ["high_rise_commercial", "industrial_factory", "mixed_use", "residential", "infrastructure"],
)
def test_eng02_calibration_metadata_and_typology_bounds(project_type: str) -> None:
    provider = get_sharepoint_provider()
    matches = provider.match_benchmarks(project_type, 500.0, 3)  # Below min bounds
    est = generate_project_estimation(
        title=f"Bound Check {project_type}",
        client_name="Synthetic",
        project_type=project_type,
        gfa_sqm=500.0,
        target_duration_months=3,
        matched_benchmarks=matches,
        parsed_files=[],
        assumptions=AssumptionsModel(),
    )
    meta = est["calibration_metadata"]
    assert meta["status"] == "pending_engineering_signoff"
    assert meta["typology"] == project_type
    assert meta["parameters"]["tower_crane_delta_usd"] == CALIBRATION_DEFAULTS["tower_crane_delta_usd"]
    assert est["effective_duration_months"] >= CALIBRATION_DEFAULTS["min_duration_months"]
    assert est["equipment_module"]["items"][0]["quantity"] >= 1
    assert est["cost_module"]["total_preliminary_cost_usd"] >= 500_000.0
