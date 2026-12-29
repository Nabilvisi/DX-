from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.models import BOQItem, ProjectRun, User
from backend.schemas import BOQItemInput
from backend.services.boq_engine import (
    evaluate_boq_batch,
    resolve_project_outline_params,
    seed_default_formulas,
)
from backend.services.rbac_sanitizer import is_cost_restricted

BOQ_WHATIF_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "simulate_boq_whatif",
        "description": (
            "Read-only deterministic what-if simulation for BOQ and Preliminaries (T&E) "
            "using PLANIE's formula engine. Evaluates impacts of duration delays, superstructure "
            "phase extension, GFA changes, worker count shifts, or FX rate changes without mutating the database."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "duration_delta_months": {"type": "number", "default": 0},
                "superstructure_delta_months": {"type": "number", "default": 0},
                "gfa_delta_pct": {"type": "number", "default": 0},
                "workers_avg_delta": {"type": "number", "default": 0},
                "fx_usd_idr_override": {"type": ["number", "null"], "default": None},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
    },
}


class BoqWhatIfToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, max_length=64)
    duration_delta_months: float = Field(default=0.0, ge=-24.0, le=36.0)
    superstructure_delta_months: float = Field(default=0.0, ge=-24.0, le=36.0)
    gfa_delta_pct: float = Field(default=0.0, ge=-50.0, le=200.0)
    workers_avg_delta: float = Field(default=0.0, ge=-500.0, le=2000.0)
    fx_usd_idr_override: float | None = Field(default=None, gt=0.0)


_WHATIF_KEYWORD_RE = re.compile(
    r"\b(prelim|preliminaries|t\s*&\s*e|boq|scaffolding|perancah|bedeng|molor|kurs|fx|cost\s+down|what[\s-]if|simulasi|tambahan\s+biaya|temporary\s+work)\b",
    re.IGNORECASE,
)


def should_attach_boq_whatif_tool(message: str) -> bool:
    return bool(_WHATIF_KEYWORD_RE.search(message or ""))


def parse_whatif_deltas_from_message(message: str) -> dict[str, Any]:
    q = (message or "").lower()
    duration_delta = 0.0
    super_delta = 0.0
    gfa_pct = 0.0
    workers_delta = 0.0
    fx_override: float | None = None

    m_dur = re.search(r"([+-]?\d+(?:\.\d+)?)\s*(?:bulan|month|months|mth|mo)\b", q)
    if m_dur:
        val = float(m_dur.group(1))
        if any(w in q for w in ("lebih cepat", "percepat", "shorten", "compress", "hemat", "reduce")):
            val = -abs(val)
        if any(w in q for w in ("superstructure", "struktur atas", "scaffold", "perancah")):
            super_delta = val
            duration_delta = val
        else:
            duration_delta = val
    elif any(w in q for w in ("molor", "delay", "slip", "extend")):
        duration_delta = 2.0

    m_gfa = re.search(r"gfa[^0-9+-]{0,12}([+-]?\d+(?:\.\d+)?)\s*%", q)
    if m_gfa:
        gfa_pct = float(m_gfa.group(1))

    m_wrk = re.search(r"(?:worker|pekerja)[^0-9+-]{0,12}([+-]?\d+)", q)
    if m_wrk:
        workers_delta = float(m_wrk.group(1))

    m_fx = re.search(r"(?:kurs|fx|usd)[^0-9]{0,12}(\d{4,6}(?:\.\d+)?)", q)
    if m_fx:
        fx_override = float(m_fx.group(1))

    # Ensure there is always a meaningful delta when user asks a generic what-if
    if duration_delta == 0 and super_delta == 0 and gfa_pct == 0 and workers_delta == 0 and fx_override is None:
        duration_delta = 2.0

    return {
        "duration_delta_months": duration_delta,
        "superstructure_delta_months": super_delta,
        "gfa_delta_pct": gfa_pct,
        "workers_avg_delta": workers_delta,
        "fx_usd_idr_override": fx_override,
    }


