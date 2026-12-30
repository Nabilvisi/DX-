"""Extract and optionally clean a T&E reference workbook into a golden JSON fixture.

Usage (local confidential workbook -> git-ignored tmp/ only):
    python -m backend.scripts.te_parity_extract \
        --excel "docs/MANE - T & E_3547.xlsx" \
        --clean-out "tmp/MANE_TE_3547_clean.xlsx" \
        --out "tmp/mane_golden.json"
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _num(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return default


def _text(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).split())


def _scan_workbook_errors(excel_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (visible_errors, hidden_errors) across cached values in workbook."""
    wb_v = load_workbook(excel_path, data_only=True)
    visible_errs: list[dict[str, Any]] = []
    hidden_errs: list[dict[str, Any]] = []
    try:
        for ws in wb_v:
            sheet_hidden = ws.sheet_state != "visible"
            # Cap oversized blank tails (e.g., B1 STAFF with 54k formatted rows)
            max_r = min(ws.max_row, 600) if "STAFF" in ws.title.upper() else ws.max_row
            for r in range(1, max_r + 1):
                row_hidden = sheet_hidden or bool(ws.row_dimensions[r].hidden)
                for c in range(1, ws.max_column + 1):
                    v = ws.cell(r, c).value
                    if isinstance(v, str) and v.startswith("#"):
                        entry = {
                            "sheet": ws.title,
                            "cell": ws.cell(r, c).coordinate,
                            "error": v,
                            "hidden": row_hidden,
                        }
                        if row_hidden:
                            hidden_errs.append(entry)
                        else:
                            visible_errs.append(entry)
    finally:
        wb_v.close()
    return visible_errs, hidden_errs


def clean_te_workbook_openpyxl(src_path: Path, dst_path: Path) -> dict[str, Any]:
    """Create a cleaned copy using openpyxl (portable fallback; does not evaluate formulas)."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_path, dst_path)
    wb = load_workbook(dst_path, data_only=False)
    actions: list[str] = []
    try:
        if "01_OUTLINE" in wb.sheetnames:
            ws_o = wb["01_OUTLINE"]
            if ws_o["E53"].value == "=SUM(E50:F52)":
                ws_o["E53"].value = "=SUM(E50:E52)"
                actions.append("01_OUTLINE!E53 fixed SUM(E50:F52)->SUM(E50:E52)")

        if "02_SUMMARY" in wb.sheetnames:
            ws_s = wb["02_SUMMARY"]
            repairs = {
                "I18": "=EXPSENSE!Q26",
                "I21": "=SUM(I14:I20)",
                "I22": "=I21",
                "I23": "=IFERROR(I22/G8,0)",
                "E31": "='01_OUTLINE'!G30",
                "I39": "='TEMP. WORK'!M33",
                "I46": "=SUM(I39:I45)",
                "I47": "=I46",
                "I48": "=IFERROR(I47/G33,0)",
            }
            repaired_cells: list[str] = []
            for coord, fml in repairs.items():
                cur = ws_s[coord].value
                if (isinstance(cur, str) and "#REF!" in cur) or coord == "E31":
                    ws_s[coord].value = fml
                    repaired_cells.append(coord)
            if repaired_cells:
                actions.append(f"02_SUMMARY repaired legacy cells: {','.join(repaired_cells)}")

        for sh_name in ("B1 STAFF", "B1 STAFF (OPTIMIZED)"):
            if sh_name in wb.sheetnames:
                ws_st = wb[sh_name]
                if ws_st.max_row > 300:
                    last_nonempty = 1
                    for r in range(1, min(ws_st.max_row, 500) + 1):
                        if any(ws_st.cell(r, c).value is not None for c in range(1, min(ws_st.max_column, 55) + 1)):
                            last_nonempty = r
                    cut_start = max(last_nonempty + 10, 260)
                    if ws_st.max_row > cut_start:
                        ws_st.delete_rows(cut_start, ws_st.max_row - cut_start + 1)
                        actions.append(f"{sh_name} trimmed trailing rows from {cut_start}")

        wb.save(dst_path)
    finally:
        wb.close()

    return {"method": "openpyxl", "cleaned_path": str(dst_path), "actions": actions}


def clean_te_workbook_com(src_path: Path, dst_path: Path) -> dict[str, Any]:
    """Create a cleaned copy via Microsoft Excel COM, recalculate fully, and verify 0 errors."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_path, dst_path)

    abs_dst = str(dst_path.resolve()).replace("'", "''")
    ps_script = rf"""
$ErrorActionPreference = 'Stop'
$xl = $null
$wb = $null
try {{
    $xl = New-Object -ComObject Excel.Application
    $xl.Visible = $false
    $xl.DisplayAlerts = $false
    $xl.AskToUpdateLinks = $false
    $xl.EnableEvents = $false
    $xl.ScreenUpdating = $false
    $wb = $xl.Workbooks.Open('{abs_dst}', 0, $false)
    $xl.Calculation = -4135

    $actions = @()
    $wsO = $wb.Worksheets.Item('01_OUTLINE')
    if ($wsO.Range('E53').Formula -eq '=SUM(E50:F52)') {{
        $wsO.Range('E53').Formula = '=SUM(E50:E52)'
        $actions += '01_OUTLINE!E53 fixed'
    }}

    $wsS = $wb.Worksheets.Item('02_SUMMARY')
    $repairs = @{{
        'I18' = '=EXPSENSE!Q26'
        'I21' = '=SUM(I14:I20)'
        'I22' = '=I21'
        'I23' = '=IFERROR(I22/G8,0)'
        'E31' = "='01_OUTLINE'!G30"
        'I39' = "='TEMP. WORK'!M33"
        'I46' = '=SUM(I39:I45)'
        'I47' = '=I46'
        'I48' = '=IFERROR(I47/G33,0)'
    }}
    foreach ($k in $repairs.Keys) {{
        $rng = $wsS.Range($k)
        $f = [string]$rng.Formula
        if ($f -like '*#REF!*' -or $k -eq 'E31') {{
            $rng.Formula = $repairs[$k]
            $actions += "02_SUMMARY!$k repaired"
        }}
    }}

    foreach ($sn in @('B1 STAFF', 'B1 STAFF (OPTIMIZED)')) {{
        try {{
            $wsSt = $wb.Worksheets.Item($sn)
            $usedRows = $wsSt.UsedRange.Row + $wsSt.UsedRange.Rows.Count - 1
            if ($usedRows -gt 300) {{
                $wsSt.Rows("260:$usedRows").Delete() | Out-Null
                $actions += "$sn trimmed rows 260:$usedRows"
            }}
        }} catch {{}}
    }}

    $xl.Calculation = -4105
    $xl.CalculateFull()
    $wb.Save()
    $wb.Close($true)
    $wb = $null
    Write-Output ($actions -join '; ')
}} finally {{
    if ($wb -ne $null) {{ try {{ $wb.Close($false) }} catch {{}} }}
    if ($xl -ne $null) {{ try {{ $xl.Quit() }} catch {{}} }}
}}
"""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Excel COM cleanup failed: {proc.stderr or proc.stdout}")

    vis_errs, hid_errs = _scan_workbook_errors(dst_path)
    return {
        "method": "excel_com",
        "cleaned_path": str(dst_path),
        "actions": [a.strip() for a in proc.stdout.strip().split(";") if a.strip()],
        "visible_errors_after": len(vis_errs),
        "hidden_errors_after": len(hid_errs),
    }


