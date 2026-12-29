from __future__ import annotations

import io
from defusedxml import ElementTree as DefusedET
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.models import AuditLog
from backend.database import get_db
from backend.services.file_parser import parse_uploaded_file


def _sheet_all_text(wb) -> str:
    vals: list[str] = []
    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(values_only=True):
            for cell in row:
                if cell is not None:
                    vals.append(str(cell))
    return "\n".join(vals)


def test_mspdi_xml_and_excel_schedule_exports_with_cm_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "Zero-IT Schedule Export Tower",
            "client_name": "Shimizu Internal Review",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "62000",
            "target_duration_months": "24",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert cr.status_code == 201
    project_id = cr.json()["id"]

    # 1. MSPDI XML Export + round-trip via file_parser
    xml_resp = client.get(f"/api/projects/{project_id}/export/mspdi-xml", headers=pm_headers)
    assert xml_resp.status_code == 200
    assert "xml" in xml_resp.headers["content-type"]

    root = DefusedET.fromstring(xml_resp.content)
    ns = "{http://schemas.microsoft.com/project}"
    task_nodes = root.findall(f".//{ns}Task")
    uids = [t.findtext(f"{ns}UID") for t in task_nodes]
    assert "0" in uids  # UID=0 summary present
    assert any(t.find(f"{ns}PredecessorLink") is not None for t in task_nodes)
    assert any((t.findtext(f"{ns}Duration") or "").startswith("PT") for t in task_nodes)

    calendar = root.find(f".//{ns}Calendars/{ns}Calendar")
    assert calendar is not None
    week_days = calendar.findall(f"{ns}WeekDays/{ns}WeekDay")
    working_types = {
        int(wd.findtext(f"{ns}DayType"))
        for wd in week_days
        if wd.findtext(f"{ns}DayWorking") == "1"
    }
    assert working_types == {2, 3, 4, 5, 6, 7}
    for wd in week_days:
        if wd.findtext(f"{ns}DayWorking") == "1":
            assert len(wd.findall(f"{ns}WorkingTimes/{ns}WorkingTime")) == 2

    reparsed = parse_uploaded_file(xml_resp.content, "roundtrip_schedule.xml")
    assert reparsed["file_type"] == "schedule"
    assert reparsed["extraction_method"] == "mspdi_xml"
    assert reparsed["task_count"] == 28

    # 2. PM Excel Export (full 4 sheets incl. cost breakdown & cash flow)
    pm_xlsx_resp = client.get(f"/api/projects/{project_id}/export/excel?mode=pm", headers=pm_headers)
    assert pm_xlsx_resp.status_code == 200
    wb_pm = load_workbook(io.BytesIO(pm_xlsx_resp.content), data_only=True)
    assert wb_pm.sheetnames == ["Project KPIs", "WBS Schedule", "S-Curve & Cash Flow", "Cost Breakdown"]
    assert wb_pm["WBS Schedule"].max_row == 29  # 1 header + 28 WBS tasks
    pm_text = _sheet_all_text(wb_pm)
    assert "Estimated Preliminary Cost" in pm_text

    # 3. CM Excel Export RBAC (cannot request mode=pm; mode=construction omits cost columns & sheets)
    cm_forbidden = client.get(f"/api/projects/{project_id}/export/excel?mode=pm", headers=cm_headers)
    assert cm_forbidden.status_code == 403

    cm_xlsx_resp = client.get(f"/api/projects/{project_id}/export/excel", headers=cm_headers)
    assert cm_xlsx_resp.status_code == 200
    wb_cm = load_workbook(io.BytesIO(cm_xlsx_resp.content), data_only=True)
    assert wb_cm.sheetnames == ["Project KPIs", "WBS Schedule", "S-Curve Trajectory"]
    assert wb_cm["WBS Schedule"].max_row == 29

    cm_text = _sheet_all_text(wb_cm).lower()
    assert "$" not in cm_text
    for forbidden in ("preliminary cost", "unit rate", "outflow", "cost breakdown", "contingency"):
        assert forbidden not in cm_text, f"Commercial label '{forbidden}' leaked into CM Excel export"

    # Verify audit records created
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        logs = db.query(AuditLog).filter(AuditLog.project_id == project_id, AuditLog.action == "SCHEDULE_EXPORTED").all()
        assert len(logs) == 3
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass
