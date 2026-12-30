from __future__ import annotations

import io
import time

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.services.formula_evaluator import evaluate_expression
from backend.services.te_calculators import (
    calc_fuel_consumption,
    calc_it_expense,
    calc_machinery_cranes,
    calc_power_supply,
    calc_scaffold_bom,
    calc_staff_and_expenses,
    calc_water_supply,
    evaluate_te_calculator_bundle,
    scaffold_phase_monthly_utilization,
)


def _create_ready_project(client: TestClient, headers: dict[str, str], title: str = "TE Calc Tower") -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": "PT Synthetic Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "12000",
            "target_duration_months": "14",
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


def test_scaffold_bom_utilization_and_buyback() -> None:
    # Span=2.5 -> month 1 util=0.30, month 2 util=1.0 -> sum=1.30
    assert scaffold_phase_monthly_utilization(1, 1.0, 2.5) == pytest.approx(0.30)
    assert scaffold_phase_monthly_utilization(2, 1.0, 2.5) == pytest.approx(1.0)
    assert scaffold_phase_monthly_utilization(3, 1.0, 2.5) == 0.0

    outline = {
        "duration_months": 12.0,
        "precon_months": 2.0,
        "excavation_start_month": 1.0,
        "excavation_end_month": 2.5,
        "superstructure_start_month": 4.0,
        "superstructure_end_month": 9.0,
    }
    cfg = {
        "bay_height_m": 1.7,
        "bay_length_m": 1.829,
        "contingency_multiplier": 1.2,
        "scaffolder_manpower_idr": 50_000_000.0,
        "alternative_factor": 0.6,
        "fix": {
            "scheme": "Rent",
            "buyback_rate_pct": 40.0,
            "mob_demob_idr": 10_000_000.0,
            "phases": {
                "excavation": {"height_m": 10.0, "length_m": 7.316, "working_platform": 2, "ladder_set": 2}
            },
            "rates": {
                "vertical_frame": {"rent": 10000.0, "buy": 250000.0},
                "cross_bracing": {"rent": 5000.0, "buy": 90000.0},
            },
        },
        "mobile": {
            "scheme": "Buy",
            "buyback_rate_pct": 25.0,
            "mob_demob_idr": 5_000_000.0,
            "phases": {
                "superstructure": {
                    "num_towers": 2.0,
                    "height_m": 6.8,
                    "length_m": 3.658,
                    "working_platform": 1,
                    "ladder_set": 1,
                }
            },
            "rates": {"vertical_frame": {"rent": 10000.0, "buy": 200000.0}},
        },
    }
    res = calc_scaffold_bom(cfg, outline)
    fix_by_el = {x["element"]: x for x in res["fix_lines"]}
    # Nbay = ceil(7.316/1.829)=4, Nlift=ceil(10/1.7)=6 -> base VF=(4+1)*6=30 * 1.3 = 39
    assert fix_by_el["vertical_frame"]["qty"] == pytest.approx(39.0)
    assert res["primary_total_idr"] > 50_000_000.0
    assert res["alternative_total_idr"] == pytest.approx(res["primary_total_idr"] * 0.6)


