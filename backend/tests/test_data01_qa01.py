from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient

from backend.scripts.import_benchmarks import BenchmarkRowInput
from backend.services.sharepoint_provider import LocalJsonSharePointProvider


def test_data01_provenance_defaulted_fields_and_weak_match() -> None:
    row = BenchmarkRowInput(
        project_code="SHZ-SYN-2026-99",
        name="Synthetic Partial Benchmark",
        location="Jakarta",
        project_type="high_rise_commercial",
        completion_year=2025,
        gfa_sqm=40000.0,
        floors_above=20,
        basements=2,
        structural_system="RC Core",
        actual_duration_months=18,
        unit_cost_usd_per_sqm=790.0,
        tower_cranes=2,
        peak_csa_workers=120,
        peak_mep_workers=60,
    )
    canon = row.to_canonical_dict()
    assert canon["provenance_status"] == "imported_with_defaults"
    assert "equipment_ratios.sqm_per_passenger_hoist" in canon["defaulted_fields"]
    assert "cost_distribution_pct" in canon["defaulted_fields"]
    assert "manpower_benchmarks.trade_shares_pct" in canon["defaulted_fields"]
    assert "phase_windows_norm" in canon["defaulted_fields"]
    assert "procurement_lead_times_weeks" in canon["defaulted_fields"]
    assert "facade_system" in canon["defaulted_fields"]

    provider = LocalJsonSharePointProvider()
    strong_matches = provider.match_benchmarks("high_rise_commercial", 62000.0, 24, top_k=3)
    assert strong_matches[0]["match_quality"] == "strong"
    assert strong_matches[0]["is_weak_match"] is False
    assert strong_matches[0]["provenance_status"] == "seed_reference"
    assert strong_matches[0]["has_defaulted_fields"] is False

    # Extreme size/duration/type mismatch triggers weak match warning (< 70%)
    weak_matches = provider.match_benchmarks("infrastructure", 500000.0, 60, top_k=3)
    assert any(m["is_weak_match"] is True and m["match_quality"] == "weak" for m in weak_matches)


def test_qa01_split_pilot_timing_metrics_and_csv(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    empty_sum = client.get("/api/pilot/summary", headers=pm_headers).json()
    assert empty_sum["avg_time_to_first_output_seconds"] == 0.0
    assert empty_sum["avg_time_to_review_ready_minutes"] == 0.0
    assert empty_sum["ai_sla_met"] is False

    proj_id = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "QA01 Split Timing Tower",
            "client_name": "Synthetic QA Board",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    ).json()["id"]

    rev = client.post(
        f"/api/projects/{proj_id}/review",
        headers=pm_headers,
        json={
            "reviewer_name": "Synthetic PM",
            "checklist": {
                "substructure_duration_verified": True,
                "equipment_quantities_confirmed": True,
                "manpower_histogram_checked": True,
                "cost_contingency_reviewed": True,
            },
            "notes": "Verified",
            "approved": True,
        },
    )
    assert rev.status_code == 200

    fb = client.post(
        f"/api/projects/{proj_id}/pilot-feedback",
        headers=pm_headers,
        json={
            "reviewer_name": "QA PM Reviewer",
            "reviewer_role": "pm",
            "accuracy_score_1_to_5": 4,
            "usability_score_1_to_5": 5,
            "human_review_minutes": 42.0,
            "baseline_manual_hours": 36.0,
            "comments": "Split timing test",
        },
    )
    assert fb.status_code == 201

    summary = client.get("/api/pilot/summary", headers=pm_headers).json()
    assert summary["avg_time_to_first_output_seconds"] == summary["avg_ai_run_seconds"]
    assert summary["avg_time_to_review_ready_minutes"] >= 42.0
    assert summary["ai_sla_met"] is True

    csv_resp = client.get("/api/pilot/export-csv", headers=pm_headers)
    assert csv_resp.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    header = rows[0]
    assert "time_to_first_output_seconds" in header
    assert "time_to_review_ready_minutes" in header
    rr_idx = header.index("time_to_review_ready_minutes")
    assert float(rows[1][rr_idx]) >= 42.0
