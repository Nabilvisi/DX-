from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook

from backend.scripts.te_parity_extract import (
    clean_te_workbook_openpyxl,
    extract_te_golden,
)
from backend.scripts.te_parity_run import run_te_parity


def _build_synthetic_te_workbook(path: Path) -> None:
    wb = Workbook()

    # 1. 01_OUTLINE
    ws_o = wb.active
    ws_o.title = "01_OUTLINE"
    ws_o["F4"] = "Synthetic Test Tower"
    ws_o["F6"] = "HIGH RISE"
    ws_o["F8"] = "Commercial"
    ws_o["F11"] = True
    ws_o["F26"] = 100_000_000_000.0
    ws_o["F28"] = 10_000_000.0
    ws_o["G30"] = 12.0
    ws_o["I31"], ws_o["K31"], ws_o["G31"] = 1.0, 2.0, 2.0
    ws_o["I32"], ws_o["K32"], ws_o["G32"] = 2.0, 4.0, 3.0
    ws_o["I33"], ws_o["K33"], ws_o["G33"] = 4.0, 9.0, 6.0
    ws_o["I34"], ws_o["K34"], ws_o["G34"] = 6.0, 11.0, 6.0
    ws_o["I35"], ws_o["K35"], ws_o["G35"] = 7.0, 12.0, 6.0
    ws_o["F37"] = 4000.0
    ws_o["F39"] = 2500.0
    ws_o["F41"] = 10000.0
    ws_o["F43"] = 10
    ws_o["F46"] = True
    ws_o["E53"] = "=SUM(E50:F52)"  # intentional legacy typo to verify cleaner
    ws_o["G55"] = 2500.0  # ROUNDUP(10000*0.25, -2)
    ws_o["G56"] = 400.0   # ROUNDUP(2500*160/1000, -1)
    ws_o["G58"] = 16000.0
    ws_o["G59"] = 100.0

    # 2. TEMP. WORK
    ws_tw = wb.create_sheet("TEMP. WORK")
    temp_sections = [
        (15, "A-1", "SURVEY & MARKING", 10_000_000.0, 10_000_000.0),
        (16, "A-2", "EXAMINATION & STUDY", 20_000_000.0, 20_000_000.0),
        (17, "A-3", "TEMPORARY FENCE", 30_000_000.0, 30_000_000.0),
        (18, "A-4", "TEMPORARY BUILDING", 40_000_000.0, 40_000_000.0),
        (19, "A-5", "TEMPORARY ACCESS & YARD", 50_000_000.0, 50_000_000.0),
        (20, "A-6", "SCAFFOLDING", 100_000_000.0, 80_000_000.0),
        (21, "A-7", "MACHINERY", 200_000_000.0, 180_000_000.0),
        (22, "A-8", "CONSUMABLE TOOLS", 15_000_000.0, 15_000_000.0),
        (23, "A-9", "POWER SUPPLY", 150_000_000.0, 150_000_000.0),
        (24, "A-10", "WATER SUPPLY", 60_000_000.0, 60_000_000.0),
        (25, "A-11", "CURING", 5_000_000.0, 5_000_000.0),
        (26, "A-12", "CLEANING", 25_000_000.0, 25_000_000.0),
        (27, "A-13", "TEMPORARY TRANSPORTATION", 0.0, 0.0),
        (28, "A-14", "SEWAGE & DRAINAGE", 10_000_000.0, 10_000_000.0),
        (29, "A-15", "DRAWING & AS BUILT DOCUMENTS", 10_000_000.0, 10_000_000.0),
        (30, "A-16", "MISCELLANEOUS TEMPORARY WORKS", 30_000_000.0, 20_000_000.0),
        (31, "A-17", "TEMP. SUPPORT FOR CONSTRUCTION METHOD", 20_000_000.0, 20_000_000.0),
    ]
    for r, code, lbl, p_v, a_v in temp_sections:
        ws_tw.cell(r, 1, code)
        ws_tw.cell(r, 2, lbl)
        ws_tw.cell(r, 13, p_v)
        ws_tw.cell(r, 14, a_v)
    ws_tw["M33"] = sum(x[3] for x in temp_sections)
    ws_tw["N33"] = sum(x[4] for x in temp_sections)
    ws_tw["H49"] = 96.0
    ws_tw["H50"] = 200.0

    # 3. WORKER'S FACILITY
    ws_wf = wb.create_sheet("WORKER'S FACILITY")
    ws_wf["K5"] = 100.0
    ws_wf["K6"] = 250.0
    ws_wf["K7"] = 200.0
    ws_wf["K8"] = 400.0
    ws_wf["K9"] = 300.0
    wf_sections = [
        (15, "C-1", "LAND RENT", 50_000_000.0),
        (16, "C-2", "BEDENG FENCE", 10_000_000.0),
        (17, "C-3", "TEMPORARY BUILDING", 120_000_000.0),
        (18, "C-4", "TRANSPORTATION", 80_000_000.0),
        (19, "C-5", "CONSUMABLE TOOLS", 30_000_000.0),
        (20, "C-6", "CLEANING", 15_000_000.0),
        (21, "C-7", "SEWAGE & DRAINAGE", 10_000_000.0),
    ]
    for r, code, lbl, p_v in wf_sections:
        ws_wf.cell(r, 1, code)
        ws_wf.cell(r, 2, lbl)
        ws_wf.cell(r, 13, p_v)
    ws_wf["M33"] = sum(x[3] for x in wf_sections)

    # 4. EXPSENSE
    ws_ex = wb.create_sheet("EXPSENSE")
    ex_sections = [
        (15, "B-1", "SALARIES TO EMPLOYEES", 1_000_000_000.0, 850_000_000.0),
        (16, "B-2", "LAND HOUSE & RENT", 40_000_000.0, 40_000_000.0),
        (17, "B-3", "IT EXPENSES", 60_000_000.0, 60_000_000.0),
        (18, "B-4", "STATIONERY EXPENSES", 25_000_000.0, 25_000_000.0),
        (19, "B-5", "SAFETY & LABOUR CONTROL EXPENSES", 20_000_000.0, 20_000_000.0),
        (20, "B-6", "REPAIR EXPENSES", 50_000_000.0, 50_000_000.0),
        (21, "B-7", "INSURANCE EXPENSES", 30_000_000.0, 30_000_000.0),
        (22, "B-8", "LEGAL WELFARE EXPENSES", 10_000_000.0, 10_000_000.0),
        (23, "B-9", "SECURITY", 60_000_000.0, 60_000_000.0),
        (24, "B-10", "MEETING EXPENSES & MISCELLANEOUS", 15_000_000.0, 15_000_000.0),
    ]
    for r, code, lbl, p_v, o_v in ex_sections:
        ws_ex.cell(r, 2, code)
        ws_ex.cell(r, 5, lbl)
        ws_ex.cell(r, 17, p_v)
        ws_ex.cell(r, 18, o_v)
    ws_ex["Q26"] = sum(x[3] for x in ex_sections)
    ws_ex["R26"] = sum(x[4] for x in ex_sections)

    # 5. B1 STAFF
    ws_st = wb.create_sheet("B1 STAFF")
    ws_st["E7"] = 20.0
    ws_st["G7"] = 18.0
    ws_st["I7"] = 2.0
    ws_st["E8"] = 200.0
    ws_st["E9"] = 212.0

    # 6. 02_SUMMARY (with hidden broken legacy rows 1..51 + clean active rows 53..81)
    ws_sm = wb.create_sheet("02_SUMMARY")
    for r in range(1, 52):
        ws_sm.row_dimensions[r].hidden = True
    ws_sm["G8"] = 16000.0
    ws_sm["G33"] = 16000.0
    ws_sm["E31"] = "='01_OUTLINE'!G61"
    for coord in ("I18", "I21", "I22", "I23", "I39", "I46", "I47", "I48"):
        ws_sm[coord] = "#REF!"

    ws_sm["E62"] = 100_000_000_000.0
    ws_sm["H63"] = 0.12
    ws_sm["E63"] = 12_000_000_000.0
    ws_sm["I68"] = ws_tw["M33"].value
    ws_sm["I69"] = ws_wf["M33"].value
    ws_sm["I70"] = ws_ex["Q26"].value
    ws_sm["I72"] = ws_sm["I68"].value + ws_sm["I69"].value + ws_sm["I70"].value
    ws_sm["E64"] = ws_sm["E63"].value - ws_sm["I72"].value
    ws_sm["K77"] = ws_tw["M33"].value
    ws_sm["K79"] = ws_ex["R26"].value
    ws_sm["K81"] = ws_sm["K77"].value + ws_sm["K79"].value

    wb.save(path)
    wb.close()