def test_power_supply_pln_vs_genset_and_fuel() -> None:
    outline = {
        "gfa_sqm": 10000.0,
        "duration_months": 6.0,
        "superstructure_start_month": 2.0,
        "superstructure_end_month": 5.0,
        "power_supply_option": "pln",
    }
    cfg = {
        "staff_headcount": 10.0,
        "power_factor": 0.9,
        "load_factor": 0.6,
        "tariff_idr_per_kwh": 1500.0,
        "excel_double_pf": True,
        "pln_connection_fee_idr": 100_000_000.0,
        "installation_material_idr": 15_000_000.0,
        "option2_genset_rental_idr": 120_000_000.0,
        "option2_genset_fuel_idr": 300_000_000.0,
        "panel_tiers": {
            "main_panel": {"le_5000": 10_000_000.0, "le_10000": 15_000_000.0, "le_20000": 25_000_000.0, "gt_20000": 40_000_000.0}
        },
        "heavy_hours_day": 8.0,
        "heavy_hours_night": 8.0,
        "heavy_days_month": 22.0,
        "heavy_equipment": [
            {"name": "Genset", "kva": 150.0, "fuel_powered": True, "monthly_units": [1, 1, 1, 1, 1, 1]},
            {"name": "Tower Crane", "kva": 100.0, "fuel_powered": False, "monthly_units": [0, 1, 1, 1, 1, 0]},
        ],
        "office_hours_day": 12.0,
        "office_hours_night": 12.0,
        "office_days_month": 22.0,
        "site_office": [{"name": "Laptop", "kva": 0.1, "staff_ratio": 1.0, "night_ratio": 0.5}],
        "activity_hours_day": 8.0,
        "activity_hours_night": 6.0,
        "activity_days_month": 22.0,
        "construction_activities": [
            {"name": "Rebar Cutter", "kva": 3.0, "gfa_step_m2": 2000.0, "phase": "superstructure"}
        ],
        "fuel": {
            "fuel_prices_idr": {"crane": 20000.0},
            "items": [
                {
                    "name": "Mobile Crane",
                    "category": "crane",
                    "fuel_liters_per_hr": 10.0,
                    "hours_per_day": 8.0,
                    "days_per_month": 20.0,
                    "effectiveness": 0.5,
                    "unit_months": 4.0,
                }
            ],
        },
    }
    res = calc_power_supply(cfg, outline)
    # Fuel: 10 * 8 * 20 * 0.5 * 4 = 3200 L * 20000 = 64,000,000
    assert res["fuel_summary"]["total_liters"] == pytest.approx(3200.0)
    assert res["fuel_summary"]["total_cost_idr"] == pytest.approx(64_000_000.0)
    # Fuel-powered genset is excluded from electrical load; peak day = 100 + 1 + 15 = 116 kVA
    assert res["peak_kva_day"] == pytest.approx(116.0)
    assert res["selected_option"] == "pln"
    assert res["selected_total_idr"] == res["option1_pln_total_idr"]
    assert res["option2_genset_total_idr"] > res["option1_pln_total_idr"]


def test_water_cranes_staff_it_calculators() -> None:
    outline = {
        "gfa_sqm": 10000.0,
        "duration_months": 10.0,
        "superstructure_start_month": 3.0,
        "superstructure_end_month": 7.0,
        "project_value_idr": 120_000_000_000.0,
        "fx_jpy_idr": 100.0,
        "fx_usd_idr": 16000.0,
    }
    w_res = calc_water_supply(
        {
            "price_per_m3_idr": 12000.0,
            "waste_water_pct": 10.0,
            "initial_connection_fee_idr": 20_000_000.0,
            "site_items": [{"name": "Toilets", "m3_per_day": 10.0, "qty": 1.0}],
            "office_items": [{"name": "Office", "m3_per_day": 2.0, "qty": 1.0}],
            "activity_items": [{"name": "Concrete", "m3_per_day": 4.0, "gfa_step_m2": 2000.0, "phase": "superstructure"}],
            "plumbing_sections": [{"pipe_subtotal_idr": 10_000_000.0, "accessories_pct": 20.0, "valves_and_install_idr": 5_000_000.0}],
            "storage_and_pumps_idr": 8_000_000.0,
        },
        outline,
    )
    # 10 months * (12*22 = 264) + 5 months * (20*30 = 600) = 2640 + 3000 = 5640 m3
    assert w_res["total_m3"] == pytest.approx(5640.0)
    assert w_res["plumbing_idr"] == pytest.approx(17_000_000.0)

    m_res = calc_machinery_cranes(
        {
            "tower_cranes": [
                {
                    "name": "TC-1",
                    "duration_months": 6.0,
                    "discount_factor": 0.95,
                    "foundation_idr": 50_000_000.0,
                    "rental_per_month_idr": 100_000_000.0,
                }
            ],
            "general_equipment": [{"name": "Hoist", "unit_months": 5.0, "rate_per_unit_month_idr": 20_000_000.0}],
        }
    )
    assert m_res["cranes_primary_idr"] == pytest.approx(650_000_000.0 * 0.95)
    assert m_res["primary_total_idr"] == pytest.approx(650_000_000.0 * 0.95 + 100_000_000.0)

    st_res = calc_staff_and_expenses(
        {
            "local_staff": [
                {
                    "role": "PM",
                    "max_salary_idr": 40_000_000.0,
                    "effective_rate": 0.75,
                    "monthly": [1] * 10,
                    "opt_monthly": [1] * 8,
                    "eligible_pm_allowance": True,
                }
            ],
            "allowances": {
                "pm_allowance_idr": 5_000_000.0,
                "include_hari_raya": True,
                "pct_rates": {"bpjs_kesehatan": 0.04, "pkwt": 0.125},
            },
            "daily_workers": [{"role": "Safety", "monthly_salary_idr": 8_000_000.0, "effective_rate": 0.9, "man_months": 10.0}],
            "expat_staff": [{"role": "Advisor", "currency": "JPY", "monthly_cost_native": 1_000_000.0, "effective_rate": 0.7, "man_months": 10.0}],
        },
        outline,
    )
    assert st_res["local_primary"]["base_salary_idr"] == pytest.approx(300_000_000.0)
    assert st_res["local_optimized"]["base_salary_idr"] == pytest.approx(240_000_000.0)
    assert st_res["expat_primary_idr"] == pytest.approx(700_000_000.0)

    it_res = calc_it_expense(
        {
            "staff_headcount": 10.0,
            "infrastructure": [{"name": "Net", "qty": 1, "unit_price_idr": 10_000_000.0}],
            "hardware": [{"name": "Laptop", "qty": 5, "unit_price_idr": 15_000_000.0}],
            "it_usage_jpy_per_month": 8000.0,
            "software": [
                {"name": "ACC Build", "contract_threshold_idr": 100_000_000_000.0, "monthly_jpy": 100_000.0}
            ],
        },
        outline,
    )
    # 10M + 75M + (100 * 8000 * 100 = 80M) + (10 * 100000 * 100 = 100M) = 265M
    assert it_res["total_cost_idr"] == pytest.approx(265_000_000.0)


