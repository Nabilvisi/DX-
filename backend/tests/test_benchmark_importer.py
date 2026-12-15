from __future__ import annotations

import csv
import json
from pathlib import Path
import shutil

from openpyxl import Workbook, load_workbook
import pytest

from backend.scripts.import_benchmarks import (
    DEFAULT_JSON_PATH,
    SHAREPOINT_CSV_COLUMNS,
    TEMPLATE_COLUMNS,
    export_sharepoint_csv,
    generate_template,
    import_benchmarks_from_excel,
    main as cli_main,
)
from backend.services.sharepoint_provider import MicrosoftGraphSharePointProvider


def test_generate_template_contains_seed_rows_and_validations(tmp_path: Path) -> None:
    out_xlsx = tmp_path / "shimizu_benchmarks_template.xlsx"
    result = generate_template(out_xlsx, json_path=DEFAULT_JSON_PATH)
    assert result.exists()

    wb = load_workbook(out_xlsx, data_only=False)
    assert "Benchmarks" in wb.sheetnames
    assert "Instructions & Reference" in wb.sheetnames

    ws = wb["Benchmarks"]
    headers = [ws.cell(row=2, column=i + 1).value for i in range(len(TEMPLATE_COLUMNS))]
    assert headers[0] == "Project Code *"
    assert headers[5] == "GFA (m2) *"
    assert "Peak CSA Workers *" in headers

    # Rows 4..9 contain all 6 seed benchmarks
    codes = [ws.cell(row=r, column=1).value for r in range(4, 10)]
    assert len(codes) == 6
    assert "SHZ-JKT-2023-01" in codes
    assert len(ws.data_validations.dataValidation) >= 4


def test_import_valid_excel_deduplicates_and_updates_json(tmp_path: Path) -> None:
    json_copy = tmp_path / "historical_projects.json"
    shutil.copyfile(DEFAULT_JSON_PATH, json_copy)

    xlsx_path = tmp_path / "benchmarks_edit.xlsx"
    generate_template(xlsx_path, json_path=json_copy)

    wb = load_workbook(xlsx_path)
    ws = wb["Benchmarks"]

    # Update an existing row (Row 4 -> SHZ-JKT-2023-01) unit cost
    ws.cell(row=4, column=10, value=799.5)

    # Append a brand new project row (Row 10)
    new_row = [
        "SHZ-SBY-2026-07",
        "Surabaya Integrated Medical & Tower Annex",
        "Commercial High-Rise",  # friendly alias normalized to high_rise_commercial
        "Surabaya, East Java",
        2026,
        72000,
        26,
        2,
        25,
        825.0,
        "RC Core + Composite Frame",
        "Unitized Curtain Wall",
        3,       # Tower Cranes -> 72000 / 3 = 24000 sqm/TC
        None,    # Let importer compute sqm_per_tower_crane from count
        2,
        2,
        3,
        1,
        210,     # Peak CSA
        90,      # Peak MEP -> Total 300 => 41.67 per 10k sqm, 70% CSA / 30% MEP
        38.0,
        31.0,
        9.0,
        10.5,
        11.5,
    ]
    for c_idx, val in enumerate(new_row, start=1):
        ws.cell(row=10, column=c_idx, value=val)

    # Append duplicate code row (Row 11) -> latest should win cleanly via deduplication
    dup_row = list(new_row)
    dup_row[9] = 840.0  # updated unit cost
    for c_idx, val in enumerate(dup_row, start=1):
        ws.cell(row=11, column=c_idx, value=val)

    wb.save(xlsx_path)

    summary = import_benchmarks_from_excel(xlsx_path, json_path=json_copy)
    assert summary["inserted"] == 1
    assert summary["updated"] == 6
    assert summary["batch_deduplicated"] == 1
    assert summary["total_benchmarks"] == 7

    updated_payload = json.loads(json_copy.read_text(encoding="utf-8"))
    assert updated_payload["repository_metadata"]["benchmark_count"] == 7

    by_code = {p["project_code"]: p for p in updated_payload["projects"]}
    assert by_code["SHZ-JKT-2023-01"]["unit_cost_usd_per_sqm"] == 799.5
    sby = by_code["SHZ-SBY-2026-07"]
    assert sby["project_type"] == "high_rise_commercial"
    assert sby["unit_cost_usd_per_sqm"] == 840.0
    assert sby["equipment_ratios"]["sqm_per_tower_crane"] == pytest.approx(24000.0, rel=1e-3)
    assert sby["manpower_benchmarks"]["peak_workers_per_10k_sqm"] == pytest.approx(41.67, rel=1e-2)
    assert sby["manpower_benchmarks"]["csa_share_pct"] == pytest.approx(70.0, rel=1e-2)
    assert sby["manpower_benchmarks"]["mep_share_pct"] == pytest.approx(30.0, rel=1e-2)


