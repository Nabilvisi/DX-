from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.config import settings
from backend.database import get_db
from backend.models import AuditLog
from backend.scripts.import_benchmarks import DEFAULT_JSON_PATH, TEMPLATE_COLUMNS, generate_template


def test_local_excel_sync_reload_and_audit(
    client: TestClient,
    pm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "SHAREPOINT_TENANT_ID", None)
    xlsx_path = tmp_path / "onedrive_benchmarks.xlsx"
    generate_template(xlsx_path, json_path=DEFAULT_JSON_PATH)

    wb = load_workbook(xlsx_path)
    ws = wb["Benchmarks"]
    new_row = [
        "SHZ-MDN-2026-09",
        "Medan Regional Logistics & Plant Hub",
        "industrial_factory",
        "Medan, North Sumatra",
        2026,
        52000,
        2,
        0,
        17,
        645.0,
        "PEB Steel Frame + Piles",
        "PIR Insulated Panels",
        1,
        52000,
        1,
        2,
        3,
        3,
        140,
        85,
        35.0,
        34.0,
        8.0,
        11.5,
        11.5,
    ]
    for c_idx, val in enumerate(new_row, start=1):
        ws.cell(row=10, column=c_idx, value=val)
    wb.save(xlsx_path)

    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", str(xlsx_path))

    sync_resp = client.post("/api/benchmarks/sync", headers=pm_headers)
    assert sync_resp.status_code == 200, sync_resp.text
    sync_body = sync_resp.json()
    assert sync_body["status"] == "LOCAL_FALLBACK"
    assert sync_body["source"] == "local_excel_sync"
    assert sync_body["record_count"] == 7
    assert "onedrive_benchmarks.xlsx" in sync_body["detail"]

    list_resp = client.get("/api/benchmarks", headers=pm_headers)
    assert list_resp.status_code == 200
    codes = {p["project_code"] for p in list_resp.json()["projects"]}
    assert "SHZ-MDN-2026-09" in codes
    assert len(codes) == 7

    readiness_resp = client.get("/api/system/readiness", headers=pm_headers)
    assert readiness_resp.status_code == 200
    sp_comp = readiness_resp.json()["components"]["sharepoint_graph"]
    assert sp_comp["status"] == "LOCAL_FALLBACK"
    assert sp_comp["active_provider"] == "local_excel_sync"

    # Verify BENCHMARKS_SYNCED audit record
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        audit = db.query(AuditLog).filter(AuditLog.action == "BENCHMARKS_SYNCED").first()
        assert audit is not None
        assert "local_excel_sync" in audit.details_json
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_local_excel_missing_and_malformed_fallback_to_json(
    client: TestClient,
    pm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "SHAREPOINT_TENANT_ID", None)

    # 1. Missing Excel path falls back cleanly to historical_projects.json (6 records)
    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", str(tmp_path / "does_not_exist.xlsx"))
    missing_resp = client.post("/api/benchmarks/sync", headers=pm_headers)
    assert missing_resp.status_code == 200
    m_body = missing_resp.json()
    assert m_body["status"] == "LOCAL_FALLBACK"
    assert m_body["source"] == "local_json_mirror"
    assert m_body["record_count"] == 6
    assert m_body["error_class"] == "FileNotFoundError"

    # 2. Malformed Excel row falls back gracefully to historical_projects.json
    bad_xlsx = tmp_path / "bad_benchmarks.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Benchmarks"
    ws.append([label for _k, label, _h, _w in TEMPLATE_COLUMNS])
    ws.append(["BAD-01", "Bad Project", "invalid_type", "Jakarta", 2025, -500, 10, 0, 1, 0, "RC", "Glass"])
    wb.save(bad_xlsx)

    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", str(bad_xlsx))
    bad_resp = client.post("/api/benchmarks/sync", headers=pm_headers)
    assert bad_resp.status_code == 200
    b_body = bad_resp.json()
    assert b_body["status"] == "LOCAL_FALLBACK"
    assert b_body["source"] == "local_json_mirror"
    assert b_body["record_count"] == 6
    assert b_body["error_class"] == "ValueError"
    assert "historical_projects.json" in b_body["detail"]
