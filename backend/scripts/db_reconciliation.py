from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings  # noqa: E402
from backend.database import Base, build_engine  # noqa: E402
import backend.models  # noqa: F401, E402

JSON_COLUMNS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "project_runs": (
        "pipeline_milestones_json",
        "uploaded_files_json",
        "parsed_inputs_json",
        "parsed_tasks_json",
        "assumptions_json",
        "estimation_json",
        "matched_benchmarks_json",
    ),
    "project_tasks": ("predecessors_json",),
    "estimate_versions": ("payload_json", "assumptions_json"),
    "outbox_jobs": ("payload_json",),
    "review_records": ("checklist_json",),
    "chat_messages": ("citations_json", "token_usage_json"),
    "audit_logs": ("details_json",),
}

INTEGER_PK_TABLES: tuple[str, ...] = (
    "users",
    "project_members",
    "estimate_versions",
    "outbox_jobs",
    "project_tasks",
    "review_records",
    "chat_messages",
    "pilot_feedback",
    "audit_logs",
)


def _canonicalize_json_text(raw: Any) -> str:
    if raw is None:
        return "null"
    txt = str(raw)
    try:
        parsed = json.loads(txt)
        return json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except Exception:
        return txt


def collect_reconciliation_report(
    engine: Engine,
    *,
    fix_sequences: bool = False,
) -> dict[str, Any]:
    dialect = engine.dialect.name
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    row_counts: dict[str, int] = {}
    pk_integrity: dict[str, dict[str, Any]] = {}
    fk_orphans: dict[str, int] = {}
    json_checksums: dict[str, str] = {}
    sequences: dict[str, dict[str, Any]] = {}

    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            tname = table.name
            if tname not in existing_tables:
                row_counts[tname] = -1
                pk_integrity[tname] = {"ok": False, "reason": "missing_table"}
                continue

            total = int(conn.execute(select(func.count()).select_from(table)).scalar_one())
            row_counts[tname] = total

            pk_cols = list(table.primary_key.columns)
            if len(pk_cols) == 1:
                pk_col = pk_cols[0]
                distinct_pk = int(
                    conn.execute(select(func.count(func.distinct(pk_col))).select_from(table)).scalar_one()
                )
                null_pk = int(
                    conn.execute(select(func.count()).select_from(table).where(pk_col.is_(None))).scalar_one()
                )
                pk_integrity[tname] = {
                    "ok": (distinct_pk == total and null_pk == 0),
                    "total": total,
                    "distinct_pk": distinct_pk,
                    "null_pk": null_pk,
                }
            else:
                pk_integrity[tname] = {"ok": True, "total": total}

            for fk in table.foreign_keys:
                child_col = fk.parent
                parent_col = fk.column
                orphan_stmt = (
                    select(func.count())
                    .select_from(table)
                    .outerjoin(parent_col.table, child_col == parent_col)
                    .where(child_col.is_not(None), parent_col.is_(None))
                )
                orphan_count = int(conn.execute(orphan_stmt).scalar_one())
                fk_orphans[f"{tname}.{child_col.name}->{parent_col.table.name}.{parent_col.name}"] = orphan_count

            json_cols = JSON_COLUMNS_BY_TABLE.get(tname, ())
            if json_cols and pk_cols:
                pk_col = pk_cols[0]
                select_cols = [pk_col, *[table.c[col] for col in json_cols]]
                rows = conn.execute(select(*select_cols).order_by(pk_col.asc())).all()
                hashers = {col: hashlib.sha256() for col in json_cols}
                for row in rows:
                    pk_val = str(row[0])
                    for idx, col in enumerate(json_cols, start=1):
                        canon = _canonicalize_json_text(row[idx])
                        hashers[col].update(f"{pk_val}:{canon}\n".encode("utf-8"))
                for col, h in hashers.items():
                    json_checksums[f"{tname}.{col}"] = h.hexdigest()
            elif json_cols:
                for col in json_cols:
                    json_checksums[f"{tname}.{col}"] = hashlib.sha256(b"").hexdigest()

        if dialect == "postgresql":
            for tname in INTEGER_PK_TABLES:
                if tname not in existing_tables:
                    continue
                seq_name = conn.execute(
                    text("SELECT pg_get_serial_sequence(:tbl, 'id')"),
                    {"tbl": tname},
                ).scalar_one_or_none()
                if not seq_name:
                    sequences[tname] = {"sequence": None, "ok": False}
                    continue
                max_id = int(
                    conn.execute(text(f'SELECT COALESCE(MAX(id), 0) FROM "{tname}"')).scalar_one()
                )
                if fix_sequences:
                    target_val = max(1, max_id)
                    is_called = max_id > 0
                    conn.execute(
                        text("SELECT setval(:seq, :val, :called)"),
                        {"seq": seq_name, "val": target_val, "called": is_called},
                    )
                seq_row = conn.execute(text(f"SELECT last_value, is_called FROM {seq_name}")).one()
                last_val = int(seq_row[0])
                is_called_flag = bool(seq_row[1])
                seq_ok = (last_val >= max_id) if max_id > 0 else (last_val >= 1)
                sequences[tname] = {
                    "sequence": seq_name,
                    "max_id": max_id,
                    "last_value": last_val,
                    "is_called": is_called_flag,
                    "ok": seq_ok,
                }

    overall_hasher = hashlib.sha256()
    for key in sorted(json_checksums):
        overall_hasher.update(f"{key}={json_checksums[key]}\n".encode("utf-8"))

    all_pk_ok = all(item.get("ok", False) for item in pk_integrity.values())
    all_fk_ok = all(cnt == 0 for cnt in fk_orphans.values())
    all_seq_ok = all(item.get("ok", False) for item in sequences.values()) if sequences else True

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dialect": dialect,
        "row_counts": row_counts,
        "pk_integrity": pk_integrity,
        "fk_orphans": fk_orphans,
        "json_checksums": json_checksums,
        "overall_json_sha256": overall_hasher.hexdigest(),
        "sequences": sequences,
        "healthy": bool(all_pk_ok and all_fk_ok and all_seq_ok),
    }


