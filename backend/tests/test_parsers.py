from __future__ import annotations

import io
from pathlib import Path
import pandas as pd

from backend.config import SAMPLE_DATA_DIR
from backend.services.file_parser import ensure_sample_spec_pdf, parse_uploaded_file


def test_parse_sample_ms_project_csv() -> None:
    csv_path = SAMPLE_DATA_DIR / "commercial_tower_schedule.csv"
    assert csv_path.exists()
    parsed = parse_uploaded_file(csv_path.read_bytes(), csv_path.name)
    assert parsed["file_type"] == "schedule"
    assert parsed["task_count"] == 28
    assert parsed["detected_duration_months"] in (23, 24, 25)
    phases = parsed["phase_progress_pct"]
    assert phases["Substructure"] > 80.0
    assert "Superstructure" in phases
    assert "Façade" in phases
    assert "Finishing" in phases


def test_parse_excel_xlsx_schedule() -> None:
    df = pd.DataFrame(
        [
            {
                "Task Name": "Bored Piling & Excavation",
                "Phase": "Substructure",
                "Duration": "60 days",
                "Start": "2026-06-01",
                "Finish": "2026-08-15",
                "% Complete": 100,
            },
            {
                "Task Name": "Tower Core Wall & Slab Cycle",
                "Phase": "Superstructure",
                "Duration": "180 days",
                "Start": "2026-08-16",
                "Finish": "2027-04-30",
                "% Complete": 45,
            },
            {
                "Task Name": "MEP Rough-In & Fit-Out",
                "Phase": "Finishing",
                "Duration": "150 days",
                "Start": "2027-02-01",
                "Finish": "2027-09-30",
                "% Complete": 15,
            },
        ]
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)

    parsed = parse_uploaded_file(buf.getvalue(), "ms_project_export.xlsx")
    assert parsed["file_type"] == "schedule"
    assert parsed["task_count"] == 3
    assert parsed["detected_duration_months"] >= 15


def test_generate_and_parse_consultant_spec_pdf(tmp_path: Path) -> None:
    pdf_path = ensure_sample_spec_pdf(tmp_path / "commercial_tower_specs.pdf")
    assert pdf_path.exists() and pdf_path.stat().st_size > 1200

    parsed = parse_uploaded_file(pdf_path.read_bytes(), pdf_path.name)
    assert parsed["file_type"] == "specification_pdf"
    assert parsed["page_count"] == 2
    assert parsed["detected_gfa_sqm"] == 62000.0
    assert parsed["detected_floors"] == 32
    assert parsed["detected_basements"] == 3
    assert "Unitized Curtain Wall" in parsed["detected_systems"]
    assert "Tower Crane" in parsed["detected_systems"]
