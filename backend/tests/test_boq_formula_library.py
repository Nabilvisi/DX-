from __future__ import annotations

import io
import time

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.services.formula_evaluator import (
    FormulaEvaluationError,
    FormulaSyntaxError,
    evaluate_expression,
    resolve_evaluation_order,
    translate_expression_to_excel,
    validate_formula_definition,
)


def _create_ready_sample_project(client: TestClient, headers: dict[str, str], title: str = "BOQ Test Tower") -> str:
    resp = client.post(
        "/api/projects",
        headers=headers,
        data={
            "title": title,
            "client_name": "PT Test Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "40000",
            "target_duration_months": "24",
            "use_sample": "true",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    project_id = resp.json()["id"]

    deadline = time.time() + 15.0
    while time.time() < deadline:
        st = client.get(f"/api/projects/{project_id}/status", headers=headers)
        assert st.status_code == 200
        data = st.json()
        if data["is_ready"]:
            return project_id
        assert data["stage"] != "FAILED", data
        time.sleep(0.1)
    raise AssertionError("Sample project pipeline did not finish in time.")


def test_formula_evaluator_math_rounding_and_security() -> None:
    res = evaluate_expression(
        "length * width * height * count * (1 + waste_pct / 100)",
        {"length": 10.0, "width": 0.4, "height": 0.6, "count": 5, "waste_pct": 3},
        rounding_mode="round_2",
    )
    assert res["raw_value"] == pytest.approx(12.36, rel=1e-6)
    assert res["value"] == 12.36
    assert res["substituted_expression"] == "(((10 * 0.4) * 0.6) * 5) * (1 + (3 / 100))"

    ceil_res = evaluate_expression("12.34 / 3", {}, rounding_mode="ceil")
    assert ceil_res["value"] == 5.0

    cond_res = evaluate_expression(
        "if_else(thickness > 0.2, area * 1.1, area * 1.0)",
        {"thickness": 0.25, "area": 100.0},
        rounding_mode="round_2",
    )
    assert cond_res["value"] == 110.0

    # Security: block arbitrary code execution / attribute access / huge powers
    for bad_expr in (
        "__import__('os').system('echo pwned')",
        "().__class__.__bases__[0]",
        "[x for x in range(10)]",
        "lambda x: x + 1",
        "open('/etc/passwd')",
    ):
        with pytest.raises(FormulaSyntaxError):
            evaluate_expression(bad_expr, {})

    with pytest.raises(FormulaEvaluationError):
        evaluate_expression("10 / zero_var", {"zero_var": 0})

    with pytest.raises(FormulaEvaluationError):
        evaluate_expression("2 ** 999", {})


def test_formula_dependency_dag_and_cycle_detection() -> None:
    order = resolve_evaluation_order(
        {
            "REB-01": ["CON-01"],
            "FRM-01": ["CON-01"],
            "CON-01": [],
            "SUM-01": ["REB-01", "CON-01"],
        }
    )
    assert order.index("CON-01") < order.index("REB-01")
    assert order.index("CON-01") < order.index("FRM-01")
    assert order.index("REB-01") < order.index("SUM-01")

    with pytest.raises(FormulaEvaluationError, match="Circular dependency"):
        resolve_evaluation_order({"A": ["B"], "B": ["A"]})

    with pytest.raises(FormulaEvaluationError, match="Self-reference"):
        resolve_evaluation_order({"A": ["A"]})

    with pytest.raises(FormulaEvaluationError, match="unknown item_code"):
        resolve_evaluation_order({"A": ["MISSING"]})


def test_validate_formula_definition_and_excel_translation() -> None:
    used, refs = validate_formula_definition(
        "length * width * (1 + waste_pct / 100)",
        [
            {"name": "length", "label": "Length", "unit": "m", "default": 5.0},
            {"name": "width", "label": "Width", "unit": "m", "default": 2.0},
            {"name": "waste_pct", "label": "Waste", "unit": "%", "default": 3.0},
        ],
    )
    assert used == ["length", "waste_pct", "width"]
    assert refs == []

    with pytest.raises(FormulaSyntaxError, match="undeclared"):
        validate_formula_definition("length * missing_var", [{"name": "length", "label": "L"}])

    excel_formula = translate_expression_to_excel(
        "length * width * (1 + waste_pct / 100)",
        {"length": "G5", "width": "H5", "waste_pct": "I5"},
    )
    assert excel_formula == "=(G5*H5)*(1+(I5/100))"


def test_formula_library_endpoints_and_versioning(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    # Default curated templates are seeded automatically
    list_resp = client.get("/api/formulas", headers=cm_headers)
    assert list_resp.status_code == 200
    codes = {row["code"] for row in list_resp.json()}
    assert {"QTY_RECT_VOLUME", "QTY_SLAB_VOLUME", "QTY_REBAR_RATIO"}.issubset(codes)

    # Preview valid & invalid expressions
    prev_ok = client.post(
        "/api/formulas/preview",
        headers=pm_headers,
        json={
            "expression": "ref('STR-01.qty') * ratio",
            "inputs": {"ratio": 120},
            "ref_values": {"STR-01.qty": 50},
        },
    )
    assert prev_ok.status_code == 200
    assert prev_ok.json()["valid"] is True
    assert prev_ok.json()["value"] == 6000.0
    assert prev_ok.json()["referenced_items"] == ["STR-01.qty"]

    prev_bad = client.post(
        "/api/formulas/preview",
        headers=pm_headers,
        json={"expression": "__import__('os')", "inputs": {}},
    )
    assert prev_bad.status_code == 200
    assert prev_bad.json()["valid"] is False
    assert prev_bad.json()["error"]

    # CM cannot create formula templates
    cm_create = client.post(
        "/api/formulas",
        headers=cm_headers,
        json={
            "code": "CUSTOM_CM_TRY",
            "name": "Blocked",
            "expression": "a * b",
            "variables_schema": [
                {"name": "a", "label": "A", "default": 1},
                {"name": "b", "label": "B", "default": 2},
            ],
        },
    )
    assert cm_create.status_code == 403

    # PM creates and updates custom formula template (increments version)
    pm_create = client.post(
        "/api/formulas",
        headers=pm_headers,
        json={
            "code": "QTY_TILE_BOXES",
            "name": "Floor Tile Boxes",
            "category": "Finishing",
            "calc_type": "quantity",
            "expression": "ceil((area_m2 * (1 + waste_pct / 100)) / box_coverage_m2)",
            "variables_schema": [
                {"name": "area_m2", "label": "Area", "unit": "m2", "default": 100, "min": 0},
                {"name": "waste_pct", "label": "Waste", "unit": "%", "default": 5, "min": 0, "max": 30},
                {"name": "box_coverage_m2", "label": "Box Coverage", "unit": "m2/box", "default": 1.44, "min": 0.1},
            ],
            "output_unit": "boxes",
            "rounding_mode": "ceil",
        },
    )
    assert pm_create.status_code == 201, pm_create.text
    assert pm_create.json()["version"] == 1

    pm_patch = client.patch(
        "/api/formulas/QTY_TILE_BOXES",
        headers=pm_headers,
        json={"expression": "ceil((area_m2 * (1 + waste_pct / 100)) / max(0.1, box_coverage_m2))"},
    )
    assert pm_patch.status_code == 200
    assert pm_patch.json()["version"] == 2


def test_project_boq_save_cross_refs_optimistic_lock_rbac_and_excel_export(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_sample_project(client, pm_headers)

    # Note: REB-01 is placed BEFORE CON-01 in input list to verify topological evaluation order!
    boq_payload = {
        "expected_boq_version": 0,
        "items": [
            {
                "item_code": "REB-01",
                "wbs_code": "2.2",
                "work_package": "Superstructure",
                "description": "Beam Reinforcement Steel",
                "expression_override": "ref('CON-01.qty') * ratio_kg_m3 * (1 + waste_pct / 100)",
                "inputs": {"ratio_kg_m3": 140.0, "waste_pct": 5.0},
                "unit": "kg",
                "unit_rate_usd": 1.25,
            },
            {
                "item_code": "CON-01",
                "wbs_code": "2.1",
                "work_package": "Superstructure",
                "description": "Beam Concrete K-350",
                "formula_code": "QTY_RECT_VOLUME",
                "inputs": {"length": 10.0, "width": 0.5, "height": 0.8, "count": 5, "waste_pct": 0.0},
                "unit_rate_usd": 110.0,
            },
            {
                "item_code": "MEP-01",
                "wbs_code": "5.1",
                "work_package": "MEP",
                "description": "Main Switchboard Allowance",
                "manual_quantity": 2.0,
                "unit": "set",
                "unit_rate_usd": 25000.0,
            },
        ],
    }

    # Dry-run evaluate works before saving
    eval_resp = client.post(
        f"/api/projects/{project_id}/boq/evaluate",
        headers=pm_headers,
        json={"items": boq_payload["items"]},
    )
    assert eval_resp.status_code == 200, eval_resp.text
    eval_data = eval_resp.json()
    assert eval_data["boq_version"] == 0
    by_code = {i["item_code"]: i for i in eval_data["items"]}
    # CON-01 = 10 * 0.5 * 0.8 * 5 = 20 m3 -> $2,200
    assert by_code["CON-01"]["computed_quantity"] == 20.0
    assert by_code["CON-01"]["total_cost_usd"] == 2200.0
    # REB-01 = 20 * 140 * 1.05 = 2940 kg -> $3,675
    assert by_code["REB-01"]["computed_quantity"] == 2940.0
    assert by_code["REB-01"]["total_cost_usd"] == 3675.0
    assert by_code["REB-01"]["depends_on_codes"] == ["CON-01"]
    assert eval_data["total_boq_cost_usd"] == pytest.approx(2200.0 + 3675.0 + 50000.0)

    # Save BOQ (v0 -> v1)
    save_resp = client.put(f"/api/projects/{project_id}/boq", headers=pm_headers, json=boq_payload)
    assert save_resp.status_code == 200, save_resp.text
    saved = save_resp.json()
    assert saved["boq_version"] == 1
    assert saved["item_count"] == 3
    assert saved["parametric_cost_usd"] > 0

    # Stale version triggers 409 conflict
    stale_resp = client.put(f"/api/projects/{project_id}/boq", headers=pm_headers, json=boq_payload)
    assert stale_resp.status_code == 409

    # Circular reference rejected with 422
    cycle_resp = client.post(
        f"/api/projects/{project_id}/boq/evaluate",
        headers=pm_headers,
        json={
            "items": [
                {
                    "item_code": "A",
                    "description": "A",
                    "expression_override": "ref('B.qty') + 1",
                },
                {
                    "item_code": "B",
                    "description": "B",
                    "expression_override": "ref('A.qty') + 1",
                },
            ]
        },
    )
    assert cycle_resp.status_code == 422

    # RBAC: CM cannot save BOQ, and GET /boq hides commercial rates & costs while keeping quantities
    cm_put = client.put(f"/api/projects/{project_id}/boq", headers=cm_headers, json=boq_payload)
    assert cm_put.status_code == 403

    cm_get = client.get(f"/api/projects/{project_id}/boq", headers=cm_headers)
    assert cm_get.status_code == 200
    cm_data = cm_get.json()
    assert cm_data["cost_restricted"] is True
    assert cm_data["total_boq_cost_usd"] is None
    assert cm_data["parametric_cost_usd"] is None
    assert cm_data["variance_usd"] is None
    cm_items = {i["item_code"]: i for i in cm_data["items"]}
    assert cm_items["CON-01"]["computed_quantity"] == 20.0
    assert cm_items["CON-01"]["unit_rate_usd"] is None
    assert cm_items["CON-01"]["total_cost_usd"] is None

    # Excel export for PM includes native Excel formulas for Quantity & Cost
    pm_xlsx_resp = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert pm_xlsx_resp.status_code == 200
    wb_pm = load_workbook(io.BytesIO(pm_xlsx_resp.content), data_only=False)
    assert "BOQ Calculation" in wb_pm.sheetnames
    assert "Work Package Summary" in wb_pm.sheetnames
    ws_calc = wb_pm["BOQ Calculation"]
    headers_pm = [ws_calc.cell(row=4, column=c).value for c in range(1, ws_calc.max_column + 1)]
    assert "Unit Rate (USD)" in headers_pm
    assert "Total Cost (USD)" in headers_pm
    qty_col = headers_pm.index("Quantity") + 1
    cost_col = headers_pm.index("Total Cost (USD)") + 1
    # Row 5 = REB-01, Row 6 = CON-01 -> both should hold Excel formulas starting with '='
    assert str(ws_calc.cell(row=5, column=qty_col).value).startswith("=")
    assert str(ws_calc.cell(row=6, column=qty_col).value).startswith("=")
    assert str(ws_calc.cell(row=5, column=cost_col).value).startswith("=")

    # Excel export for CM omits commercial columns
    cm_xlsx_resp = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=cm_headers)
    assert cm_xlsx_resp.status_code == 200
    wb_cm = load_workbook(io.BytesIO(cm_xlsx_resp.content), data_only=False)
    ws_cm = wb_cm["BOQ Calculation"]
    headers_cm = [ws_cm.cell(row=4, column=c).value for c in range(1, ws_cm.max_column + 1)]
    assert "Unit Rate (USD)" not in headers_cm
    assert "Total Cost (USD)" not in headers_cm


def test_formula_evaluator_roundup_negative_iferror_clamp_and_param() -> None:
    # Negative ndigits ROUNDUP / ROUNDDOWN matching Excel semantics
    assert evaluate_expression("roundup(1234, -2)", {}, rounding_mode="none")["value"] == 1300.0
    assert evaluate_expression("roundup(1234, -1)", {}, rounding_mode="none")["value"] == 1240.0
    assert evaluate_expression("roundup(123456, -5)", {}, rounding_mode="none")["value"] == 200000.0
    assert evaluate_expression("rounddown(1299, -2)", {}, rounding_mode="none")["value"] == 1200.0
    assert evaluate_expression("roundup(-1234, -2)", {}, rounding_mode="none")["value"] == -1300.0
    assert evaluate_expression("rounddown(-1299, -2)", {}, rounding_mode="none")["value"] == -1200.0

    # Rounding mode shortcuts
    assert evaluate_expression("75001", {}, rounding_mode="roundup_neg5")["value"] == 100000.0
    assert evaluate_expression("1210", {}, rounding_mode="roundup_neg2")["value"] == 1300.0

    # Short-circuit iferror catches division by zero safely
    assert evaluate_expression("iferror(100 / denom, 0)", {"denom": 0}, rounding_mode="none")["value"] == 0.0
    assert evaluate_expression("iferror(100 / denom, 0)", {"denom": 4}, rounding_mode="none")["value"] == 25.0

    # clamp() bounds check
    assert evaluate_expression("clamp(val, 10, 50)", {"val": 5}, rounding_mode="none")["value"] == 10.0
    assert evaluate_expression("clamp(val, 10, 50)", {"val": 80}, rounding_mode="none")["value"] == 50.0
    assert evaluate_expression("clamp(val, 10, 50)", {"val": 25}, rounding_mode="none")["value"] == 25.0

    # param("key") evaluation & validation
    p_res = evaluate_expression(
        'roundup(param("gfa_sqm") * factor, -2)',
        {"factor": 0.25},
        rounding_mode="none",
        params={"gfa_sqm": 10050.0},
    )
    assert p_res["value"] == 2600.0

    with pytest.raises(FormulaSyntaxError, match="Unknown outline parameter"):
        evaluate_expression('param("not_a_real_param")', {})

    # Excel formula translation for new functions + param()
    ex_fml = translate_expression_to_excel(
        'iferror(roundup(param("gfa_sqm") * factor, -2), 0)',
        {"factor": "H5"},
        param_to_cell={"gfa_sqm": "'01_OUTLINE'!$C$5"},
    )
    assert ex_fml == "=IFERROR(ROUNDUP(('01_OUTLINE'!$C$5*H5),-2),0)"

    ex_clamp = translate_expression_to_excel("clamp(x, 0, 100)", {"x": "G5"})
    assert ex_clamp == "=MIN(MAX(G5,0),100)"


def test_preliminaries_multicurrency_optimized_scenario_rbac_and_multisheet_excel(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_sample_project(client, pm_headers, title="Prelim TE Test Tower")

    # Verify Preliminaries templates are seeded
    tpl_resp = client.get("/api/formulas", headers=pm_headers)
    assert tpl_resp.status_code == 200
    tpl_codes = {t["code"] for t in tpl_resp.json()}
    assert {
        "PRELIM_CONCRETE_INDEX",
        "PRELIM_REBAR_INDEX",
        "PRELIM_CONTAINER_BUY_RENT",
        "PRELIM_SCAFFOLD_AREA_MTH",
        "PRELIM_POWER_KWH",
        "PRELIM_PLUMBING_ACCESSORIES",
        "PRELIM_WORKERS_FACILITY_SQM",
        "PRELIM_STAFF_MANMONTH",
    }.issubset(tpl_codes)

    outline_params = {
        "reporting_currency": "IDR",
        "gfa_sqm": 10000.0,
        "site_area_sqm": 4000.0,
        "footprint_sqm": 2500.0,
        "floors": 10,
        "duration_months": 12.0,
        "precon_months": 2.0,
        "excavation_start_month": 1.0,
        "excavation_end_month": 2.0,
        "substructure_start_month": 2.0,
        "substructure_end_month": 4.0,
        "superstructure_start_month": 4.0,
        "superstructure_end_month": 9.0,  # 6 months inclusive
        "mep_start_month": 6.0,
        "mep_end_month": 11.0,
        "finishing_start_month": 7.0,
        "finishing_end_month": 12.0,
        "workers_avg": 100.0,
        "workers_peak": 250.0,
        "facility_capacity_workers": 200.0,
        "target_prelim_pct": 10.0,
        "project_value_idr": 100_000_000_000.0,
        "budget_factor": 1.0,
        "fx_usd_idr": 16000.0,
        "fx_jpy_idr": 100.0,
        "fx_sgd_idr": 12000.0,
    }

    # Synthetic placeholder rates only!
    payload = {
        "expected_boq_version": 0,
        "outline_params": outline_params,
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
                "schedule_start_month": 4,
                "schedule_end_month": 9,
            },
            {
                "item_code": "A4-CONT",
                "wbs_code": "A.4",
                "work_package": "Prelim: Temp. Works",
                "section_code": "A-4",
                "description": "Site Container (Rent Mode)",
                "formula_code": "PRELIM_CONTAINER_BUY_RENT",
                "inputs": {"proc_mode": 1, "unit_count": 2, "active_months": 12, "buyback_ratio": 0.5},
                "currency": "USD",
                "unit_rate_native": 1000,
                "schedule_start_month": 1,
                "schedule_end_month": 12,
            },
            {
                "item_code": "B1-STF",
                "wbs_code": "B.1",
                "work_package": "Prelim: Site Expenses",
                "section_code": "B-1",
                "description": "Site Staff (Primary vs Optimized)",
                "formula_code": "PRELIM_STAFF_MANMONTH",
                "inputs": {"headcount": 5, "active_months": 12, "precon_lead_months": 2, "effective_rate": 1.0},
                "currency": "JPY",
                "unit_rate_native": 100000,
                "opt_quantity": 50.0,
                "schedule_start_month": 1,
                "schedule_end_month": 12,
            },
        ],
    }

    save_resp = client.put(f"/api/projects/{project_id}/boq", headers=pm_headers, json=payload)
    assert save_resp.status_code == 200, save_resp.text
    saved = save_resp.json()
    by_code = {i["item_code"]: i for i in saved["items"]}

    # A6-SCAF = 100 * 30 * 1.0 * 6 (superstructure_months) = 18,000 m2.month -> Rp 180,000,000
    assert by_code["A6-SCAF"]["computed_quantity"] == 18000.0
    assert by_code["A6-SCAF"]["total_cost_idr"] == 180_000_000.0

    # A4-CONT = 2 * 12 = 24 unit.month * $1,000 = $24,000 -> Rp 384,000,000
    assert by_code["A4-CONT"]["computed_quantity"] == 24.0
    assert by_code["A4-CONT"]["total_cost_usd"] == 24000.0
    assert by_code["A4-CONT"]["total_cost_idr"] == 384_000_000.0

    # B1-STF = 5 * (12+2) * 1.0 = 70 mm * JPY 100,000 * 100 = Rp 700,000,000
    # Optimized = 50 mm -> Rp 500,000,000
    assert by_code["B1-STF"]["computed_quantity"] == 70.0
    assert by_code["B1-STF"]["total_cost_idr"] == 700_000_000.0
    assert by_code["B1-STF"]["total_cost_opt_idr"] == 500_000_000.0

    assert saved["prelim_cost_idr"] == 1_264_000_000.0
    assert saved["total_optimized_cost_idr"] == 1_064_000_000.0
    assert saved["target_prelim_idr"] == 10_000_000_000.0
    assert saved["cost_down_target_idr"] == 8_736_000_000.0

    # RBAC: CM sees quantities and schedule, NO commercial rates/totals/target prelim
    cm_resp = client.get(f"/api/projects/{project_id}/boq", headers=cm_headers)
    assert cm_resp.status_code == 200
    cm_data = cm_resp.json()
    assert cm_data["cost_restricted"] is True
    assert cm_data["total_boq_cost_idr"] is None
    assert cm_data["total_optimized_cost_idr"] is None
    assert cm_data["prelim_cost_idr"] is None
    assert cm_data["target_prelim_idr"] is None
    assert cm_data["outline_params"]["project_value_idr"] == 0.0
    cm_by_code = {i["item_code"]: i for i in cm_data["items"]}
    assert cm_by_code["A6-SCAF"]["computed_quantity"] == 18000.0
    assert cm_by_code["A6-SCAF"]["unit_rate_native"] is None
    assert cm_by_code["A6-SCAF"]["total_cost_idr"] is None
    assert cm_by_code["B1-STF"]["total_cost_opt_idr"] is None

    # Multi-sheet live-formula Excel export check (PM)
    xlsx_resp = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=False)
    for required_sheet in (
        "01_OUTLINE",
        "02_SUMMARY",
        "BOQ Calculation",
        "Work Package Summary",
        "Monthly Schedule Matrix",
    ):
        assert required_sheet in wb.sheetnames

    # Ensure zero #REF! anywhere in exported workbook and verify live Excel formulas exist
    all_formulas = []
    for sname in wb.sheetnames:
        ws = wb[sname]
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    assert "#REF!" not in val, f"Found #REF! in {sname}: {val}"
                    if val.startswith("="):
                        all_formulas.append(val)

    assert any("SUMIF(" in f for f in all_formulas)
    assert any("VLOOKUP(" in f for f in all_formulas)
    assert any("ROUNDUP(" in f for f in all_formulas)
    assert any("IF(AND(" in f for f in all_formulas)
    assert any("'01_OUTLINE'!" in f for f in all_formulas)

    # Multi-sheet Excel export check (CM) omits commercial columns & rows
    cm_xlsx = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=cm_headers)
    assert cm_xlsx.status_code == 200
    wb_cm = load_workbook(io.BytesIO(cm_xlsx.content), data_only=False)
    ws_cm_calc = wb_cm["BOQ Calculation"]
    cm_hdrs = [ws_cm_calc.cell(row=4, column=c).value for c in range(1, ws_cm_calc.max_column + 1)]
    assert "Native Unit Rate" not in cm_hdrs
    assert "Total Cost (IDR)" not in cm_hdrs
    assert "Optimized Total (USD)" not in cm_hdrs