def test_new_scalar_templates_and_api_preview_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    # Exact material test parity: ROUNDUP(4000/50*4, 0) * 1 = 320, ROUNDUP(640/50*4, 0) * 3 = 156
    c_test = evaluate_expression(
        "if_else(included_in_direct == 1, 0, roundup((volume_qty / lot_interval) * tests_per_lot, 0) * samples_per_test)",
        {"included_in_direct": 0, "volume_qty": 4000, "lot_interval": 50, "tests_per_lot": 4, "samples_per_test": 1},
        rounding_mode="roundup_0",
    )
    r_test = evaluate_expression(
        "if_else(included_in_direct == 1, 0, roundup((volume_qty / lot_interval) * tests_per_lot, 0) * samples_per_test)",
        {"included_in_direct": 0, "volume_qty": 640, "lot_interval": 50, "tests_per_lot": 4, "samples_per_test": 3},
        rounding_mode="roundup_0",
    )
    assert c_test["value"] == 320.0
    assert r_test["value"] == 156.0

    # API endpoint preview + RBAC check + Excel 02_SUMMARY section breakdown
    project_id = _create_ready_project(client, pm_headers)
    bundle = {
        "water": {
            "price_per_m3_idr": 10000.0,
            "site_items": [{"name": "Site", "m3_per_day": 5.0, "qty": 1.0}],
        }
    }
    pm_prev = client.post(
        f"/api/projects/{project_id}/boq/te-calculators/preview",
        headers=pm_headers,
        json={"bundle": bundle},
    )
    assert pm_prev.status_code == 200, pm_prev.text
    pm_data = pm_prev.json()
    assert pm_data["cost_restricted"] is False
    assert pm_data["water"]["total_m3"] > 0
    assert pm_data["water"]["total_cost_idr"] > 0
    assert pm_data["emitted_items"][0]["section_code"] == "A-10"
    assert pm_data["emitted_items"][0]["unit_rate_native"] > 0

    # CM sees quantities (total_m3) but NO cost fields
    cm_prev = client.post(
        f"/api/projects/{project_id}/boq/te-calculators/preview",
        headers=cm_headers,
        json={"bundle": bundle},
    )
    assert cm_prev.status_code == 200, cm_prev.text
    cm_data = cm_prev.json()
    assert cm_data["cost_restricted"] is True
    assert cm_data["water"]["total_m3"] == pm_data["water"]["total_m3"]
    assert cm_data["water"]["total_cost_idr"] is None
    assert cm_data["emitted_items"][0]["unit_rate_native"] is None

    # Save emitted item and verify 02_SUMMARY has section breakdown SUMIF formulas
    save_resp = client.put(
        f"/api/projects/{project_id}/boq",
        headers=pm_headers,
        json={"expected_boq_version": 0, "items": pm_data["emitted_items"]},
    )
    assert save_resp.status_code == 200, save_resp.text
    xlsx = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content), data_only=False)
    ws_sum = wb["02_SUMMARY"]
    sec_vals = [ws_sum.cell(r, 1).value for r in range(1, ws_sum.max_row + 1)]
    assert "A-10" in sec_vals
    a10_row = sec_vals.index("A-10") + 1
    assert str(ws_sum.cell(a10_row, 5).value).startswith("=SUMIF(")