def _extract_outline(ws_v: Any, ws_f: Any) -> dict[str, Any]:
    tender_type = "build_only"
    for r, label in ((10, "design_and_build"), (11, "build_only"), (12, "other")):
        if ws_v.cell(r, 6).value is True:
            tender_type = label
            break

    budget_category = "minimum"
    for r, label in ((45, "maximum"), (46, "minimum"), (47, "average")):
        if ws_v.cell(r, 6).value is True:
            budget_category = label
            break

    gfa = _num(ws_v["F41"].value)
    concrete_vol = _num(ws_v["G55"].value)
    rebar_ton = _num(ws_v["G56"].value)
    conc_fml = _text(ws_f["G55"].value)
    reb_fml = _text(ws_f["G56"].value)
    m_conc = re.search(r"F41\*([0-9.]+)", conc_fml)
    m_reb = re.search(r"G55\*([0-9.]+)/1000", reb_fml)
    concrete_idx = float(m_conc.group(1)) if m_conc else (round(concrete_vol / gfa, 4) if gfa > 0 else 0.25)
    rebar_ratio = float(m_reb.group(1)) if m_reb else (round((rebar_ton * 1000.0) / concrete_vol, 2) if concrete_vol > 0 else 160.0)

    return {
        "project_name": _text(ws_v["F4"].value),
        "building_function": _text(ws_v["F6"].value),
        "main_product": _text(ws_v["F8"].value),
        "tender_type": tender_type,
        "budget_category": budget_category,
        "contract_amount_idr": _num(ws_v["F26"].value),
        "contract_amount_per_m2_idr": _num(ws_v["F28"].value),
        "duration_months": _num(ws_v["G30"].value, 16.0),
        "duration_formula": _text(ws_f["G30"].value),
        "excavation_start_month": _num(ws_v["I31"].value),
        "excavation_end_month": _num(ws_v["K31"].value),
        "excavation_months": _num(ws_v["G31"].value),
        "substructure_start_month": _num(ws_v["I32"].value),
        "substructure_end_month": _num(ws_v["K32"].value),
        "substructure_months": _num(ws_v["G32"].value),
        "superstructure_start_month": _num(ws_v["I33"].value),
        "superstructure_end_month": _num(ws_v["K33"].value),
        "superstructure_months": _num(ws_v["G33"].value),
        "mep_start_month": _num(ws_v["I34"].value),
        "mep_end_month": _num(ws_v["K34"].value),
        "mep_months": _num(ws_v["G34"].value),
        "finishing_start_month": _num(ws_v["I35"].value),
        "finishing_end_month": _num(ws_v["K35"].value),
        "finishing_months": _num(ws_v["G35"].value),
        "site_area_sqm": _num(ws_v["F37"].value),
        "footprint_sqm": _num(ws_v["F39"].value),
        "gfa_sqm": gfa,
        "floors": int(_num(ws_v["F43"].value, 1.0)),
        "concrete_volume_m3": concrete_vol,
        "concrete_index_m3_per_m2": concrete_idx,
        "rebar_tonnage": rebar_ton,
        "rebar_kg_per_m3": rebar_ratio,
        "fx_usd_idr": _num(ws_v["G58"].value, 18000.0),
        "fx_jpy_idr": _num(ws_v["G59"].value, 113.0),
    }


