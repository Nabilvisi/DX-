from __future__ import annotations

import io
import json
from pathlib import Path

import ezdxf
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.config import settings
from backend.services import file_parser, vision_extractor


def _build_realistic_spec_pdf(path: Path) -> bytes:
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(48, h - 55, "SHIMIZU TENDER TECHNICAL SPECIFICATION")
    c.setFont("Helvetica", 10)
    lines = [
        "Project Title: Sudirman-TB Simatupang Commercial Tower",
        "Project Location: South Jakarta",
        "Gross Floor Area (GFA): 78,500 m2 across 32 Floors + 3 Basements",
        "Structural System: RC / SRC Core Wall with Outrigger Belt Truss and Diaphragm Wall",
        "Facade System: Unitized Curtain Wall with Low-E Double Glazing",
        "Vertical Plant: 3x Tower Crane + 2x Passenger Hoist + Centrifugal Chiller",
    ]
    y = h - 90
    for line in lines:
        c.drawString(48, y, line)
        y -= 18
    c.showPage()
    c.save()
    return path.read_bytes()


def _build_realistic_mspdi_xml(path: Path) -> bytes:
    activities = [
        ("1", "1.1", 2, "Bored Foundation Piling", "2026-06-01T08:00:00", "2026-08-15T17:00:00", "PT480H0M0S", 100),
        ("2", "1.2", 2, "Diaphragm Wall & Earth Retention", "2026-06-20T08:00:00", "2026-09-10T17:00:00", "PT440H0M0S", 100),
        ("3", "1.3", 2, "Basement Excavation B1-B3", "2026-08-20T08:00:00", "2026-11-30T17:00:00", "PT520H0M0S", 85),
        ("4", "1.4", 2, "Mat Foundation & Basement Slabs", "2026-11-15T08:00:00", "2027-02-10T17:00:00", "PT460H0M0S", 70),
        ("5", "2.1", 2, "Tower Core Wall Hydraulic Jumpform", "2027-01-15T08:00:00", "2027-08-25T17:00:00", "PT1120H0M0S", 35),
        ("6", "2.2", 2, "Post-Tensioned Typical Floor Slabs", "2027-02-20T08:00:00", "2027-10-30T17:00:00", "PT1360H0M0S", 20),
        ("7", "3.1", 2, "Unitized Curtain Wall Installation", "2027-05-10T08:00:00", "2027-12-20T17:00:00", "PT1200H0M0S", 10),
        ("8", "4.1", 2, "20kV Switchgear & Chiller Plant Rigging", "2027-07-01T08:00:00", "2028-01-15T17:00:00", "PT1040H0M0S", 0),
        ("9", "4.2", 2, "Architectural Interior Fit-Out", "2027-09-01T08:00:00", "2028-03-30T17:00:00", "PT1120H0M0S", 0),
        ("10", "4.3", 2, "Integrated MEP Testing & Commissioning", "2028-02-15T08:00:00", "2028-05-15T17:00:00", "PT480H0M0S", 0),
    ]
    task_nodes = [
        "<Task><UID>0</UID><Name>Commercial Tower Master Schedule</Name><Summary>1</Summary></Task>",
        "<Task><UID>100</UID><Name>Phase 1 - Substructure Summary</Name><WBS>1</WBS><OutlineLevel>1</OutlineLevel><Summary>1</Summary></Task>",
        "<Task><UID>200</UID><Name>Phase 2 - Superstructure Summary</Name><WBS>2</WBS><OutlineLevel>1</OutlineLevel><Summary>1</Summary></Task>",
    ]
    for uid, wbs, lvl, name, st, fn, dur, pct in activities:
        safe_name = name.replace("&", "&amp;")
        task_nodes.append(
            f"<Task><UID>{uid}</UID><WBS>{wbs}</WBS><OutlineLevel>{lvl}</OutlineLevel>"
            f"<Name>{safe_name}</Name><Start>{st}</Start><Finish>{fn}</Finish>"
            f"<Duration>{dur}</Duration><PercentComplete>{pct}</PercentComplete><Summary>0</Summary></Task>"
        )

    xml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Project xmlns="http://schemas.microsoft.com/project">\n'
        "  <Tasks>\n    "
        + "\n    ".join(task_nodes)
        + "\n  </Tasks>\n</Project>\n"
    )
    path.write_text(xml_text, encoding="utf-8")
    return path.read_bytes()


