from __future__ import annotations

import io
from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest

from backend.config import SAMPLE_DATA_DIR
from backend.services.file_parser import parse_uploaded_file

SYNTHETIC_WP1_MSPDI_XML = """<?xml version="1.0" encoding="utf-8"?>
<Project xmlns="http://schemas.microsoft.com/project">
  <SaveVersion>14</SaveVersion>
  <Name>WP1 Synthetic Tender - Office Annex</Name>
  <Title>WP1 Synthetic Tender - Office Annex</Title>
  <ScheduleFromStart>1</ScheduleFromStart>
  <StartDate>2026-06-01T08:00:00</StartDate>
  <FinishDate>2027-01-29T17:00:00</FinishDate>
  <CalendarUID>10</CalendarUID>
  <MinutesPerDay>480</MinutesPerDay>
  <Calendars>
    <Calendar>
      <UID>10</UID>
      <Name>WP1 6-Day Synthetic Calendar</Name>
      <IsBaseCalendar>1</IsBaseCalendar>
      <WeekDays>
        <WeekDay><DayType>1</DayType><DayWorking>0</DayWorking></WeekDay>
        <WeekDay><DayType>2</DayType><DayWorking>1</DayWorking></WeekDay>
        <WeekDay><DayType>3</DayType><DayWorking>1</DayWorking></WeekDay>
        <WeekDay><DayType>4</DayType><DayWorking>1</DayWorking></WeekDay>
        <WeekDay><DayType>5</DayType><DayWorking>1</DayWorking></WeekDay>
        <WeekDay><DayType>6</DayType><DayWorking>1</DayWorking></WeekDay>
        <WeekDay><DayType>7</DayType><DayWorking>1</DayWorking></WeekDay>
      </WeekDays>
      <Exceptions>
        <Exception>
          <TimePeriod>
            <FromDate>2026-08-17T00:00:00</FromDate>
            <ToDate>2026-08-17T23:59:00</ToDate>
          </TimePeriod>
          <Name>Synthetic National Holiday</Name>
          <DayWorking>0</DayWorking>
        </Exception>
      </Exceptions>
    </Calendar>
  </Calendars>
  <Tasks>
    <Task><UID>0</UID><ID>0</ID><Name>Root</Name><WBS>0</WBS><Summary>1</Summary></Task>
    <Task>
      <UID>1</UID><ID>1</ID><Name>Site Mobilization &amp; Enabling</Name><WBS>A100</WBS>
      <Start>2026-06-01T08:00:00</Start><Finish>2026-06-26T17:00:00</Finish>
      <Duration>PT160H0M0S</Duration><PercentComplete>100</PercentComplete><Milestone>0</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
    </Task>
    <Task>
      <UID>2</UID><ID>2</ID><Name>Foundation Piling &amp; Pile Caps</Name><WBS>A101</WBS>
      <Start>2026-06-29T08:00:00</Start><Finish>2026-08-07T17:00:00</Finish>
      <Duration>PT240H0M0S</Duration><PercentComplete>50</PercentComplete><Milestone>0</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
      <PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type><LinkLag>0</LinkLag></PredecessorLink>
    </Task>
    <Task>
      <UID>3</UID><ID>3</ID><Name>Superstructure Core &amp; Slabs L1-L12</Name><WBS>A102</WBS>
      <Start>2026-07-20T08:00:00</Start><Finish>2026-11-06T17:00:00</Finish>
      <Duration>PT640H0M0S</Duration><PercentComplete>0</PercentComplete><Milestone>0</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
      <PredecessorLink><PredecessorUID>2</PredecessorUID><Type>3</Type><LinkLag>72000</LinkLag></PredecessorLink>
    </Task>
    <Task>
      <UID>4</UID><ID>4</ID><Name>Unitized Curtain Wall Facade</Name><WBS>A103</WBS>
      <Start>2026-09-14T08:00:00</Start><Finish>2026-12-18T17:00:00</Finish>
      <Duration>PT560H0M0S</Duration><PercentComplete>0</PercentComplete><Milestone>0</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
      <PredecessorLink><PredecessorUID>3</PredecessorUID><Type>3</Type><LinkLag>192000</LinkLag></PredecessorLink>
    </Task>
    <Task>
      <UID>5</UID><ID>5</ID><Name>MEP Rough-In &amp; Fit-Out</Name><WBS>A104</WBS>
      <Start>2026-10-05T08:00:00</Start><Finish>2027-01-29T17:00:00</Finish>
      <Duration>PT680H0M0S</Duration><PercentComplete>0</PercentComplete><Milestone>0</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
      <PredecessorLink><PredecessorUID>3</PredecessorUID><Type>1</Type><LinkLag>-96000</LinkLag></PredecessorLink>
      <PredecessorLink><PredecessorUID>4</PredecessorUID><Type>3</Type><LinkLag>72000</LinkLag></PredecessorLink>
    </Task>
    <Task>
      <UID>6</UID><ID>6</ID><Name>TOP Handover Milestone</Name><WBS>A105</WBS>
      <Start>2027-01-29T17:00:00</Start><Finish>2027-01-29T17:00:00</Finish>
      <Duration>PT0H0M0S</Duration><PercentComplete>0</PercentComplete><Milestone>1</Milestone><CalendarUID>10</CalendarUID><Summary>0</Summary>
      <PredecessorLink><PredecessorUID>5</PredecessorUID><Type>1</Type><LinkLag>0</LinkLag></PredecessorLink>
    </Task>
  </Tasks>
</Project>
""".encode("utf-8")


