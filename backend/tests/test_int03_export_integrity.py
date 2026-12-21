from __future__ import annotations

import io
from defusedxml import ElementTree as DefusedET
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pptx import Presentation

from backend.services.file_parser import parse_uploaded_file
from backend.tests.test_int01_schedule_intake import SYNTHETIC_WP1_MSPDI_XML


def test_int03_mspdi_excel_pptx_export_integrity_and_roundtrip(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    cr = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "INT03 Export Integrity Annex",
            "client_name": "Synthetic Tender Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("wp1_synthetic_schedule.xml", SYNTHETIC_WP1_MSPDI_XML, "application/xml")},
    )
    assert cr.status_code == 201, cr.text
    proj_id = cr.json()["id"]

    # 1. MSPDI XML export preserves real links, milestone, calendar, chronological order, and DRAFT v1 marker
    xml_resp = client.get(f"/api/projects/{proj_id}/export/mspdi-xml?mode=pm", headers=pm_headers)
    assert xml_resp.status_code == 200
    root = DefusedET.fromstring(xml_resp.content)
    ns = "{http://schemas.microsoft.com/project}"

    assert root.findtext(f"{ns}Subject") == "DRAFT v1"
    cals = root.findall(f".//{ns}Calendars/{ns}Calendar")
    assert len(cals) == 1
    assert cals[0].findtext(f"{ns}Name") == "WP1 6-Day Synthetic Calendar"

    tasks_by_wbs: dict[str, object] = {}
    leaf_order: list[str] = []
    for t in root.findall(f".//{ns}Tasks/{ns}Task"):
        if t.findtext(f"{ns}Summary") == "0":
            wbs = t.findtext(f"{ns}WBS") or ""
            tasks_by_wbs[wbs] = t
            leaf_order.append(wbs)

    # Chronological package order puts MEP (A104) BEFORE Finishing milestone (A105)
    assert leaf_order.index("A104") < leaf_order.index("A105")

    # Zero fabricated links: A100 has no predecessors
    assert len(tasks_by_wbs["A100"].findall(f"{ns}PredecessorLink")) == 0

    # A104 has exact two links (A102 FS -20d, A103 SS +15d)
    a102_uid = tasks_by_wbs["A102"].findtext(f"{ns}UID")
    a103_uid = tasks_by_wbs["A103"].findtext(f"{ns}UID")
    a104_uid = tasks_by_wbs["A104"].findtext(f"{ns}UID")
    a104_preds = [
        (p.findtext(f"{ns}PredecessorUID"), p.findtext(f"{ns}Type"), p.findtext(f"{ns}LinkLag"))
        for p in tasks_by_wbs["A104"].findall(f"{ns}PredecessorLink")
    ]
    assert a104_preds == [(a102_uid, "1", "-96000"), (a103_uid, "3", "72000")]

    # A105 is a 0-duration milestone linked ONLY to A104 (never inverted A105 -> A104)
    a105 = tasks_by_wbs["A105"]
    assert a105.findtext(f"{ns}Milestone") == "1"
    assert a105.findtext(f"{ns}Duration") == "PT0H0M0S"
    assert a105.findtext(f"{ns}Start")[:10] == a105.findtext(f"{ns}Finish")[:10]
    a105_preds = [p.findtext(f"{ns}PredecessorUID") for p in a105.findall(f"{ns}PredecessorLink")]
    assert a105_preds == [a104_uid]

    # Round-trip re-parse preserves all 6 tasks, 0-day milestone, links, and calendar
    reparsed = parse_uploaded_file(xml_resp.content, "roundtrip_int03.xml")
    assert reparsed["task_count"] == 6
    assert reparsed["calendars"][0]["name"] == "WP1 6-Day Synthetic Calendar"
    re_by_wbs = {t["wbs"]: t for t in reparsed["tasks"]}
    assert re_by_wbs["A105"]["is_milestone"] is True
    assert re_by_wbs["A105"]["duration_days"] == 0.0
    assert re_by_wbs["A105"]["predecessors"][0]["predecessor_wbs"] == "A104"

    # 2. Excel export includes DRAFT|v1 banner, Predecessors/Milestone/Calendar columns, and 0-week milestone
    xlsx_resp = client.get(f"/api/projects/{proj_id}/export/excel?mode=pm", headers=pm_headers)
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content), data_only=True)
    assert "DRAFT | v1" in str(wb["Project KPIs"]["A1"].value)
    ws_wbs = wb["WBS Schedule"]
    assert ws_wbs.max_row == 7  # 1 header + 6 tasks
    headers = [c.value for c in ws_wbs[1]]
    assert headers[-3:] == ["Predecessors", "Milestone", "Calendar"]
    ms_row = [c.value for c in ws_wbs[7]]
    assert ms_row[0] == "A105"
    assert ms_row[4] == ms_row[5]  # Start Date == Finish Date
    assert ms_row[6] == 0.0
    assert ms_row[9] == "A104 FS"
    assert ms_row[10] == "Yes"
    assert ms_row[11] == "WP1 6-Day Synthetic Calendar"
    wb.close()

    # 3. PowerPoint export includes Rev v1 across slides
    pptx_resp = client.post(
        f"/api/projects/{proj_id}/export-pptx",
        headers=pm_headers,
        json={"draft_preview": True, "active_mode": "pm", "include_wbs": True},
    )
    assert pptx_resp.status_code == 200
    prs = Presentation(io.BytesIO(pptx_resp.content))
    for slide in prs.slides:
        text = "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)
        assert "Rev v1" in text
