#!/usr/bin/env python3
"""Validate SharePoint DSR schema & synthetic seed against DX-00/DX-01 guardrails."""
import argparse
import json
import re
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    parser.add_argument("--data", required=True)
    args = parser.parse_args()

    with open(args.schema, encoding="utf-8") as f:
        schema = json.load(f)
    with open(args.data, encoding="utf-8") as f:
        data = json.load(f)

    # 1. Zero Lookup columns
    for list_name, lst in schema["lists"].items():
        for col in lst["columns"]:
            assert col["type"].lower() != "lookup", f"Lookup column forbidden: {list_name}.{col['name']}"

    # 2. Unique dsr_id idempotency & composite key format
    seen_dsr = set()
    for row in data["DSR_Header"]:
        dsr_id = row["dsr_id"]
        assert dsr_id not in seen_dsr, f"Duplicate dsr_id: {dsr_id}"
        seen_dsr.add(dsr_id)
        expected = f"{row['project_id']}_{row['report_date_int']}_{row['zone_code']}"
        assert dsr_id == expected, f"dsr_id mismatch: {dsr_id} != {expected}"
        assert re.match(r"^\d{8}$", str(row["report_date_int"])), f"Invalid report_date_int: {row['report_date_int']}"

    # 3. Valid wbs_code + locked uom against Dim_WBS_Ref
    wbs_uom = {(r["project_id"], r["wbs_code"]): r["uom"] for r in data["Dim_WBS_Ref"]}
    for line in data["DSR_Progress_Lines"]:
        assert line["dsr_id"] in seen_dsr, f"Orphan progress line dsr_id: {line['dsr_id']}"
        key = (line["project_id"], line["wbs_code"])
        assert key in wbs_uom, f"Unknown WBS {key}"
        assert line["uom"] == wbs_uom[key], f"UOM drift on {key}: {line['uom']} != {wbs_uom[key]}"

    # 4. Non-null blocker ownership, severity, target_close_date
    for blk in data["DSR_Blockers"]:
        assert blk["dsr_id"] in seen_dsr, f"Orphan blocker dsr_id: {blk['dsr_id']}"
        for req in ("owner_email", "severity", "target_close_date"):
            assert blk.get(req), f"Missing {req} on blocker {blk.get('blocker_id')}"

    print(
        f"PASS: 0 Lookup columns, {len(seen_dsr)} unique DSR headers, "
        f"{len(data['DSR_Progress_Lines'])} unit-locked progress lines, "
        f"{len(data['DSR_Blockers'])} owned blockers."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
