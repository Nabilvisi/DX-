from __future__ import annotations

import io
import ezdxf
from fastapi.testclient import TestClient
import pandas as pd
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.config import settings
from backend.services import file_parser, vision_extractor


def _make_shapes_only_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.rect(50, 50, 300, 300, stroke=1, fill=0)
    c.line(50, 50, 350, 350)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_scanned_pdf_fallback_and_vision_override(monkeypatch) -> None:
    pdf_bytes = _make_shapes_only_pdf()

    monkeypatch.setattr(file_parser, "_local_ocr_available", lambda: False)
    monkeypatch.setattr(vision_extractor, "extract_with_vision", lambda imgs, fn: None)

    fallback = file_parser.parse_uploaded_file(pdf_bytes, "scanned_blueprint.pdf")
    assert fallback["extraction_method"] == "ocr_unavailable_fallback"
    assert fallback["pages_processed"] == 1
    assert fallback["notice"]

    monkeypatch.setattr(
        vision_extractor,
        "extract_with_vision",
        lambda imgs, fn: {
            "project_title": "Vision Tower",
            "gfa_sqm": 62000,
            "floors_above": 32,
            "basements": 3,
            "structural_system": "RC Core Wall",
            "equipment_hints": ["Tower Crane"],
            "long_lead_items": ["20kV Switchgear"],
            "confidence_0_to_100": 92,
        },
    )
    vision_res = file_parser.parse_uploaded_file(pdf_bytes, "scanned_blueprint.pdf")
    assert vision_res["extraction_method"] == "vision_ai"
    assert vision_res["detected_gfa_sqm"] == 62000.0
    assert vision_res["ocr_confidence"] == 92.0


def test_mspdi_xml_dxf_xlsx_and_png_parsers(monkeypatch) -> None:
    # 1. MSPDI XML
    xml_bytes = """<?xml version="1.0" encoding="UTF-8"?>
<Project xmlns="http://schemas.microsoft.com/project">
  <Tasks>
    <Task><UID>0</UID><Name>Root Project</Name><Summary>1</Summary></Task>
    <Task><UID>1</UID><Name>Bored Foundation Piling</Name><WBS>1.1</WBS><OutlineLevel>2</OutlineLevel><Start>2026-06-01T08:00:00</Start><Finish>2026-08-15T17:00:00</Finish><Duration>PT480H0M0S</Duration><PercentComplete>100</PercentComplete><Summary>0</Summary></Task>
    <Task><UID>2</UID><Name>Core Wall Jumpform</Name><WBS>2.1</WBS><OutlineLevel>2</OutlineLevel><Start>2026-08-16T08:00:00</Start><Finish>2027-02-28T17:00:00</Finish><Duration>PT960H0M0S</Duration><PercentComplete>50</PercentComplete><Summary>0</Summary></Task>
    <Task><UID>3</UID><Name>Chiller &amp; MEP Commissioning</Name><WBS>4.1</WBS><OutlineLevel>2</OutlineLevel><Start>2027-03-01T08:00:00</Start><Finish>2027-06-30T17:00:00</Finish><Duration>PT640H0M0S</Duration><PercentComplete>0</PercentComplete><Summary>0</Summary></Task>
  </Tasks>
</Project>""".encode("utf-8")

    xml_res = file_parser.parse_uploaded_file(xml_bytes, "master_schedule.xml")
    assert xml_res["file_type"] == "schedule"
    assert xml_res["extraction_method"] == "mspdi_xml"
    assert xml_res["task_count"] == 3
    assert xml_res["tasks"][0]["duration_days"] == 60.0

    # 2. XLSX
    df = pd.DataFrame([{"Task Name": "Mat Foundation", "Duration": "30 days", "Start": "2026-06-01", "Finish": "2026-07-15", "% Complete": 100}])
    xbuf = io.BytesIO()
    with pd.ExcelWriter(xbuf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
    x_res = file_parser.parse_uploaded_file(xbuf.getvalue(), "sched.xlsx")
    assert x_res["extraction_method"] == "tabular_excel"

    # 3. DXF
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("PROJECT: DX TOWER - GFA 62,000 m2 - 32 storeys", dxfattribs={"height": 2.5})
    sbuf = io.StringIO()
    doc.write(sbuf)
    dxf_res = file_parser.parse_uploaded_file(sbuf.getvalue().encode("utf-8"), "floorplan.dxf")
    assert dxf_res["file_type"] == "drawing"
    assert dxf_res["extraction_method"] == "dxf_parser"
    assert dxf_res["detected_gfa_sqm"] == 62000.0

    # 4. PNG drawing
    pbuf = io.BytesIO()
    Image.new("RGB", (64, 64), color="navy").save(pbuf, format="PNG")
    monkeypatch.setattr(file_parser, "_local_ocr_available", lambda: False)
    monkeypatch.setattr(vision_extractor, "extract_with_vision", lambda imgs, fn: None)
    png_res = file_parser.parse_uploaded_file(pbuf.getvalue(), "elevation.png")
    assert png_res["file_type"] == "drawing"
    assert png_res["extraction_method"] == "ocr_unavailable_fallback"


def test_upload_security_validation(
    client: TestClient,
    pm_headers: dict[str, str],
    monkeypatch,
) -> None:
    # .exe rejected with 400
    resp_exe = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"title": "Bad File", "sync_pipeline": "true"},
        files=[("files", ("malware.exe", b"MZ\x90\x00", "application/octet-stream"))],
    )
    assert resp_exe.status_code == 400

    # fake pdf magic bytes rejected with 400
    resp_fake_pdf = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"title": "Fake PDF", "sync_pipeline": "true"},
        files=[("files", ("fake.pdf", b"NOT_A_PDF_HEADER", "application/pdf"))],
    )
    assert resp_fake_pdf.status_code == 400

    # oversize upload rejected with 413
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 0.0001)
    resp_big = client.post(
        "/api/projects",
        headers=pm_headers,
        data={"title": "Too Big", "sync_pipeline": "true"},
        files=[("files", ("spec.pdf", b"%PDF-1.4\n" + (b"0" * 512), "application/pdf"))],
    )
    assert resp_big.status_code == 413