def compare_reports(baseline: dict[str, Any], current: dict[str, Any]) -> list[str]:
    mismatches: list[str] = []

    base_counts = baseline.get("row_counts", {})
    curr_counts = current.get("row_counts", {})
    for table in sorted(set(base_counts) | set(curr_counts)):
        if base_counts.get(table) != curr_counts.get(table):
            mismatches.append(
                f"row_count mismatch on '{table}': baseline={base_counts.get(table)} current={curr_counts.get(table)}"
            )

    base_hashes = baseline.get("json_checksums", {})
    curr_hashes = current.get("json_checksums", {})
    for key in sorted(set(base_hashes) | set(curr_hashes)):
        if base_hashes.get(key) != curr_hashes.get(key):
            mismatches.append(
                f"json_checksum mismatch on '{key}': baseline={base_hashes.get(key)} current={curr_hashes.get(key)}"
            )

    for fk_name, count in current.get("fk_orphans", {}).items():
        if count != 0:
            mismatches.append(f"fk_orphan detected on '{fk_name}': {count}")

    for tname, pk_info in current.get("pk_integrity", {}).items():
        if not pk_info.get("ok", False):
            mismatches.append(f"pk_integrity failed on '{tname}': {pk_info}")

    for tname, seq_info in current.get("sequences", {}).items():
        if not seq_info.get("ok", False):
            mismatches.append(f"sequence_drift on '{tname}': {seq_info}")

    return mismatches


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PLANIE DB03/DB06 database parity, FK/PK, JSON checksum & PG sequence reconciliation tool."
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Target SQLAlchemy DATABASE_URL (defaults to settings.DATABASE_URL).",
    )
    parser.add_argument(
        "--fix-sequences",
        action="store_true",
        help="Reset PostgreSQL serial/identity sequences via setval() to MAX(id).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write JSON reconciliation report.",
    )
    parser.add_argument(
        "--compare",
        type=Path,
        default=None,
        help="Optional baseline JSON report path to compare against.",
    )
    args = parser.parse_args(argv)

    db_url = args.database_url or settings.DATABASE_URL
    eng = build_engine(db_url)
    try:
        report = collect_reconciliation_report(eng, fix_sequences=args.fix_sequences)
    finally:
        eng.dispose()

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    mismatches: list[str] = []
    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        mismatches = compare_reports(baseline, report)
        report["comparison_mismatches"] = mismatches
        report["parity_ok"] = len(mismatches) == 0

    print(json.dumps(report, indent=2))
    if not report["healthy"] or mismatches:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
