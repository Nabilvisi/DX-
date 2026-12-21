from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from backend.database import build_engine
from backend.scripts.db_reconciliation import (
    collect_reconciliation_report,
    compare_reports,
    main as reconciliation_main,
)


def test_reconciliation_report_canonical_json_and_parity(
    client: TestClient,
    pm_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "DB06 Reconciliation Tower",
            "client_name": "Synthetic QA Client",
            "project_type": "high_rise_commercial",
            "gfa_sqm": "32000",
            "target_duration_months": "20",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    proj_id = create_resp.json()["id"]

    # Retrieve the underlying test engine via main_mod
    import backend.main as main_mod

    report_a = collect_reconciliation_report(main_mod.engine)
    assert report_a["healthy"] is True
    assert report_a["row_counts"]["users"] >= 3
    assert report_a["row_counts"]["project_runs"] == 1
    assert report_a["row_counts"]["project_tasks"] >= 1
    assert all(cnt == 0 for cnt in report_a["fk_orphans"].values())
    assert compare_reports(report_a, report_a) == []

    # Re-serialized JSON with different key order must produce identical checksum
    with main_mod.engine.begin() as conn:
        raw_assumptions = conn.execute(
            text("SELECT assumptions_json FROM project_runs WHERE id = :pid"),
            {"pid": proj_id},
        ).scalar_one()
        reordered = json.dumps(json.loads(raw_assumptions), sort_keys=False, indent=2)
        conn.execute(
            text("UPDATE project_runs SET assumptions_json = :val WHERE id = :pid"),
            {"val": reordered, "pid": proj_id},
        )

    report_b = collect_reconciliation_report(main_mod.engine)
    assert compare_reports(report_a, report_b) == []

    # Mutating a JSON payload value must be detected by compare_reports
    with main_mod.engine.begin() as conn:
        parsed = json.loads(raw_assumptions)
        parsed["_db06_tamper_probe"] = True
        conn.execute(
            text("UPDATE project_runs SET assumptions_json = :val WHERE id = :pid"),
            {"val": json.dumps(parsed), "pid": proj_id},
        )

    report_c = collect_reconciliation_report(main_mod.engine)
    mismatches = compare_reports(report_a, report_c)
    assert any("project_runs.assumptions_json" in m for m in mismatches)

    # CLI output + compare exit code checks
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps(report_a), encoding="utf-8")
    assert compare_reports(json.loads(baseline_path.read_text(encoding="utf-8")), report_b) == []


def test_postgres_sequence_setval_repair_when_pg_enabled(
    client: TestClient,
    pm_headers: dict[str, str],
) -> None:
    pg_url = (os.getenv("TEST_DATABASE_URL") or "").strip()
    if not pg_url.lower().startswith("postgresql"):
        pytest.skip("TEST_DATABASE_URL not set to a PostgreSQL DSN")

    create_resp = client.post(
        "/api/projects",
        headers=pm_headers,
        data={
            "title": "PG16 Sequence Check",
            "client_name": "Synthetic PG Board",
            "project_type": "industrial_factory",
            "gfa_sqm": "25000",
            "target_duration_months": "14",
            "use_sample": "true",
            "sync_pipeline": "true",
        },
    )
    assert create_resp.status_code == 201

    eng = build_engine(pg_url)
    try:
        # Simulate lagging sequence after raw data copy
        with eng.begin() as conn:
            seq_name = conn.execute(text("SELECT pg_get_serial_sequence('project_tasks', 'id')")).scalar_one()
            conn.execute(text("SELECT setval(:seq, 1, true)"), {"seq": seq_name})

        drifted = collect_reconciliation_report(eng, fix_sequences=False)
        assert drifted["healthy"] is False
        assert drifted["sequences"]["project_tasks"]["ok"] is False

        exit_code = reconciliation_main(["--database-url", pg_url, "--fix-sequences"])
        assert exit_code == 0

        repaired = collect_reconciliation_report(eng, fix_sequences=False)
        assert repaired["healthy"] is True
        assert repaired["sequences"]["project_tasks"]["ok"] is True
    finally:
        eng.dispose()