def _extract_summary(ws_v: Any) -> dict[str, Any]:
    hidden_rows = [r for r in range(1, 52) if ws_v.row_dimensions[r].hidden]
    return {
        "hidden_legacy_row_count": len(hidden_rows),
        "active_block_rows": "53:81",
        "project_value_idr": _num(ws_v["E62"].value),
        "target_prelim_pct": round(_num(ws_v["H63"].value) * 100.0, 4),
        "target_prelim_idr": _num(ws_v["E63"].value),
        "cost_down_target_idr": _num(ws_v["E64"].value),
        "temp_work_idr": _num(ws_v["I68"].value),
        "workers_facility_idr": _num(ws_v["I69"].value),
        "site_expenses_idr": _num(ws_v["I70"].value),
        "total_primary_idr": _num(ws_v["I72"].value),
        "alternative_temp_work_idr": _num(ws_v["K77"].value),
        "alternative_site_expenses_idr": _num(ws_v["K79"].value),
        "alternative_total_idr": _num(ws_v["K81"].value),
    }


def _extract_temp_work(ws_v: Any) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    for r in range(15, 32):
        code = _text(ws_v.cell(r, 1).value)
        label = _text(ws_v.cell(r, 2).value)
        if not code and not label:
            continue
        sections.append(
            {
                "code": code,
                "label": label,
                "primary_idr": _num(ws_v.cell(r, 13).value),
                "alternative_idr": _num(ws_v.cell(r, 14).value),
            }
        )

    metrics = {
        "a2_rebar_test_pcs": _num(ws_v["H49"].value),
        "a2_concrete_test_pcs": _num(ws_v["H50"].value),
        "a3_fence_length_m": _num(ws_v["E71"].value),
        "a3_fence_height_m": _num(ws_v["E70"].value),
        "a4_site_office_m2": _num(ws_v["H92"].value),
        "a4_container_20ft_office_unit_mth": _num(ws_v["H93"].value),
        "a4_container_40ft_office_unit_mth": _num(ws_v["H95"].value),
        "a4_portable_toilet_std_unit_mth": _num(ws_v["H124"].value),
        "a5_main_access_m2": _num(ws_v["H135"].value),
        "a9_crane_fuel_idr": _num(ws_v["M296"].value),
        "a9_car_fuel_idr": _num(ws_v["M297"].value),
        "a9_pln_connection_idr": _num(ws_v["M299"].value),
        "a9_pln_monthly_charge_idr": _num(ws_v["M301"].value),
        "a10_water_connection_idr": _num(ws_v["M322"].value),
        "a10_water_monthly_charge_idr": _num(ws_v["M323"].value),
        "a12_cleaning_man_months": _num(ws_v["H371"].value),
    }
    return {
        "sections": sections,
        "total_primary_idr": _num(ws_v["M33"].value),
        "total_alternative_idr": _num(ws_v["N33"].value),
        "metrics": metrics,
    }


def _extract_workers_facility(ws_v: Any) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    for r in range(15, 22):
        code = _text(ws_v.cell(r, 1).value)
        label = _text(ws_v.cell(r, 2).value)
        if not code and not label:
            continue
        sections.append(
            {
                "code": code,
                "label": label,
                "primary_idr": _num(ws_v.cell(r, 13).value),
            }
        )
    return {
        "workers_avg": _num(ws_v["K5"].value, 150.0),
        "workers_peak": _num(ws_v["K6"].value, 400.0),
        "facility_capacity_workers": _num(ws_v["K7"].value, 300.0),
        "bedeng_area_sqm": _num(ws_v["K8"].value, 600.0),
        "land_area_sqm": _num(ws_v["K9"].value, 400.0),
        "sections": sections,
        "total_primary_idr": _num(ws_v["M33"].value),
    }


def _extract_site_expenses(ws_v: Any) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    for r in range(15, 25):
        code = _text(ws_v.cell(r, 2).value)
        label = _text(ws_v.cell(r, 5).value)
        if not code and not label:
            continue
        sections.append(
            {
                "code": code,
                "label": label,
                "primary_idr": _num(ws_v.cell(r, 17).value),
                "optimized_idr": _num(ws_v.cell(r, 18).value),
            }
        )
    return {
        "sections": sections,
        "total_primary_idr": _num(ws_v["Q26"].value),
        "total_optimized_idr": _num(ws_v["R26"].value),
    }