def _default_structural_whatif_items() -> list[BOQItemInput]:
    """Synthetic structure-only sensitivity pack used when a project has no saved BOQ rows yet."""
    return [
        BOQItemInput(
            item_code="A6-SCAF-IDX",
            wbs_code="A.6",
            work_package="Prelim: Temp. Works",
            section_code="A-6",
            description="Exterior Scaffolding Index",
            formula_code="PRELIM_SCAFFOLD_AREA_MTH",
            inputs={"perimeter_m": 120, "height_m": 36, "elevation_coverage": 1.0},
            currency="IDR",
            unit_rate_native=0.0,
        ),
        BOQItemInput(
            item_code="A9-PWR-IDX",
            wbs_code="A.9",
            work_package="Prelim: Temp. Works",
            section_code="A-9",
            description="Temporary Power Index",
            formula_code="PRELIM_POWER_KWH",
            inputs={
                "connected_kw": 120,
                "load_factor": 0.6,
                "hrs_per_day": 10,
                "days_per_month": 26,
                "office_kwh_per_worker": 20,
            },
            currency="IDR",
            unit_rate_native=0.0,
        ),
        BOQItemInput(
            item_code="C3-CAMP-IDX",
            wbs_code="C.3",
            work_package="Prelim: Worker's Facility",
            section_code="C-3",
            description="Worker Accommodation Area Index",
            formula_code="PRELIM_WORKERS_FACILITY_SQM",
            inputs={"sqm_per_worker": 2.0, "common_facility_sqm": 100.0},
            currency="IDR",
            unit_rate_native=0.0,
        ),
        BOQItemInput(
            item_code="B3-IT-IDX",
            wbs_code="B.3",
            work_package="Prelim: Site Expenses",
            section_code="B-3",
            description="IT Workstations Index",
            formula_code="PRELIM_IT_WORKSTATIONS",
            inputs={"staff_headcount": 10, "devices_per_staff": 1},
            currency="IDR",
            unit_rate_native=0.0,
        ),
    ]


def _rows_to_inputs(rows: list[BOQItem]) -> list[BOQItemInput]:
    inputs: list[BOQItemInput] = []
    for row in rows:
        try:
            in_dict = json.loads(row.inputs_json or "{}")
        except ValueError:
            in_dict = {}
        try:
            trace_dict = json.loads(row.eval_trace_json or "{}")
        except ValueError:
            trace_dict = {}
        try:
            alloc_dict = json.loads(getattr(row, "monthly_allocations_json", "{}") or "{}")
        except ValueError:
            alloc_dict = {}
        inputs.append(
            BOQItemInput(
                item_code=row.item_code,
                wbs_code=row.wbs_code,
                work_package=row.work_package,  # type: ignore[arg-type]
                section_code=row.section_code or "",
                description=row.description,
                formula_code=row.formula_code,
                expression_override=None if row.formula_code else row.formula_expression_snapshot,
                inputs=in_dict,
                manual_quantity=(
                    float(row.computed_quantity)
                    if not row.formula_code and not row.formula_expression_snapshot
                    else None
                ),
                unit=row.unit,
                rounding_mode=trace_dict.get("rounding_mode") or None,  # type: ignore[arg-type]
                currency=(row.currency or "USD").upper(),  # type: ignore[arg-type]
                unit_rate_native=float(row.unit_rate_native or 0.0),
                unit_rate_usd=float(row.unit_rate_usd or 0.0),
                opt_quantity=row.opt_quantity,
                schedule_start_month=row.schedule_start_month,
                schedule_end_month=row.schedule_end_month,
                monthly_allocations=alloc_dict if isinstance(alloc_dict, dict) else {},
                notes=row.notes or "",
            )
        )
    return inputs


