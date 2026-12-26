from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import math
from typing import Any

import pandas as pd

from backend.schemas import AssumptionsModel

PROJECT_TYPE_LABELS: dict[str, str] = {
    "high_rise_commercial": "High-Rise Commercial",
    "industrial_factory": "Industrial / Factory",
    "residential": "Residential High-Rise",
    "infrastructure": "Infrastructure / Data Center",
    "mixed_use": "Mixed-Use Development",
}

COST_CATEGORY_META: list[tuple[str, str, str]] = [
    ("structure", "Structure (CSA)", "#0D9488"),
    ("mep", "MEP Systems", "#2563EB"),
    ("temporary_works", "Temporary Works", "#D97706"),
    ("equipment", "Plant & Equipment", "#7C3AED"),
    ("preliminary_overheads", "Preliminary Overheads", "#64748B"),
]

WORK_PACKAGE_COLORS: dict[str, str] = {
    "Substructure": "#0D9488",
    "Superstructure": "#2563EB",
    "Façade": "#D97706",
    "Finishing": "#64748B",
    "MEP": "#7C3AED",
}

# ENG02 centralized empirical engineering calibration constants & typology guardrails.
# Pending formal Planning/Engineering calibration sign-off; defaults preserve validated pilot baselines.
CALIBRATION_DEFAULTS: dict[str, Any] = {
    "min_gfa_sqm": 1_000.0,
    "min_duration_months": 6,
    "min_equipment_gfa_ratio_sqm": 15_000.0,
    "tower_crane_delta_usd": 320_000.0,
    "acceleration_cost_slope": 0.35,
    "labor_prod_fixed_share": 0.72,
    "labor_prod_variable_share": 0.28,
    "manpower_duration_exponent": 0.72,
    "supervision_staff_ratio": 0.145,
    "site_office_sqm_per_staff": 9.5,
    "site_office_base_sqm": 80.0,
    "worker_welfare_sqm_per_worker": 1.4,
    "laydown_gfa_ratio": 0.015,
    "laydown_min_sqm": 450.0,
    "laydown_max_sqm": 2_200.0,
    "concrete_intensity_m3_per_sqm": 0.42,
    "crane_hook_hours_per_month": 240,
    "safe_manhours_per_man_month": 210,
    "progress_retention_pct": 5.0,
    "default_as_of_fraction": 0.46,
}


def _month_labels(start_iso: str | None, count: int) -> list[dict[str, Any]]:
    try:
        start_dt = datetime.strptime(start_iso, "%Y-%m-%d") if start_iso else datetime(2026, 6, 1)
    except ValueError:
        start_dt = datetime(2026, 6, 1)

    labels: list[dict[str, Any]] = []
    year = start_dt.year
    month = start_dt.month
    for idx in range(1, count + 1):
        dt = datetime(year, month, 1)
        labels.append(
            {
                "month_index": idx,
                "short_label": dt.strftime("%b '%y"),
                "month_only": dt.strftime("%b"),
                "full_label": dt.strftime("%b %Y"),
                "iso_month": dt.strftime("%Y-%m"),
            }
        )
        month += 1
        if month > 12:
            month = 1
            year += 1
    return labels


def _logistic_scurve(n_months: int, steepness: float = 9.2, midpoint: float = 0.50) -> list[float]:
    raw: list[float] = []
    for i in range(n_months + 1):
        t = i / max(1, n_months)
        val = 1.0 / (1.0 + math.exp(-steepness * (t - midpoint)))
        raw.append(val)
    v0, v1 = raw[0], raw[-1]
    span = max(1e-9, v1 - v0)
    return [round(((v - v0) / span) * 100.0, 2) for v in raw[1:]]


def _map_task_work_package(phase: str, task_name: str, resource_group: str) -> str:
    if phase in ("Substructure", "Superstructure", "Façade"):
        return phase
    rg = resource_group.strip().upper()
    tl = task_name.lower()
    if phase == "MEP" or rg == "MEP" or any(
        kw in tl for kw in ("mep", "chiller", "switchgear", "substation", "elevator", "hvac", "commissioning")
    ):
        return "MEP"
    return "Finishing"