def _extract_support_metrics(wb_v: Any) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    if "B1 STAFF" in wb_v.sheetnames:
        ws_st = wb_v["B1 STAFF"]
        metrics["staff_headcount"] = _num(ws_st["E7"].value)
        metrics["staff_csa_count"] = _num(ws_st["G7"].value)
        metrics["staff_mep_count"] = _num(ws_st["I7"].value)
        metrics["staff_manmonth_regional"] = _num(ws_st["E8"].value)
        metrics["staff_manmonth_total"] = _num(ws_st["E9"].value)
    if "B1 STAFF (OPTIMIZED)" in wb_v.sheetnames:
        ws_opt = wb_v["B1 STAFF (OPTIMIZED)"]
        metrics["staff_opt_headcount"] = _num(ws_opt["E7"].value)
        metrics["staff_opt_manmonth_total"] = _num(ws_opt["E9"].value)
    if "A9 FUEL CONSUMPTION" in wb_v.sheetnames:
        ws_fl = wb_v["A9 FUEL CONSUMPTION"]
        metrics["fuel_genset_liters"] = _num(ws_fl["I84"].value)
        metrics["fuel_crane_liters"] = _num(ws_fl["I85"].value)
        metrics["fuel_car_liters"] = _num(ws_fl["I86"].value)
    if "A9 POWER SUPPLY" in wb_v.sheetnames:
        ws_pw = wb_v["A9 POWER SUPPLY"]
        metrics["power_pf"] = _num(ws_pw["F129"].value, 0.9)
        metrics["power_lf"] = _num(ws_pw["F130"].value, 0.6)
        metrics["power_tariff_idr_kwh"] = _num(ws_pw["F131"].value)
        metrics["power_total_cost_idr"] = _num(ws_pw["J151"].value)
    if "A10 WATER " in wb_v.sheetnames:
        ws_wt = wb_v["A10 WATER "]
        metrics["water_sheet_present"] = True
        metrics["water_max_row"] = ws_wt.max_row
    return metrics


