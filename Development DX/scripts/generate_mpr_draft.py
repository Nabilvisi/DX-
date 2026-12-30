#!/usr/bin/env python3
"""Generate standardized 6-slide MPR PPTX from a frozen DX-05 snapshot."""
import argparse
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_mpr_snapshot import compute_kpis  # noqa: E402


def add_slide(prs: Presentation, title: str, lines: list[str], is_draft: bool) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    tf = slide.placeholders[1].text_frame
    tf.clear()
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = line
        p.font.size = Pt(14)
    if is_draft:
        wm = slide.shapes.add_textbox(Inches(6.8), Inches(0.2), Inches(2.8), Inches(0.5))
        p = wm.text_frame.paragraphs[0]
        p.text = "DRAFT - NOT FOR ISSUE"
        p.font.bold = True
        p.font.size = Pt(14)
        p.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--mode", choices=["draft", "final"], default="draft")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.data, encoding="utf-8") as f:
        data = json.load(f)

    kpis = compute_kpis(data)
    is_draft = args.mode == "draft"
    if not is_draft and (kpis["unapproved_dsrs"] or kpis["orphan_wbs"]):
        print("BLOCKED: Cannot render --mode final with unapproved DSRs or orphan WBS.", file=sys.stderr)
        return 2

    prs = Presentation()
    add_slide(
        prs,
        f"MPR {data['report_month']} — {data['project_name']}",
        [
            f"Project ID: {data['project_id']}",
            f"Cut-Off Date: {data['cutoff_date_int']}",
            f"Snapshot Hash: {data['snapshot_hash']}",
            f"Review Status: {data['review_status']}",
        ],
        is_draft,
    )
    add_slide(
        prs,
        "Executive KPI Scorecard & Data Gate",
        [
            f"Planned Progress: {kpis['planned_pct']}%",
            f"Actual Progress (Approved DSRs): {kpis['actual_pct']}%",
            f"SPI: {kpis['spi']}",
            f"[DATA MISSING] Unapproved DSRs: {len(kpis['unapproved_dsrs'])}",
            f"[STALE] Long-Lead >7d: {len(kpis['stale_long_lead'])}",
        ],
        is_draft,
    )
    add_slide(
        prs,
        "Discipline Progress (DX-01 Approved DSRs)",
        [f"{w['wbs_code']} ({w['discipline']}): Planned {w['planned_pct']}% | Weight {w['weight_pct']}%" for w in data["wbs_baseline"]],
        is_draft,
    )
    add_slide(
        prs,
        "Manpower & Equipment Summary",
        [f"{r['resource_type']}: {r['trade_or_equipment']} — {r['headcount_or_units']} ({r['operating_hours']}h)" for r in data["dsr_resource_lines"]],
        is_draft,
    )
    add_slide(
        prs,
        "Long-Lead & Submittal Radar (DX-02)",
        [f"{i['item_id']} | {i['item_name']} | Submittal: {i['submittal_status']} | ETA: {i['eta_site_int']} vs ROS: {i['ros_date_int']}" for i in data["long_lead_items"]],
        is_draft,
    )
    add_slide(
        prs,
        "High-Severity Open Blockers (DSR_Blockers)",
        [f"{b['blocker_id']} [{b['severity']}] {b['description']} (Owner: {b['owner_email']})" for b in data["dsr_blockers"]],
        is_draft,
    )

    prs.save(args.out)
    print(f"PASS: Generated 6-slide {args.mode.upper()} PPTX at {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