def seed_tasks_from_parsed(
    parsed_files: list[dict[str, Any]],
    estimation: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    """Produces normalized initial ProjectTask rows from parsed schedule files or benchmark template."""
    schedule_files = [f for f in parsed_files if f.get("file_type") == "schedule" and f.get("tasks")]
    if schedule_files:
        raw_tasks: list[dict[str, Any]] = []
        for sf in schedule_files:
            raw_tasks.extend(sf.get("tasks", []))

        parsed_starts = [
            pd.to_datetime(t["start_date"], errors="coerce")
            for t in raw_tasks
            if t.get("start_date")
        ]
        valid_starts = [ts for ts in parsed_starts if pd.notna(ts)]
        project_start = min(valid_starts) if valid_starts else None

        rows: list[dict[str, Any]] = []
        raw_weights: list[float] = []
        for idx, t in enumerate(raw_tasks, start=1):
            ts = pd.to_datetime(t.get("start_date"), errors="coerce") if t.get("start_date") else pd.NaT
            tf = pd.to_datetime(t.get("finish_date"), errors="coerce") if t.get("finish_date") else pd.NaT

            if project_start is not None and pd.notna(ts):
                start_week = max(1, int((ts - project_start).days // 7) + 1)
            else:
                start_week = 1 + ((idx - 1) * 2)

            is_milestone = bool(t.get("is_milestone")) or float(t.get("duration_days", 1.0)) == 0.0
            if is_milestone:
                dur_weeks = 0.0
                w_raw = 0.0
            else:
                if pd.notna(ts) and pd.notna(tf):
                    dur_weeks = max(0.5, round((tf - ts).days / 7.0, 1))
                else:
                    dur_weeks = max(0.5, round(float(t.get("duration_days", 15.0)) / 5.0, 1))
                w_raw = max(0.5, float(t.get("duration_days", dur_weeks * 5.0)))

            wp = _map_task_work_package(
                str(t.get("phase", "Superstructure")),
                str(t.get("name", f"Task {idx}")),
                str(t.get("resource_group", "CSA")),
            )
            raw_weights.append(w_raw)
            rows.append(
                {
                    "sort_order": idx,
                    "wbs_code": str(t.get("wbs") or idx),
                    "task_name": str(t.get("name") or f"Task {idx}")[:240],
                    "work_package": wp,
                    "start_week": start_week,
                    "duration_weeks": dur_weeks,
                    "weight_pct": w_raw,
                    "percent_complete": min(100.0, max(0.0, float(t.get("percent_complete", 0.0)))),
                    "is_milestone": is_milestone,
                    "calendar_name": t.get("calendar_name"),
                    "predecessors": list(t.get("predecessors") or []),
                }
            )

        w_sum = sum(raw_weights) or 1.0
        for row in rows:
            row["weight_pct"] = round((row["weight_pct"] / w_sum) * 100.0, 2)
        non_ms = [r for r in rows if not r["is_milestone"]]
        if non_ms:
            diff = round(100.0 - sum(r["weight_pct"] for r in rows), 2)
            non_ms[-1]["weight_pct"] = round(max(0.0, non_ms[-1]["weight_pct"] + diff), 2)
        elif rows:
            diff = round(100.0 - sum(r["weight_pct"] for r in rows), 2)
            rows[-1]["weight_pct"] = round(max(0.0, rows[-1]["weight_pct"] + diff), 2)
        return rows, "uploaded_schedule"

    # Fallback: build canonical tasks from work_packages_template
    total_weeks = max(24, int(estimation.get("total_weeks", 96)))
    templates = estimation.get("work_packages_template", [])
    rows = []
    raw_weights = []
    for idx, wp in enumerate(templates, start=1):
        s_n = float(wp.get("start_norm", 0.0))
        e_n = float(wp.get("end_norm", 1.0))
        start_w = max(1, round(s_n * total_weeks) + 1)
        end_w = max(start_w + 1, round(e_n * total_weeks))
        dur_w = float(end_w - start_w + 1)
        pkg = _map_task_work_package(str(wp.get("phase", "Superstructure")), str(wp.get("name", "")), "CSA")
        raw_weights.append(dur_w)
        rows.append(
            {
                "sort_order": idx,
                "wbs_code": f"1.{idx}",
                "task_name": str(wp.get("name", f"Work Package {idx}")),
                "work_package": pkg,
                "start_week": start_w,
                "duration_weeks": dur_w,
                "weight_pct": dur_w,
                "percent_complete": 0.0,
                "is_milestone": False,
                "calendar_name": None,
                "predecessors": [],
            }
        )

    w_sum = sum(raw_weights) or 1.0
    for row in rows:
        row["weight_pct"] = round((row["weight_pct"] / w_sum) * 100.0, 2)
    if rows:
        diff = round(100.0 - sum(r["weight_pct"] for r in rows), 2)
        rows[-1]["weight_pct"] = round(max(0.0, rows[-1]["weight_pct"] + diff), 2)
    return rows, "benchmark_template"


def generate_project_estimation(
    *,
    title: str,
    client_name: str,
    project_type: str,
    gfa_sqm: float,
    target_duration_months: int,
    matched_benchmarks: list[dict[str, Any]],
    parsed_files: list[dict[str, Any]],
    assumptions: AssumptionsModel,
    schedule_tasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    safe_gfa = max(float(CALIBRATION_DEFAULTS["min_gfa_sqm"]), float(gfa_sqm))
    min_dur = int(CALIBRATION_DEFAULTS["min_duration_months"])
    base_dur = max(min_dur, int(target_duration_months))

    has_custom_tasks = bool(schedule_tasks)
    if has_custom_tasks and schedule_tasks:
        span_weeks = max(
            1.0,
            max(float(t["start_week"]) + float(t["duration_weeks"]) - 1.0 for t in schedule_tasks),
        )
        effective_dur = max(min_dur, round((span_weeks / 4.345) * (1.0 + assumptions.duration_buffer_pct / 100.0)))
    else:
        span_weeks = float(base_dur * 4)
        effective_dur = max(min_dur, round(base_dur * (1.0 + assumptions.duration_buffer_pct / 100.0)))

    total_weeks = effective_dur * 4

    # Normalize benchmark weights
    total_w = sum(float(b.get("weight", 1.0)) for b in matched_benchmarks) or 1.0
    weights = [float(b.get("weight", 1.0)) / total_w for b in matched_benchmarks]

    def w_avg(extractor) -> float:
        return sum(w * float(extractor(b)) for w, b in zip(weights, matched_benchmarks))

    # Extract parsed schedule / PDF / drawing / BOQ signals
    schedule_files = [f for f in parsed_files if f.get("file_type") == "schedule"]
    pdf_files = [f for f in parsed_files if f.get("file_type") in ("specification_pdf", "drawing", "quantity_survey")]

    start_iso = schedule_files[0].get("project_start_date") if schedule_files and schedule_files[0].get("project_start_date") else "2026-06-01"
    months_meta = _month_labels(start_iso, effective_dur)

    # 1. Cost & Contingency Calculation
    base_unit_cost = w_avg(lambda b: b.get("unit_cost_usd_per_sqm", 780.0))
    compression_ratio = max(0.0, -assumptions.duration_buffer_pct / 100.0)
    acceleration_factor = 1.0 + (compression_ratio * float(CALIBRATION_DEFAULTS["acceleration_cost_slope"]))
    contingency_pct = (
        assumptions.cost_contingency_pct
        if assumptions.cost_contingency_pct is not None
        else 10.0
    )
    contingency_delta_factor = (1.0 + contingency_pct / 100.0) / 1.10
    labor_prod_cost_factor = (
        float(CALIBRATION_DEFAULTS["labor_prod_fixed_share"])
        + float(CALIBRATION_DEFAULTS["labor_prod_variable_share"]) * (1.0 / max(0.7, assumptions.manpower_productivity_factor))
    )

    min_equip_ratio = float(CALIBRATION_DEFAULTS["min_equipment_gfa_ratio_sqm"])
    weighted_sqm_per_tc = max(min_equip_ratio, w_avg(lambda b: b["equipment_ratios"]["sqm_per_tower_crane"]))
    recommended_tc = max(1, round(safe_gfa / weighted_sqm_per_tc))
    active_tc = assumptions.tower_cranes_override if assumptions.tower_cranes_override is not None else recommended_tc
    tc_cost_delta_usd = (active_tc - recommended_tc) * float(CALIBRATION_DEFAULTS["tower_crane_delta_usd"])

    adjusted_unit_cost = base_unit_cost * acceleration_factor * contingency_delta_factor * labor_prod_cost_factor
    total_cost_usd = max(500_000.0, safe_gfa * adjusted_unit_cost + tc_cost_delta_usd)
    effective_unit_cost = total_cost_usd / safe_gfa

    if schedule_files and pdf_files:
        confidence_band_pct = 10
    elif schedule_files or pdf_files:
        confidence_band_pct = 12
    else:
        confidence_band_pct = 14

    cat_shares: dict[str, float] = {}
    for key, _, _ in COST_CATEGORY_META:
        cat_shares[key] = w_avg(lambda b, k=key: b["cost_distribution_pct"][k])
    share_sum = sum(cat_shares.values()) or 100.0
    cost_categories: list[dict[str, Any]] = []
    for key, label, color in COST_CATEGORY_META:
        norm_pct = round((cat_shares[key] / share_sum) * 100.0, 1)
        amt_usd = total_cost_usd * (cat_shares[key] / share_sum)
        cost_categories.append(
            {
                "key": key,
                "name": label,
                "share_pct": norm_pct,
                "amount_usd": round(amt_usd, 0),
                "amount_millions": round(amt_usd / 1_000_000.0, 2),
                "color": color,
            }
        )

    # 2. Schedule & S-Curve Model
    default_as_of = min(
        effective_dur,
        max(1, round(effective_dur * float(CALIBRATION_DEFAULTS["default_as_of_fraction"]))),
    )
    earned_progress_pct: float | None = None
    if has_custom_tasks and schedule_tasks:
        total_task_w = sum(max(0.0, float(t["weight_pct"])) for t in schedule_tasks) or 1.0
        planned_curve: list[float] = []
        for m in range(1, effective_dur + 1):
            w_at_m = (m / effective_dur) * span_weeks
            acc = 0.0
            for t in schedule_tasks:
                t_start = float(t["start_week"]) - 1.0
                t_dur = max(0.25, float(t["duration_weeks"]))
                frac = min(1.0, max(0.0, (w_at_m - t_start) / t_dur))
                acc += float(t["weight_pct"]) * frac
            val = round((acc / total_task_w) * 100.0, 2)
            if m == effective_dur:
                val = 100.0
            planned_curve.append(val)
        earned_progress_pct = round(
            sum(float(t["weight_pct"]) * float(t.get("percent_complete", 0.0)) for t in schedule_tasks) / total_task_w,
            1,
        )
    else:
        planned_curve = _logistic_scurve(effective_dur, steepness=9.0, midpoint=0.50)

    has_reported_progress = bool(
        has_custom_tasks and earned_progress_pct is not None and earned_progress_pct > 0.0
    )
    projected_curve: list[float] = []
    if has_reported_progress and earned_progress_pct is not None:
        anchor_idx = default_as_of - 1
        p_anchor = float(planned_curve[anchor_idx])
        rem_planned_span = max(1e-6, 100.0 - p_anchor)
        rem_earned_span = max(0.0, 100.0 - earned_progress_pct)
        prev_val = 0.0
        for idx, p_val in enumerate(planned_curve, start=1):
            if idx < default_as_of:
                if p_anchor > 1e-6:
                    raw_val = float(p_val) * (earned_progress_pct / p_anchor)
                else:
                    raw_val = earned_progress_pct * (idx / max(1, default_as_of))
                proj_val = round(min(100.0, max(prev_val, raw_val)), 1)
            elif idx == default_as_of:
                proj_val = round(min(100.0, max(prev_val, earned_progress_pct)), 1)
            elif idx == effective_dur:
                proj_val = 100.0
            else:
                frac = max(0.0, min(1.0, (float(p_val) - p_anchor) / rem_planned_span))
                proj_val = round(min(100.0, max(prev_val, earned_progress_pct + rem_earned_span * frac)), 1)
            prev_val = proj_val
            projected_curve.append(proj_val)
        scurve_mode = "earned_progress_anchored"
    else:
        for idx, p_val in enumerate(planned_curve, start=1):
            proj_val = 100.0 if idx == effective_dur else round(float(p_val), 1)
            projected_curve.append(proj_val)
        scurve_mode = "planned_baseline_no_synthetic_lag"

    scurve_points: list[dict[str, Any]] = []
    prev_p = 0.0
    prev_proj = 0.0
    for idx, m_info in enumerate(months_meta):
        p_cum = round(planned_curve[idx], 1)
        proj_cum = round(projected_curve[idx], 1)
        scurve_points.append(
            {
                "month_index": m_info["month_index"],
                "month": m_info["short_label"],
                "month_only": m_info["month_only"],
                "full_label": m_info["full_label"],
                "planned_pct": p_cum,
                "projected_pct": proj_cum,
                "monthly_planned_pct": round(max(0.0, p_cum - prev_p), 2),
                "monthly_projected_pct": round(max(0.0, proj_cum - prev_proj), 2),
            }
        )
        prev_p = p_cum
        prev_proj = proj_cum

    phase_defs = [
        ("substructure", "Substructure", "#0D9488"),
        ("superstructure", "Superstructure", "#2563EB"),
        ("facade", "Façade", "#D97706"),
        ("finishing", "Finishing & MEP", "#7C3AED"),
    ]
    phases_timeline: list[dict[str, Any]] = []
    if has_custom_tasks and schedule_tasks:
        pkg_to_phase = {
            "Substructure": "substructure",
            "Superstructure": "superstructure",
            "Façade": "facade",
            "Finishing": "finishing",
            "MEP": "finishing",
        }
        grouped: dict[str, list[dict[str, Any]]] = {k: [] for k, _, _ in phase_defs}
        for t in schedule_tasks:
            pk = pkg_to_phase.get(str(t["work_package"]), "finishing")
            grouped[pk].append(t)

        for p_key, p_label, p_color in phase_defs:
            g_tasks = grouped[p_key]
            if g_tasks:
                s_w = min(float(t["start_week"]) for t in g_tasks)
                e_w = max(s_w, max(float(t["start_week"]) + max(0.0, float(t["duration_weeks"])) - 1.0 for t in g_tasks))
                s_norm = max(0.0, (s_w - 1.0) / span_weeks)
                e_norm = min(1.0, e_w / span_weeks)
            else:
                s_norm = w_avg(lambda b, k=p_key: b["phase_windows_norm"][k][0])
                e_norm = w_avg(lambda b, k=p_key: b["phase_windows_norm"][k][1])
            s_month = max(1, min(effective_dur, round(s_norm * effective_dur) + 1))
            e_month = max(s_month, min(effective_dur, round(e_norm * effective_dur)))
            phases_timeline.append(
                {
                    "key": p_key,
                    "name": p_label,
                    "start_month": s_month,
                    "end_month": e_month,
                    "start_label": months_meta[s_month - 1]["short_label"],
                    "end_label": months_meta[e_month - 1]["short_label"],
                    "duration_months": e_month - s_month + 1,
                    "color": p_color,
                }
            )

        work_packages_template: list[dict[str, Any]] = []
        for pkg_name in ("Substructure", "Superstructure", "Façade", "Finishing", "MEP"):
            pkg_tasks = [t for t in schedule_tasks if t["work_package"] == pkg_name]
            if not pkg_tasks:
                continue
            s_w = min(float(t["start_week"]) for t in pkg_tasks)
            e_w = max(s_w, max(float(t["start_week"]) + max(0.0, float(t["duration_weeks"])) - 1.0 for t in pkg_tasks))
            work_packages_template.append(
                {
                    "name": f"{pkg_name} Package",
                    "phase": pkg_name if pkg_name != "MEP" else "Finishing & MEP",
                    "start_norm": round(max(0.0, (s_w - 1.0) / span_weeks), 4),
                    "end_norm": round(min(1.0, e_w / span_weeks), 4),
                    "color": WORK_PACKAGE_COLORS.get(pkg_name, "#64748B"),
                }
            )
    else:
        for p_key, p_label, p_color in phase_defs:
            s_norm = w_avg(lambda b, k=p_key: b["phase_windows_norm"][k][0])
            e_norm = w_avg(lambda b, k=p_key: b["phase_windows_norm"][k][1])
            s_month = max(1, min(effective_dur, round(s_norm * effective_dur) + 1))
            e_month = max(s_month, min(effective_dur, round(e_norm * effective_dur)))
            phases_timeline.append(
                {
                    "key": p_key,
                    "name": p_label,
                    "start_month": s_month,
                    "end_month": e_month,
                    "start_label": months_meta[s_month - 1]["short_label"],
                    "end_label": months_meta[e_month - 1]["short_label"],
                    "duration_months": e_month - s_month + 1,
                    "color": p_color,
                }
            )

        work_packages_template = [
            {"name": "Foundation Piling", "phase": "Substructure", "start_norm": 0.00, "end_norm": 0.16, "color": "#0D9488"},
            {"name": "Basement Excavation & Mat", "phase": "Substructure", "start_norm": 0.10, "end_norm": 0.28, "color": "#0D9488"},
            {"name": "Core Wall Jumpform", "phase": "Superstructure", "start_norm": 0.22, "end_norm": 0.64, "color": "#2563EB"},
            {"name": "Slab Levels (Superstructure)", "phase": "Superstructure", "start_norm": 0.28, "end_norm": 0.72, "color": "#2563EB"},
            {"name": "Unitized Curtain Wall Façade", "phase": "Façade", "start_norm": 0.40, "end_norm": 0.85, "color": "#D97706"},
            {"name": "MEP Rough-In & Plantrooms", "phase": "Finishing & MEP", "start_norm": 0.45, "end_norm": 0.90, "color": "#7C3AED"},
            {"name": "Interior Fit-Out & T&C", "phase": "Finishing & MEP", "start_norm": 0.62, "end_norm": 1.00, "color": "#64748B"},
        ]

    # 3. Equipment Schedule & Site Office Logistics
    ph_count = max(1, round(safe_gfa / max(min_equip_ratio, w_avg(lambda b: b["equipment_ratios"]["sqm_per_passenger_hoist"]))))
    cp_count = max(1, round(safe_gfa / max(min_equip_ratio, w_avg(lambda b: b["equipment_ratios"]["sqm_per_concrete_pump"]))))
    ex_count = max(1, round((safe_gfa / 20000.0) * w_avg(lambda b: b["equipment_ratios"]["excavators_per_20k_sqm"])))
    mc_count = max(1, round(w_avg(lambda b: b["equipment_ratios"]["mobile_cranes_base"])))

    tc_start, tc_end = max(1, round(total_weeks * 0.14)), max(4, round(total_weeks * 0.84))
    ph_start, ph_end = max(2, round(total_weeks * 0.28)), max(6, round(total_weeks * 0.96))
    cp_start, cp_end = max(1, round(total_weeks * 0.10)), max(4, round(total_weeks * 0.76))
    ex_start, ex_end = 1, max(4, round(total_weeks * 0.30))
    mc_start, mc_end = 1, total_weeks

    if has_custom_tasks and schedule_tasks:
        scale_w = total_weeks / max(1.0, span_weeks)

        def _pkg_bounds(pkgs: tuple[str, ...]) -> tuple[int, int] | None:
            pts = [t for t in schedule_tasks if t["work_package"] in pkgs]
            if not pts:
                return None
            sw = min(float(t["start_week"]) for t in pts)
            ew = max(float(t["start_week"]) + float(t["duration_weeks"]) - 1.0 for t in pts)
            return max(1, round(sw * scale_w)), max(2, min(total_weeks, round(ew * scale_w)))

        sub_b = _pkg_bounds(("Substructure",))
        sup_b = _pkg_bounds(("Superstructure",))
        sup_fac_b = _pkg_bounds(("Superstructure", "Façade"))
        if sup_b:
            tc_start = sup_b[0]
            tc_end = sup_fac_b[1] if sup_fac_b else sup_b[1]
            tc_end = max(tc_start + 2, tc_end)
            ph_start = max(2, round((sup_b[0] + sup_b[1]) / 2.0))
            ph_end = total_weeks
        if sub_b:
            ex_start, ex_end = sub_b[0], max(sub_b[0] + 2, sub_b[1])
            cp_start = sub_b[0]
            cp_end = max(cp_start + 2, sup_b[1] if sup_b else sub_b[1])

    tc_util = round(min(96.0, max(52.0, 88.0 * (recommended_tc / max(1, active_tc)))), 0)
    equipment_items = [
        {
            "code": f"TC-01..0{active_tc}" if active_tc > 1 else "TC-01",
            "name": "Tower Crane",
            "spec": "Luffing / Hammerhead 12T–16T",
            "quantity": active_tc,
            "recommended_quantity": recommended_tc,
            "start_week": tc_start,
            "end_week": tc_end,
            "utilization_pct": int(tc_util),
            "color": "#0D9488",
        },
        {
            "code": f"PH-01..0{ph_count}" if ph_count > 1 else "PH-01",
            "name": "Passenger Hoist",
            "spec": "Twin-Cage High-Speed 2.0T",
            "quantity": ph_count,
            "recommended_quantity": ph_count,
            "start_week": ph_start,
            "end_week": ph_end,
            "utilization_pct": 84,
            "color": "#2563EB",
        },
        {
            "code": f"CP-01..0{cp_count}" if cp_count > 1 else "CP-01",
            "name": "Concrete Pump",
            "spec": "High-Pressure Stationary + Placing Boom",
            "quantity": cp_count,
            "recommended_quantity": cp_count,
            "start_week": cp_start,
            "end_week": cp_end,
            "utilization_pct": 76,
            "color": "#6366F1",
        },
        {
            "code": f"EX-01..0{ex_count}" if ex_count > 1 else "EX-01",
            "name": "Hydraulic Excavator",
            "spec": "20T–35T Bulk & Long-Reach",
            "quantity": ex_count,
            "recommended_quantity": ex_count,
            "start_week": ex_start,
            "end_week": ex_end,
            "utilization_pct": 91,
            "color": "#D97706",
        },
        {
            "code": f"MC-01..0{mc_count}" if mc_count > 1 else "MC-01",
            "name": "Mobile Crane",
            "spec": "60T–80T All-Terrain Telescopic",
            "quantity": mc_count,
            "recommended_quantity": mc_count,
            "start_week": mc_start,
            "end_week": mc_end,
            "utilization_pct": 62,
            "color": "#64748B",
        },
    ]
    avg_equip_util = round(
        sum(item["utilization_pct"] * item["quantity"] for item in equipment_items)
        / max(1, sum(item["quantity"] for item in equipment_items))
    )

    # 4. Manpower Histogram (CSA vs MEP & 5-Trade Breakdown)
    base_peak_per_10k = w_avg(lambda b: b["manpower_benchmarks"]["peak_workers_per_10k_sqm"])
    duration_intensity = (base_dur / max(min_dur, effective_dur)) ** float(CALIBRATION_DEFAULTS["manpower_duration_exponent"])
    prod_multiplier = 1.0 / max(0.70, assumptions.manpower_productivity_factor)
    target_peak_workers = max(25, round((safe_gfa / 10000.0) * base_peak_per_10k * duration_intensity * prod_multiplier))

    csa_share_base = w_avg(lambda b: b["manpower_benchmarks"]["csa_share_pct"]) / 100.0
    trade_keys = ("formwork", "rebar", "concrete", "mep", "steel")
    trade_weights = {
        tk: w_avg(lambda b, k=tk: b["manpower_benchmarks"]["trade_shares_pct"][k]) for tk in trade_keys
    }
    tw_sum = sum(trade_weights.values()) or 100.0
    trade_weights = {tk: val / tw_sum for tk, val in trade_weights.items()}

    raw_month_curves: list[tuple[float, float]] = []
    if has_custom_tasks and schedule_tasks:
        for idx in range(1, effective_dur + 1):
            w_mid = ((idx - 0.5) / effective_dur) * span_weeks
            csa_active = 0.0
            mep_active = 0.0
            for t in schedule_tasks:
                t_s = float(t["start_week"]) - 1.0
                t_e = t_s + max(0.25, float(t["duration_weeks"]))
                if t_s <= w_mid <= t_e:
                    w_val = max(0.5, float(t["weight_pct"]))
                    if t["work_package"] in ("Substructure", "Superstructure", "Façade"):
                        csa_active += w_val
                    else:
                        mep_active += w_val
            raw_month_curves.append((max(0.02, csa_active), max(0.02, mep_active)))
        max_csa = max(c for c, _ in raw_month_curves) or 1.0
        max_mep = max(m for _, m in raw_month_curves) or 1.0
        raw_month_curves = [(c / max_csa, m / max_mep) for c, m in raw_month_curves]
    else:
        for idx in range(1, effective_dur + 1):
            t = idx / effective_dur
            csa_env = math.exp(-0.5 * (((t - 0.44) / 0.22) ** 2))
            mep_env = math.exp(-0.5 * (((t - 0.68) / 0.20) ** 2))
            raw_month_curves.append((csa_env, mep_env))

    raw_totals = [csa_share_base * c + (1.0 - csa_share_base) * m for c, m in raw_month_curves]
    max_raw = max(raw_totals) or 1.0

    manpower_monthly: list[dict[str, Any]] = []
    trade_man_months = {tk: 0 for tk in trade_keys}
    peak_workers_actual = 0
    peak_month_label = months_meta[0]["short_label"]

    non_mep_weight_sum = sum(trade_weights[k] for k in ("formwork", "rebar", "concrete", "steel")) or 1.0

    for idx, (csa_env, mep_env) in enumerate(raw_month_curves):
        m_info = months_meta[idx]
        csa_w = round((csa_share_base * csa_env / max_raw) * target_peak_workers)
        mep_w = round(((1.0 - csa_share_base) * mep_env / max_raw) * target_peak_workers)
        tot_w = max(8, csa_w + mep_w)
        if tot_w > peak_workers_actual:
            peak_workers_actual = tot_w
            peak_month_label = m_info["full_label"]

        fw = round(csa_w * (trade_weights["formwork"] / non_mep_weight_sum))
        rb = round(csa_w * (trade_weights["rebar"] / non_mep_weight_sum))
        st = round(csa_w * (trade_weights["steel"] / non_mep_weight_sum))
        cn = max(0, csa_w - fw - rb - st)

        trade_man_months["formwork"] += fw
        trade_man_months["rebar"] += rb
        trade_man_months["concrete"] += cn
        trade_man_months["mep"] += mep_w
        trade_man_months["steel"] += st

        manpower_monthly.append(
            {
                "month_index": m_info["month_index"],
                "month": m_info["short_label"],
                "month_only": m_info["month_only"],
                "csa_team": csa_w,
                "mep_team": mep_w,
                "total": tot_w,
                "formwork": fw,
                "rebar": rb,
                "concrete": cn,
                "mep": mep_w,
                "steel": st,
            }
        )

    supervision_staff = max(8, round(peak_workers_actual * float(CALIBRATION_DEFAULTS["supervision_staff_ratio"])))
    site_office_sqm = int(
        round(
            (
                supervision_staff * float(CALIBRATION_DEFAULTS["site_office_sqm_per_staff"])
                + float(CALIBRATION_DEFAULTS["site_office_base_sqm"])
            )
            / 10.0
        )
        * 10
    )
    worker_welfare_sqm = int(
        round((peak_workers_actual * float(CALIBRATION_DEFAULTS["worker_welfare_sqm_per_worker"])) / 10.0) * 10
    )
    laydown_area_sqm = int(
        round(
            min(
                float(CALIBRATION_DEFAULTS["laydown_max_sqm"]),
                max(
                    float(CALIBRATION_DEFAULTS["laydown_min_sqm"]),
                    safe_gfa * float(CALIBRATION_DEFAULTS["laydown_gfa_ratio"]),
                ),
            )
            / 10.0
        )
        * 10
    )

    # 5. Monthly Cash Flow & Progress Claims
    retention_factor = 1.0 - (float(CALIBRATION_DEFAULTS["progress_retention_pct"]) / 100.0)
    cash_flow_monthly: list[dict[str, Any]] = []
    cum_cash = 0.0
    cum_claim = 0.0
    total_millions = total_cost_usd / 1_000_000.0
    for pt in scurve_points:
        m_out = total_millions * (pt["monthly_planned_pct"] / 100.0)
        cum_cash += m_out
        m_claim = m_out * retention_factor if pt["month_index"] < effective_dur else (total_millions - cum_claim)
        cum_claim += m_claim
        cash_flow_monthly.append(
            {
                "month_index": pt["month_index"],
                "month": pt["month"],
                "full_label": pt["full_label"],
                "monthly_outflow_millions": round(m_out, 2),
                "cumulative_cash_millions": round(cum_cash, 2),
                "progress_claim_millions": round(m_claim, 2),
                "cumulative_claim_millions": round(cum_claim, 2),
            }
        )

    # 6. Long-Lead Procurement Schedule
    top_bench = matched_benchmarks[0] if matched_benchmarks else {}
    bench_dur = max(min_dur, int(top_bench.get("actual_duration_months", effective_dur)))
    raw_proc = top_bench.get("procurement_lead_times_weeks", [])
    procurement_items: list[dict[str, Any]] = []
    for item in raw_proc:
        req_m = max(2, min(effective_dur, round((int(item["required_on_site_month"]) / bench_dur) * effective_dur)))
        lead_months = max(1, round(int(item["lead_weeks"]) / 4.33))
        order_m = max(1, req_m - lead_months)
        procurement_items.append(
            {
                "item": item["item"],
                "category": item["category"],
                "lead_weeks": int(item["lead_weeks"]),
                "order_by_month_index": order_m,
                "order_by_label": months_meta[order_m - 1]["full_label"],
                "on_site_month_index": req_m,
                "on_site_label": months_meta[req_m - 1]["full_label"],
            }
        )

    result: dict[str, Any] = {
        "project_type_label": PROJECT_TYPE_LABELS.get(project_type, "Commercial Construction"),
        "project_start_date": start_iso,
        "effective_duration_months": effective_dur,
        "total_weeks": total_weeks,
        "default_as_of_month": default_as_of,
        "has_reported_progress": has_reported_progress,
        "calibration_metadata": {
            "status": "pending_engineering_signoff",
            "scurve_mode": scurve_mode,
            "earned_progress_applied": has_reported_progress,
            "typology": project_type,
            "typology_bounds": {
                "min_gfa_sqm": CALIBRATION_DEFAULTS["min_gfa_sqm"],
                "min_duration_months": CALIBRATION_DEFAULTS["min_duration_months"],
                "min_equipment_gfa_ratio_sqm": CALIBRATION_DEFAULTS["min_equipment_gfa_ratio_sqm"],
            },
            "parameters": dict(CALIBRATION_DEFAULTS),
        },
        "available_months": months_meta,
        "scurve_points": scurve_points,
        "phases_timeline": phases_timeline,
        "work_packages_template": work_packages_template,
        "equipment_module": {
            "total_weeks": total_weeks,
            "average_utilization_pct": avg_equip_util,
            "items": equipment_items,
            "site_logistics": {
                "recommended_site_office_sqm": site_office_sqm,
                "supervision_staff_capacity": supervision_staff,
                "worker_welfare_canteen_sqm": worker_welfare_sqm,
                "rebar_laydown_yard_sqm": laydown_area_sqm,
            },
        },
        "manpower_module": {
            "peak_workers": peak_workers_actual,
            "peak_month_label": peak_month_label,
            "average_workers": round(sum(m["total"] for m in manpower_monthly) / max(1, len(manpower_monthly))),
            "total_man_months": sum(m["total"] for m in manpower_monthly),
            "csa_share_pct": round(csa_share_base * 100.0, 1),
            "mep_share_pct": round((1.0 - csa_share_base) * 100.0, 1),
            "monthly": manpower_monthly,
            "trade_summary": [
                {"trade": "Formwork", "key": "formwork", "man_months": trade_man_months["formwork"], "color": "#2563EB"},
                {"trade": "Rebar", "key": "rebar", "man_months": trade_man_months["rebar"], "color": "#0D9488"},
                {"trade": "Concrete", "key": "concrete", "man_months": trade_man_months["concrete"], "color": "#D97706"},
                {"trade": "MEP", "key": "mep", "man_months": trade_man_months["mep"], "color": "#7C3AED"},
                {"trade": "Steel / Façade", "key": "steel", "man_months": trade_man_months["steel"], "color": "#64748B"},
            ],
        },
        "cost_module": {
            "total_preliminary_cost_usd": round(total_cost_usd, 0),
            "total_cost_millions": round(total_millions, 1),
            "unit_cost_usd_per_sqm": round(effective_unit_cost, 1),
            "confidence_band_pct": confidence_band_pct,
            "low_estimate_millions": round(total_millions * (1.0 - confidence_band_pct / 100.0), 1),
            "high_estimate_millions": round(total_millions * (1.0 + confidence_band_pct / 100.0), 1),
            "contingency_pct": contingency_pct,
            "categories": cost_categories,
            "cash_flow_monthly": cash_flow_monthly,
        },
        "procurement_items": procurement_items,
    }
    if earned_progress_pct is not None:
        result["earned_progress_pct"] = earned_progress_pct
        result["schedule_source"] = "task_editor"
    return result


def evaluate_estimation_snapshot(
    base_estimation: dict[str, Any],
    *,
    as_of_month: int | None = None,
    gfa_sqm: float = 62000.0,
) -> dict[str, Any]:
    """Evaluates dynamic progress KPIs, S-Curve 'Today' split, and procurement statuses at `as_of_month`."""
    est = deepcopy(base_estimation)
    eff_dur = int(est["effective_duration_months"])
    active_month = max(1, min(eff_dur, as_of_month or int(est["default_as_of_month"])))
    months_meta = est["available_months"]
    today_meta = months_meta[active_month - 1]
    has_reported = bool(est.get("has_reported_progress")) and est.get("earned_progress_pct") is not None

    scurve_series: list[dict[str, Any]] = []
    for pt in est["scurve_points"]:
        m_idx = int(pt["month_index"])
        row = dict(pt)
        if has_reported:
            row["actual_pct"] = pt["projected_pct"] if m_idx <= active_month else None
        else:
            row["actual_pct"] = None
        scurve_series.append(row)

    current_pt = scurve_series[active_month - 1]
    overall_progress_pct = round(float(current_pt["projected_pct"]))
    pct_diff = float(current_pt["projected_pct"]) - float(current_pt["planned_pct"])
    schedule_variance_days = round((pct_diff / 100.0) * (eff_dur * 30.4) * 0.35)

    t_now = active_month / max(1, eff_dur)
    work_packages: list[dict[str, Any]] = []
    for wp in est["work_packages_template"]:
        s_n, e_n = float(wp["start_norm"]), float(wp["end_norm"])
        if t_now <= s_n:
            pct = 0
        elif t_now >= e_n:
            pct = 100
        else:
            raw_ratio = (t_now - s_n) / max(0.01, e_n - s_n)
            pct = min(99, max(2, round(raw_ratio * 100)))
        s_m = max(1, min(eff_dur, round(s_n * eff_dur) + 1))
        e_m = max(s_m, min(eff_dur, round(e_n * eff_dur)))
        work_packages.append(
            {
                "name": wp["name"],
                "phase": wp["phase"],
                "completion_pct": pct,
                "window_label": f"{months_meta[s_m - 1]['short_label']} – {months_meta[e_m - 1]['short_label']}",
                "color": wp["color"],
            }
        )

    proc_enriched: list[dict[str, Any]] = []
    for item in est.get("procurement_items", []):
        row = dict(item)
        if active_month >= int(item["on_site_month_index"]):
            row["status"] = "Delivered on Site"
        elif active_month >= int(item["order_by_month_index"]):
            row["status"] = "PO Released / Fabrication"
        elif active_month >= int(item["order_by_month_index"]) - 2:
            row["status"] = "Action Required — Tender Award"
        else:
            row["status"] = "Scheduled"
        proc_enriched.append(row)

    cost_mod = est["cost_module"]
    equip_mod = est["equipment_module"]
    man_mod = est["manpower_module"]

    kpis = {
        "overall_progress_pct": overall_progress_pct,
        "planned_progress_pct": round(float(current_pt["planned_pct"]), 1),
        "schedule_variance_days": schedule_variance_days,
        "equipment_utilization_pct": equip_mod["average_utilization_pct"],
        "peak_workers": man_mod["peak_workers"],
        "preliminary_cost_millions": cost_mod["total_cost_millions"],
        "preliminary_cost_usd": cost_mod["total_preliminary_cost_usd"],
        "confidence_band_pct": cost_mod["confidence_band_pct"],
        "unit_cost_usd_per_sqm": cost_mod["unit_cost_usd_per_sqm"],
    }

    schedule_module = {
        "today_month_index": active_month,
        "today_month_label": today_meta["short_label"],
        "today_full_label": today_meta["full_label"],
        "scurve": scurve_series,
        "phases": est["phases_timeline"],
        "work_packages": work_packages,
    }

    tc_item = equip_mod["items"][0]
    construction_ops_module = {
        "typical_slab_cycle_days": round(max(4.0, min(8.0, 5.0 * (24.0 / max(12, eff_dur)))), 1),
        "monthly_concrete_target_m3": round(
            (gfa_sqm * float(CALIBRATION_DEFAULTS["concrete_intensity_m3_per_sqm"])) / max(6, eff_dur * 0.65)
        ),
        "crane_hook_hours_per_month": tc_item["quantity"] * int(CALIBRATION_DEFAULTS["crane_hook_hours_per_month"]),
        "safe_manhours_target": man_mod["total_man_months"] * int(CALIBRATION_DEFAULTS["safe_manhours_per_man_month"]),
        "field_priorities": [
            f"Maintain {tc_item['quantity']}x Tower Crane hook allocation ({tc_item['utilization_pct']}% utilization) between Core Jumpform and Rebar cages.",
            f"Operate {equip_mod['site_logistics']['recommended_site_office_sqm']} m² Site Office & {equip_mod['site_logistics']['worker_welfare_canteen_sqm']} m² welfare zone for {man_mod['peak_workers']} peak workforce.",
            "Enforce weekly BIM 4D look-ahead coordination across CSA and MEP riser rough-in teams.",
        ],
    }

    return {
        "as_of_month": active_month,
        "kpis": kpis,
        "schedule_module": schedule_module,
        "equipment_module": equip_mod,
        "manpower_module": man_mod,
        "cost_module": cost_mod,
        "procurement_module": {
            "lead_time_schedule": proc_enriched,
            "progress_claims_monthly": cost_mod["cash_flow_monthly"],
            "retention_pct": float(CALIBRATION_DEFAULTS["progress_retention_pct"]),
        },
        "construction_ops_module": construction_ops_module,
    }
