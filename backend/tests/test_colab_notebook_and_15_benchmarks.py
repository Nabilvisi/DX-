from __future__ import annotations

import ast
import io
import json
from pathlib import Path
import re
import shutil

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from backend.config import DATA_DIR, PLANIE_ROOT, settings
from backend.database import get_db
from backend.models import EstimateVersion, OutboxJob, ProjectRun
from backend.scripts.import_benchmarks import (
    CANONICAL_BUILDING_TYPES,
    DEFAULT_JSON_PATH,
    generate_anonymized_15_workbook,
    validate_benchmark_workbook,
)
from backend.services.sharepoint_provider import reset_sharepoint_provider


def test_delete_project_with_linked_estimate_version_and_outbox_job_fk_safe(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    resp = client.post(
        "/api/projects",
        headers={**pm_headers, "Idempotency-Key": "fk-delete-check-001"},
        data={
            "title": "FK Safe Delete Tower",
            "client_name": "Synthetic QA Board",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "45000",
            "target_duration_months": "22",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert resp.status_code == 201, resp.text
    proj_id = resp.json()["id"]

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        ev_count = db.query(EstimateVersion).filter(EstimateVersion.project_id == proj_id).count()
        job = db.query(OutboxJob).filter(OutboxJob.project_id == proj_id).first()
        assert ev_count >= 1
        assert job is not None and job.estimate_version_id is not None
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass

    del_resp = client.delete(f"/api/projects/{proj_id}", headers=pm_headers)
    assert del_resp.status_code == 204, del_resp.text

    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    try:
        assert db.query(ProjectRun).filter(ProjectRun.id == proj_id).count() == 0
        assert db.query(EstimateVersion).filter(EstimateVersion.project_id == proj_id).count() == 0
        assert db.query(OutboxJob).filter(OutboxJob.project_id == proj_id).count() == 0
    finally:
        try:
            next(db_gen)
        except StopIteration:
            pass


def test_colab_preview_notebook_valid_ast_clean_and_safe() -> None:
    nb_path = PLANIE_ROOT / "notebooks" / "planie_colab_preview.ipynb"
    assert nb_path.is_file()
    raw = nb_path.read_text(encoding="utf-8")
    nb = json.loads(raw)

    assert nb["nbformat"] == 4
    assert isinstance(nb.get("cells"), list) and len(nb["cells"]) >= 6
    assert "SYNTHETIC DUMMY DATA ONLY" in raw
    assert "SERVE_FRONTEND_DIST" in raw
    assert "LLM_NUM_CTX" in raw
    assert "AI_POLICY_MODE" in raw
    assert "shimizu_benchmarks_15_anonymized.xlsx" in raw
    assert "A100" in raw
    assert "qwen2.5:14b" in raw
    assert "gemma3:12b" in raw
    assert "OLLAMA_FLASH_ATTENTION" in raw
    assert 'BRANCH = \\"main\\"' in raw

    # Zero secret tokens hardcoded
    for pat in (r"AIza[0-9A-Za-z\-_]{35}", r"sk-[A-Za-z0-9]{20,}", r"(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}"):
        assert not re.search(pat, raw), f"Secret pattern {pat} detected in notebook!"

    code_cells = [c for c in nb["cells"] if c.get("cell_type") == "code"]
    assert len(code_cells) >= 6
    for idx, cell in enumerate(code_cells, start=1):
        assert cell.get("outputs") == [], f"Code cell {idx} must have empty outputs"
        assert cell.get("execution_count") is None
        src = "".join(cell.get("source") or [])
        ast.parse(src, filename=f"colab_cell_{idx}.py")


def test_anonymized_15_benchmark_pack_validation_and_api_endpoints(
    client: TestClient,
    pm_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pack_path = DATA_DIR / "shimizu_benchmarks_15_anonymized.xlsx"
    assert pack_path.is_file()

    # 1. Validate committed 15-project workbook
    report = validate_benchmark_workbook(pack_path)
    assert report["valid"] is True
    assert report["row_count"] == 15
    assert report["complete_provenance_count"] == 15
    assert report["defaulted_provenance_count"] == 0
    assert report["warnings"] == []
    assert report["min_weight_coverage"] == 100.0
    assert report["all_typologies_above_70_pct"] is True
    for btype in CANONICAL_BUILDING_TYPES:
        assert report["type_distribution"][btype] == 3

    # 2. Download via GET /api/benchmarks/template?preset=anonymized_15
    dl_resp = client.get("/api/benchmarks/template?preset=anonymized_15", headers=pm_headers)
    assert dl_resp.status_code == 200
    assert "shimizu_benchmarks_15_anonymized.xlsx" in dl_resp.headers.get("content-disposition", "")
    wb = load_workbook(io.BytesIO(dl_resp.content), data_only=False)
    assert {"Benchmarks", "Typology Summary & QA", "Instructions & Reference"}.issubset(wb.sheetnames)
    wb.close()

    # 3. Sync via LOCAL_BENCHMARK_XLSX_PATH
    monkeypatch.setattr(settings, "SHAREPOINT_TENANT_ID", None)
    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", str(pack_path))
    reset_sharepoint_provider()
    sync_resp = client.post("/api/benchmarks/sync", headers=pm_headers)
    assert sync_resp.status_code == 200
    assert sync_resp.json()["source"] == "local_excel_sync"
    assert sync_resp.json()["record_count"] == 21  # 6 seed + 15 synthetic pack

    # 4. Upload via POST /api/benchmarks/upload-excel into temp JSON copy
    json_copy = tmp_path / "historical_projects.json"
    shutil.copyfile(DEFAULT_JSON_PATH, json_copy)
    monkeypatch.setattr(settings, "HISTORICAL_JSON_PATH", json_copy)
    monkeypatch.setattr(settings, "LOCAL_BENCHMARK_XLSX_PATH", "")
    reset_sharepoint_provider()

    up_resp = client.post(
        "/api/benchmarks/upload-excel",
        headers=pm_headers,
        files={
            "file": (
                "shimizu_benchmarks_15_anonymized.xlsx",
                pack_path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert up_resp.status_code == 200, up_resp.text
    assert up_resp.json()["inserted"] == 15
    assert up_resp.json()["total_benchmarks"] == 21

    # 5. Reject formula injection, bad phase windows, and invalid trade-share sums
    bad_formula = tmp_path / "bad_formula.xlsx"
    generate_anonymized_15_workbook(bad_formula)
    wb_f = load_workbook(bad_formula)
    wb_f["Benchmarks"].cell(row=4, column=2, value='=CMD("calc")')
    wb_f.save(bad_formula)
    wb_f.close()
    with pytest.raises(ValueError, match="formula prefix"):
        validate_benchmark_workbook(bad_formula)

    bad_phase = tmp_path / "bad_phase.xlsx"
    generate_anonymized_15_workbook(bad_phase)
    wb_p = load_workbook(bad_phase)
    wb_p["Benchmarks"].cell(row=4, column=26, value="0.00-0.30;0.20-0.70;0.40-0.80;0.50-0.90")
    wb_p.save(bad_phase)
    wb_p.close()
    with pytest.raises(ValueError, match="finishing"):
        validate_benchmark_workbook(bad_phase)

    bad_trade = tmp_path / "bad_trade.xlsx"
    generate_anonymized_15_workbook(bad_trade)
    wb_t = load_workbook(bad_trade)
    wb_t["Benchmarks"].cell(row=4, column=27, value="30,30,30,30,10")
    wb_t.save(bad_trade)
    wb_t.close()
    with pytest.raises(ValueError, match="100%"):
        validate_benchmark_workbook(bad_trade)
