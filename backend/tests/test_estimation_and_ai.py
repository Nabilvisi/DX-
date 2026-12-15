from __future__ import annotations

from backend.schemas import AssumptionsModel
from backend.services.ai_engine import generate_ai_chat_response
from backend.services.estimation_engine import (
    evaluate_estimation_snapshot,
    generate_project_estimation,
)
from backend.services.sharepoint_provider import get_sharepoint_provider


def test_benchmark_matching_and_estimation_calibration() -> None:
    provider = get_sharepoint_provider()
    matches = provider.match_benchmarks(
        project_type="high_rise_commercial",
        gfa_sqm=62000.0,
        target_duration_months=24,
        top_k=3,
    )
    assert len(matches) == 3
    assert matches[0]["project_type"] == "high_rise_commercial"
    assert matches[0]["similarity_pct"] >= 90.0

    est = generate_project_estimation(
        title="Commercial Tower Development",
        client_name="Client Executive Board",
        project_type="high_rise_commercial",
        gfa_sqm=62000.0,
        target_duration_months=24,
        matched_benchmarks=matches,
        parsed_files=[],
        assumptions=AssumptionsModel(),
    )
    snap = evaluate_estimation_snapshot(est, gfa_sqm=62000.0)

    # Verify KPIs calibrate closely to Slide 5 Commercial Tower benchmarks
    assert 46.0 <= snap["kpis"]["preliminary_cost_millions"] <= 51.0
    assert 235 <= snap["kpis"]["peak_workers"] <= 260
    tc_item = snap["equipment_module"]["items"][0]
    assert tc_item["name"] == "Tower Crane"
    assert tc_item["quantity"] == 2
    assert snap["equipment_module"]["site_logistics"]["recommended_site_office_sqm"] >= 380


def test_deterministic_ai_chatbot_queries() -> None:
    provider = get_sharepoint_provider()
    matches = provider.match_benchmarks("high_rise_commercial", 62000.0, 24)
    est = generate_project_estimation(
        title="Commercial Tower Development",
        client_name="Client Executive Board",
        project_type="high_rise_commercial",
        gfa_sqm=62000.0,
        target_duration_months=24,
        matched_benchmarks=matches,
        parsed_files=[],
        assumptions=AssumptionsModel(),
    )
    snap = evaluate_estimation_snapshot(est, gfa_sqm=62000.0)
    ctx = {
        "title": "Commercial Tower Development",
        "client_name": "Client Executive Board",
        "project_type_label": "High-Rise Commercial",
        "gfa_sqm": 62000.0,
        "effective_duration_months": 24,
        "matched_benchmarks": matches,
        "assumptions": AssumptionsModel().model_dump(),
        **snap,
    }

    reply_tc, _ = generate_ai_chat_response("Why are 2 Tower Cranes recommended for this GFA?", ctx, "pm")
    assert "Tower Crane" in reply_tc
    assert "31,000 m²/TC" in reply_tc

    reply_comp, _ = generate_ai_chat_response(
        "What happens to peak manpower if we compress Superstructure by 4 weeks?", ctx, "pm"
    )
    assert "4-Week Superstructure Acceleration" in reply_comp
    assert "workers" in reply_comp

    # Construction Manager asking about commercial cost must be gated
    reply_cm_cost, _ = generate_ai_chat_response("What is our dollar cost margin?", ctx, "cm")
    assert "Restricted" in reply_cm_cost