def simulate_boq_whatif(
    db: Session,
    proj: ProjectRun,
    current_user: User,
    *,
    active_mode: str | None = None,
    duration_delta_months: float = 0.0,
    superstructure_delta_months: float = 0.0,
    gfa_delta_pct: float = 0.0,
    workers_avg_delta: float = 0.0,
    fx_usd_idr_override: float | None = None,
) -> dict[str, Any]:
    """Read-only deterministic BOQ & Preliminaries what-if simulation backed by boq_engine."""
    seed_default_formulas(db)
    restricted = is_cost_restricted(current_user.role, active_mode)
    base_outline = resolve_project_outline_params(proj)
    sim_outline = dict(base_outline)

    sim_outline["duration_months"] = max(
        1.0, round(float(base_outline["duration_months"]) + float(duration_delta_months), 2)
    )
    sim_outline["superstructure_end_month"] = max(
        float(base_outline["superstructure_start_month"]),
        round(float(base_outline["superstructure_end_month"]) + float(superstructure_delta_months), 2),
    )
    if gfa_delta_pct != 0:
        sim_outline["gfa_sqm"] = max(
            0.0, round(float(base_outline["gfa_sqm"]) * (1.0 + float(gfa_delta_pct) / 100.0), 1)
        )
    if workers_avg_delta != 0:
        sim_outline["workers_avg"] = max(
            0.0, round(float(base_outline["workers_avg"]) + float(workers_avg_delta), 1)
        )
    if fx_usd_idr_override is not None and fx_usd_idr_override > 0:
        sim_outline["fx_usd_idr"] = float(fx_usd_idr_override)

    rows = (
        db.query(BOQItem)
        .filter(BOQItem.project_id == proj.id)
        .order_by(BOQItem.sort_order.asc(), BOQItem.id.asc())
        .all()
    )
    if rows:
        item_inputs = _rows_to_inputs(rows)
        baseline_source = "saved_project_boq"
    else:
        item_inputs = _default_structural_whatif_items()
        baseline_source = "parametric_prelim_index"

    base_eval = evaluate_boq_batch(db, item_inputs, outline_params=base_outline)
    sim_eval = evaluate_boq_batch(db, item_inputs, outline_params=sim_outline)
    sim_by_code = {r["item_code"]: r for r in sim_eval}

    item_deltas: list[dict[str, Any]] = []
    for b in base_eval:
        s = sim_by_code[b["item_code"]]
        qty_delta = round(float(s["computed_quantity"]) - float(b["computed_quantity"]), 2)
        entry: dict[str, Any] = {
            "item_code": b["item_code"],
            "description": b["description"],
            "unit": b["unit"],
            "baseline_qty": float(b["computed_quantity"]),
            "simulated_qty": float(s["computed_quantity"]),
            "delta_qty": qty_delta,
        }
        if not restricted:
            entry["baseline_idr"] = float(b["total_cost_idr"])
            entry["simulated_idr"] = float(s["total_cost_idr"])
            entry["delta_idr"] = round(float(s["total_cost_idr"]) - float(b["total_cost_idr"]), 0)
            entry["delta_usd"] = round(float(s["total_cost_usd"]) - float(b["total_cost_usd"]), 2)
        item_deltas.append(entry)

    result: dict[str, Any] = {
        "project_id": proj.id,
        "baseline_source": baseline_source,
        "cost_restricted": restricted,
        "applied_deltas": {
            "duration_delta_months": duration_delta_months,
            "superstructure_delta_months": superstructure_delta_months,
            "gfa_delta_pct": gfa_delta_pct,
            "workers_avg_delta": workers_avg_delta,
            "fx_usd_idr_override": fx_usd_idr_override,
        },
        "outline_before": {
            "duration_months": base_outline["duration_months"],
            "superstructure_end_month": base_outline["superstructure_end_month"],
            "gfa_sqm": base_outline["gfa_sqm"],
            "workers_avg": base_outline["workers_avg"],
        },
        "outline_after": {
            "duration_months": sim_outline["duration_months"],
            "superstructure_end_month": sim_outline["superstructure_end_month"],
            "gfa_sqm": sim_outline["gfa_sqm"],
            "workers_avg": sim_outline["workers_avg"],
        },
        "items": item_deltas,
    }

    if not restricted:
        base_idr = round(sum(float(i["total_cost_idr"]) for i in base_eval), 0)
        sim_idr = round(sum(float(i["total_cost_idr"]) for i in sim_eval), 0)
        base_usd = round(sum(float(i["total_cost_usd"]) for i in base_eval), 2)
        sim_usd = round(sum(float(i["total_cost_usd"]) for i in sim_eval), 2)
        result["totals"] = {
            "baseline_idr": base_idr,
            "simulated_idr": sim_idr,
            "delta_idr": round(sim_idr - base_idr, 0),
            "baseline_usd": base_usd,
            "simulated_usd": sim_usd,
            "delta_usd": round(sim_usd - base_usd, 2),
        }

    return result