def test_cost_type_formula_excel_export_does_not_multiply_by_zero_unit_rate(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    """Regression test: calc_type='cost' formulas (e.g. PRELIM_PLUMBING_ACCESSORIES)
    compute native cost directly as Computed Qty, so Excel Total Cost formulas must
    convert Computed Qty via FX VLOOKUP without multiplying by Native Unit Rate (0)."""
    project_id = _create_ready_sample_project(client, pm_headers, title="Cost Formula Export Test")
    payload = {
        "expected_boq_version": 0,
        "outline_params": {"fx_usd_idr": 16000.0},
        "items": [
            {
                "sort_order": 1,
                "item_code": "A10-PLMB",
                "wbs_code": "A.10.01",
                "work_package": "Prelim: Temp. Works",
                "section_code": "A10",
                "description": "Plumbing Accessories Allowance",
                "formula_code": "PRELIM_PLUMBING_ACCESSORIES",
                "inputs": {"pipe_subtotal": 50_000_000.0, "allowance_pct": 20.0},
                "currency": "IDR",
                "unit_rate_native": 0.0,
            }
        ],
    }
    put_resp = client.put(f"/api/projects/{project_id}/boq", json=payload, headers=pm_headers)
    assert put_resp.status_code == 200
    saved = put_resp.json()
    item = saved["items"][0]
    assert item["computed_quantity"] == 10_000_000.0
    assert item["total_cost_idr"] == 10_000_000.0
    assert item["total_cost_usd"] == 625.0

    xlsx_resp = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=False)
    ws = wb["BOQ Calculation"]
    hdrs = {
        ws.cell(row=4, column=c).value: c
        for c in range(1, ws.max_column + 1)
        if ws.cell(row=4, column=c).value
    }
    from openpyxl.utils import get_column_letter

    nrate_l = get_column_letter(hdrs["Native Unit Rate"])
    rate_usd_l = get_column_letter(hdrs["Unit Rate (USD)"])
    cost_idr_formula = str(ws.cell(row=5, column=hdrs["Total Cost (IDR)"]).value)
    cost_usd_formula = str(ws.cell(row=5, column=hdrs["Total Cost (USD)"]).value)

    assert "VLOOKUP(" in cost_idr_formula
    assert f"*{nrate_l}5" not in cost_idr_formula
    assert f"*{rate_usd_l}5" not in cost_usd_formula
    assert "VLOOKUP(" in cost_usd_formula