def test_csv_preserves_predecessors_and_rejects_empty() -> None:
    csv_path = SAMPLE_DATA_DIR / "commercial_tower_schedule.csv"
    parsed = parse_uploaded_file(csv_path.read_bytes(), csv_path.name)
    by_wbs = {t["wbs"]: t for t in parsed["tasks"]}

    assert by_wbs["1.1"]["predecessors"] == []
    assert by_wbs["1.2"]["predecessors"] == [
        {"predecessor_wbs": "1.1", "link_type": "SS", "lag_days": 10.0, "raw": "1SS+10d"}
    ]
    assert by_wbs["1.4"]["predecessors"] == [
        {"predecessor_wbs": "1.2", "link_type": "FS", "lag_days": 0.0, "raw": "2"},
        {"predecessor_wbs": "1.3", "link_type": "FS", "lag_days": -10.0, "raw": "3FS-10d"},
    ]

    empty_csv = b"Task_Name,WBS,Duration_Days\n"
    with pytest.raises(ValueError, match="zero valid task rows"):
        parse_uploaded_file(empty_csv, "empty_schedule.csv")


def test_xlsx_over_2000_rows_sets_truncation_notice() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws.append(["Item", "GFA (m2): 25000"])
    for idx in range(2005):
        ws.append([f"Line {idx + 1}", 100])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()

    parsed = parse_uploaded_file(buf.getvalue(), "large_boq.xlsx")
    assert parsed["file_type"] == "quantity_survey"
    assert parsed["notice"] and "2000 rows" in parsed["notice"]


def test_mspdi_intake_preserves_links_milestone_and_calendar_end_to_end(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "INT01 Synthetic Annex",
            "client_name": "Synthetic Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "20000",
            "target_duration_months": "12",
            "use_sample": "false",
            "sync_pipeline": "true",
        },
        files={"files": ("wp1_synthetic_schedule.xml", SYNTHETIC_WP1_MSPDI_XML, "application/xml")},
    )
    assert create_resp.status_code == 201, create_resp.text
    proj_id = create_resp.json()["id"]

    tasks_resp = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers)
    assert tasks_resp.status_code == 200, tasks_resp.text
    body = tasks_resp.json()

    assert len(body["calendars"]) == 1
    cal = body["calendars"][0]
    assert cal["name"] == "WP1 6-Day Synthetic Calendar"
    assert cal["working_days"] == [2, 3, 4, 5, 6, 7]
    assert cal["exceptions"][0]["from_date"] == "2026-08-17"

    by_wbs = {t["wbs_code"]: t for t in body["tasks"]}
    assert by_wbs["A100"]["predecessors"] == []
    assert by_wbs["A101"]["predecessors"][0]["predecessor_wbs"] == "A100"
    assert by_wbs["A102"]["predecessors"][0]["link_type"] == "SS"
    assert by_wbs["A102"]["predecessors"][0]["lag_days"] == 15.0
    assert len(by_wbs["A104"]["predecessors"]) == 2
    assert by_wbs["A104"]["predecessors"][0]["lag_days"] == -20.0

    ms = by_wbs["A105"]
    assert ms["is_milestone"] is True
    assert ms["duration_weeks"] == 0.0
    assert ms["weight_pct"] == 0.0
    assert ms["calendar_name"] == "WP1 6-Day Synthetic Calendar"
    assert ms["predecessors"][0]["predecessor_wbs"] == "A104"

    # PATCH /tasks round-trip preserves links, milestone, and calendar
    patch_payload = {
        "tasks": [
            {
                "wbs_code": t["wbs_code"],
                "task_name": t["task_name"],
                "work_package": t["work_package"],
                "start_week": t["start_week"],
                "duration_weeks": t["duration_weeks"],
                "weight_pct": t["weight_pct"],
                "percent_complete": t["percent_complete"],
                "is_milestone": t["is_milestone"],
                "calendar_name": t["calendar_name"],
                "predecessors": t["predecessors"],
            }
            for t in body["tasks"]
        ]
    }
    patch_resp = client.patch(f"/api/projects/{proj_id}/tasks", headers=pm_headers, json=patch_payload)
    assert patch_resp.status_code == 200, patch_resp.text

    after_tasks = client.get(f"/api/projects/{proj_id}/tasks", headers=pm_headers).json()["tasks"]
    after_ms = next(t for t in after_tasks if t["wbs_code"] == "A105")
    assert after_ms["is_milestone"] is True
    assert after_ms["duration_weeks"] == 0.0
    assert after_ms["weight_pct"] == 0.0
    assert after_ms["calendar_name"] == "WP1 6-Day Synthetic Calendar"
    assert after_ms["predecessors"][0]["predecessor_wbs"] == "A104"