def test_synthetic_te_extract_clean_and_parity(tmp_path: Path) -> None:
    raw_xlsx = tmp_path / "synthetic_te.xlsx"
    clean_xlsx = tmp_path / "synthetic_te_clean.xlsx"
    _build_synthetic_te_workbook(raw_xlsx)

    golden = extract_te_golden(raw_xlsx)
    assert golden["diagnostics"]["visible_error_count"] == 0
    assert golden["diagnostics"]["hidden_error_count"] == 8
    assert golden["summary"]["hidden_legacy_row_count"] == 51
    assert golden["summary"]["total_primary_idr"] == 2_400_000_000.0
    assert len(golden["temp_work"]["sections"]) == 17
    assert len(golden["workers_facility"]["sections"]) == 7
    assert len(golden["site_expenses"]["sections"]) == 10

    # Clean workbook removes all #REF! and fixes 01_OUTLINE!E53
    clean_res = clean_te_workbook_openpyxl(raw_xlsx, clean_xlsx)
    assert clean_res["method"] == "openpyxl"
    assert len(clean_res["actions"]) >= 2

    wb_clean = load_workbook(clean_xlsx, data_only=False)
    try:
        assert wb_clean["01_OUTLINE"]["E53"].value == "=SUM(E50:E52)"
        for ws in wb_clean:
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if isinstance(v, str):
                        assert "#REF!" not in v
    finally:
        wb_clean.close()

    # Parity run against Planie's current BOQ engine
    report = run_te_parity(golden)
    assert report["project_name"] == "Synthetic Test Tower"
    assert len(report["quantity_checks"]) == 6
    by_metric = {q["metric"]: q for q in report["quantity_checks"]}
    # Planie default concrete index (0.30) vs synthetic 0.25 -> +20%
    assert by_metric["Concrete Volume (m3)"]["planie_qty"] == 3000.0
    assert by_metric["Concrete Volume (m3)"]["delta_pct"] == 20.0
    # Planie Bedeng formula: 200 * 2 + 100 = 500 vs Excel TFA 400 -> +25%
    assert by_metric["Worker Bedeng Area (m2 TFA)"]["planie_qty"] == 500.0
    assert by_metric["Worker Bedeng Area (m2 TFA)"]["delta_pct"] == 25.0

    # Lump-sum baseline coverage vs unmodeled calculators
    assert report["grand_total"]["excel_primary_idr"] == 2_400_000_000.0
    assert report["grand_total"]["planie_lumpsum_only_idr"] > 0.0
    assert report["grand_total"]["gap_idr"] < 0.0
    assert "GAP_MISSING_CALCULATOR" in report["coverage_breakdown"]["counts_by_status"]