def test_import_rejects_invalid_rows_without_corrupting_json(tmp_path: Path) -> None:
    json_copy = tmp_path / "historical_projects.json"
    shutil.copyfile(DEFAULT_JSON_PATH, json_copy)
    before_bytes = json_copy.read_bytes()

    bad_xlsx = tmp_path / "bad_benchmarks.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Benchmarks"
    ws.append([label for _k, label, _h, _w in TEMPLATE_COLUMNS])
    ws.append(
        [
            "SHZ-BAD-01",
            "Broken Tower",
            "spaceship_bay",   # invalid building type
            "Jakarta",
            2025,
            -1200,             # invalid GFA
            10,
            1,
            2,                 # invalid duration (< 3)
            0,                 # invalid unit cost
            "Steel",
            "Glass",
            None,
            None,              # missing crane count and sqm_per_tc
            1,
            1,
            1,
            1,
            0,
            0,                 # total workers = 0
        ]
    )
    wb.save(bad_xlsx)

    with pytest.raises(ValueError) as exc_info:
        import_benchmarks_from_excel(bad_xlsx, json_path=json_copy)

    err_msg = str(exc_info.value)
    assert "Row 2 [SHZ-BAD-01]" in err_msg
    assert json_copy.read_bytes() == before_bytes


def test_export_sharepoint_csv_roundtrips_through_graph_mapper(tmp_path: Path) -> None:
    csv_path = tmp_path / "sharepoint_benchmarks.csv"
    res = export_sharepoint_csv(csv_path, json_path=DEFAULT_JSON_PATH)
    assert res["exported_count"] == 6
    assert csv_path.exists()

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == SHAREPOINT_CSV_COLUMNS
        rows = list(reader)

    assert len(rows) == 6
    mapper = MicrosoftGraphSharePointProvider()
    for row in rows:
        # Both full payload mapping and flat-column mapping should yield valid canonical items
        mapped_full = mapper.map_sharepoint_item(row)
        assert mapped_full is not None
        assert mapped_full["project_code"] == row["ProjectCode"]

        flat_only = {k: v for k, v in row.items() if k != "BenchmarkPayloadJson"}
        mapped_flat = mapper.map_sharepoint_item(flat_only)
        assert mapped_flat is not None
        assert mapped_flat["gfa_sqm"] == pytest.approx(float(row["GFA_sqm"]), rel=1e-3)


def test_cli_entrypoint_end_to_end(tmp_path: Path) -> None:
    tpl = tmp_path / "cli_tpl.xlsx"
    csv_out = tmp_path / "cli_sp.csv"
    assert cli_main(["--generate-template", str(tpl), "--json-path", str(DEFAULT_JSON_PATH)]) == 0
    assert tpl.exists()
    assert cli_main(["--export-sharepoint-csv", str(csv_out), "--json-path", str(DEFAULT_JSON_PATH)]) == 0
    assert csv_out.exists()
