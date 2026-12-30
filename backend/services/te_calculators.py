"""Detailed T&E (Preliminaries) engineering calculators matching workbook logic.

Implements exact, deterministic calculators for multi-line T&E schedules that cannot
be expressed as a single scalar BOQ expression:
  - A-6 Fix & Mobile Scaffolds (Nbay/Nlift BOM, phase bell-curve utilization, Rent vs Buyback)
  - A-9 Power Supply (day/night kVA load groups, PF/LF tariff, PLN vs Genset option) & Fuel
  - A-10 Water Supply & Temporary Plumbing (site/office/construction demand, waste %, piping)
  - A-7 Machinery & Cranes (Tower/Crawler/Mobile crane cost build-ups)
  - B-1 Staff Allocation, Allowances/BPJS, Daily Workers & Expat (Japan/International)
  - B-3 IT Expenses (Infrastructure, Hardware, IT Usage, role-matched Software licenses)
  - Bundle orchestrator emitting Planie BOQItemInput rows across A-1..A-17, C-1..C-7, B-1..B-10

All unit rates, tariffs, and salary scales are caller-supplied inputs (zero confidential
internal prices are hardcoded in this module).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_UP
import math
from typing import Any

from backend.schemas import BOQItemInput


def excel_roundup(val: float, ndigits: int = 0) -> float:
    """Excel-compatible ROUNDUP (away from zero)."""
    if not math.isfinite(val) or val == 0.0:
        return 0.0
    dec = Decimal(str(val))
    quant = Decimal(1).scaleb(-ndigits)
    return float(dec.quantize(quant, rounding=ROUND_UP))


def _fx_rate(currency: str, outline: dict[str, Any]) -> float:
    cur = (currency or "IDR").upper()
    if cur == "IDR":
        return 1.0
    if cur == "USD":
        return float(outline.get("fx_usd_idr") or 16000.0)
    if cur == "JPY":
        return float(outline.get("fx_jpy_idr") or 105.0)
    if cur == "SGD":
        return float(outline.get("fx_sgd_idr") or 11900.0)
    if cur == "EUR":
        return float(outline.get("fx_eur_idr") or 17500.0)
    return float(outline.get("fx_usd_idr") or 16000.0)


# ---------------------------------------------------------------------------
# 1. A-6 Fix & Mobile Scaffolds
# ---------------------------------------------------------------------------

FIX_SCAFFOLD_ELEMENTS: tuple[tuple[str, str], ...] = (
    ("vertical_frame", "pc"),
    ("cross_bracing", "pc"),
    ("joint_pin", "pc"),
    ("jack_base", "pc"),
    ("cat_walk", "pc"),
    ("fix_clamp", "pc"),
    ("swivel_clamp", "pc"),
    ("access_ladder", "pc"),
    ("steel_pipe_6m", "pc"),
    ("wall_ties", "point"),
    ("guard_rail", "m"),
    ("toe_board", "m"),
    ("safety_net", "m2"),
    ("base_plate", "pc"),
)

MOBILE_SCAFFOLD_ELEMENTS: tuple[tuple[str, str], ...] = (
    ("vertical_frame", "pc"),
    ("cross_bracing", "pc"),
    ("joint_pin", "pc"),
    ("lockable_swivel", "pc"),
    ("cat_walk", "pc"),
    ("adjustable_level", "pc"),
    ("bracing", "pc"),
    ("access_ladder", "pc"),
    ("steel_pipe_6m", "pc"),
    ("wall_ties", "point"),
    ("guard_rail", "m"),
    ("toe_board", "m"),
    ("safety_net", "m2"),
    ("safety_pin", "pc"),
)


def scaffold_phase_monthly_utilization(
    month_index: int,
    start_month: float,
    end_month: float,
) -> float:
    """Exact workbook ramp-up/peak/ramp-down utilization factor for month_index."""
    if month_index < start_month or month_index > end_month:
        return 0.0
    span = end_month - start_month + 1.0
    if span <= 2.0:
        return 1.0
    idx = month_index - start_month + 1.0
    peak_dur = excel_roundup(span / 2.0, 0)
    ramp_up = excel_roundup((span - peak_dur) / 2.0, 0)
    if idx <= ramp_up:
        return 0.30 + 0.30 * (idx - 1.0) / max(1.0, ramp_up - 1.0)
    if idx <= ramp_up + peak_dur:
        return 1.0
    ramp_down = max(1.0, span - peak_dur - ramp_up)
    return 1.0 - 0.60 * (idx - ramp_up - peak_dur) / ramp_down


def _fix_phase_base_bom(
    height_m: float,
    length_m: float,
    working_platform: float,
    ladder_set: float,
    bay_h: float,
    bay_l: float,
) -> dict[str, float]:
    if (height_m + length_m + working_platform + ladder_set) == 0.0:
        return {k: 0.0 for k, _ in FIX_SCAFFOLD_ELEMENTS}
    nbay = excel_roundup(length_m / bay_l, 0) if bay_l > 0 else 0.0
    nlift = excel_roundup(height_m / bay_h, 0) if bay_h > 0 else 0.0
    clamp_qty = excel_roundup(2.0 * excel_roundup(2.0 * length_m / 6.0, 0) * 1.05, 0)
    return {
        "vertical_frame": (nbay + 1.0) * nlift,
        "cross_bracing": 2.0 * nbay * nlift,
        "joint_pin": 2.0 * (nbay + 1.0) * max(0.0, nlift - 1.0),
        "jack_base": 2.0 * (nbay + 1.0),
        "cat_walk": nbay * nlift,
        "fix_clamp": clamp_qty,
        "swivel_clamp": clamp_qty,
        "access_ladder": max(1.0, working_platform, ladder_set),
        "steel_pipe_6m": excel_roundup(2.0 * length_m / 6.0, 0),
        "wall_ties": excel_roundup(length_m / 4.0, 0) * excel_roundup(height_m / 4.0, 0),
        "guard_rail": 2.0 * length_m,
        "toe_board": length_m,
        "safety_net": length_m * height_m,
        "base_plate": excel_roundup((length_m / bay_l) * 4.0 + 2.0, 0) if bay_l > 0 else 0.0,
    }


def _mobile_phase_base_bom(
    num_towers: float,
    height_m: float,
    length_m: float,
    working_platform: float,
    ladder_set: float,
    bay_h: float,
    bay_l: float,
) -> dict[str, float]:
    if num_towers <= 0.0:
        return {k: 0.0 for k, _ in MOBILE_SCAFFOLD_ELEMENTS}
    nlift = excel_roundup(height_m / bay_h, 0) if bay_h > 0 else 0.0
    nbay = excel_roundup(length_m / bay_l, 0) if bay_l > 0 else 0.0
    return {
        "vertical_frame": 2.0 * nlift * num_towers,
        "cross_bracing": 2.0 * nlift * num_towers,
        "joint_pin": 0.0 if nlift == 0.0 else 2.0 * (nlift - 1.0),
        "lockable_swivel": 4.0 * num_towers,
        "cat_walk": nbay * nlift * num_towers,
        "adjustable_level": 4.0 * num_towers,
        "bracing": 2.0 * nlift * num_towers,
        "access_ladder": max(1.0, working_platform, ladder_set) * num_towers,
        "steel_pipe_6m": excel_roundup(2.0 * length_m / 6.0, 0) * num_towers,
        "wall_ties": excel_roundup(length_m / 4.0, 0) * excel_roundup(height_m / 4.0, 0) * num_towers,
        "guard_rail": 2.0 * length_m * num_towers,
        "toe_board": length_m * num_towers,
        "safety_net": length_m * height_m * num_towers,
        "safety_pin": 4.0 * num_towers,
    }


def _phase_month_axis(outline: dict[str, Any], max_month_override: int | None = None) -> list[int]:
    dur = int(excel_roundup(float(outline.get("duration_months") or 16.0), 0))
    precon = int(excel_roundup(float(outline.get("precon_months") or 3.0), 0))
    upper = max(dur, max_month_override or dur, 22)
    return list(range(-precon, 0)) + list(range(1, upper + 1))


def _phase_window(outline: dict[str, Any], phase_key: str) -> tuple[float, float]:
    return (
        float(outline.get(f"{phase_key}_start_month") or 1.0),
        float(outline.get(f"{phase_key}_end_month") or 1.0),
    )


def calc_scaffold_bom(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute Fix & Mobile scaffold element quantities and costs from phase dimensions."""
    bay_h = float(config.get("bay_height_m", 1.7))
    bay_l = float(config.get("bay_length_m", 1.829))
    months = _phase_month_axis(outline, config.get("max_month"))

    fix_cfg = config.get("fix") or {}
    fix_scheme = str(fix_cfg.get("scheme", "Rent"))
    fix_buyback_pct = float(fix_cfg.get("buyback_rate_pct", 40.0)) / 100.0
    fix_rates = fix_cfg.get("rates") or {}  # {key: {rent: ..., buy: ...}}
    fix_phases = fix_cfg.get("phases") or {}

    fix_totals: dict[str, float] = {k: 0.0 for k, _ in FIX_SCAFFOLD_ELEMENTS}
    for ph_name, ph_in in fix_phases.items():
        if not ph_in:
            continue
        p_key = str(ph_in.get("phase_window", ph_name))
        s_m, e_m = _phase_window(outline, p_key)
        # Optional explicit utilization sum override for non-standard month grids
        if "util_sum_override" in ph_in:
            util_sum = float(ph_in["util_sum_override"])
        else:
            util_sum = sum(scaffold_phase_monthly_utilization(m, s_m, e_m) for m in months)
        bom = _fix_phase_base_bom(
            float(ph_in.get("height_m") or 0.0),
            float(ph_in.get("length_m") or 0.0),
            float(ph_in.get("working_platform") or 0.0),
            float(ph_in.get("ladder_set") or 0.0),
            bay_h,
            bay_l,
        )
        for k in fix_totals:
            fix_totals[k] += bom[k] * util_sum

    fix_lines: list[dict[str, Any]] = []
    fix_material_cost = 0.0
    for key, unit in FIX_SCAFFOLD_ELEMENTS:
        qty = fix_totals[key]
        r_info = fix_rates.get(key) or {}
        rent_p = float(r_info.get("rent") or 0.0)
        buy_p = float(r_info.get("buy") or 0.0)
        buy_net = buy_p * (1.0 - fix_buyback_pct)
        unit_cost = buy_net if fix_scheme.lower() == "buy" else rent_p
        total = qty * unit_cost
        fix_material_cost += total
        fix_lines.append(
            {
                "element": key,
                "unit": unit,
                "qty": qty,
                "unit_rate_idr": unit_cost,
                "total_idr": total,
            }
        )

    fix_mob = float(fix_cfg.get("mob_demob_idr") or 0.0)
    fix_total_cost = fix_material_cost + fix_mob

    mob_cfg = config.get("mobile") or {}
    mob_scheme = str(mob_cfg.get("scheme", "Rent"))
    mob_buyback_pct = float(mob_cfg.get("buyback_rate_pct", 25.0)) / 100.0
    mob_rates = mob_cfg.get("rates") or {}
    mob_phases = mob_cfg.get("phases") or {}

    mob_totals: dict[str, float] = {k: 0.0 for k, _ in MOBILE_SCAFFOLD_ELEMENTS}
    for ph_name, ph_in in mob_phases.items():
        if not ph_in:
            continue
        p_key = str(ph_in.get("phase_window", ph_name))
        s_m, e_m = _phase_window(outline, p_key)
        if "util_sum_override" in ph_in:
            util_sum = float(ph_in["util_sum_override"])
        else:
            util_sum = sum(scaffold_phase_monthly_utilization(m, s_m, e_m) for m in months)
        bom = _mobile_phase_base_bom(
            float(ph_in.get("num_towers") or 0.0),
            float(ph_in.get("height_m") or 0.0),
            float(ph_in.get("length_m") or 0.0),
            float(ph_in.get("working_platform") or 0.0),
            float(ph_in.get("ladder_set") or 0.0),
            bay_h,
            bay_l,
        )
        for k in mob_totals:
            mob_totals[k] += bom[k] * util_sum

    mob_lines: list[dict[str, Any]] = []
    mob_material_cost = 0.0
    for key, unit in MOBILE_SCAFFOLD_ELEMENTS:
        qty = mob_totals[key]
        r_info = mob_rates.get(key) or {}
        rent_p = float(r_info.get("rent") or 0.0)
        buy_p = float(r_info.get("buy") or 0.0)
        buy_net = buy_p * (1.0 - mob_buyback_pct)
        unit_cost = buy_net if mob_scheme.lower() == "buy" else rent_p
        total = qty * unit_cost
        mob_material_cost += total
        mob_lines.append(
            {
                "element": key,
                "unit": unit,
                "qty": qty,
                "unit_rate_idr": unit_cost,
                "total_idr": total,
            }
        )

    mob_mob = float(mob_cfg.get("mob_demob_idr") or 0.0)
    mob_total_cost = mob_material_cost + mob_mob

    contingency_mult = float(config.get("contingency_multiplier", 1.2))
    manpower_cost = float(config.get("scaffolder_manpower_idr") or 0.0)
    alt_factor = float(config.get("alternative_factor", 0.6))

    primary_total = (fix_total_cost + mob_total_cost) * contingency_mult + manpower_cost
    alternative_total = primary_total * alt_factor

    return {
        "fix_lines": fix_lines,
        "fix_material_idr": fix_material_cost,
        "fix_total_idr": fix_total_cost,
        "mobile_lines": mob_lines,
        "mobile_material_idr": mob_material_cost,
        "mobile_total_idr": mob_total_cost,
        "manpower_idr": manpower_cost,
        "primary_total_idr": primary_total,
        "alternative_total_idr": alternative_total,
    }


