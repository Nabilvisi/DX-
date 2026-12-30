#!/usr/bin/env python3
"""Validate Long-Lead Radar SharePoint schema & synthetic seed against DX-02 guardrails."""
import argparse
import datetime as dt
import json
import sys

FORBIDDEN_COMMERCIAL = ("price", "cost", "amount", "rate", "quote", "margin", "budget")


def parse_ymd(val: int) -> dt.date:
    return dt.datetime.strptime(str(val), "%Y%m%d").date()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    parser.add_argument("--data", required=True)
    args = parser.parse_args()

    with open(args.schema, encoding="utf-8") as f:
        schema = json.load(f)
    with open(args.data, encoding="utf-8") as f:
        data = json.load(f)

    # 1. Zero Lookup columns & zero commercial/price fields
    for list_name, lst in schema["lists"].items():
        for col in lst["columns"]:
            assert col["type"].lower() != "lookup", f"Lookup column forbidden: {list_name}.{col['name']}"
            cname = col["name"].lower()
            assert not any(tok in cname for tok in FORBIDDEN_COMMERCIAL), f"Commercial field forbidden: {list_name}.{col['name']}"

    # 2. Valid wbs_code join against Dim_WBS_Ref & unique item_id
    valid_wbs = {(r["project_id"], r["wbs_code"]) for r in data["Dim_WBS_Ref"]}
    ref_date = parse_ymd(data["reference_date_int"])
    seen_items = set()
    red_slips = 0
    stale_items = 0

    for item in data["LongLead_Items"]:
        iid = item["item_id"]
        assert iid not in seen_items, f"Duplicate item_id: {iid}"
        seen_items.add(iid)
        assert (item["project_id"], item["wbs_code"]) in valid_wbs, f"Unknown WBS on {iid}"
        assert item.get("stage_owner_email"), f"Missing stage_owner_email on {iid}"

        if item.get("eta_site_int") and item.get("ros_date_int"):
            slip_days = (parse_ymd(item["eta_site_int"]) - parse_ymd(item["ros_date_int"])).days
            if slip_days > 0:
                red_slips += 1

        age_days = (ref_date - parse_ymd(item["last_verified_date_int"])).days
        if age_days > 7:
            stale_items += 1

    # 3. Non-empty LongLead_Events for revised items
    event_items = {e["item_id"] for e in data["LongLead_Events"]}
    assert event_items.issubset(seen_items), "Orphan LongLead_Events item_id found"
    for item in data["LongLead_Items"]:
        if item["submittal_status"] == "Rev & Resubmit":
            assert item["item_id"] in event_items, f"Missing LongLead_Events audit for {item['item_id']}"

    print(
        f"PASS: 0 Lookup/commercial columns, {len(seen_items)} unique items, "
        f"{red_slips} ETA>ROS red slips, {stale_items} stale (>7d) items, "
        f"{len(data['LongLead_Events'])} audit events."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
