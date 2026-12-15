from __future__ import annotations

import io
import json
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.config import settings
from backend.database import get_db
from backend.main import app
from backend.models import AuditLog
from backend.scripts.import_benchmarks import DEFAULT_JSON_PATH, generate_template
from backend.services.sharepoint_provider import reset_sharepoint_provider


def _build_xlsx_bytes(tmp_path: Path, json_copy: Path, append_row: list[object] | None = None) -> bytes:
    xlsx_path = tmp_path / "upload_test.xlsx"
    generate_template(xlsx_path, json_path=json_copy)
    if append_row is not None:
        wb = load_workbook(xlsx_path)
        ws = wb["Benchmarks"]
        next_row = ws.max_row + 1
        for col_idx, val in enumerate(append_row, start=1):
            ws.cell(row=next_row, column=col_idx, value=val)
        wb.save(xlsx_path)
    return xlsx_path.read_bytes()


def test_benchmark_template_download_and_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    proc_headers: dict[str, str],
) -> None:
    cm_resp = client.get("/api/benchmarks/template", headers=cm_headers)
    assert cm_resp.status_code == 403

    proc_resp = client.get("/api/benchmarks/template", headers=proc_headers)
    assert proc_resp.status_code == 403

    pm_resp = client.get("/api/benchmarks/template", headers=pm_headers)
    assert pm_resp.status_code == 200
    assert pm_resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "shimizu_benchmarks_template.xlsx" in pm_resp.headers.get("content-disposition", "")
    assert pm_resp.content[:4] == b"PK\x03\x04"

    wb = load_workbook(io.BytesIO(pm_resp.content), data_only=False)
    assert "Benchmarks" in wb.sheetnames


def test_benchmark_excel_upload_success_validation_security_and_rbac(
    client: TestClient,
    pm_headers: dict[str, str],
    cm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    json_copy = tmp_path / "historical_projects.json"
    shutil.copyfile(DEFAULT_JSON_PATH, json_copy)
    monkeypatch.setattr(settings, "HISTORICAL_JSON_PATH", json_copy)
    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", "")
    reset_sharepoint_provider()

    before_payload = json.loads(json_copy.read_text(encoding="utf-8"))
    initial_count = len(before_payload["projects"])

    # 1. CM role blocked from uploading
    valid_row = [
        "SHZ-BDG-2026-08",
        "Bandung Innovation Hub Tower",
        "high_rise_commercial",
        "Bandung, West Java",
        2026,
        54000,
        22,
        2,
        22,
        790.0,
        "RC Core + Post-Tensioned Slab",
        "Unitized Curtain Wall",
        2,
        None,
        2,
        2,
        2,
        1,
        175,
        75,
        38.5,
        29.5,
        9.5,
        11.0,
        11.5,
    ]
    valid_bytes = _build_xlsx_bytes(tmp_path, json_copy, append_row=valid_row)

    cm_upload = client.post(
        "/api/benchmarks/upload-excel",
        headers=cm_headers,
        files={"file": ("benchmarks.xlsx", valid_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert cm_upload.status_code == 403

    # 2. Invalid extension (.txt) rejected with 400
    txt_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={"file": ("notes.txt", b"not an excel file", "text/plain")},
    )
    assert txt_resp.status_code == 400

    # 3. Spoofed .xlsx with bad magic bytes rejected with 400
    spoof_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={"file": ("fake.xlsx", b"NOT_A_ZIP_ARCHIVE", "application/octet-stream")},
    )
    assert spoof_resp.status_code == 400

    # 4. Invalid-row .xlsx rejected with 422 without modifying existing benchmark JSON
    bad_row = list(valid_row)
    bad_row[0] = "SHZ-BAD-ROW"
    bad_row[2] = "spaceship_hangar"  # unsupported building type
    bad_row[5] = -500  # invalid negative GFA
    bad_bytes = _build_xlsx_bytes(tmp_path / "bad", json_copy, append_row=bad_row)
    before_bytes = json_copy.read_bytes()

    invalid_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={"file": ("bad_benchmarks.xlsx", bad_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert invalid_resp.status_code == 422
    detail = invalid_resp.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["errors"]
    assert any("SHZ-BAD-ROW" in err for err in detail["errors"])
    assert json_copy.read_bytes() == before_bytes

    # 5. Valid .xlsx upload succeeds (200), increases count, updates provider, logs AuditLog
    ok_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={"file": ("updated_benchmarks.xlsx", valid_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    body = ok_resp.json()
    assert body["total_benchmarks"] == initial_count + 1
    assert body["record_count"] == initial_count + 1
    assert body["inserted"] == 1
    assert body["updated"] == initial_count
    assert body["source"] == "excel_ui_upload"

    # Active provider /api/benchmarks reflects the uploaded project immediately
    list_resp = client.get("/api/benchmarks", headers=pm_headers)
    assert list_resp.status_code == 200
    codes = [p["project_code"] for p in list_resp.json()["projects"]]
    assert "SHZ-BDG-2026-08" in codes
    assert len(codes) == initial_count + 1

    # AuditLog BENCHMARKS_SYNCED recorded with project_id=None
    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        audit = (
            db.query(AuditLog)
            .filter(AuditLog.action == "BENCHMARKS_SYNCED")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert audit is not None
        assert audit.project_id is None
        audit_details = json.loads(audit.details_json)
        assert audit_details["source"] == "excel_ui_upload"
        assert audit_details["record_count"] == initial_count + 1
        assert audit_details["inserted"] == 1
    finally:
        db_gen.close()

    # 6. Oversized .xlsx rejected with 413
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 0.0001)
    big_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={"file": ("oversized.xlsx", valid_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert big_resp.status_code == 413