def _extract_calculator_bundle(wb_v: Any, wb_f: Any) -> dict[str, Any]:
    """Extract structured input tables for T&E detailed calculators (local golden only)."""
    bundle: dict[str, Any] = {}

    # 1. Scaffold inputs (A6 FIX SCAFFOLDS, A6 MOBILE SCAFFOLDS, TEMP. WORK A-6)
    if "A6 FIX SCAFFOLDS" in wb_v.sheetnames and "A6 MOBILE SCAFFOLDS" in wb_v.sheetnames:
        ws_fx = wb_v["A6 FIX SCAFFOLDS"]
        ws_mb = wb_v["A6 MOBILE SCAFFOLDS"]
        ws_tw = wb_v["TEMP. WORK"]
        # Read month headers K4..AF4 to match workbook's exact horizon
        month_hdrs = [ws_fx.cell(4, c).value for c in range(11, 41)]
        max_m = max([int(_num(v)) for v in month_hdrs if v is not None] or [18])

        fix_rates = {}
        for idx, (el_key, _) in enumerate(
            (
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
        ):
            tw_r = 183 + idx
            tw_qty = _num(ws_tw.cell(tw_r, 8).value)
            tw_amt = _num(ws_tw.cell(tw_r, 13).value)
            rent_u = (tw_amt / tw_qty) if (tw_qty > 0 and tw_amt > 0) else _num(ws_fx.cell(12 + idx, 6).value)
            fix_rates[el_key] = {
                "rent": rent_u,
                "buy": _num(ws_fx.cell(12 + idx, 7).value),
            }

        fix_phases = {}
        for ph_name, base_r, win in (
            ("excavation", 29, "excavation"),
            ("substructure", 51, "substructure"),
            ("superstructure", 73, "superstructure"),
            ("mep", 95, "mep"),
            ("finishing", 117, "finishing"),
        ):
            h = _num(ws_fx.cell(base_r, 3).value)
            ln = _num(ws_fx.cell(base_r + 1, 3).value)
            wp = _num(ws_fx.cell(base_r + 2, 3).value)
            ld = _num(ws_fx.cell(base_r + 3, 3).value)
            if (h + ln + wp + ld) > 0:
                fix_phases[ph_name] = {
                    "phase_window": win,
                    "height_m": h,
                    "length_m": ln,
                    "working_platform": wp,
                    "ladder_set": ld,
                }

        mob_rates = {}
        for idx, (el_key, _) in enumerate(
            (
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
        ):
            tw_r = 200 + idx
            tw_qty = _num(ws_tw.cell(tw_r, 8).value)
            tw_amt = _num(ws_tw.cell(tw_r, 13).value)
            rent_u = (tw_amt / tw_qty) if (tw_qty > 0 and tw_amt > 0) else _num(ws_mb.cell(12 + idx, 6).value)
            mob_rates[el_key] = {
                "rent": rent_u,
                "buy": _num(ws_mb.cell(12 + idx, 7).value),
            }

        mob_phases = {}
        for ph_name, base_r, win in (
            ("substructure", 29, "excavation"),
            ("steel", 52, "superstructure"),
            ("concrete", 75, "superstructure"),
            ("mep", 98, "mep"),
            ("finishing", 121, "finishing"),
        ):
            nt = _num(ws_mb.cell(base_r, 3).value)
            h = _num(ws_mb.cell(base_r + 1, 3).value)
            ln = _num(ws_mb.cell(base_r + 2, 3).value)
            wp = _num(ws_mb.cell(base_r + 3, 3).value)
            ld = _num(ws_mb.cell(base_r + 4, 3).value)
            if nt > 0:
                mob_phases[ph_name] = {
                    "phase_window": win,
                    "num_towers": nt,
                    "height_m": h,
                    "length_m": ln,
                    "working_platform": wp,
                    "ladder_set": ld,
                }

        bundle["scaffold"] = {
            "bay_height_m": _num(ws_fx["C6"].value, 1.7),
            "bay_length_m": _num(ws_fx["C7"].value, 1.829),
            "max_month": max_m,
            "contingency_multiplier": 1.2,
            "scaffolder_manpower_idr": _num(ws_tw["M217"].value),
            "alternative_factor": 0.6,
            "fix": {
                "scheme": _text(ws_fx["C9"].value) or "Rent",
                "buyback_rate_pct": 40.0,
                "mob_demob_idr": _num(ws_tw["M197"].value),
                "phases": fix_phases,
                "rates": fix_rates,
            },
            "mobile": {
                "scheme": _text(ws_mb["C9"].value) or "Rent",
                "buyback_rate_pct": 25.0,
                "mob_demob_idr": _num(ws_tw["M214"].value),
                "phases": mob_phases,
                "rates": mob_rates,
            },
        }

    # 2. Power & Fuel (A9 POWER SUPPLY, A9 FUEL CONSUMPTION, A7 EQUIPMENT, TEMP. WORK A-9)
    if "A9 POWER SUPPLY" in wb_v.sheetnames and "A9 FUEL CONSUMPTION" in wb_v.sheetnames:
        ws_pw = wb_v["A9 POWER SUPPLY"]
        ws_fl = wb_v["A9 FUEL CONSUMPTION"]
        ws_eq = wb_v["A7 EQUIPMENT"]
        ws_tw = wb_v["TEMP. WORK"]

        fuel_items = []
        p_genset = _num(ws_fl["K84"].value)
        p_crane = _num(ws_fl["K85"].value)
        p_car = _num(ws_fl["K86"].value)
        for r in range(11, 82):
            cat = "genset" if r <= 45 else ("crane" if r <= 75 else "car")
            m_burn = _num(ws_fl.cell(r, 13).value)
            row_tot = _num(ws_fl.cell(r, 44).value)  # AR
            if m_burn > 0 and row_tot > 0:
                fuel_items.append(
                    {
                        "name": _text(ws_fl.cell(r, 3).value),
                        "category": cat,
                        "fuel_liters_per_hr": _num(ws_fl.cell(r, 9).value),
                        "hours_per_day": _num(ws_fl.cell(r, 10).value),
                        "days_per_month": _num(ws_fl.cell(r, 11).value),
                        "effectiveness": _num(ws_fl.cell(r, 12).value, 1.0),
                        "unit_months": row_tot / m_burn,
                    }
                )

        heavy_eq = []
        for r in range(10, 50):
            kva = _num(ws_pw.cell(r, 4).value)
            eq_r = 50 + r  # A9 row 10 -> A7 EQUIPMENT row 60
            m_units = [_num(ws_eq.cell(eq_r, c).value) for c in range(13, 41)]  # M..AN? cols M(13)..
            if kva > 0 and sum(m_units) > 0:
                heavy_eq.append(
                    {
                        "name": _text(ws_pw.cell(r, 3).value),
                        "kva": kva,
                        "fuel_powered": _text(ws_pw.cell(r, 54).value) == "Fuel-powered",
                        "hours_day": _num(ws_pw.cell(r, 6).value),
                        "hours_night": _num(ws_pw.cell(r, 7).value),
                        "days_month": _num(ws_pw.cell(r, 8).value),
                        "monthly_units": m_units,
                    }
                )

        office_items = []
        for r in range(54, 74):
            kva = _num(ws_pw.cell(r, 4).value)
            qty = _num(ws_pw.cell(r, 9).value)
            if kva > 0 and qty > 0:
                office_items.append(
                    {
                        "name": _text(ws_pw.cell(r, 3).value),
                        "kva": kva,
                        "qty": qty,
                        "night_ratio": 0.5,
                        "hours_day": _num(ws_pw.cell(r, 6).value),
                        "hours_night": _num(ws_pw.cell(r, 7).value),
                        "days_month": _num(ws_pw.cell(r, 8).value),
                    }
                )

        act_items = []
        for ph, r1, r2 in (
            ("excavation", 79, 85),
            ("substructure", 87, 93),
            ("superstructure", 95, 101),
            ("mep", 103, 111),
            ("finishing", 113, 120),
        ):
            for r in range(r1, r2 + 1):
                kva = _num(ws_pw.cell(r, 4).value)
                qty = _num(ws_pw.cell(r, 9).value)
                if kva > 0 and qty > 0:
                    hd = _num(ws_pw.cell(r, 6).value)
                    act_items.append(
                        {
                            "name": _text(ws_pw.cell(r, 3).value),
                            "phase": ph,
                            "kva": kva,
                            "qty": qty,
                            "day_ratio": 1.0 if hd > 0 else 0.0,
                            "night_ratio": 1.0 if _num(ws_pw.cell(r, 7).value) > 0 else 0.0,
                            "hours_day": hd,
                            "hours_night": _num(ws_pw.cell(r, 7).value),
                            "days_month": _num(ws_pw.cell(r, 8).value),
                        }
                    )

        # In A9 POWER SUPPLY, K139:K141 evaluate to 0 due to K51/K75/K122 cell offset
        night_active = (_num(ws_pw["K139"].value) + _num(ws_pw["K140"].value) + _num(ws_pw["K141"].value)) > 0
        bundle["power"] = {
            "power_factor": _num(ws_pw["F129"].value, 0.9),
            "load_factor": _num(ws_pw["F130"].value, 0.6),
            "tariff_idr_per_kwh": _num(ws_pw["F131"].value),
            "excel_double_pf": True,
            "pln_connection_fee_idr": _num(ws_tw["M299"].value),
            "installation_material_idr": _num(ws_tw["M300"].value),
            "lighting_cost_idr": sum(_num(ws_tw.cell(r, 13).value) for r in (303, 304, 305)),
            "main_panel_idr": _num(ws_tw["M307"].value),
            "db_panel_idr": _num(ws_tw["M308"].value),
            "pole_idr": _num(ws_tw["M313"].value),
            "ancillary_electrical_idr": sum(_num(ws_tw.cell(r, 13).value) for r in (309, 310, 311, 314, 315)),
            "heavy_equipment": heavy_eq,
            "site_office": office_items,
            "construction_activities": act_items,
            "heavy_hours_night": 8.0 if night_active else 0.0,
            "office_hours_night": 2.0 if night_active else 0.0,
            "activity_hours_night": 6.0 if night_active else 0.0,
            "fuel": {
                "fuel_prices_idr": {"genset": p_genset, "crane": p_crane, "car": p_car},
                "items": fuel_items,
            },
        }

    # 3. Water Supply (A10 WATER , TEMP. WORK A-10)
    if "A10 WATER " in wb_v.sheetnames:
        ws_wt = wb_v["A10 WATER "]
        ws_tw = wb_v["TEMP. WORK"]
        site_w = [
            {"name": _text(ws_wt.cell(r, 3).value), "m3_per_day": _num(ws_wt.cell(r, 4).value), "qty": _num(ws_wt.cell(r, 5).value)}
            for r in range(9, 15)
            if _num(ws_wt.cell(r, 5).value) > 0
        ]
        off_w = [
            {"name": _text(ws_wt.cell(r, 3).value), "m3_per_day": _num(ws_wt.cell(r, 4).value), "qty": _num(ws_wt.cell(r, 5).value)}
            for r in range(19, 22)
            if _num(ws_wt.cell(r, 5).value) > 0
        ]
        act_w = []
        for ph, rows in (
            ("excavation", (27,)),
            ("substructure", (29, 30)),
            ("superstructure", (32,)),
            ("mep", (34,)),
            ("finishing", (36,)),
        ):
            for r in rows:
                qty = _num(ws_wt.cell(r, 5).value)
                m3d = _num(ws_wt.cell(r, 4).value)
                if qty > 0 and m3d > 0:
                    act_w.append({"name": _text(ws_wt.cell(r, 3).value), "phase": ph, "m3_per_day": m3d, "qty": qty})
        storage_pumps = sum(_num(ws_tw.cell(r, 13).value) for r in range(325, 350))
        plumbing_total = sum(_num(ws_tw.cell(r, 13).value) for r in range(351, 356))
        bundle["water"] = {
            "site_days_per_month": _num(ws_wt["F45"].value, 22.0),
            "office_days_per_month": _num(ws_wt["F46"].value, 22.0),
            "activity_days_per_month": _num(ws_wt["F47"].value, 30.0),
            "price_per_m3_idr": _num(ws_wt["E54"].value),
            "waste_water_pct": _num(ws_wt["E59"].value, 0.1) * 100.0,
            "initial_connection_fee_idr": _num(ws_tw["M322"].value),
            "site_items": site_w,
            "office_items": off_w,
            "activity_items": act_w,
            "storage_and_pumps_idr": storage_pumps,
            "plumbing_sections": [{"pipe_subtotal_idr": plumbing_total, "accessories_pct": 0.0, "valves_and_install_idr": 0.0}],
        }

    # 4. Machinery & Cranes (TEMP. WORK A-7)
    if "TEMP. WORK" in wb_v.sheetnames:
        ws_tw = wb_v["TEMP. WORK"]
        # Extract active A-7 machinery items (preserving exact M268 offset if any)
        gen_eq = []
        for r in range(224, 268):
            m_val = _num(ws_tw.cell(r, 13).value)
            qty = _num(ws_tw.cell(r, 8).value)
            if m_val != 0:
                gen_eq.append(
                    {
                        "name": _text(ws_tw.cell(r, 2).value) or _text(ws_tw.cell(r, 3).value) or f"Equip-{r}",
                        "unit_months": qty if qty > 0 else 1.0,
                        "rate_per_unit_month_idr": m_val / (qty if qty > 0 else 1.0),
                    }
                )
        # Account for explicit offset in TEMP. WORK!M268 (=SUM(M222:M267)-9614622)
        m268_val = _num(ws_tw["M268"].value)
        sum_eq = sum(e["unit_months"] * e["rate_per_unit_month_idr"] for e in gen_eq)
        if abs(m268_val - sum_eq) > 1.0:
            gen_eq.append({"name": "Sheet Adjustment", "unit_months": 1.0, "rate_per_unit_month_idr": m268_val - sum_eq})
        bundle["machinery"] = {"general_equipment": gen_eq}

    # 5. Staff & Allowances + Daily Workers + Expat (B1 STAFF, B1 STAFF (OPTIMIZED), EXPSENSE)
    if "B1 STAFF" in wb_v.sheetnames and "EXPSENSE" in wb_v.sheetnames:
        ws_st = wb_v["B1 STAFF"]
        ws_opt = wb_v["B1 STAFF (OPTIMIZED)"] if "B1 STAFF (OPTIMIZED)" in wb_v.sheetnames else None
        ws_ex = wb_v["EXPSENSE"]
        local_staff = []
        for r in range(18, 178):
            pos = _text(ws_st.cell(r, 3).value)
            mm_p = _num(ws_st.cell(r, 9).value)
            mm_o = _num(ws_opt.cell(r, 9).value) if ws_opt else mm_p
            max_sal = _num(ws_st.cell(r, 6).value)
            sal_eff = _num(ws_st.cell(r, 7).value)
            if pos and (mm_p > 0 or mm_o > 0) and max_sal > 0:
                eff = sal_eff / max_sal if max_sal > 0 else 1.0
                # Exact eligibility inferred from sheet allowance columns AL(38), AM(39)
                el_pm = _num(ws_st.cell(r, 38).value) > 0
                el_tr = _num(ws_st.cell(r, 39).value) > 0
                el_oc = _num(ws_st.cell(r, 40).value) > 0
                el_ot = _num(ws_st.cell(r, 41).value) > 0
                local_staff.append(
                    {
                        "role": pos,
                        "max_salary_idr": max_sal,
                        "effective_rate": eff,
                        "headcount": _num(ws_st.cell(r, 8).value),
                        "man_months": mm_p,
                        "opt_headcount": _num(ws_opt.cell(r, 8).value) if ws_opt else None,
                        "opt_man_months": mm_o,
                        "eligible_pm_allowance": el_pm,
                        "eligible_transport": el_tr,
                        "eligible_out_of_city": el_oc,
                        "eligible_overtime": el_ot,
                        "eligible_statutory_pct": _num(ws_st.cell(r, 42).value) > 0,
                    }
                )

        daily_workers = []
        for r in range(201, 219):
            role = _text(ws_st.cell(r, 3).value)
            mm_p = _num(ws_st.cell(r, 9).value)
            mm_o = _num(ws_opt.cell(r, 9).value) if ws_opt else mm_p
            rate_idr = _num(ws_st.cell(r, 7).value)
            if role and (mm_p > 0 or mm_o > 0):
                daily_workers.append(
                    {
                        "role": role,
                        "monthly_salary_idr": rate_idr,
                        "effective_rate": 1.0,
                        "man_months": mm_p,
                        "opt_man_months": mm_o,
                    }
                )

        expat_staff = []
        for r in range(185, 194):
            role = _text(ws_st.cell(r, 3).value)
            mm_p = _num(ws_st.cell(r, 9).value)
            mm_o = _num(ws_opt.cell(r, 9).value) if ws_opt else mm_p
            sal_idr = _num(ws_st.cell(r, 7).value)
            if role and (mm_p > 0 or mm_o > 0):
                expat_staff.append(
                    {
                        "role": role,
                        "currency": "IDR",
                        "monthly_cost_idr": sal_idr,
                        "effective_rate": 1.0,
                        "man_months": mm_p,
                        "opt_man_months": mm_o,
                    }
                )

        bundle["staff"] = {
            "local_staff": local_staff,
            "daily_workers": daily_workers,
            "expat_staff": expat_staff,
            "allowances": {
                "pm_allowance_idr": _num(ws_st["AL15"].value),
                "transport_allowance_idr": _num(ws_st["AM15"].value),
                "out_of_city_allowance_idr": _num(ws_st["AN15"].value),
                "overtime_holiday_allowance_idr": _num(ws_st["AO15"].value),
                "include_hari_raya": _num(ws_ex["L68"].value) > 0,
                "pct_rates": {
                    "bpjs_kesehatan": _num(ws_st["AP15"].value),
                    "bpjs_jht": _num(ws_st["AQ15"].value),
                    "bpjs_pension": _num(ws_st["AR15"].value),
                    "kecelakaan_kerja": _num(ws_st["AS15"].value),
                    "bumida": _num(ws_st["AT15"].value),
                    "medical": _num(ws_st["AU15"].value),
                    "pkwt": _num(ws_st["AV15"].value),
                    "contingency": _num(ws_st["AW15"].value),
                },
            },
        }

        # 6. IT Expense (EXPSENSE R104..139)
        infra = [
            {"name": _text(ws_ex.cell(r, 5).value), "qty": _num(ws_ex.cell(r, 12).value), "unit_price_idr": _num(ws_ex.cell(r, 14).value)}
            for r in range(104, 108)
        ]
        hw = [
            {"name": _text(ws_ex.cell(r, 5).value), "qty": _num(ws_ex.cell(r, 12).value), "unit_price_idr": _num(ws_ex.cell(r, 14).value)}
            for r in range(111, 124)
            if _num(ws_ex.cell(r, 12).value) > 0 and _num(ws_ex.cell(r, 17).value) > 0
        ]
        sw = [
            {"name": _text(ws_ex.cell(r, 5).value), "man_months": _num(ws_ex.cell(r, 12).value), "monthly_idr": _num(ws_ex.cell(r, 14).value)}
            for r in range(127, 138)
            if _num(ws_ex.cell(r, 12).value) > 0
        ]
        it_mm = _num(ws_ex["L124"].value)
        it_rate_idr = _num(ws_ex["N124"].value)
        fx_jpy = _num(wb_v["01_OUTLINE"]["G59"].value, 113.0)
        bundle["it_expense"] = {
            "staff_headcount": _num(ws_st["E7"].value),
            "infrastructure": infra,
            "hardware": hw,
            "it_usage_man_months": it_mm,
            "it_usage_jpy_per_month": it_rate_idr / fx_jpy if fx_jpy > 0 else 0.0,
            "software": sw,
            "optional_software_idr": _num(ws_ex["Q139"].value),
        }

    return bundle


def extract_te_golden(excel_path: Path) -> dict[str, Any]:
    """Extract normalized T&E golden fixture from an Excel workbook."""
    vis_errs, hid_errs = _scan_workbook_errors(excel_path)
    wb_v = load_workbook(excel_path, data_only=True)
    wb_f = load_workbook(excel_path, data_only=False)
    try:
        golden = {
            "schema_version": 1,
            "extracted_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_filename": excel_path.name,
            "diagnostics": {
                "sheet_count": len(wb_v.sheetnames),
                "visible_error_count": len(vis_errs),
                "hidden_error_count": len(hid_errs),
                "visible_errors": vis_errs,
                "hidden_errors": hid_errs,
            },
            "outline": _extract_outline(wb_v["01_OUTLINE"], wb_f["01_OUTLINE"]),
            "summary": _extract_summary(wb_v["02_SUMMARY"]),
            "temp_work": _extract_temp_work(wb_v["TEMP. WORK"]),
            "workers_facility": _extract_workers_facility(wb_v["WORKER'S FACILITY"]),
            "site_expenses": _extract_site_expenses(wb_v["EXPSENSE"]),
            "support_metrics": _extract_support_metrics(wb_v),
            "calculator_bundle": _extract_calculator_bundle(wb_v, wb_f),
        }
    finally:
        wb_v.close()
        wb_f.close()
    return golden


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean (optional) and extract T&E golden JSON.")
    parser.add_argument("--excel", type=Path, default=REPO_ROOT / "docs" / "MANE - T & E_3547.xlsx")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "tmp" / "mane_golden.json")
    parser.add_argument("--clean-out", type=Path, default=None, help="Optional path for cleaned workbook copy.")
    parser.add_argument("--recalc-com", action="store_true", help="Attempt Excel COM recalculation after cleaning (Windows only).")
    args = parser.parse_args()

    extract_source = args.excel
    clean_report: dict[str, Any] | None = None
    if args.clean_out is not None:
        if args.recalc_com:
            try:
                clean_report = clean_te_workbook_com(args.excel, args.clean_out)
                extract_source = args.clean_out
            except Exception as exc:
                print(f"[warn] Excel COM unavailable ({exc}); falling back to openpyxl cleaner.", file=sys.stderr)
                clean_report = clean_te_workbook_openpyxl(args.excel, args.clean_out)
        else:
            clean_report = clean_te_workbook_openpyxl(args.excel, args.clean_out)

    golden = extract_te_golden(extract_source)
    if clean_report is not None:
        golden["clean_report"] = clean_report

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(golden, indent=2), encoding="utf-8")

    diag = golden["diagnostics"]
    print(
        f"Extracted golden fixture from {extract_source.name} -> {args.out}\n"
        f"  Sheets: {diag['sheet_count']} | Visible errors: {diag['visible_error_count']} | "
        f"Hidden errors: {diag['hidden_error_count']}"
    )
    if clean_report:
        print(f"  Clean method: {clean_report['method']} | Actions: {clean_report['actions']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