def _build_area_boq_xlsx(path: Path) -> bytes:
    wb = Workbook()
    ws_area = wb.active
    ws_area.title = "Area Breakdown"
    ws_area.append(["Zone", "Floor Range", "Area Breakdown", "Unit"])
    ws_area.append(["Basement Parking & Plant", "B3-B1", 12500, "sqm"])
    ws_area.append(["Retail Podium", "L1-L4", 14000, "sqm"])
    ws_area.append(["Typical Office Tower", "L5-L32", 52000, "sqm"])
    ws_area.append(["Total GFA", "All Levels", "78,500 sqm", "sqm"])

    ws_boq = wb.create_sheet("BOQ Cost Summary")
    ws_boq.append(["Division", "Description", "Estimated Amount (USD)"])
    ws_boq.append(["Div 03", "Substructure & Concrete Structure", 24200000])
    ws_boq.append(["Div 23/26", "MEP Plant & Electrical Systems", 18400000])
    ws_boq.append(["Div 08", "Unitized Facade Envelope", 11500000])
    wb.save(path)
    return path.read_bytes()


def _build_cad_site_plan_dxf(path: Path) -> bytes:
    doc = ezdxf.new("R2010")
    doc.layers.add("SITE_BOUNDARY")
    doc.layers.add("TOWER_CORE")
    doc.layers.add("CRANE_ZONE")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (80, 0), (80, 60), (0, 60), (0, 0)], dxfattribs={"layer": "SITE_BOUNDARY"})
    msp.add_mtext("SHIMIZU SITE PLAN - GFA 78,500 m2 - 32 Floors + 3 Basements", dxfattribs={"layer": "TOWER_CORE"})
    doc.saveas(path)
    return path.read_bytes()


def _build_raster_drawing_png(path: Path) -> bytes:
    img = Image.new("RGB", (320, 200), color="#0F2744")
    img.save(path, format="PNG")
    return path.read_bytes()


