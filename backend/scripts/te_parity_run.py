"""Run a Phase 0 baseline parity check comparing a T&E golden JSON against Planie's current BOQ engine.

Usage:
    python -m backend.scripts.te_parity_run \
        --golden "tmp/mane_golden.json" \
        --out-json "tmp/mane_parity_baseline.json"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.models import Base, ProjectRun, User
from backend.schemas import BOQItemInput, BOQOutlineParams
from backend.services.boq_engine import (
    build_boq_summary,
    evaluate_boq_batch,
    seed_default_formulas,
)
from backend.services.te_calculators import evaluate_te_calculator_bundle


# Mapping of workbook section codes to Planie's current capability status
SECTION_GAP_CATALOG: dict[str, dict[str, str]] = {
    "A-1": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Survey equip rent/buy + setting out + daily worker link"},
    "A-2": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_MATERIAL_TESTS", "note": "Excel uses ROUNDUP(vol/50*4,0) vs Planie lot_interval*samples"},
    "A-3": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_SITE_FENCE", "note": "Missing fence type, gate types, height, consultant fee"},
    "A-4": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_CONTAINER_BUY_RENT", "note": "Missing staff office m2, stacking structure, % maint/dismantle"},
    "A-5": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Access road pavement build-up, land rent, washing bay"},
    "A-6": {"status": "GAP_MISSING_CALCULATOR", "template": "PRELIM_SCAFFOLD_AREA_MTH", "note": "Planie has area*months only; Excel has 15-element Nbay/Nlift BOM + buyback"},
    "A-7": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_EQUIP_UNIT_MONTH", "note": "Missing crane foundation/erection/dismantle/tie-in/permit/operator"},
    "A-8": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "PPE quantities scaled from staff headcount"},
    "A-9": {"status": "GAP_MISSING_CALCULATOR", "template": "PRELIM_POWER_KWH", "note": "Missing day/night kVA load list, PF/LF, Fuel-powered vs PLN, GFA panel LET"},
    "A-10": {"status": "GAP_MISSING_CALCULATOR", "template": "PRELIM_PLUMBING_ACCESSORIES", "note": "Planie has accessories % only; missing daily m3 demand & tariff"},
    "A-11": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Curing m2 area + unit rate"},
    "A-12": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Duration-2 months + cleaning manpower link"},
    "A-13": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Temp transportation"},
    "A-14": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Sewage ditch m1 + septic unit"},
    "A-15": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Shop/as-built drawing sheets"},
    "A-16": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Misc temp works (safety screen, mockups, fire protection)"},
    "A-17": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Construction method support allowances"},
    "C-1": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Land rent = bedeng LT m2 * duration"},
    "C-2": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_SITE_FENCE", "note": "Bedeng fence + gate"},
    "C-3": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_WORKERS_FACILITY_SQM", "note": "Planie mixes TFA (cap*2) and LT (TFA/2+100) + % maint/dismantle"},
    "C-4": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Worker bus & shuttle units"},
    "C-5": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Worker PPE scaled from workers_peak"},
    "C-6": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Cleaning (duration-2)"},
    "C-7": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Bedeng drainage"},
    "B-1": {"status": "GAP_MISSING_CALCULATOR", "template": "PRELIM_STAFF_MANMONTH", "note": "Missing ~40-role salary/BPJS/THR/contingency, daily workers, JP/Intl expat"},
    "B-2": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Staff housing scaled by headcount + monthly utilities"},
    "B-3": {"status": "PARTIAL_TEMPLATE", "template": "PRELIM_IT_WORKSTATIONS", "note": "Missing infra lump, role-based software licenses, ACC contract-value rule"},
    "B-4": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Stationery, furniture, printer rent/buy"},
    "B-5": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Safety manpower + night meal allowances"},
    "B-6": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Repair allowance as % of Contract Value"},
    "B-7": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Bond & insurance fees as % of Contract Value"},
    "B-8": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Legal/notary fees tiered by Contract Value"},
    "B-9": {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Security manpower + external coordination"},
    "B-10": {"status": "RATE_ONLY_LUMPSUM", "template": "NONE", "note": "Meetings, ceremonies, contingency"},
}


def build_outline_params_from_golden(golden: dict[str, Any]) -> BOQOutlineParams:
    o = golden["outline"]
    w = golden["workers_facility"]
    s = golden["summary"]
    return BOQOutlineParams(
        reporting_currency="IDR",
        gfa_sqm=float(o.get("gfa_sqm") or 0.0),
        site_area_sqm=float(o.get("site_area_sqm") or 0.0),
        footprint_sqm=float(o.get("footprint_sqm") or 0.0),
        floors=max(1, int(o.get("floors") or 1)),
        duration_months=max(1.0, float(o.get("duration_months") or 1.0)),
        precon_months=0.0,
        excavation_start_month=float(o.get("excavation_start_month") or 1.0),
        excavation_end_month=float(o.get("excavation_end_month") or 1.0),
        substructure_start_month=float(o.get("substructure_start_month") or 1.0),
        substructure_end_month=float(o.get("substructure_end_month") or 1.0),
        superstructure_start_month=float(o.get("superstructure_start_month") or 1.0),
        superstructure_end_month=float(o.get("superstructure_end_month") or 1.0),
        mep_start_month=float(o.get("mep_start_month") or 1.0),
        mep_end_month=float(o.get("mep_end_month") or 1.0),
        finishing_start_month=float(o.get("finishing_start_month") or 1.0),
        finishing_end_month=float(o.get("finishing_end_month") or 1.0),
        workers_avg=float(w.get("workers_avg") or 150.0),
        workers_peak=float(w.get("workers_peak") or 350.0),
        facility_capacity_workers=float(w.get("facility_capacity_workers") or 250.0),
        concrete_index_m3_per_m2=float(o.get("concrete_index_m3_per_m2") or 0.25),
        rebar_kg_per_m3=float(o.get("rebar_kg_per_m3") or 160.0),
        facility_tfa_sqm_per_worker=2.0,
        facility_lt_offset_sqm=100.0,
        target_prelim_pct=float(s.get("target_prelim_pct") or 15.0),
        project_value_idr=float(s.get("project_value_idr") or o.get("contract_amount_idr") or 0.0),
        budget_factor=1.0,
        fx_usd_idr=float(o.get("fx_usd_idr") or 18000.0),
        fx_jpy_idr=float(o.get("fx_jpy_idr") or 113.0),
    )


def _pct_diff(planie_val: float, excel_val: float) -> float | None:
    if abs(excel_val) < 1e-9:
        return 0.0 if abs(planie_val) < 1e-9 else None
    return round(((planie_val - excel_val) / excel_val) * 100.0, 2)


def run_te_parity(golden: dict[str, Any]) -> dict[str, Any]:
    """Run Planie's current BOQ engine on golden inputs and return quantity + cost parity report."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    outline_obj = build_outline_params_from_golden(golden)
    outline_dict = outline_obj.model_dump()

    with SessionLocal() as db:
        seed_default_formulas(db)
        user = User(
            email="parity@planie.local",
            full_name="Parity Runner",
            password_hash="not-for-login",
            role="pm",
        )
        db.add(user)
        db.flush()
        proj = ProjectRun(
            id="parity-baseline-01",
            title=golden["outline"].get("project_name") or "Parity Baseline",
            client_name="Internal Parity",
            project_type="high_rise_commercial",
            gfa_sqm=outline_obj.gfa_sqm,
            target_duration_months=int(round(outline_obj.duration_months)),
            pipeline_stage="READY",
            boq_params_json=json.dumps(outline_dict),
            created_by_id=user.id,
        )
        db.add(proj)
        db.commit()

        # 1. Quantity-level checks using Planie's current default templates
        tw_m = golden["temp_work"].get("metrics") or {}
        wf = golden["workers_facility"]
        sup = golden.get("support_metrics") or {}
        out_g = golden["outline"]

        qty_probe_inputs = [
            BOQItemInput(
                item_code="PROBE-CONC",
                work_package="Prelim: Temp. Works",
                description="Concrete Index (Planie default 0.30 vs Excel 0.25)",
                formula_code="PRELIM_CONCRETE_INDEX",
                inputs={"equiv_thickness_m": 0.30},
                currency="IDR",
                unit_rate_native=0.0,
            ),
            BOQItemInput(
                item_code="PROBE-REBAR",
                work_package="Prelim: Temp. Works",
                description="Rebar Index (Planie default 120 vs Excel 160)",
                formula_code="PRELIM_REBAR_INDEX",
                inputs={
                    "concrete_m3": float(out_g.get("concrete_volume_m3") or 0.0),
                    "steel_ratio_kg_m3": 120.0,
                },
                currency="IDR",
                unit_rate_native=0.0,
            ),
            BOQItemInput(
                item_code="PROBE-TEST-CONC",
                work_package="Prelim: Temp. Works",
                description="Concrete Compression Tests",
                formula_code="PRELIM_MATERIAL_TESTS",
                inputs={
                    "included_in_direct": 0.0,
                    "volume_qty": float(out_g.get("concrete_volume_m3") or 0.0),
                    "lot_interval": 50.0,
                    "samples_per_lot": 4.0,
                },
                currency="IDR",
                unit_rate_native=0.0,
            ),
            BOQItemInput(
                item_code="PROBE-TEST-REBAR",
                work_package="Prelim: Temp. Works",
                description="Rebar Strength Tests",
                formula_code="PRELIM_MATERIAL_TESTS",
                inputs={
                    "included_in_direct": 0.0,
                    "volume_qty": float(out_g.get("rebar_tonnage") or 0.0),
                    "lot_interval": 50.0,
                    "samples_per_lot": 12.0,
                },
                currency="IDR",
                unit_rate_native=0.0,
            ),
            BOQItemInput(
                item_code="PROBE-BEDENG",
                work_package="Prelim: Worker's Facility",
                description="Bedeng Area (TFA m2)",
                formula_code="PRELIM_WORKERS_FACILITY_SQM",
                inputs={"sqm_per_worker": 2.0, "common_facility_sqm": 100.0},
                currency="IDR",
                unit_rate_native=0.0,
            ),
            BOQItemInput(
                item_code="PROBE-STAFF",
                work_package="Prelim: Site Expenses",
                description="Site Staff Man-Months (headcount * duration)",
                formula_code="PRELIM_STAFF_MANMONTH",
                inputs={
                    "headcount": float(sup.get("staff_headcount") or 0.0),
                    "active_months": float(out_g.get("duration_months") or 0.0),
                    "precon_lead_months": 0.0,
                    "effective_rate": 1.0,
                },
                currency="IDR",
                unit_rate_native=0.0,
            ),
        ]

        probe_eval = {r["item_code"]: r for r in evaluate_boq_batch(db, qty_probe_inputs, outline_params=outline_dict)}

        quantity_checks = [
            {
                "metric": "Concrete Volume (m3)",
                "planie_template": "PRELIM_CONCRETE_INDEX (default 0.30)",
                "excel_qty": float(out_g.get("concrete_volume_m3") or 0.0),
                "planie_qty": probe_eval["PROBE-CONC"]["computed_quantity"],
            },
            {
                "metric": "Rebar Tonnage (ton)",
                "planie_template": "PRELIM_REBAR_INDEX (default 120 kg/m3)",
                "excel_qty": float(out_g.get("rebar_tonnage") or 0.0),
                "planie_qty": probe_eval["PROBE-REBAR"]["computed_quantity"],
            },
            {
                "metric": "Concrete Test Samples (pcs)",
                "planie_template": "PRELIM_MATERIAL_TESTS",
                "excel_qty": float(tw_m.get("a2_concrete_test_pcs") or 0.0),
                "planie_qty": probe_eval["PROBE-TEST-CONC"]["computed_quantity"],
            },
            {
                "metric": "Rebar Test Samples (pcs)",
                "planie_template": "PRELIM_MATERIAL_TESTS",
                "excel_qty": float(tw_m.get("a2_rebar_test_pcs") or 0.0),
                "planie_qty": probe_eval["PROBE-TEST-REBAR"]["computed_quantity"],
            },
            {
                "metric": "Worker Bedeng Area (m2 TFA)",
                "planie_template": "PRELIM_WORKERS_FACILITY_SQM",
                "excel_qty": float(wf.get("bedeng_area_sqm") or 0.0),
                "planie_qty": probe_eval["PROBE-BEDENG"]["computed_quantity"],
            },
            {
                "metric": "Total Staff Man-Months",
                "planie_template": "PRELIM_STAFF_MANMONTH (flat)",
                "excel_qty": float(sup.get("staff_manmonth_total") or 0.0),
                "planie_qty": probe_eval["PROBE-STAFF"]["computed_quantity"],
            },
        ]
        for qc in quantity_checks:
            qc["delta"] = round(qc["planie_qty"] - qc["excel_qty"], 4)
            qc["delta_pct"] = _pct_diff(qc["planie_qty"], qc["excel_qty"])

        # 2. Cost-level baseline coverage across A, C, B sections
        # Only sections where Planie has a template or lump-sum support count toward current baseline;
        # GAP_MISSING_CALCULATOR sections report 0 until their calculator is built in Phases 2-3.
        section_rows: list[dict[str, Any]] = []
        boq_items_for_summary: list[BOQItemInput] = []

        def _process_group(wp_name: str, items_list: list[dict[str, Any]]) -> None:
            for sec in items_list:
                code = sec["code"]
                excel_idr = float(sec.get("primary_idr") or 0.0)
                meta = SECTION_GAP_CATALOG.get(
                    code, {"status": "GAP_MISSING_CALCULATOR", "template": "NONE", "note": "Unmapped section"}
                )
                status = meta["status"]
                # Today Planie can only model RATE_ONLY_LUMPSUM directly via manual LS;
                # PARTIAL_TEMPLATE & GAP_MISSING_CALCULATOR lack the workbook's detailed math.
                planie_modeled_idr = excel_idr if status == "RATE_ONLY_LUMPSUM" else 0.0
                if status == "RATE_ONLY_LUMPSUM":
                    boq_items_for_summary.append(
                        BOQItemInput(
                            item_code=code,
                            wbs_code=code,
                            work_package=wp_name,  # type: ignore[arg-type]
                            section_code=code,
                            description=sec.get("label") or code,
                            manual_quantity=1.0,
                            unit="LS",
                            currency="IDR",
                            unit_rate_native=excel_idr,
                        )
                    )
                section_rows.append(
                    {
                        "work_package": wp_name,
                        "code": code,
                        "label": sec.get("label") or code,
                        "status": status,
                        "planie_template": meta["template"],
                        "excel_idr": excel_idr,
                        "planie_current_idr": planie_modeled_idr,
                        "delta_idr": round(planie_modeled_idr - excel_idr, 2),
                        "delta_pct": _pct_diff(planie_modeled_idr, excel_idr),
                        "gap_note": meta["note"],
                    }
                )

        _process_group("Prelim: Temp. Works", golden["temp_work"]["sections"])
        _process_group("Prelim: Worker's Facility", golden["workers_facility"]["sections"])
        _process_group("Prelim: Site Expenses", golden["site_expenses"]["sections"])

        evaluated = evaluate_boq_batch(db, boq_items_for_summary, outline_params=outline_dict)
        summary = build_boq_summary(proj, evaluated, outline_params=outline_dict)

        excel_total = float(golden["summary"]["total_primary_idr"])
        planie_total = float(summary.get("prelim_cost_idr") or 0.0)

        wp_excel_totals = {
            "Prelim: Temp. Works": float(golden["temp_work"]["total_primary_idr"]),
            "Prelim: Worker's Facility": float(golden["workers_facility"]["total_primary_idr"]),
            "Prelim: Site Expenses": float(golden["site_expenses"]["total_primary_idr"]),
        }
        wp_summary: list[dict[str, Any]] = []
        for wp_row in summary["work_package_breakdown"]:
            wp_name = wp_row["work_package"]
            if wp_name not in wp_excel_totals:
                continue
            ex_v = wp_excel_totals[wp_name]
            pl_v = float(wp_row["total_cost_idr"] or 0.0)
            wp_summary.append(
                {
                    "work_package": wp_name,
                    "excel_idr": ex_v,
                    "planie_lumpsum_only_idr": pl_v,
                    "unmodeled_calculator_idr": round(ex_v - pl_v, 2),
                    "lumpsum_coverage_pct": round((pl_v / ex_v) * 100.0, 2) if ex_v > 0 else 0.0,
                }
            )

        status_counts: dict[str, int] = {}
        status_idr: dict[str, float] = {}
        for sr in section_rows:
            st = sr["status"]
            status_counts[st] = status_counts.get(st, 0) + 1
            status_idr[st] = round(status_idr.get(st, 0.0) + sr["excel_idr"], 2)

        # 3. Full T&E Calculator + Outline-Profile Parity (when calculator_bundle is present)
        calc_parity: dict[str, Any] | None = None
        calc_bundle = golden.get("calculator_bundle") or {}
        if calc_bundle:
            # New outline-profile scalar checks
            new_probes = [
                BOQItemInput(
                    item_code="PROF-CONC",
                    work_package="Prelim: Temp. Works",
                    description="Concrete Index (01_OUTLINE profile)",
                    formula_code="PRELIM_CONCRETE_OUTLINE_INDEX",
                    inputs={},
                    currency="IDR",
                ),
                BOQItemInput(
                    item_code="PROF-REBAR",
                    work_package="Prelim: Temp. Works",
                    description="Rebar Index (01_OUTLINE profile)",
                    formula_code="PRELIM_REBAR_OUTLINE_INDEX",
                    inputs={"concrete_m3": float(out_g.get("concrete_volume_m3") or 0.0)},
                    currency="IDR",
                ),
                BOQItemInput(
                    item_code="PROF-TEST-CONC",
                    work_package="Prelim: Temp. Works",
                    description="Concrete Tests Exact",
                    formula_code="PRELIM_MATERIAL_TESTS_EXACT",
                    inputs={"included_in_direct": 0.0, "volume_qty": float(out_g.get("concrete_volume_m3") or 0.0), "lot_interval": 50.0, "tests_per_lot": 4.0, "samples_per_test": 1.0},
                    currency="IDR",
                ),
                BOQItemInput(
                    item_code="PROF-TEST-REB",
                    work_package="Prelim: Temp. Works",
                    description="Rebar Tests Exact",
                    formula_code="PRELIM_MATERIAL_TESTS_EXACT",
                    inputs={"included_in_direct": 0.0, "volume_qty": float(out_g.get("rebar_tonnage") or 0.0), "lot_interval": 50.0, "tests_per_lot": 4.0, "samples_per_test": 3.0},
                    currency="IDR",
                ),
                BOQItemInput(
                    item_code="PROF-BEDENG-TFA",
                    work_package="Prelim: Worker's Facility",
                    description="Bedeng TFA",
                    formula_code="PRELIM_WORKERS_FACILITY_TFA_SQM",
                    inputs={},
                    currency="IDR",
                ),
                BOQItemInput(
                    item_code="PROF-BEDENG-LT",
                    work_package="Prelim: Worker's Facility",
                    description="Bedeng LT",
                    formula_code="PRELIM_WORKERS_FACILITY_LAND_SQM",
                    inputs={},
                    currency="IDR",
                ),
            ]
            new_probe_ev = {r["item_code"]: r for r in evaluate_boq_batch(db, new_probes, outline_params=outline_dict)}
            profile_qty_checks = [
                {"metric": "Concrete Volume (m3)", "excel_qty": float(out_g.get("concrete_volume_m3") or 0.0), "planie_qty": new_probe_ev["PROF-CONC"]["computed_quantity"]},
                {"metric": "Rebar Tonnage (ton)", "excel_qty": float(out_g.get("rebar_tonnage") or 0.0), "planie_qty": new_probe_ev["PROF-REBAR"]["computed_quantity"]},
                {"metric": "Concrete Tests (pcs)", "excel_qty": float(tw_m.get("a2_concrete_test_pcs") or 0.0), "planie_qty": new_probe_ev["PROF-TEST-CONC"]["computed_quantity"]},
                {"metric": "Rebar Tests (pcs)", "excel_qty": float(tw_m.get("a2_rebar_test_pcs") or 0.0), "planie_qty": new_probe_ev["PROF-TEST-REB"]["computed_quantity"]},
                {"metric": "Bedeng TFA (m2)", "excel_qty": float(wf.get("bedeng_area_sqm") or 0.0), "planie_qty": new_probe_ev["PROF-BEDENG-TFA"]["computed_quantity"]},
                {"metric": "Bedeng LT (m2)", "excel_qty": float(wf.get("land_area_sqm") or 0.0), "planie_qty": new_probe_ev["PROF-BEDENG-LT"]["computed_quantity"]},
            ]
            for pq in profile_qty_checks:
                pq["delta_pct"] = _pct_diff(pq["planie_qty"], pq["excel_qty"])

            bundle_res = evaluate_te_calculator_bundle(calc_bundle, outline_dict)
            excel_by_sec = {r["code"]: r["excel_idr"] for r in section_rows}
            calc_map = {
                "A-6": (bundle_res.get("scaffold") or {}).get("primary_total_idr"),
                "A-7": (bundle_res.get("machinery") or {}).get("primary_total_idr"),
                "A-9": (bundle_res.get("power") or {}).get("selected_total_idr"),
                "A-10": (bundle_res.get("water") or {}).get("total_cost_idr"),
                "B-1": (bundle_res.get("staff") or {}).get("b1_primary_total_idr"),
                "B-3": (bundle_res.get("it_expense") or {}).get("total_cost_idr"),
            }
            calc_checks = []
            for sc, pl_val in calc_map.items():
                if pl_val is None:
                    continue
                ex_val = float(excel_by_sec.get(sc, 0.0))
                calc_checks.append(
                    {
                        "section": sc,
                        "excel_idr": ex_val,
                        "planie_idr": float(pl_val),
                        "delta_idr": round(float(pl_val) - ex_val, 2),
                        "delta_pct": _pct_diff(float(pl_val), ex_val),
                    }
                )
            # Full BOQ assembly substituting calculator outputs for covered sections
            full_items = []
            for sr in section_rows:
                sc = sr["code"]
                pl_v = calc_map.get(sc) if calc_map.get(sc) is not None else sr["excel_idr"]
                full_items.append(
                    BOQItemInput(
                        item_code=f"TE-{sc}",
                        wbs_code=sc,
                        work_package=sr["work_package"],  # type: ignore[arg-type]
                        section_code=sc,
                        description=sr["label"],
                        manual_quantity=1.0,
                        unit="LS",
                        currency="IDR",
                        unit_rate_native=float(pl_v),
                    )
                )
            full_eval = evaluate_boq_batch(db, full_items, outline_params=outline_dict)
            full_summary = build_boq_summary(proj, full_eval, outline_params=outline_dict)
            full_total_idr = float(full_summary.get("prelim_cost_idr") or 0.0)
            calc_parity = {
                "profile_quantity_checks": profile_qty_checks,
                "calculator_section_checks": calc_checks,
                "full_prelim_excel_idr": excel_total,
                "full_prelim_planie_idr": full_total_idr,
                "full_prelim_delta_pct": _pct_diff(full_total_idr, excel_total),
            }

        return {
            "project_name": golden["outline"].get("project_name"),
            "quantity_checks": quantity_checks,
            "work_package_summary": wp_summary,
            "section_rows": section_rows,
            "coverage_breakdown": {
                "counts_by_status": status_counts,
                "excel_idr_by_status": status_idr,
                "excel_pct_by_status": {
                    k: round((v / excel_total) * 100.0, 2) if excel_total > 0 else 0.0
                    for k, v in status_idr.items()
                },
            },
            "grand_total": {
                "excel_primary_idr": excel_total,
                "planie_lumpsum_only_idr": planie_total,
                "gap_idr": round(planie_total - excel_total, 2),
                "gap_pct": _pct_diff(planie_total, excel_total),
                "target_prelim_idr": float(golden["summary"]["target_prelim_idr"]),
                "planie_target_prelim_idr": float(summary.get("target_prelim_idr") or 0.0),
            },
            "calculator_parity": calc_parity,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 0 baseline parity comparison against Planie BOQ engine.")
    parser.add_argument("--golden", type=Path, default=REPO_ROOT / "tmp" / "mane_golden.json")
    parser.add_argument("--out-json", type=Path, default=REPO_ROOT / "tmp" / "mane_parity_baseline.json")
    parser.add_argument("--redact-amounts", action="store_true", help="Omit absolute IDR figures from stdout.")
    args = parser.parse_args()

    golden = json.loads(args.golden.read_text(encoding="utf-8"))
    report = run_te_parity(golden)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=== PHASE 0 QUANTITY CHECKS ===")
    for qc in report["quantity_checks"]:
        print(
            f"  {qc['metric']:30s} | Excel={qc['excel_qty']:10.2f} | "
            f"Planie={qc['planie_qty']:10.2f} | delta={qc['delta_pct']}%"
        )

    print("\n=== PHASE 0 COVERAGE BY GAP TYPE (% of Excel Total) ===")
    for st, pct in report["coverage_breakdown"]["excel_pct_by_status"].items():
        cnt = report["coverage_breakdown"]["counts_by_status"][st]
        print(f"  {st:26s} | sections={cnt:2d} | share={pct:6.2f}%")

    if not args.redact_amounts:
        print("\n=== WORK PACKAGE SUMMARY (IDR) ===")
        for wp in report["work_package_summary"]:
            print(
                f"  {wp['work_package']:25s} | Excel={wp['excel_idr']:16,.0f} | "
                f"LumpSumCoverage={wp['lumpsum_coverage_pct']:5.2f}%"
            )

    cp = report.get("calculator_parity")
    if cp:
        print("\n=== NEW PROFILE & CALCULATOR PARITY (AFTER PHASES 1-4) ===")
        for pq in cp["profile_quantity_checks"]:
            print(f"  {pq['metric']:26s} | Excel={pq['excel_qty']:10.2f} | Planie={pq['planie_qty']:10.2f} | delta={pq['delta_pct']}%")
        for cs in cp["calculator_section_checks"]:
            print(f"  Section {cs['section']:4s}               | delta={cs['delta_pct']}%")
        print(f"  FULL PRELIM TOTAL PARITY   | delta={cp['full_prelim_delta_pct']}%")
    print(f"\nSaved full baseline report -> {args.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