def test_monthly_matrix_sheet_has_scurve_rows_and_chart(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_sample_project(client, pm_headers, title="S-Curve Export Test")
    payload = {
        "expected_boq_version": 0,
        "outline_params": {"duration_months": 6.0, "fx_usd_idr": 16000.0},
        "items": [
            {
                "sort_order": 1,
                "item_code": "B1-MTRX",
                "wbs_code": "B.01",
                "work_package": "Prelim: Site Expenses",
                "section_code": "B1",
                "description": "Staff matrix",
                "formula_code": "PRELIM_MONTHLY_MATRIX_SUM",
                "inputs": {"matrix_sum": 0, "effective_rate": 1.0},
                "currency": "IDR",
                "unit_rate_native": 1_000_000.0,
                "monthly_allocations": {"1": 2, "2": 4, "3": 4, "4": 2},
            }
        ],
    }
    assert client.put(f"/api/projects/{project_id}/boq", json=payload, headers=pm_headers).status_code == 200
    xlsx = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content), data_only=False)
    ws = wb["Monthly Schedule Matrix"]
    labels = {str(ws.cell(row=r, column=1).value) for r in range(1, ws.max_row + 1)}
    assert "Monthly Total (all items)" in labels
    assert "Cumulative" in labels
    assert any(lbl.startswith("Cumulative %") for lbl in labels)
    assert len(ws._charts) == 1