# ---------------------------------------------------------------------------
# 2. A-9 Power Supply & Fuel Consumption
# ---------------------------------------------------------------------------

def calc_fuel_consumption(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute monthly and total liters/cost for Genset, Crane, and Operational Cars."""
    items = config.get("items") or []
    totals_by_cat: dict[str, dict[str, float]] = {
        "genset": {"liters": 0.0, "cost_idr": 0.0},
        "crane": {"liters": 0.0, "cost_idr": 0.0},
        "car": {"liters": 0.0, "cost_idr": 0.0},
    }
    prices = config.get("fuel_prices_idr") or {}
    lines: list[dict[str, Any]] = []

    for it in items:
        cat = str(it.get("category") or "crane").lower()
        if cat not in totals_by_cat:
            totals_by_cat[cat] = {"liters": 0.0, "cost_idr": 0.0}
        fuel_per_hr = float(it.get("fuel_liters_per_hr") or 0.0)
        hrs_per_day = float(it.get("hours_per_day") or 0.0)
        days_per_mth = float(it.get("days_per_month") or 0.0)
        eff = float(it.get("effectiveness", 1.0))
        monthly_burn = fuel_per_hr * hrs_per_day * days_per_mth * eff
        unit_months = float(it.get("unit_months") or 0.0)
        if not unit_months and isinstance(it.get("monthly_units"), list):
            unit_months = sum(float(x or 0.0) for x in it["monthly_units"])
        liters = unit_months * monthly_burn
        price = float(it.get("fuel_price_idr") if it.get("fuel_price_idr") is not None else prices.get(cat, 0.0))
        cost = liters * price
        totals_by_cat[cat]["liters"] += liters
        totals_by_cat[cat]["cost_idr"] += cost
        lines.append({"name": it.get("name", cat), "category": cat, "liters": liters, "cost_idr": cost})

    total_liters = sum(v["liters"] for v in totals_by_cat.values())
    total_cost = sum(v["cost_idr"] for v in totals_by_cat.values())
    return {
        "by_category": totals_by_cat,
        "lines": lines,
        "total_liters": total_liters,
        "total_cost_idr": total_cost,
    }


def _gfa_tiered_cost(gfa_sqm: float, tiers: dict[str, float]) -> float:
    if gfa_sqm <= 0:
        return 0.0
    if gfa_sqm <= 5000:
        return float(tiers.get("le_5000") or 0.0)
    if gfa_sqm <= 10000:
        return float(tiers.get("le_10000") or 0.0)
    if gfa_sqm <= 20000:
        return float(tiers.get("le_20000") or 0.0)
    return float(tiers.get("gt_20000") or 0.0)


def calc_power_supply(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute monthly kVA, kWh, PLN vs Genset energy cost, and A-9 ancillary electrical items."""
    dur_m = int(excel_roundup(float(outline.get("duration_months") or 16.0), 0))
    gfa = float(outline.get("gfa_sqm") or 0.0)
    staff_hc = float(config.get("staff_headcount") or 0.0)
    pf = float(config.get("power_factor", 0.9))
    lf = float(config.get("load_factor", 0.6))
    tariff = float(config.get("tariff_idr_per_kwh") or 0.0)
    # Workbook J145 multiplies monthly kWh (which already includes PF) by PF*LF*tariff
    pf_charge_mult = pf if bool(config.get("excel_double_pf", True)) else 1.0

    heavy = config.get("heavy_equipment") or []
    office = config.get("site_office") or []
    activities = config.get("construction_activities") or []

    def _max_hrs(rows: list[dict[str, Any]], key: str) -> float:
        return max([float(r.get(key) or 0.0) for r in rows] or [0.0])

    h_day_a = float(config["heavy_hours_day"]) if config.get("heavy_hours_day") is not None else _max_hrs(heavy, "hours_day")
    h_night_a = float(config["heavy_hours_night"]) if config.get("heavy_hours_night") is not None else _max_hrs(heavy, "hours_night")
    d_a = float(config["heavy_days_month"]) if config.get("heavy_days_month") is not None else _max_hrs(heavy, "days_month")

    h_day_b = float(config["office_hours_day"]) if config.get("office_hours_day") is not None else _max_hrs(office, "hours_day")
    h_night_b = float(config["office_hours_night"]) if config.get("office_hours_night") is not None else _max_hrs(office, "hours_night")
    d_b = float(config["office_days_month"]) if config.get("office_days_month") is not None else _max_hrs(office, "days_month")

    h_day_c = float(config["activity_hours_day"]) if config.get("activity_hours_day") is not None else _max_hrs(activities, "hours_day")
    h_night_c = float(config["activity_hours_night"]) if config.get("activity_hours_night") is not None else _max_hrs(activities, "hours_night")
    d_c = float(config["activity_days_month"]) if config.get("activity_days_month") is not None else _max_hrs(activities, "days_month")

    monthly_rows: list[dict[str, Any]] = []
    total_kwh = 0.0
    total_energy_charge_idr = 0.0
    peak_kva_day = 0.0
    peak_kva_night = 0.0

    for m in range(1, dur_m + 1):
        # Group A: Heavy equipment (fuel_powered items zeroed out in electrical load)
        kva_a_day = 0.0
        kva_a_night = 0.0
        for row in heavy:
            if row.get("fuel_powered"):
                continue
            cap_kva = float(row.get("kva") or 0.0)
            m_arr = row.get("monthly_units") or []
            u_m = float(m_arr[m - 1]) if (m - 1) < len(m_arr) else float(row.get("default_units") or 0.0)
            kva_a_day += u_m * cap_kva
            kva_a_night += u_m * cap_kva

        # Group B: Site office appliances
        kva_b_day = 0.0
        kva_b_night = 0.0
        for row in office:
            cap_kva = float(row.get("kva") or 0.0)
            if "staff_ratio" in row and staff_hc > 0:
                qty = float(round(staff_hc * float(row["staff_ratio"])))
            else:
                qty = float(row.get("qty") or 0.0)
            day_v = qty * cap_kva
            night_v = day_v * float(row.get("night_ratio", 0.5))
            kva_b_day += day_v
            kva_b_night += night_v

        # Group C: Construction activities
        kva_c_day = 0.0
        kva_c_night = 0.0
        for row in activities:
            ph = str(row.get("phase") or "superstructure")
            s_m, e_m = _phase_window(outline, ph)
            if m < s_m or m > e_m:
                continue
            cap_kva = float(row.get("kva") or 0.0)
            step = float(row.get("gfa_step_m2") or 0.0)
            if step > 0 and gfa > 0:
                qty = max(1.0, excel_roundup(gfa / step, 0))
            else:
                qty = float(row.get("qty") or 0.0)
            kva_c_day += qty * cap_kva * float(row.get("day_ratio", 1.0))
            kva_c_night += qty * cap_kva * float(row.get("night_ratio", 1.0))

        day_kva = kva_a_day + kva_b_day + kva_c_day
        night_kva = kva_a_night + kva_b_night + kva_c_night
        peak_kva_day = max(peak_kva_day, day_kva)
        peak_kva_night = max(peak_kva_night, night_kva)

        kwh_a = (kva_a_day * h_day_a * d_a + kva_a_night * h_night_a * d_a) * pf
        kwh_b = (kva_b_day * h_day_b * d_b + kva_b_night * h_night_b * d_b) * pf
        kwh_c = (kva_c_day * h_day_c * d_c + kva_c_night * h_night_c * d_c) * pf
        m_kwh = kwh_a + kwh_b + kwh_c
        m_charge = m_kwh * pf_charge_mult * lf * tariff
        total_kwh += m_kwh
        total_energy_charge_idr += m_charge
        monthly_rows.append(
            {
                "month": m,
                "day_kva": round(day_kva, 3),
                "night_kva": round(night_kva, 3),
                "kwh": round(m_kwh, 2),
                "charge_idr": m_charge,
            }
        )

    pln_connection_idr = float(config.get("pln_connection_fee_idr") or 0.0)
    install_material_idr = float(config.get("installation_material_idr") or 0.0)
    lighting_cost_idr = float(config.get("lighting_cost_idr") or 0.0)
    panel_tiers = config.get("panel_tiers") or {}
    main_panel_idr = _gfa_tiered_cost(gfa, panel_tiers.get("main_panel") or {}) or float(config.get("main_panel_idr") or 0.0)
    db_panel_idr = _gfa_tiered_cost(gfa, panel_tiers.get("db_panel") or {}) or float(config.get("db_panel_idr") or 0.0)
    pole_idr = _gfa_tiered_cost(gfa, panel_tiers.get("pole") or {}) or float(config.get("pole_idr") or 0.0)
    ancillary_idr = float(config.get("ancillary_electrical_idr") or 0.0)

    fuel_res = calc_fuel_consumption(config.get("fuel") or {}, outline)
    option_mode = str(outline.get("power_supply_option") or config.get("power_supply_option") or "pln").lower()

    pln_power_total = pln_connection_idr + install_material_idr + total_energy_charge_idr
    fixed_site_elec = lighting_cost_idr + main_panel_idr + db_panel_idr + pole_idr + ancillary_idr
    option1_pln_total = fuel_res["total_cost_idr"] + pln_power_total + fixed_site_elec

    genset_fuel_extra_idr = float(config.get("option2_genset_fuel_idr") or 0.0)
    genset_rental_extra_idr = float(config.get("option2_genset_rental_idr") or 0.0)
    option2_genset_total = fuel_res["total_cost_idr"] + genset_fuel_extra_idr + genset_rental_extra_idr + fixed_site_elec

    selected_total = option2_genset_total if option_mode == "genset" else option1_pln_total

    return {
        "peak_kva_day": round(peak_kva_day, 2),
        "peak_kva_night": round(peak_kva_night, 2),
        "total_kwh": round(total_kwh, 2),
        "pln_connection_fee_idr": pln_connection_idr,
        "pln_monthly_charge_idr": total_energy_charge_idr,
        "fuel_summary": fuel_res,
        "fixed_site_electrical_idr": fixed_site_elec + install_material_idr,
        "option1_pln_total_idr": option1_pln_total,
        "option2_genset_total_idr": option2_genset_total,
        "selected_option": option_mode,
        "selected_total_idr": selected_total,
        "monthly": monthly_rows,
    }


# ---------------------------------------------------------------------------
# 3. A-10 Water Supply & Plumbing
# ---------------------------------------------------------------------------

def calc_water_supply(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute monthly m3 water demand, tariff + waste-water charge, connection & plumbing."""
    dur_m = int(excel_roundup(float(outline.get("duration_months") or 16.0), 0))
    gfa = float(outline.get("gfa_sqm") or 0.0)

    site_days = float(config.get("site_days_per_month", 22.0))
    office_days = float(config.get("office_days_per_month", 22.0))
    act_days = float(config.get("activity_days_per_month", 30.0))
    price_per_m3 = float(config.get("price_per_m3_idr") or 0.0)
    waste_pct = float(config.get("waste_water_pct", 10.0)) / 100.0
    conn_fee = float(config.get("initial_connection_fee_idr") or 0.0)

    site_items = config.get("site_items") or []
    office_items = config.get("office_items") or []
    act_items = config.get("activity_items") or []

    site_daily = sum(float(r.get("m3_per_day") or 0.0) * float(r.get("qty") or 0.0) for r in site_items)
    office_daily = sum(float(r.get("m3_per_day") or 0.0) * float(r.get("qty") or 0.0) for r in office_items)

    total_m3 = 0.0
    monthly_charge_idr = 0.0
    for m in range(1, dur_m + 1):
        act_daily = 0.0
        for row in act_items:
            ph = str(row.get("phase") or "superstructure")
            s_m, e_m = _phase_window(outline, ph)
            if m < s_m or m > e_m:
                continue
            m3d = float(row.get("m3_per_day") or 0.0)
            step = float(row.get("gfa_step_m2") or 0.0)
            qty = max(1.0, excel_roundup(gfa / step, 0)) if (step > 0 and gfa > 0) else float(row.get("qty") or 0.0)
            act_daily += m3d * qty

        m_m3 = site_daily * site_days + office_daily * office_days + act_daily * act_days
        m_water_fee = m_m3 * price_per_m3
        m_waste = m_water_fee * waste_pct
        total_m3 += m_m3
        monthly_charge_idr += m_water_fee + m_waste

    # Plumbing sections (Site, Main Office, Subcon, Worker) + Storage/Pumps
    plumbing_cost_idr = 0.0
    plumbing_sections = config.get("plumbing_sections") or []
    for sec in plumbing_sections:
        pipe_sub = float(sec.get("pipe_subtotal_idr") or 0.0)
        acc_pct = float(sec.get("accessories_pct", 20.0)) / 100.0
        acc = pipe_sub * acc_pct
        valves_install = float(sec.get("valves_and_install_idr") or 0.0)
        plumbing_cost_idr += pipe_sub + acc + valves_install

    storage_pump_idr = float(config.get("storage_and_pumps_idr") or 0.0)
    total_cost_idr = conn_fee + monthly_charge_idr + plumbing_cost_idr + storage_pump_idr

    return {
        "total_m3": round(total_m3, 2),
        "connection_fee_idr": conn_fee,
        "monthly_charge_idr": monthly_charge_idr,
        "plumbing_idr": plumbing_cost_idr,
        "storage_and_pumps_idr": storage_pump_idr,
        "total_cost_idr": total_cost_idr,
    }


# ---------------------------------------------------------------------------
# 4. A-7 Machinery & Cranes
# ---------------------------------------------------------------------------

def calc_machinery_cranes(config: dict[str, Any]) -> dict[str, Any]:
    """Compute Tower/Crawler/Mobile Crane packages plus general equipment unit-months."""
    crane_lines: list[dict[str, Any]] = []
    cranes_primary = 0.0
    cranes_alt = 0.0

    for tc in config.get("tower_cranes") or []:
        dur = float(tc.get("duration_months") or 0.0)
        if dur <= 0:
            continue
        discount = float(tc.get("discount_factor", 0.95))
        lump = (
            float(tc.get("foundation_idr") or 0.0)
            + float(tc.get("mob_demob_idr") or 0.0)
            + float(tc.get("erection_idr") or 0.0)
            + float(tc.get("dismantle_idr") or 0.0)
            + float(tc.get("erection_crane_idr") or 0.0)
            + float(tc.get("dismantle_crane_idr") or 0.0)
            + float(tc.get("tie_in_qty") or 0.0) * float(tc.get("tie_in_rate_idr") or 0.0)
        )
        monthly = dur * (
            float(tc.get("rental_per_month_idr") or 0.0)
            + float(tc.get("permit_per_month_idr") or 0.0)
            + float(tc.get("operator_per_month_idr") or 0.0)
            + float(tc.get("insurance_per_month_idr") or 0.0)
            + float(tc.get("maintenance_per_month_idr") or 0.0)
        )
        tot = (lump + monthly) * discount
        is_alt = bool(tc.get("is_alternative"))
        if is_alt:
            cranes_alt += tot
        else:
            cranes_primary += tot
        crane_lines.append({"name": tc.get("name", "Tower Crane"), "duration_months": dur, "total_idr": tot, "is_alternative": is_alt})

    for mc in config.get("mobile_and_crawler_cranes") or []:
        dur = float(mc.get("duration_months") or 0.0)
        if dur <= 0:
            continue
        lump = float(mc.get("mob_demob_idr") or 0.0) + float(mc.get("erection_idr") or 0.0) + float(mc.get("dismantle_idr") or 0.0)
        monthly = dur * (
            float(mc.get("rental_per_month_idr") or 0.0)
            + float(mc.get("operator_per_month_idr") or 0.0)
            + float(mc.get("accommodation_per_month_idr") or 0.0)
            + float(mc.get("overtime_per_month_idr") or 0.0)
            + float(mc.get("permit_per_month_idr") or 0.0)
        )
        tot = lump + monthly
        is_alt = bool(mc.get("is_alternative"))
        if is_alt:
            cranes_alt += tot
        else:
            cranes_primary += tot
        crane_lines.append({"name": mc.get("name", "Crane"), "duration_months": dur, "total_idr": tot, "is_alternative": is_alt})

    general_total = 0.0
    for eq in config.get("general_equipment") or []:
        um = float(eq.get("unit_months") or 0.0)
        rate = float(eq.get("rate_per_unit_month_idr") or 0.0)
        general_total += um * rate

    primary_total = cranes_primary + general_total
    alternative_total = (cranes_alt if cranes_alt > 0 else cranes_primary) + general_total
    return {
        "crane_lines": crane_lines,
        "cranes_primary_idr": cranes_primary,
        "general_equipment_idr": general_total,
        "primary_total_idr": primary_total,
        "alternative_total_idr": alternative_total,
    }


# ---------------------------------------------------------------------------
# 5. B-1 Staff Allocation, Daily Workers, Expat & B-3 IT Expenses
# ---------------------------------------------------------------------------

def _eval_staff_group(
    positions: list[dict[str, Any]],
    allowances_cfg: dict[str, Any],
    *,
    use_optimized: bool = False,
) -> dict[str, Any]:
    base_salary_idr = 0.0
    one_month_expense_idr = 0.0
    total_headcount = 0.0
    total_man_months = 0.0

    pm_allow_rate = float(allowances_cfg.get("pm_allowance_idr") or 0.0)
    transport_rate = float(allowances_cfg.get("transport_allowance_idr") or 0.0)
    out_of_city_rate = float(allowances_cfg.get("out_of_city_allowance_idr") or 0.0)
    ot_rate = float(allowances_cfg.get("overtime_holiday_allowance_idr") or 0.0)
    pct_rates = allowances_cfg.get("pct_rates") or {}

    allowance_totals = {
        "pm_allowance": 0.0,
        "transport_allowance": 0.0,
        "out_of_city_allowance": 0.0,
        "overtime_holiday": 0.0,
        "bpjs_kesehatan": 0.0,
        "bpjs_jht": 0.0,
        "bpjs_pension": 0.0,
        "kecelakaan_kerja": 0.0,
        "bumida": 0.0,
        "medical": 0.0,
        "pkwt": 0.0,
        "contingency": 0.0,
    }

    for pos in positions:
        alloc = pos.get("opt_monthly") if (use_optimized and pos.get("opt_monthly") is not None) else (pos.get("monthly") or [])
        if alloc:
            mm = float(sum(float(x or 0.0) for x in alloc))
            peak = float(max(float(x or 0.0) for x in alloc))
        else:
            mm = float(pos.get("opt_man_months") if (use_optimized and pos.get("opt_man_months") is not None) else pos.get("man_months") or 0.0)
            peak = float(pos.get("opt_headcount") if (use_optimized and pos.get("opt_headcount") is not None) else pos.get("headcount") or 0.0)

        max_sal = float(pos.get("max_salary_idr") or 0.0)
        eff_rate = float(pos.get("effective_rate", 1.0))
        eff_sal = max_sal * eff_rate
        row_monthly = eff_sal * peak
        row_base = eff_sal * mm

        total_headcount += peak
        total_man_months += mm
        one_month_expense_idr += row_monthly
        base_salary_idr += row_base

        if pos.get("eligible_pm_allowance"):
            allowance_totals["pm_allowance"] += mm * pm_allow_rate
        if pos.get("eligible_transport"):
            allowance_totals["transport_allowance"] += mm * transport_rate
        if pos.get("eligible_out_of_city", mm > 0):
            allowance_totals["out_of_city_allowance"] += mm * out_of_city_rate
        if pos.get("eligible_overtime", mm > 0):
            allowance_totals["overtime_holiday"] += mm * ot_rate

        if pos.get("eligible_statutory_pct", True):
            for pk in (
                "bpjs_kesehatan",
                "bpjs_jht",
                "bpjs_pension",
                "kecelakaan_kerja",
                "bumida",
                "medical",
                "pkwt",
                "contingency",
            ):
                allowance_totals[pk] += row_base * float(pct_rates.get(pk) or 0.0)

    thr_idr = one_month_expense_idr if bool(allowances_cfg.get("include_hari_raya", True)) else 0.0
    total_idr = base_salary_idr + sum(allowance_totals.values()) + thr_idr
    return {
        "headcount": total_headcount,
        "man_months": total_man_months,
        "base_salary_idr": base_salary_idr,
        "one_month_expense_idr": one_month_expense_idr,
        "allowances_idr": allowance_totals,
        "hari_raya_idr": thr_idr,
        "total_idr": total_idr,
    }


def calc_staff_and_expenses(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute B-1 Local Staff, Daily Workers, Japan/International Expat (Primary & Optimized)."""
    positions = config.get("local_staff") or []
    allow_cfg = config.get("allowances") or {}
    daily_workers = config.get("daily_workers") or []
    expats = config.get("expat_staff") or []

    local_pri = _eval_staff_group(positions, allow_cfg, use_optimized=False)
    local_opt = _eval_staff_group(positions, allow_cfg, use_optimized=True)

    dw_pri = 0.0
    dw_opt = 0.0
    dw_mm_pri = 0.0
    dw_mm_opt = 0.0
    for dw in daily_workers:
        rate = float(dw.get("monthly_salary_idr") or 0.0) * float(dw.get("effective_rate", 1.0))
        mm_p = float(dw.get("man_months") or 0.0)
        mm_o = float(dw.get("opt_man_months") if dw.get("opt_man_months") is not None else mm_p)
        dw_pri += rate * mm_p
        dw_opt += rate * mm_o
        dw_mm_pri += mm_p
        dw_mm_opt += mm_o

    expat_pri = 0.0
    expat_opt = 0.0
    expat_mm_pri = 0.0
    expat_mm_opt = 0.0
    for ex in expats:
        cur = str(ex.get("currency") or "IDR")
        monthly_native = float(ex.get("monthly_cost_native") or 0.0)
        monthly_idr = float(ex.get("monthly_cost_idr") or (monthly_native * _fx_rate(cur, outline)))
        eff = float(ex.get("effective_rate", 1.0))
        mm_p = float(ex.get("man_months") or 0.0)
        mm_o = float(ex.get("opt_man_months") if ex.get("opt_man_months") is not None else mm_p)
        expat_pri += monthly_idr * eff * mm_p
        expat_opt += monthly_idr * eff * mm_o
        expat_mm_pri += mm_p
        expat_mm_opt += mm_o

    return {
        "local_primary": local_pri,
        "local_optimized": local_opt,
        "daily_workers_primary_idr": dw_pri,
        "daily_workers_optimized_idr": dw_opt,
        "daily_workers_man_months": dw_mm_pri,
        "expat_primary_idr": expat_pri,
        "expat_optimized_idr": expat_opt,
        "expat_man_months": expat_mm_pri,
        "b1_primary_total_idr": local_pri["total_idr"] + dw_pri + expat_pri,
        "b1_optimized_total_idr": local_opt["total_idr"] + dw_opt + expat_opt,
    }


def calc_it_expense(config: dict[str, Any], outline: dict[str, Any]) -> dict[str, Any]:
    """Compute B-3 IT Expenses: infrastructure, hardware, IT usage, role-based software, ACC."""
    dur_ceil = int(excel_roundup(float(outline.get("duration_months") or 16.0), 0))
    proj_val = float(outline.get("project_value_idr") or 0.0)
    fx_jpy = float(outline.get("fx_jpy_idr") or 105.0)
    staff_hc = float(config.get("staff_headcount") or 0.0)

    infra_idr = sum(float(x.get("qty") or 0.0) * float(x.get("unit_price_idr") or 0.0) for x in (config.get("infrastructure") or []))
    hardware_idr = sum(float(x.get("qty") or 0.0) * float(x.get("unit_price_idr") or 0.0) for x in (config.get("hardware") or []))

    it_usage_jpy = float(config.get("it_usage_jpy_per_month") or 0.0)
    it_usage_mm = float(config.get("it_usage_man_months") or (staff_hc * dur_ceil))
    it_usage_idr = it_usage_mm * it_usage_jpy * fx_jpy

    software_idr = 0.0
    for sw in config.get("software") or []:
        if sw.get("contract_threshold_idr") is not None:
            qty = float(dur_ceil) if proj_val > float(sw["contract_threshold_idr"]) else 0.0
        elif sw.get("man_months") is not None:
            qty = float(sw["man_months"])
        elif sw.get("headcount") is not None:
            qty = float(sw["headcount"]) * dur_ceil
        else:
            qty = float(dur_ceil) if sw.get("per_project") else 0.0
        rate_idr = float(sw.get("monthly_idr") if sw.get("monthly_idr") is not None else float(sw.get("monthly_jpy") or 0.0) * fx_jpy)
        software_idr += qty * rate_idr

    optional_idr = float(config.get("optional_software_idr") or 0.0)
    total_idr = infra_idr + hardware_idr + it_usage_idr + software_idr + optional_idr
    return {
        "infrastructure_idr": infra_idr,
        "hardware_idr": hardware_idr,
        "it_usage_idr": it_usage_idr,
        "software_idr": software_idr,
        "optional_software_idr": optional_idr,
        "total_cost_idr": total_idr,
    }


def evaluate_te_calculator_bundle(
    bundle: dict[str, Any],
    outline: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate all T&E detailed calculators together and emit BOQItemInput rows + summary."""
    scaff = calc_scaffold_bom(bundle.get("scaffold") or {}, outline) if bundle.get("scaffold") else None
    power = calc_power_supply(bundle.get("power") or {}, outline) if bundle.get("power") else None
    water = calc_water_supply(bundle.get("water") or {}, outline) if bundle.get("water") else None
    mach = calc_machinery_cranes(bundle.get("machinery") or {}) if bundle.get("machinery") else None
    staff = calc_staff_and_expenses(bundle.get("staff") or {}, outline) if bundle.get("staff") else None
    it_exp = calc_it_expense(bundle.get("it_expense") or {}, outline) if bundle.get("it_expense") else None

    emitted_items: list[BOQItemInput] = []

    def _emit(
        code: str,
        wbs: str,
        wp: str,
        sec: str,
        desc: str,
        qty: float,
        unit: str,
        rate_idr: float,
        opt_qty: float | None = None,
        notes: str = "",
    ) -> None:
        emitted_items.append(
            BOQItemInput(
                item_code=code,
                wbs_code=wbs,
                work_package=wp,  # type: ignore[arg-type]
                section_code=sec,
                description=desc,
                manual_quantity=round(qty, 4),
                unit=unit,
                currency="IDR",
                unit_rate_native=round(rate_idr, 4),
                opt_quantity=round(opt_qty, 4) if opt_qty is not None else None,
                notes=notes,
            )
        )

    if scaff:
        _emit(
            "TE-A6-SCAF",
            "A.6",
            "Prelim: Temp. Works",
            "A-6",
            "Scaffolding (Fix + Mobile BOM + Scaffolder Manpower)",
            1.0,
            "LS",
            scaff["primary_total_idr"],
            opt_qty=round(scaff["alternative_total_idr"] / scaff["primary_total_idr"], 6)
            if scaff["primary_total_idr"] > 0
            else None,
            notes="Computed by T&E Scaffold BOM Calculator",
        )
    if mach:
        _emit(
            "TE-A7-MACH",
            "A.7",
            "Prelim: Temp. Works",
            "A-7",
            "Machinery & Cranes (Tower / Mobile / General Equipment)",
            1.0,
            "LS",
            mach["primary_total_idr"],
            opt_qty=round(mach["alternative_total_idr"] / mach["primary_total_idr"], 6)
            if mach["primary_total_idr"] > 0
            else None,
            notes="Computed by T&E Machinery & Cranes Calculator",
        )
    if power:
        _emit(
            "TE-A9-PWR",
            "A.9",
            "Prelim: Temp. Works",
            "A-9",
            f"Power Supply & Fuel ({power['selected_option'].upper()})",
            1.0,
            "LS",
            power["selected_total_idr"],
            notes=f"Peak kVA Day={power['peak_kva_day']}, kWh={power['total_kwh']}",
        )
    if water:
        _emit(
            "TE-A10-WTR",
            "A.10",
            "Prelim: Temp. Works",
            "A-10",
            "Water Supply, Waste Charge & Temp. Plumbing",
            1.0,
            "LS",
            water["total_cost_idr"],
            notes=f"Total Water={water['total_m3']} m3",
        )
    if staff:
        _emit(
            "TE-B1-STAFF",
            "B.1",
            "Prelim: Site Expenses",
            "B-1",
            "Staff Salaries, Allowances/BPJS, Daily Workers & Expat",
            1.0,
            "LS",
            staff["b1_primary_total_idr"],
            opt_qty=round(staff["b1_optimized_total_idr"] / staff["b1_primary_total_idr"], 6)
            if staff["b1_primary_total_idr"] > 0
            else None,
            notes="Computed by T&E Staff & Allowances Calculator",
        )
    if it_exp:
        _emit(
            "TE-B3-IT",
            "B.3",
            "Prelim: Site Expenses",
            "B-3",
            "IT Infrastructure, Hardware & Role-Based Software",
            1.0,
            "LS",
            it_exp["total_cost_idr"],
            notes="Computed by T&E IT Expense Calculator",
        )

    return {
        "scaffold": scaff,
        "power": power,
        "water": water,
        "machinery": mach,
        "staff": staff,
        "it_expense": it_exp,
        "emitted_items": [i.model_dump() for i in emitted_items],
    }
