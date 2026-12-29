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
