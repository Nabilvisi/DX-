#!/usr/bin/env python3
"""Deterministic Decimal validator and KPI calculator for DX-05 MPR snapshots."""
import argparse
import datetime as dt
import json
import sys
from decimal import Decimal, ROUND_HALF_UP


def parse_ymd(val: int) -> dt.date:
    return dt.datetime.strptime(str(val), "%Y%m%d").date()


def compute_kpis(data: dict) -> dict:
    cutoff = data["cutoff_date_int"]
    cutoff_date = parse_ymd(cutoff)
    wbs_map = {w["wbs_code"]: w for w in data["wbs_baseline"]}

    weight_sum = sum(Decimal(str(w["weight_pct"])) for w in data["wbs_baseline"])
    approved_dsrs = {
        h["dsr_id"]
        for h in data["dsr_headers"]
        if h["status"] == "Approved" and h["report_date_int"] <= cutoff
    }
    unapproved_dsrs = [
        h["dsr_id"]
        for h in data["dsr_headers"]
        if h["status"] != "Approved" and h["report_date_int"] <= cutoff
    ]

    actual_by_wbs = {code: Decimal("0") for code in wbs_map}
    orphan_wbs = []
    for line in data["dsr_progress_lines"]:
        if line["dsr_id"] not in approved_dsrs:
            continue
        code = line["wbs_code"]
        if code not in wbs_map:
            orphan_wbs.append(code)
            continue
        actual_by_wbs[code] += Decimal(str(line["actual_qty"]))

    planned_pct = Decimal("0")
    actual_pct = Decimal("0")
    for code, w in wbs_map.items():
        wt = Decimal(str(w["weight_pct"])) / Decimal("100")
        planned_pct += wt * Decimal(str(w["planned_pct"]))
        p_qty = Decimal(str(w["planned_qty"]))
        pct_done = min(Decimal("100"), (actual_by_wbs[code] / p_qty) * Decimal("100")) if p_qty > 0 else Decimal("0")
        actual_pct += wt * pct_done

    spi = (actual_pct / planned_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if planned_pct > 0 else None
    stale_ll = [
        i["item_id"]
        for i in data["long_lead_items"]
        if (cutoff_date - parse_ymd(i["last_verified_date_int"])).days > 7
    ]

    return {
        "weight_sum": weight_sum,
        "planned_pct": planned_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "actual_pct": actual_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "spi": spi,
        "unapproved_dsrs": unapproved_dsrs,
        "orphan_wbs": orphan_wbs,
        "stale_long_lead": stale_ll,
        "approved_dsr_count": len(approved_dsrs),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--mode", choices=["draft", "final"], default="draft")
    args = parser.parse_args()

    with open(args.schema, encoding="utf-8") as f:
        schema = json.load(f)
    with open(args.data, encoding="utf-8") as f:
        data = json.load(f)

    for req in schema["required_root_fields"]:
        assert req in data, f"Missing root field: {req}"

    kpis = compute_kpis(data)
    hard_errors = []
    if abs(kpis["weight_sum"] - Decimal("100.00")) > Decimal("0.01"):
        hard_errors.append(f"Baseline weights sum to {kpis['weight_sum']}% != 100.00%")
    if kpis["orphan_wbs"]:
        hard_errors.append(f"Orphan WBS codes: {kpis['orphan_wbs']}")
    if kpis["unapproved_dsrs"]:
        hard_errors.append(f"Unapproved DSRs on/before cutoff: {kpis['unapproved_dsrs']}")

    if args.mode == "final" and hard_errors:
        print(f"BLOCKED (--mode final): {'; '.join(hard_errors)}", file=sys.stderr)
        return 2

    flags = []
    if kpis["unapproved_dsrs"]:
        flags.append(f"[DATA MISSING: {len(kpis['unapproved_dsrs'])} unapproved DSR]")
    if kpis["stale_long_lead"]:
        flags.append(f"[STALE: {len(kpis['stale_long_lead'])} long-lead >7d]")

    print(
        f"PASS ({args.mode}): Planned={kpis['planned_pct']}%, Actual={kpis['actual_pct']}%, "
        f"SPI={kpis['spi']}, Flags={' '.join(flags) or 'None'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