def format_boq_whatif_markdown(report: dict[str, Any], *, cost_restricted: bool) -> str:
    """Render deterministic What-If report. Strictly omits commercial tokens when cost_restricted=True."""
    deltas = report.get("applied_deltas") or {}
    delta_parts: list[str] = []
    if deltas.get("duration_delta_months"):
        delta_parts.append(f"Duration `{deltas['duration_delta_months']:+g} months`")
    if deltas.get("superstructure_delta_months"):
        delta_parts.append(f"Superstructure `{deltas['superstructure_delta_months']:+g} months`")
    if deltas.get("gfa_delta_pct"):
        delta_parts.append(f"GFA `{deltas['gfa_delta_pct']:+g}%`")
    if deltas.get("workers_avg_delta"):
        delta_parts.append(f"Avg Workers `{deltas['workers_avg_delta']:+g}`")
    if not cost_restricted and deltas.get("fx_usd_idr_override"):
        delta_parts.append(f"FX USD/IDR `{deltas['fx_usd_idr_override']:,.0f}`")

    source_note = (
        "saved project schedule/quantity takeoff"
        if report.get("baseline_source") == "saved_project_boq"
        else "structural preliminaries index (no saved project rows yet)"
    )

    lines = [
        "### Deterministic Preliminaries What-If Simulation",
        f"**Scenario Applied:** {', '.join(delta_parts) or 'Baseline'} *(Source: {source_note})*",
        "",
    ]

    if not cost_restricted and isinstance(report.get("totals"), dict):
        tot = report["totals"]
        lines.append(
            f"- **Primary Total Impact:** `Rp {tot['baseline_idr']:,.0f}` -> `Rp {tot['simulated_idr']:,.0f}` "
            f"(**`{tot['delta_idr']:+,.0f} IDR`** / **`{tot['delta_usd']:+,.2f} USD`**)"
        )
        lines.append("")

    changed_items = [it for it in (report.get("items") or []) if it.get("delta_qty", 0) != 0 or (not cost_restricted and it.get("delta_idr", 0) != 0)]
    shown = changed_items if changed_items else (report.get("items") or [])[:6]
    lines.append("#### Item-Level Sensitivity")
    for it in shown[:8]:
        qty_part = (
            f"`{it['baseline_qty']:,.2f}` -> `{it['simulated_qty']:,.2f} {it['unit']}` "
            f"(`{it['delta_qty']:+,.2f}`)"
        )
        if not cost_restricted and "delta_idr" in it:
            lines.append(
                f"- **{it['item_code']} — {it['description']}**: {qty_part} | "
                f"Impact: `{it['delta_idr']:+,.0f} IDR` (`{it['delta_usd']:+,.2f} USD`)"
            )
        else:
            lines.append(f"- **{it['item_code']} — {it['description']}**: {qty_part}")

    if cost_restricted:
        lines.append("")
        lines.append("*Operational quantities only — Construction Mode active.*")
    return "\n".join(lines)


def dispatch_boq_whatif_tool_call(
    tool_name: str,
    raw_arguments: str,
    *,
    db: Session,
    current_user: User,
    expected_project_id: str,
    active_mode: str | None = None,
) -> dict[str, Any]:
    if tool_name != "simulate_boq_whatif":
        raise ValueError(f"Unsupported tool '{tool_name}'.")
    parsed_raw = json.loads(raw_arguments) if isinstance(raw_arguments, str) else dict(raw_arguments or {})
    parsed_raw.setdefault("project_id", expected_project_id)
    args = BoqWhatIfToolArgs(**parsed_raw)
    proj = db.query(ProjectRun).filter(ProjectRun.id == expected_project_id).first()
    if not proj:
        raise ValueError("Project not found.")
    report = simulate_boq_whatif(
        db,
        proj,
        current_user,
        active_mode=active_mode,
        duration_delta_months=args.duration_delta_months,
        superstructure_delta_months=args.superstructure_delta_months,
        gfa_delta_pct=args.gfa_delta_pct,
        workers_avg_delta=args.workers_avg_delta,
        fx_usd_idr_override=args.fx_usd_idr_override,
    )
    return {"tool_result": report}
