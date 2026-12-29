from __future__ import annotations

import io
import json
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.models import BOQItem, FormulaTemplate, ProjectRun
from backend.schemas import BOQItemInput
from backend.security import sanitize_spreadsheet_cell
from backend.services.formula_evaluator import (
    FormulaEvaluationError,
    FormulaSyntaxError,
    ParsedRef,
    apply_rounding,
    evaluate_expression,
    inspect_formula,
    resolve_evaluation_order,
    translate_expression_to_excel,
    validate_formula_definition,
)

CANONICAL_WORK_PACKAGES: tuple[str, ...] = (
    "Substructure",
    "Superstructure",
    "Façade",
    "Finishing",
    "MEP",
)

DEFAULT_FORMULA_TEMPLATES: list[dict[str, Any]] = [
    {
        "code": "QTY_RECT_VOLUME",
        "name": "Rectangular Concrete / Excavation Volume",
        "description": "Calculates volume (m3) for rectangular elements (beams, columns, footings, trench excavation) with waste factor.",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "length * width * height * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "length", "label": "Length", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "width", "label": "Width", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "height", "label": "Height / Depth", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "count", "label": "Element Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_SLAB_VOLUME",
        "name": "Slab Concrete Volume (Area x Thickness)",
        "description": "Calculates slab concrete volume (m3) from floor area, thickness in meters, and waste percentage.",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "area_m2 * thickness_m * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "area_m2", "label": "Slab Area", "unit": "m2", "default": 100.0, "min": 0.0, "required": True},
            {"name": "thickness_m", "label": "Slab Thickness", "unit": "m", "default": 0.15, "min": 0.0, "required": True},
            {"name": "count", "label": "Typical Floors", "unit": "floors", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_CYLINDER_PILE",
        "name": "Bored Pile / Circular Column Volume",
        "description": "Calculates cylindrical concrete volume (m3) from diameter, depth/length, and pile count.",
        "category": "Substructure",
        "calc_type": "quantity",
        "expression": "pi * ((diameter_m / 2) ** 2) * depth_m * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "diameter_m", "label": "Diameter", "unit": "m", "default": 0.8, "min": 0.0, "required": True},
            {"name": "depth_m", "label": "Depth / Length", "unit": "m", "default": 24.0, "min": 0.0, "required": True},
            {"name": "count", "label": "Pile Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Overbreak / Waste", "unit": "%", "default": 5.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_REBAR_RATIO",
        "name": "Reinforcement Steel by Concrete Ratio",
        "description": "Derives reinforcement weight (kg) from concrete volume (m3) and steel ratio (kg/m3).",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "concrete_m3 * rebar_kg_per_m3 * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "concrete_m3", "label": "Concrete Volume", "unit": "m3", "default": 1.0, "min": 0.0, "required": True},
            {"name": "rebar_kg_per_m3", "label": "Rebar Ratio", "unit": "kg/m3", "default": 135.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Lap & Cutting Waste", "unit": "%", "default": 4.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "kg",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_FORMWORK_BEAM_COL",
        "name": "Beam / Column Formwork Contact Area",
        "description": "Calculates formwork contact area (m2) for rectangular beams (sides+soffit) or columns (perimeter).",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "((2 * height) + (width * soffit_sides)) * length * count",
        "variables_schema": [
            {"name": "length", "label": "Length / Height", "unit": "m", "default": 4.0, "min": 0.0, "required": True},
            {"name": "width", "label": "Section Width", "unit": "m", "default": 0.4, "min": 0.0, "required": True},
            {"name": "height", "label": "Section Depth", "unit": "m", "default": 0.6, "min": 0.0, "required": True},
            {"name": "soffit_sides", "label": "Soffit Factor (1=beam, 2=column)", "unit": "factor", "default": 1.0, "min": 0.0, "max": 2.0, "required": True},
            {"name": "count", "label": "Element Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
        ],
        "output_unit": "m2",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_WALL_NET_AREA",
        "name": "Wall / Facade Net Area (Less Openings)",
        "description": "Calculates net wall or facade cladding area (m2) subtracting door/window opening deductions.",
        "category": "Façade",
        "calc_type": "quantity",
        "expression": "max(0, (length * height * count) - opening_deduction_m2) * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "length", "label": "Wall Length", "unit": "m", "default": 10.0, "min": 0.0, "required": True},
            {"name": "height", "label": "Wall Height", "unit": "m", "default": 3.5, "min": 0.0, "required": True},
            {"name": "count", "label": "Wall / Floor Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "opening_deduction_m2", "label": "Opening Deduction", "unit": "m2", "default": 0.0, "min": 0.0, "required": False},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m2",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_LINEAR_RUN",
        "name": "Linear Pipe / Cable / Duct Run",
        "description": "Calculates total linear meter run (m) for MEP conduits, pipes, or perimeter trims with fittings allowance.",
        "category": "MEP",
        "calc_type": "quantity",
        "expression": "(run_length + riser_drop) * count * (1 + allowance_pct / 100)",
        "variables_schema": [
            {"name": "run_length", "label": "Horizontal Run", "unit": "m", "default": 10.0, "min": 0.0, "required": True},
            {"name": "riser_drop", "label": "Vertical Drop / Riser", "unit": "m", "default": 0.0, "min": 0.0, "required": False},
            {"name": "count", "label": "Circuit / Branch Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "allowance_pct", "label": "Bends & Slack Allowance", "unit": "%", "default": 5.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m",
        "rounding_mode": "round_2",
    },
]


def seed_default_formulas(db: Session) -> int:
    """Idempotently populate default FormulaTemplate rows when missing."""
    existing_codes = {
        row[0] for row in db.query(FormulaTemplate.code).all()
    }
    created = 0
    for tpl in DEFAULT_FORMULA_TEMPLATES:
        if tpl["code"] in existing_codes:
            continue
        validate_formula_definition(
            tpl["expression"],
            tpl["variables_schema"],
            rounding_mode=tpl["rounding_mode"],
        )
        db.add(
            FormulaTemplate(
                code=tpl["code"],
                name=tpl["name"],
                description=tpl["description"],
                category=tpl["category"],
                calc_type=tpl["calc_type"],
                expression=tpl["expression"],
                variables_schema_json=json.dumps(tpl["variables_schema"]),
                output_unit=tpl["output_unit"],
                rounding_mode=tpl["rounding_mode"],
                version=1,
                is_active=True,
            )
        )
        created += 1
    if created:
        db.commit()
    return created


def formula_template_to_dict(tpl: FormulaTemplate) -> dict[str, Any]:
    try:
        vars_schema = json.loads(tpl.variables_schema_json or "[]")
    except ValueError:
        vars_schema = []
    try:
        _, refs = inspect_formula(tpl.expression)
        ref_items = [f"{r.item_code}.{r.field}" for r in refs]
    except FormulaSyntaxError:
        ref_items = []
    return {
        "id": tpl.id,
        "code": tpl.code,
        "name": tpl.name,
        "description": tpl.description,
        "category": tpl.category,
        "calc_type": tpl.calc_type,
        "expression": tpl.expression,
        "variables_schema": vars_schema,
        "referenced_items": ref_items,
        "output_unit": tpl.output_unit,
        "rounding_mode": tpl.rounding_mode,
        "version": tpl.version,
        "is_active": bool(tpl.is_active),
        "created_at": tpl.created_at,
        "updated_at": tpl.updated_at,
    }


def _resolve_inputs_with_schema(
    raw_inputs: dict[str, float],
    variables_schema: list[dict[str, Any]],
) -> dict[str, float]:
    resolved: dict[str, float] = {}
    for k, v in (raw_inputs or {}).items():
        resolved[str(k)] = float(v)

    for var_def in variables_schema:
        name = str(var_def["name"])
        if name not in resolved:
            if var_def.get("default") is not None:
                resolved[name] = float(var_def["default"])
            elif var_def.get("required", True):
                raise FormulaEvaluationError(f"Missing required variable '{name}'.")
        if name in resolved:
            val = resolved[name]
            min_v = var_def.get("min")
            max_v = var_def.get("max")
            if min_v is not None and val < float(min_v):
                raise FormulaEvaluationError(
                    f"Variable '{name}' ({val}) is below minimum {min_v}."
                )
            if max_v is not None and val > float(max_v):
                raise FormulaEvaluationError(
                    f"Variable '{name}' ({val}) exceeds maximum {max_v}."
                )
    return resolved


def evaluate_boq_batch(
    db: Session,
    items: list[BOQItemInput],
) -> list[dict[str, Any]]:
    """Resolve templates, sort by cross-item dependencies (DAG), and evaluate all BOQ rows."""
    if not items:
        return []

    seen_codes: set[str] = set()
    requested_formula_codes: set[str] = set()
    for item in items:
        code = item.item_code.strip()
        if code in seen_codes:
            raise FormulaEvaluationError(f"Duplicate item_code '{code}' in BOQ batch.")
        seen_codes.add(code)
        if item.formula_code:
            requested_formula_codes.add(item.formula_code.strip())

    templates_by_code: dict[str, FormulaTemplate] = {}
    if requested_formula_codes:
        rows = (
            db.query(FormulaTemplate)
            .filter(FormulaTemplate.code.in_(requested_formula_codes))
            .all()
        )
        for row in rows:
            templates_by_code[row.code] = row

    prepared: dict[str, dict[str, Any]] = {}
    deps_graph: dict[str, list[str]] = {}

    for idx, item in enumerate(items, start=1):
        code = item.item_code.strip()
        tpl: FormulaTemplate | None = None
        vars_schema: list[dict[str, Any]] = []
        expression: str | None = (item.expression_override or "").strip() or None
        rounding_mode = item.rounding_mode
        unit = (item.unit or "").strip() or None

        if item.formula_code:
            fcode = item.formula_code.strip()
            tpl = templates_by_code.get(fcode)
            if tpl is None or not tpl.is_active:
                raise FormulaEvaluationError(
                    f"BOQ item '{code}' references unknown or inactive formula_code '{fcode}'."
                )
            try:
                vars_schema = json.loads(tpl.variables_schema_json or "[]")
            except ValueError:
                vars_schema = []
            if expression is None:
                expression = tpl.expression
            if rounding_mode is None:
                rounding_mode = tpl.rounding_mode  # type: ignore[assignment]
            if unit is None:
                unit = tpl.output_unit

        rounding_final = rounding_mode or "round_2"
        unit_final = unit or "unit"

        dep_codes: list[str] = []
        if expression:
            try:
                _, refs = inspect_formula(expression)
                dep_codes = [r.item_code for r in refs]
            except FormulaSyntaxError as exc:
                raise FormulaEvaluationError(
                    f"Invalid formula on BOQ item '{code}': {exc}"
                ) from exc

        deps_graph[code] = dep_codes
        prepared[code] = {
            "sort_order": idx,
            "item": item,
            "template": tpl,
            "vars_schema": vars_schema,
            "expression": expression,
            "rounding_mode": rounding_final,
            "unit": unit_final,
            "dep_codes": list(dict.fromkeys(dep_codes)),
        }

    eval_order = resolve_evaluation_order(deps_graph)

    computed_by_code: dict[str, dict[str, float]] = {}
    results_by_code: dict[str, dict[str, Any]] = {}

    def _resolve_ref(parsed_ref: ParsedRef) -> float:
        target = computed_by_code.get(parsed_ref.item_code)
        if target is None:
            raise FormulaEvaluationError(
                f"Referenced BOQ item '{parsed_ref.item_code}' has not been evaluated."
            )
        return float(target[parsed_ref.field])

    for code in eval_order:
        meta = prepared[code]
        item: BOQItemInput = meta["item"]
        tpl: FormulaTemplate | None = meta["template"]
        expression: str | None = meta["expression"]
        vars_schema: list[dict[str, Any]] = meta["vars_schema"]
        rounding_final: str = meta["rounding_mode"]
        unit_final: str = meta["unit"]

        unit_rate = round(float(item.unit_rate_usd or 0.0), 4)
        eval_status = "MANUAL"
        eval_error: str | None = None
        eval_trace: dict[str, Any] = {}
        clean_inputs = {str(k): float(v) for k, v in (item.inputs or {}).items()}

        if expression:
            try:
                resolved_inputs = _resolve_inputs_with_schema(clean_inputs, vars_schema)
                eval_res = evaluate_expression(
                    expression,
                    resolved_inputs,
                    rounding_mode=rounding_final,
                    ref_resolver=_resolve_ref,
                )
                qty = float(eval_res["value"])
                clean_inputs = resolved_inputs
                eval_status = "OK"
                eval_trace = {
                    "substituted_expression": eval_res["substituted_expression"],
                    "raw_value": eval_res["raw_value"],
                    "rounding_mode": rounding_final,
                }
            except (FormulaEvaluationError, FormulaSyntaxError) as exc:
                qty = 0.0
                eval_status = "ERROR"
                eval_error = str(exc)
                eval_trace = {"error": str(exc)}
        else:
            qty = apply_rounding(float(item.manual_quantity or 0.0), rounding_mode=rounding_final)
            eval_status = "MANUAL"
            eval_trace = {"mode": "manual_quantity", "raw_value": qty}

        if tpl is not None and tpl.calc_type == "cost" and expression and eval_status == "OK":
            # Cost formulas directly compute total cost when calc_type == "cost"
            total_cost = round(qty, 2)
        else:
            total_cost = round(qty * unit_rate, 2)

        computed_by_code[code] = {
            "qty": qty,
            "rate": unit_rate,
            "cost": total_cost,
        }

        results_by_code[code] = {
            "sort_order": meta["sort_order"],
            "item_code": code,
            "wbs_code": item.wbs_code.strip(),
            "work_package": item.work_package,
            "description": item.description.strip(),
            "formula_template_id": tpl.id if tpl else None,
            "formula_code": tpl.code if tpl else None,
            "formula_version": tpl.version if tpl else None,
            "formula_expression": expression,
            "inputs": clean_inputs,
            "computed_quantity": qty,
            "unit": unit_final,
            "unit_rate_usd": unit_rate,
            "total_cost_usd": total_cost,
            "depends_on_codes": meta["dep_codes"],
            "eval_status": eval_status,
            "eval_error": eval_error,
            "eval_trace": eval_trace,
            "notes": item.notes.strip(),
        }

    # Return in original display sort_order
    return sorted(results_by_code.values(), key=lambda r: r["sort_order"])


def boq_row_to_dict(row: BOQItem) -> dict[str, Any]:
    try:
        inputs = json.loads(row.inputs_json or "{}")
    except ValueError:
        inputs = {}
    try:
        deps = json.loads(row.depends_on_codes_json or "[]")
    except ValueError:
        deps = []
    try:
        trace = json.loads(row.eval_trace_json or "{}")
    except ValueError:
        trace = {}
    return {
        "id": row.id,
        "sort_order": row.sort_order,
        "item_code": row.item_code,
        "wbs_code": row.wbs_code,
        "work_package": row.work_package,
        "description": row.description,
        "formula_template_id": row.formula_template_id,
        "formula_code": row.formula_code,
        "formula_version": row.formula_version,
        "formula_expression": row.formula_expression_snapshot,
        "inputs": inputs,
        "computed_quantity": float(row.computed_quantity),
        "unit": row.unit,
        "unit_rate_usd": float(row.unit_rate_usd),
        "total_cost_usd": float(row.total_cost_usd),
        "depends_on_codes": deps,
        "eval_status": row.eval_status,
        "eval_error": row.eval_error,
        "eval_trace": trace,
        "notes": row.notes or "",
    }


def _parametric_work_package_costs(proj: ProjectRun) -> tuple[float | None, dict[str, float]]:
    try:
        est = json.loads(proj.estimation_json or "{}")
    except ValueError:
        return None, {}
    cost_mod = est.get("cost_module") or {}
    raw_total = cost_mod.get("total_preliminary_cost_usd")
    if raw_total is None:
        return None, {}
    total_param = float(raw_total)

    # Approximate work-package shares from work_packages_template cost/weight if available
    wp_shares: dict[str, float] = {wp: 0.0 for wp in CANONICAL_WORK_PACKAGES}
    templates = est.get("work_packages_template") or []
    for t in templates:
        phase = str(t.get("phase") or "")
        if phase not in wp_shares:
            phase = "MEP" if "mep" in str(t.get("name", "")).lower() else "Finishing"
        wp_shares[phase] += float(t.get("cost_weight_pct") or t.get("weight_pct") or 0.0)

    share_sum = sum(wp_shares.values())
    if share_sum <= 0.0:
        default_split = {
            "Substructure": 0.16,
            "Superstructure": 0.34,
            "Façade": 0.14,
            "Finishing": 0.16,
            "MEP": 0.20,
        }
        return total_param, {wp: round(total_param * pct, 2) for wp, pct in default_split.items()}

    return total_param, {
        wp: round(total_param * (wp_shares[wp] / share_sum), 2)
        for wp in CANONICAL_WORK_PACKAGES
    }


def build_boq_summary(
    proj: ProjectRun,
    items: list[dict[str, Any]],
    *,
    cost_restricted: bool = False,
) -> dict[str, Any]:
    """Assemble BOQ response with work-package rollup and variance vs parametric estimate."""
    total_boq_cost = round(sum(float(i.get("total_cost_usd") or 0.0) for i in items), 2)
    error_count = sum(1 for i in items if i.get("eval_status") == "ERROR")
    param_total, param_by_wp = _parametric_work_package_costs(proj)

    breakdown: list[dict[str, Any]] = []
    for wp in CANONICAL_WORK_PACKAGES:
        wp_items = [i for i in items if i.get("work_package") == wp]
        wp_cost = round(sum(float(i.get("total_cost_usd") or 0.0) for i in wp_items), 2)
        wp_param = param_by_wp.get(wp)
        wp_share = round((wp_cost / total_boq_cost) * 100.0, 2) if total_boq_cost > 0 else 0.0
        wp_var_pct = (
            round(((wp_cost - wp_param) / wp_param) * 100.0, 2)
            if (wp_param and wp_param > 0 and wp_items)
            else None
        )
        breakdown.append(
            {
                "work_package": wp,
                "item_count": len(wp_items),
                "total_cost_usd": None if cost_restricted else wp_cost,
                "cost_share_pct": None if cost_restricted else wp_share,
                "parametric_cost_usd": None if cost_restricted else wp_param,
                "variance_pct": None if cost_restricted else wp_var_pct,
            }
        )

    variance_usd: float | None = None
    variance_pct: float | None = None
    if not cost_restricted and param_total is not None and param_total > 0 and items:
        variance_usd = round(total_boq_cost - param_total, 2)
        variance_pct = round((variance_usd / param_total) * 100.0, 2)

    sanitized_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        row = dict(item)
        row.setdefault("id", idx)
        if cost_restricted:
            row["unit_rate_usd"] = None
            row["total_cost_usd"] = None
        sanitized_items.append(row)

    return {
        "project_id": proj.id,
        "boq_version": int(getattr(proj, "boq_version", 0) or 0),
        "cost_restricted": cost_restricted,
        "item_count": len(sanitized_items),
        "error_count": error_count,
        "total_boq_cost_usd": None if cost_restricted else total_boq_cost,
        "parametric_cost_usd": None if cost_restricted else param_total,
        "variance_usd": None if cost_restricted else variance_usd,
        "variance_pct": None if cost_restricted else variance_pct,
        "work_package_breakdown": breakdown,
        "items": sanitized_items,
    }


def export_boq_excel(
    project_title: str,
    boq_summary: dict[str, Any],
) -> bytes:
    """Export BOQ Calculation to Excel (.xlsx) preserving native Excel formulas where translatable."""
    wb = Workbook()
    cost_restricted = bool(boq_summary.get("cost_restricted"))
    items = list(boq_summary.get("items") or [])

    navy = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    slate = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    accent = PatternFill(start_color="CCFBF1", end_color="CCFBF1", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    body_font = Font(name="Calibri", size=10, color="1E293B")
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Collect ordered union of input variable keys across all items so each parameter gets its own column
    param_keys: list[str] = []
    seen_params: set[str] = set()
    for item in items:
        for k in (item.get("inputs") or {}).keys():
            if k not in seen_params:
                seen_params.add(k)
                param_keys.append(str(k))

    # Sheet 1: BOQ Calculation (populated first so Summary can reference it via SUMIF)
    ws_calc = wb.active
    ws_calc.title = "BOQ Calculation"
    ws_calc["A1"] = sanitize_spreadsheet_cell(f"PLANIE BOQ Calculation — {project_title}")
    ws_calc["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")
    ws_calc["A2"] = f"BOQ Version: v{boq_summary.get('boq_version', 0)} | Items: {len(items)}"
    ws_calc["A2"].font = Font(name="Calibri", size=9, italic=True, color="475569")

    base_headers = ["Item Code", "WBS", "Work Package", "Description", "Formula Code", "Expression"]
    param_headers = [f"In: {pk}" for pk in param_keys]
    tail_headers = ["Quantity", "Unit"]
    if not cost_restricted:
        tail_headers.extend(["Unit Rate (USD)", "Total Cost (USD)"])
    tail_headers.extend(["Status", "Trace / Notes"])

    headers = base_headers + param_headers + tail_headers
    header_row = 4
    for col_idx, h in enumerate(headers, start=1):
        cell = ws_calc.cell(row=header_row, column=col_idx, value=sanitize_spreadsheet_cell(h))
        cell.fill = navy
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    param_col_start = len(base_headers) + 1
    qty_col_idx = param_col_start + len(param_keys)
    unit_col_idx = qty_col_idx + 1
    rate_col_idx = unit_col_idx + 1 if not cost_restricted else None
    cost_col_idx = unit_col_idx + 2 if not cost_restricted else None

    qty_col_letter = get_column_letter(qty_col_idx)
    rate_col_letter = get_column_letter(rate_col_idx) if rate_col_idx else None
    cost_col_letter = get_column_letter(cost_col_idx) if cost_col_idx else None

    # Map item_code -> cell references for cross-item Excel formulas
    item_cell_map: dict[tuple[str, str], str] = {}
    first_data_row = header_row + 1
    for offset, item in enumerate(items):
        r = first_data_row + offset
        code = str(item.get("item_code") or "")
        item_cell_map[(code, "qty")] = f"{qty_col_letter}{r}"
        if rate_col_letter:
            item_cell_map[(code, "rate")] = f"{rate_col_letter}{r}"
        if cost_col_letter:
            item_cell_map[(code, "cost")] = f"{cost_col_letter}{r}"

    for offset, item in enumerate(items):
        r = first_data_row + offset
        inputs_dict = item.get("inputs") or {}
        var_to_cell: dict[str, str] = {}
        for p_idx, pk in enumerate(param_keys):
            if pk in inputs_dict:
                var_to_cell[pk] = f"{get_column_letter(param_col_start + p_idx)}{r}"

        expr = item.get("formula_expression")
        excel_qty_formula = (
            translate_expression_to_excel(expr, var_to_cell, item_cell_map)
            if expr and item.get("eval_status") == "OK"
            else None
        )

        row_values: list[Any] = [
            sanitize_spreadsheet_cell(item.get("item_code")),
            sanitize_spreadsheet_cell(item.get("wbs_code")),
            sanitize_spreadsheet_cell(item.get("work_package")),
            sanitize_spreadsheet_cell(item.get("description")),
            sanitize_spreadsheet_cell(item.get("formula_code") or "MANUAL"),
            sanitize_spreadsheet_cell(expr or ""),
        ]
        for pk in param_keys:
            row_values.append(float(inputs_dict[pk]) if pk in inputs_dict else None)

        qty_val = excel_qty_formula if excel_qty_formula else float(item.get("computed_quantity") or 0.0)
        row_values.append(qty_val)
        row_values.append(sanitize_spreadsheet_cell(item.get("unit") or "unit"))

        if not cost_restricted and rate_col_letter:
            row_values.append(float(item.get("unit_rate_usd") or 0.0))
            row_values.append(f"={qty_col_letter}{r}*{rate_col_letter}{r}")

        trace_obj = item.get("eval_trace") or {}
        trace_note = trace_obj.get("substituted_expression") or item.get("eval_error") or item.get("notes") or ""
        row_values.append(sanitize_spreadsheet_cell(item.get("eval_status") or "OK"))
        row_values.append(sanitize_spreadsheet_cell(str(trace_note)))

        for col_idx, val in enumerate(row_values, start=1):
            c = ws_calc.cell(row=r, column=col_idx, value=val)
            c.font = body_font
            c.border = border
            if offset % 2 == 1:
                c.fill = slate
            if col_idx == qty_col_idx:
                c.number_format = "#,##0.00"
            elif rate_col_idx and col_idx in (rate_col_idx, cost_col_idx):
                c.number_format = "$#,##0.00"

    last_data_row = first_data_row + max(0, len(items) - 1)
    if not cost_restricted and cost_col_idx and items:
        total_row = last_data_row + 1
        ws_calc.cell(row=total_row, column=1, value="TOTAL BOQ COST").font = bold_font
        total_cell = ws_calc.cell(
            row=total_row,
            column=cost_col_idx,
            value=f"=SUM({cost_col_letter}{first_data_row}:{cost_col_letter}{last_data_row})",
        )
        total_cell.font = bold_font
        total_cell.fill = accent
        total_cell.border = border
        total_cell.number_format = "$#,##0.00"

    for col_idx in range(1, len(headers) + 1):
        letter = get_column_letter(col_idx)
        ws_calc.column_dimensions[letter].width = 24 if col_idx in (4, 6, len(headers)) else 15

    # Sheet 2: Work Package Summary
    ws_sum = wb.create_sheet("Work Package Summary")
    ws_sum["A1"] = sanitize_spreadsheet_cell(f"BOQ Summary by Work Package — {project_title}")
    ws_sum["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")

    sum_headers = ["Work Package", "Line Items"]
    if not cost_restricted:
        sum_headers.extend(["BOQ Total (USD)", "Share (%)", "Parametric Benchmark (USD)", "Variance (%)"])
    for col_idx, h in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=3, column=col_idx, value=h)
        c.fill = navy
        c.font = header_font
        c.border = border

    wp_rows = list(boq_summary.get("work_package_breakdown") or [])
    for idx, wp in enumerate(wp_rows, start=4):
        wp_name = str(wp.get("work_package") or "")
        ws_sum.cell(row=idx, column=1, value=sanitize_spreadsheet_cell(wp_name)).border = border
        if items:
            cnt_formula = f"=COUNTIF('BOQ Calculation'!$C${first_data_row}:$C${last_data_row},A{idx})"
        else:
            cnt_formula = 0
        c_cnt = ws_sum.cell(row=idx, column=2, value=cnt_formula)
        c_cnt.border = border

        if not cost_restricted:
            if items and cost_col_letter:
                cost_formula = (
                    f"=SUMIF('BOQ Calculation'!$C${first_data_row}:$C${last_data_row},"
                    f"A{idx},'BOQ Calculation'!${cost_col_letter}${first_data_row}:${cost_col_letter}${last_data_row})"
                )
            else:
                cost_formula = 0.0
            c_cost = ws_sum.cell(row=idx, column=3, value=cost_formula)
            c_cost.number_format = "$#,##0.00"
            c_cost.border = border

            c_share = ws_sum.cell(row=idx, column=4, value=f"=IF($C$9>0,C{idx}/$C$9*100,0)")
            c_share.number_format = "0.00"
            c_share.border = border

            param_val = wp.get("parametric_cost_usd")
            c_param = ws_sum.cell(row=idx, column=5, value=float(param_val) if param_val is not None else None)
            c_param.number_format = "$#,##0.00"
            c_param.border = border

            c_var = ws_sum.cell(row=idx, column=6, value=f'=IF(AND(E{idx}>0,B{idx}>0),(C{idx}-E{idx})/E{idx}*100,"")')
            c_var.number_format = "0.00"
            c_var.border = border

    if not cost_restricted:
        tot_r = 4 + len(wp_rows)
        ws_sum.cell(row=tot_r, column=1, value="TOTAL").font = bold_font
        ws_sum.cell(row=tot_r, column=2, value=f"=SUM(B4:B{tot_r-1})").font = bold_font
        c_tot = ws_sum.cell(row=tot_r, column=3, value=f"=SUM(C4:C{tot_r-1})")
        c_tot.font = bold_font
        c_tot.fill = accent
        c_tot.number_format = "$#,##0.00"
        c_ptot = ws_sum.cell(row=tot_r, column=5, value=f"=SUM(E4:E{tot_r-1})")
        c_ptot.font = bold_font
        c_ptot.number_format = "$#,##0.00"

    for col_idx in range(1, len(sum_headers) + 1):
        ws_sum.column_dimensions[get_column_letter(col_idx)].width = 22

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