def test_multifile_bundle_upload_fusion_scurve_and_cm_redaction(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(file_parser, "_local_ocr_available", lambda: False)
    monkeypatch.setattr(vision_extractor, "extract_with_vision", lambda imgs, fn: None)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)

    pdf_bytes = _build_realistic_spec_pdf(tmp_path / "technical_spec.pdf")
    xml_bytes = _build_realistic_mspdi_xml(tmp_path / "ms_project_schedule.xml")
    xlsx_bytes = _build_area_boq_xlsx(tmp_path / "area_and_boq.xlsx")
    dxf_bytes = _build_cad_site_plan_dxf(tmp_path / "site_plan.dxf")
    png_bytes = _build_raster_drawing_png(tmp_path / "elevation_scan.png")

    resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "South Jakarta Mixed Commercial Tower",
            "client_name": "PT Graha Executive Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "78500",
            "target_duration_months": "24",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files=[
            ("files", ("technical_spec.pdf", pdf_bytes, "application/pdf")),
            ("files", ("ms_project_schedule.xml", xml_bytes, "application/xml")),
            (
                "files",
                (
                    "area_and_boq.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            ),
            ("files", ("site_plan.dxf", dxf_bytes, "application/dxf")),
            ("files", ("elevation_scan.png", png_bytes, "image/png")),
        ],
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    project_id = created["id"]
    assert created["pipeline_stage"] == "LAUNCH"
    assert len(created["files_accepted"]) == 5

    methods = {item["filename"]: item["extraction_method"] for item in created["parsing_telemetry"]}
    assert methods == {
        "technical_spec.pdf": "native_text",
        "ms_project_schedule.xml": "mspdi_xml",
        "area_and_boq.xlsx": "tabular_boq_xlsx",
        "site_plan.dxf": "dxf_parser",
        "elevation_scan.png": "ocr_unavailable_fallback",
    }

    # Verify WBS seeding kept exact 10 MSPDI tasks without BOQ sheet contamination
    tasks_resp = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200
    tasks_body = tasks_resp.json()
    assert tasks_body["schedule_source"] == "uploaded_schedule"
    assert len(tasks_body["tasks"]) == 10
    assert tasks_body["tasks"][0]["task_name"] == "Bored Foundation Piling"

    # Verify PM dashboard fusion & S-curve output
    pm_dash = client.get(f"/api/projects/{project_id}", headers=pm_headers).json()
    highlights = pm_dash["parsed_highlights"]
    assert highlights["detected_gfa_sqm"] == 78500.0
    assert highlights["detected_floors"] == 32
    assert highlights["detected_basements"] == 3
    assert highlights["detected_location"] == "South Jakarta"
    assert "RC / SRC" in (highlights["detected_structural_system"] or "")
    assert "Diaphragm Wall" in highlights["detected_systems"]

    scurve = pm_dash["schedule_module"]["scurve"]
    assert len(scurve) == pm_dash["effective_duration_months"]
    assert scurve[-1]["planned_pct"] == 100.0
    assert scurve[-1]["projected_pct"] == 100.0
    assert pm_dash["cost_module"] is not None
    assert pm_dash["kpis"]["preliminary_cost_millions"] is not None

    # Verify strict CM commercial redaction on the multi-file project
    cm_dash = client.get(f"/api/projects/{project_id}", headers=cm_headers).json()
    assert cm_dash["cost_restricted"] is True
    assert cm_dash["active_mode"] == "construction"
    assert cm_dash["cost_module"] is None
    assert cm_dash["procurement_module"] is None
    assert cm_dash["kpis"]["preliminary_cost_millions"] is None
    assert cm_dash["kpis"]["preliminary_cost_usd"] is None
    assert cm_dash["kpis"]["unit_cost_usd_per_sqm"] is None
    for b in cm_dash["matched_benchmarks"]:
        assert "unit_cost_usd_per_sqm" not in b
        assert "cost_distribution_pct" not in b


def test_multifile_sample_28_task_wbs_and_unit_edge_cases(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
) -> None:
    # Verify diverse GFA unit & number representations
    for text, expected in [
        ("Gross Floor Area: 78,500 m2", 78500.0),
        ("Total GFA: 78,500.0 m²", 78500.0),
        ("Area GFA = 78.500 m^2", 78500.0),
        ("Total GFA (sqm): 78,500", 78500.0),
    ]:
        parsed = file_parser._extract_entities_from_text(text)
        assert parsed["detected_gfa_sqm"] == expected

    # Verify non-schedule BOQ XLSX + DXF + PNG alongside sample 28-task schedule
    monkeypatch.setattr(file_parser, "_local_ocr_available", lambda: False)
    monkeypatch.setattr(vision_extractor, "extract_with_vision", lambda imgs, fn: None)
    xlsx_bytes = _build_area_boq_xlsx(tmp_path / "area_and_boq.xlsx")
    dxf_bytes = _build_cad_site_plan_dxf(tmp_path / "site_plan.dxf")

    resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Sample 28-Task Fusion Tower",
            "client_name": "Client Executive Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "78500",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
        files=[
            (
                "files",
                (
                    "area_and_boq.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            ),
            ("files", ("site_plan.dxf", dxf_bytes, "application/dxf")),
        ],
    )
    assert resp.status_code == 201, resp.text
    project_id = resp.json()["id"]

    tasks = client.get(f"/api/projects/{project_id}/tasks", headers=pm_headers).json()["tasks"]
    assert len(tasks) == 28

    cm_dash = client.get(f"/api/projects/{project_id}", headers=cm_headers).json()
    assert cm_dash["cost_restricted"] is True
    assert cm_dash["cost_module"] is None
    assert cm_dash["parsed_highlights"]["detected_gfa_sqm"] in (62000.0, 78500.0)