def test_eur_currency_boq_item_and_private_rate_import(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    project_id = _create_ready_sample_project(client, pm_headers, title="EUR Currency Test")
    payload = {
        "expected_boq_version": 0,
        "outline_params": {"fx_usd_idr": 16000.0, "fx_eur_idr": 17500.0},
        "items": [
            {
                "sort_order": 1,
                "item_code": "A4-CONT",
                "wbs_code": "A.04",
                "work_package": "Prelim: Temp. Works",
                "section_code": "A4",
                "description": "Container (EUR priced)",
                "formula_code": "PRELIM_CONTAINER_BUY_RENT",
                "inputs": {"proc_mode": 1.0, "unit_count": 2.0, "active_months": 10.0, "buyback_ratio": 0.5},
                "currency": "EUR",
                "unit_rate_native": 100.0,
            }
        ],
    }
    resp = client.put(f"/api/projects/{project_id}/boq", json=payload, headers=pm_headers)
    assert resp.status_code == 200, resp.text
    item = resp.json()["items"][0]
    assert item["computed_quantity"] == 20.0
    assert item["total_cost_idr"] == 20 * 100 * 17500.0
    assert item["total_cost_usd"] == round(20 * 100 * 17500.0 / 16000.0, 2)

    xlsx = client.get(f"/api/projects/{project_id}/boq/export/excel", headers=pm_headers)
    wb = load_workbook(io.BytesIO(xlsx.content), data_only=False)
    ws = wb["01_OUTLINE"]
    fx_rows = {ws.cell(row=r, column=2).value: ws.cell(row=r, column=3).value for r in range(26, 31)}
    assert fx_rows.get("EUR") == 17500.0

    csv_body = (
        "rate_code,section_code,category,name,unit,currency,unit_rate_native\n"
        "T-EUR-1,A4,Prelim: Temp. Works,Synthetic EUR item,unit,EUR,12.5\n"
    )
    imp = client.post(
        "/api/rates/import",
        headers=pm_headers,
        files={"file": ("eur_rates.csv", csv_body.encode("utf-8"), "text/csv")},
        data={"source_tag": "test_eur"},
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["items"][0]["currency"] == "EUR"
