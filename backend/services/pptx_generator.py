from __future__ import annotations

from datetime import datetime
import io
import math
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

# Shimizu Corporation Indonesia Executive Corporate Palette
NAVY = RGBColor(0x0F, 0x27, 0x44)        # Primary header navy #0F2744
SLATE_ACCENT = RGBColor(0x33, 0x41, 0x55)  # Secondary slate #334155
TEAL = RGBColor(0x0D, 0x94, 0x88)
BLUE = RGBColor(0x25, 0x63, 0xEB)
AMBER = RGBColor(0xD9, 0x77, 0x06)
EMERALD = RGBColor(0x05, 0x96, 0x69)
CANVAS_BG = RGBColor(0xF1, 0xF5, 0xF9)   # Subtle canvas background
KPI_CARD_BG = RGBColor(0xF8, 0xFA, 0xFC) # Clean light-gray KPI card #F8FAFC
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xCB, 0xD5, 0xE1)
BORDER_SOFT = RGBColor(0xE2, 0xE8, 0xF0)
TEXT_DARK = RGBColor(0x0F, 0x17, 0x2A)
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)
ALT_ROW_BG = RGBColor(0xF8, 0xFA, 0xFC)

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
WBS_ROWS_PER_SLIDE = 10

MODE_LABELS: dict[str, str] = {
    "pm": "PROJECT MANAGEMENT MODE",
    "construction": "CONSTRUCTION MODE (OPERATIONAL)",
    "procurement": "PROCUREMENT MODE",
}


def _mode_badge_label(active_mode: str, cost_restricted: bool) -> str:
    if cost_restricted or active_mode == "construction":
        return MODE_LABELS["construction"]
    return MODE_LABELS.get(active_mode, "PROJECT MANAGEMENT MODE")


def _add_slide_shell(
    prs: Presentation,
    slide_title: str,
    subtitle: str,
    is_draft: bool,
    mode_label: str,
    footer_refs: list[tuple[Any, str]],
    project_title: str,
    rev_label: str = "Rev v1",
) -> Any:
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    # Canvas background
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(SLIDE_H_IN))
    bg.fill.solid()
    bg.fill.fore_color.rgb = CANVAS_BG
    bg.line.fill.background()

    # Primary Corporate Navy Header Band (#0F2744)
    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(0.92))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = NAVY
    hdr.line.fill.background()

    # Secondary Slate & Teal thin divider bar
    accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0.92), Inches(SLIDE_W_IN), Inches(0.05))
    accent.fill.solid()
    accent.fill.fore_color.rgb = TEAL
    accent.line.fill.background()

    # Header Title & Subtitle
    tb = slide.shapes.add_textbox(Inches(0.48), Inches(0.10), Inches(7.35), Inches(0.76))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_top = Pt(2)
    tf.margin_bottom = Pt(2)
    p = tf.paragraphs[0]
    p.text = slide_title
    p.font.size = Pt(18.5)
    p.font.bold = True
    p.font.color.rgb = WHITE

    p2 = tf.add_paragraph()
    p2.text = subtitle
    p2.font.size = Pt(9.5)
    p2.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)

    # Role Mode Pill
    mode_pill = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(7.92), Inches(0.24), Inches(2.55), Inches(0.44)
    )
    mode_pill.fill.solid()
    mode_pill.fill.fore_color.rgb = SLATE_ACCENT
    mode_pill.line.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    mode_pill.line.width = Pt(0.75)
    mtf = mode_pill.text_frame
    mtf.vertical_anchor = MSO_ANCHOR.MIDDLE
    mp = mtf.paragraphs[0]
    mp.text = mode_label
    mp.alignment = PP_ALIGN.CENTER
    mp.font.size = Pt(8.0)
    mp.font.bold = True
    mp.font.color.rgb = WHITE

    # Review Status Pill
    badge = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(10.58), Inches(0.24), Inches(2.35), Inches(0.44)
    )
    badge.fill.solid()
    badge.fill.fore_color.rgb = AMBER if is_draft else EMERALD
    badge.line.fill.background()
    btf = badge.text_frame
    btf.vertical_anchor = MSO_ANCHOR.MIDDLE
    bp = btf.paragraphs[0]
    bp.text = "DRAFT — PENDING REVIEW" if is_draft else "APPROVED FOR RELEASE"
    bp.alignment = PP_ALIGN.CENTER
    bp.font.size = Pt(8.5)
    bp.font.bold = True
    bp.font.color.rgb = WHITE

    # Thin footer separator rule
    f_line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.48), Inches(7.04), Inches(12.37), Inches(0.015))
    f_line.fill.solid()
    f_line.fill.fore_color.rgb = BORDER
    f_line.line.fill.background()

    # Footer Textbox (populated dynamically after all slides are built)
    ft = slide.shapes.add_textbox(Inches(0.48), Inches(7.09), Inches(12.37), Inches(0.28))
    ftf = ft.text_frame
    ftf.margin_top = Pt(1)
    ftf.margin_bottom = Pt(1)
    fp = ftf.paragraphs[0]
    fp.font.size = Pt(8.5)
    fp.font.color.rgb = SLATE_ACCENT
    footer_refs.append((fp, f"Shimizu Corporation Indonesia  |  PLANIE  |  {project_title}  |  {mode_label}  |  {rev_label}"))
    return slide


def _add_card(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    fill_color: RGBColor = WHITE,
) -> Any:
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height)
    )
    card.adjustments[0] = 0.03
    card.fill.solid()
    card.fill.fore_color.rgb = fill_color
    card.line.color.rgb = BORDER
    card.line.width = Pt(1.0)
    return card


def _render_scurve_png(schedule_module: dict[str, Any]) -> io.BytesIO:
    pts = schedule_module.get("scurve", [])
    xs = [p["month"] for p in pts]
    planned = [p["planned_pct"] for p in pts]
    projected = [p["projected_pct"] for p in pts]
    today_idx = max(0, int(schedule_module.get("today_month_index", 1)) - 1)

    fig, ax = plt.subplots(figsize=(7.1, 4.55), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    idx_range = list(range(len(xs)))
    ax.plot(idx_range, planned, color="#2563EB", linewidth=2.6, label="Planned Cumulative (%)")
    ax.fill_between(idx_range, planned, color="#2563EB", alpha=0.09)
    ax.plot(idx_range, projected, color="#0D9488", linewidth=2.4, linestyle="--", label="Projected / Actual (%)")
    if idx_range:
        ax.axvline(
            today_idx,
            color="#D97706",
            linestyle=":",
            linewidth=1.9,
            label=f"As-Of ({xs[min(today_idx, len(xs)-1)]})",
        )

    step = max(1, len(xs) // 8)
    ax.set_xticks(idx_range[::step])
    ax.set_xticklabels(xs[::step], fontsize=8, color="#334155")
    ax.set_ylim(0, 114)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.tick_params(axis="y", labelsize=8, colors="#334155")
    ax.set_ylabel("Cumulative Progress (%)", fontsize=9, fontweight="bold", color="#0F2744")
    ax.set_title("Master Schedule S-Curve — Planned vs. Projected", fontsize=11, fontweight="bold", color="#0F2744", pad=22)
    ax.grid(True, linestyle="--", alpha=0.35, color="#CBD5E1")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=3, fontsize=7.6, frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")
    fig.tight_layout(pad=1.1)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220)
    plt.close(fig)
    buf.seek(0)
    return buf


def _render_equipment_png(equipment_module: dict[str, Any]) -> io.BytesIO:
    items = list(reversed(equipment_module.get("items", [])))
    total_weeks = int(equipment_module.get("total_weeks", 96))

    fig, ax = plt.subplots(figsize=(7.1, 4.55), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    labels = [f"{it['name']}\n({it['quantity']}x)" for it in items]
    starts = [int(it["start_week"]) for it in items]
    widths = [max(3, int(it["end_week"]) - int(it["start_week"])) for it in items]
    colors = [it.get("color", "#0D9488") for it in items]

    bars = ax.barh(labels, widths, left=starts, height=0.52, color=colors, alpha=0.92, edgecolor="#0F2744", linewidth=0.4)
    for bar, it in zip(bars, items):
        label_txt = f"{it['code']} ({it['utilization_pct']}%)"
        if bar.get_width() >= total_weeks * 0.22:
            cx = bar.get_x() + bar.get_width() / 2.0
            cy = bar.get_y() + bar.get_height() / 2.0
            ax.text(cx, cy, label_txt, va="center", ha="center", color="white", fontsize=8, fontweight="bold")
        else:
            tx = bar.get_x() + bar.get_width() + max(1.0, total_weeks * 0.015)
            cy = bar.get_y() + bar.get_height() / 2.0
            ax.text(tx, cy, label_txt, va="center", ha="left", color="#0F2744", fontsize=8, fontweight="bold")

    ax.set_xlim(0, total_weeks * 1.12)
    ax.set_xlabel("Construction Timeline (Weeks)", fontsize=9, fontweight="bold", color="#0F2744")
    ax.set_title("Heavy Plant & Machinery Deployment Schedule", fontsize=11, fontweight="bold", color="#0F2744", pad=12)
    ax.grid(True, axis="x", linestyle="--", alpha=0.35, color="#CBD5E1")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="y", labelsize=8.2, colors="#0F2744")
    ax.tick_params(axis="x", labelsize=8, colors="#334155")
    fig.tight_layout(pad=1.1)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220)
    plt.close(fig)
    buf.seek(0)
    return buf


def _render_manpower_png(manpower_module: dict[str, Any]) -> io.BytesIO:
    monthly = manpower_module.get("monthly", [])
    xs = [m["month"] for m in monthly]
    csa = [m["csa_team"] for m in monthly]
    mep = [m["mep_team"] for m in monthly]
    idx_range = list(range(len(xs)))

    fig, ax = plt.subplots(figsize=(7.1, 4.55), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    ax.bar(idx_range, csa, color="#0D9488", label="CSA Team (Civil/Struct/Arch)")
    ax.bar(idx_range, mep, bottom=csa, color="#2563EB", label="MEP Team (Mech/Elec/Plumb)")
    peak_w = float(manpower_module.get("peak_workers", 0) or 0)
    max_bar = max((c + m for c, m in zip(csa, mep)), default=peak_w)
    y_top = max(peak_w, max_bar, 10.0) * 1.24
    ax.set_ylim(0, y_top)
    if peak_w > 0:
        ax.axhline(peak_w, color="#D97706", linestyle="--", linewidth=1.6, label=f"Peak: {int(peak_w)} workers")

    step = max(1, len(xs) // 8)
    ax.set_xticks(idx_range[::step])
    ax.set_xticklabels(xs[::step], fontsize=8, color="#334155")
    ax.tick_params(axis="y", labelsize=8, colors="#334155")
    ax.set_ylabel("Active Site Workforce (Workers)", fontsize=9, fontweight="bold", color="#0F2744")
    ax.set_title("Monthly Manpower Histogram — CSA vs. MEP", fontsize=11, fontweight="bold", color="#0F2744", pad=22)
    ax.grid(True, axis="y", linestyle="--", alpha=0.35, color="#CBD5E1")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=3, fontsize=7.4, frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")
    fig.tight_layout(pad=1.1)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220)
    plt.close(fig)
    buf.seek(0)
    return buf


def _render_cost_cashflow_png(cost_module: dict[str, Any]) -> io.BytesIO:
    cats = cost_module.get("categories", [])
    cf = cost_module.get("cash_flow_monthly", [])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.25), dpi=220, gridspec_kw={"width_ratios": [1.0, 1.25]})
    fig.patch.set_facecolor("#FFFFFF")

    sizes = [max(0.1, float(c["share_pct"])) for c in cats]
    legend_labels = [f"{c['name']} ({c['share_pct']}%)" for c in cats]
    colors = [c["color"] for c in cats]
    wedges, _ = ax1.pie(
        sizes,
        colors=colors,
        startangle=140,
        radius=0.92,
        wedgeprops={"width": 0.40, "edgecolor": "white", "linewidth": 1.5},
    )
    ax1.text(
        0,
        0,
        f"${cost_module.get('total_cost_millions', 0):.1f}M\n±{cost_module.get('confidence_band_pct', 12)}%",
        ha="center",
        va="center",
        fontsize=11,
        fontweight="bold",
        color="#0F2744",
    )
    ax1.set_title("Preliminary Cost Distribution", fontsize=10.5, fontweight="bold", color="#0F2744", pad=8)
    ax1.legend(
        wedges,
        legend_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.02),
        ncol=2,
        fontsize=7.3,
        frameon=False,
    )

    ax2.set_facecolor("#F8FAFC")
    xs = [c["month"] for c in cf]
    idx_range = list(range(len(xs)))
    m_out = [c["monthly_outflow_millions"] for c in cf]
    cum_out = [c["cumulative_cash_millions"] for c in cf]

    b1 = ax2.bar(idx_range, m_out, color="#2563EB", alpha=0.78, label="Monthly Outflow ($M)")
    ax2.set_ylim(0, max(m_out or [1.0]) * 1.25)
    ax2_t = ax2.twinx()
    l1 = ax2_t.plot(idx_range, cum_out, color="#0D9488", linewidth=2.4, label="Cumulative Cash ($M)")
    ax2_t.set_ylim(0, max(cum_out or [1.0]) * 1.15)

    step = max(1, len(xs) // 7)
    ax2.set_xticks(idx_range[::step])
    ax2.set_xticklabels(xs[::step], fontsize=7.5, color="#334155")
    ax2.tick_params(axis="y", labelsize=8, colors="#2563EB")
    ax2_t.tick_params(axis="y", labelsize=8, colors="#0D9488")
    ax2.set_ylabel("Monthly Outflow ($M)", fontsize=8.5, fontweight="bold", color="#2563EB")
    ax2_t.set_ylabel("Cumulative ($M)", fontsize=8.5, fontweight="bold", color="#0D9488")
    ax2.set_title("Monthly Cash Outflow & Cumulative S-Curve", fontsize=10.5, fontweight="bold", color="#0F2744", pad=18)
    ax2.grid(True, linestyle="--", alpha=0.32, color="#CBD5E1")
    ax2.spines["top"].set_visible(False)
    ax2_t.spines["top"].set_visible(False)

    handles = [b1, l1[0]]
    lbls = [h.get_label() for h in handles]
    ax2.legend(handles, lbls, loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=2, fontsize=7.5, frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")

    fig.tight_layout(pad=1.25)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220)
    plt.close(fig)
    buf.seek(0)
    return buf


def _style_table_cell(
    cell: Any,
    text: str,
    *,
    font_size: float,
    bold: bool = False,
    color: RGBColor = TEXT_DARK,
    bg_color: RGBColor | None = None,
    align: PP_ALIGN = PP_ALIGN.LEFT,
) -> None:
    if bg_color is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = bg_color
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    cell.margin_left = Inches(0.08)
    cell.margin_right = Inches(0.08)
    cell.margin_top = Inches(0.03)
    cell.margin_bottom = Inches(0.03)
    tf = cell.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.alignment = align
    p.font.size = Pt(font_size)
    p.font.bold = bold
    p.font.color.rgb = color


def _add_wbs_paginated_slides(
    prs: Presentation,
    wbs_tasks: list[dict[str, Any]],
    *,
    project_title: str,
    schedule_source: str,
    is_draft: bool,
    mode_label: str,
    footer_refs: list[tuple[Any, str]],
    rev_label: str = "Rev v1",
) -> None:
    if not wbs_tasks:
        return

    total_pages = max(1, math.ceil(len(wbs_tasks) / WBS_ROWS_PER_SLIDE))
    col_specs: list[tuple[str, float, PP_ALIGN]] = [
        ("WBS", 0.95, PP_ALIGN.CENTER),
        ("Activity / Work Package Description", 5.08, PP_ALIGN.LEFT),
        ("Work Package", 1.65, PP_ALIGN.LEFT),
        ("Start Wk", 1.05, PP_ALIGN.CENTER),
        ("Dur (Wks)", 1.05, PP_ALIGN.CENTER),
        ("Weight %", 1.05, PP_ALIGN.RIGHT),
        ("% Done", 1.20, PP_ALIGN.RIGHT),
    ]
    total_table_w = sum(c[1] for c in col_specs)  # 12.03 in

    for page_idx in range(total_pages):
        chunk = wbs_tasks[page_idx * WBS_ROWS_PER_SLIDE : (page_idx + 1) * WBS_ROWS_PER_SLIDE]
        cont_tag = f" (Part {page_idx + 1} of {total_pages})" if total_pages > 1 else ""
        slide = _add_slide_shell(
            prs,
            f"WBS Master Schedule Breakdown{cont_tag}",
            f"{project_title}  •  Source: {schedule_source}  •  Activities {page_idx * WBS_ROWS_PER_SLIDE + 1}–{page_idx * WBS_ROWS_PER_SLIDE + len(chunk)} of {len(wbs_tasks)}",
            is_draft,
            mode_label,
            footer_refs,
            project_title,
            rev_label=rev_label,
        )

        # Card container strictly above footer (top 1.14 + height 5.76 = 6.90 < 7.04 footer rule)
        _add_card(slide, 0.48, 1.14, 12.37, 5.76, fill_color=WHITE)

        row_count = 1 + len(chunk)
        hdr_h = 0.40
        row_h = 0.49
        table_h = min(5.45, hdr_h + len(chunk) * row_h)

        tbl_shape = slide.shapes.add_table(
            row_count,
            len(col_specs),
            Inches(0.65),
            Inches(1.28),
            Inches(total_table_w),
            Inches(table_h),
        )
        tbl = tbl_shape.table
        tbl.first_row = True
        tbl.horz_banding = False

        for c_idx, (hdr_title, width_in, align) in enumerate(col_specs):
            tbl.columns[c_idx].width = Inches(width_in)
            _style_table_cell(
                tbl.cell(0, c_idx),
                hdr_title,
                font_size=9.0,
                bold=True,
                color=WHITE,
                bg_color=NAVY,
                align=align,
            )
        tbl.rows[0].height = Inches(hdr_h)

        for r_idx, task in enumerate(chunk, start=1):
            tbl.rows[r_idx].height = Inches(row_h)
            bg = ALT_ROW_BG if r_idx % 2 == 0 else WHITE
            t_name = str(task.get("task_name") or task.get("name") or "")
            if len(t_name) > 84:
                t_name = t_name[:81] + "..."
            vals = [
                str(task.get("wbs_code") or task.get("wbs") or r_idx),
                t_name,
                str(task.get("work_package") or task.get("phase") or "Superstructure"),
                f"W{int(task.get('start_week', 1))}",
                f"{float(task.get('duration_weeks', 1.0)):.1f}",
                f"{float(task.get('weight_pct', 0.0)):.1f}%",
                f"{float(task.get('percent_complete', 0.0)):.0f}%",
            ]
            for c_idx, val_str in enumerate(vals):
                _style_table_cell(
                    tbl.cell(r_idx, c_idx),
                    val_str,
                    font_size=8.5,
                    bold=(c_idx in (0, 2)),
                    color=NAVY if c_idx == 0 else (SLATE_ACCENT if c_idx == 2 else TEXT_DARK),
                    bg_color=bg,
                    align=col_specs[c_idx][2],
                )


def build_project_pptx(
    dashboard_data: dict[str, Any],
    force_draft_watermark: bool = False,
    wbs_tasks: list[dict[str, Any]] | None = None,
) -> bytes:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W_IN)
    prs.slide_height = Inches(SLIDE_H_IN)

    is_draft = force_draft_watermark or (dashboard_data.get("review_status") != "approved")
    title = str(dashboard_data.get("title", "Commercial Tower Development"))
    client = str(dashboard_data.get("client_name", "Client Executive Board"))
    gfa = float(dashboard_data.get("gfa_sqm", 62000))
    eff_dur = int(dashboard_data.get("effective_duration_months", 24))
    kpis = dashboard_data.get("kpis", {})
    active_mode = str(dashboard_data.get("active_mode", "pm"))
    cost_restricted = bool(dashboard_data.get("cost_restricted", False)) or (active_mode == "construction")
    cost_mod = None if cost_restricted else (dashboard_data.get("cost_module") or None)
    sched_mod = dashboard_data.get("schedule_module", {})
    equip_mod = dashboard_data.get("equipment_module", {})
    man_mod = dashboard_data.get("manpower_module", {})
    latest_review = dashboard_data.get("latest_review")
    logi = equip_mod.get("site_logistics", {})
    task_version = int(dashboard_data.get("task_version") or 1)
    rev_label = f"Rev v{task_version}"

    mode_label = _mode_badge_label(active_mode, cost_restricted)
    footer_refs: list[tuple[Any, str]] = []

    # ---------------- SLIDE 1: TITLE COVER ----------------
    s1 = prs.slides.add_slide(prs.slide_layouts[6])
    bg1 = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(SLIDE_H_IN))
    bg1.fill.solid()
    bg1.fill.fore_color.rgb = NAVY
    bg1.line.fill.background()

    top_band = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W_IN), Inches(0.14))
    top_band.fill.solid()
    top_band.fill.fore_color.rgb = TEAL
    top_band.line.fill.background()

    stripe = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.05), Inches(0.12), Inches(5.15))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = TEAL
    stripe.line.fill.background()

    mode_cover = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(9.55), Inches(0.45), Inches(3.25), Inches(0.42))
    mode_cover.fill.solid()
    mode_cover.fill.fore_color.rgb = SLATE_ACCENT
    mode_cover.line.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    mc_tf = mode_cover.text_frame
    mc_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    mc_p = mc_tf.paragraphs[0]
    mc_p.text = mode_label
    mc_p.alignment = PP_ALIGN.CENTER
    mc_p.font.size = Pt(8.5)
    mc_p.font.bold = True
    mc_p.font.color.rgb = WHITE

    tb1 = s1.shapes.add_textbox(Inches(1.15), Inches(1.05), Inches(11.3), Inches(4.2))
    tf1 = tb1.text_frame
    tf1.word_wrap = True
    p = tf1.paragraphs[0]
    p.text = "SHIMIZU CORPORATION INDONESIA  |  PLANIE TECHNICAL ESTIMATION"
    p.font.size = Pt(12.5)
    p.font.bold = True
    p.font.color.rgb = RGBColor(0x22, 0xD3, 0xEE)

    p_title = tf1.add_paragraph()
    p_title.text = f"\n{title}"
    p_title.font.size = Pt(34)
    p_title.font.bold = True
    p_title.font.color.rgb = WHITE

    p_sub = tf1.add_paragraph()
    p_sub.text = (
        f"\nPrepared for: {client}\n"
        f"Classification: {dashboard_data.get('project_type_label', 'Commercial High-Rise')}   •   "
        f"GFA: {gfa:,.0f} m²   •   Duration: {eff_dur} Months\n"
        f"Generated: {datetime.now().strftime('%d %b %Y')}   •   {rev_label}   •   Engineering & Planning Dept."
    )
    p_sub.font.size = Pt(13.5)
    p_sub.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)

    status_box = s1.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.15), Inches(5.65), Inches(7.2), Inches(0.72)
    )
    status_box.fill.solid()
    status_box.fill.fore_color.rgb = AMBER if is_draft else EMERALD
    status_box.line.fill.background()
    status_box.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    sp = status_box.text_frame.paragraphs[0]
    if is_draft:
        sp.text = "DRAFT PREVIEW — PENDING MANDATORY PM HUMAN REVIEW SIGN-OFF"
    else:
        reviewer = latest_review.get("reviewer_name", "Project Manager") if isinstance(latest_review, dict) else "Project Manager"
        sp.text = f"APPROVED FOR CLIENT PUBLICATION — Signed off by {reviewer}"
    sp.alignment = PP_ALIGN.CENTER
    sp.font.size = Pt(12)
    sp.font.bold = True
    sp.font.color.rgb = WHITE

    # ---------------- SLIDE 2: EXECUTIVE SUMMARY & KPIS ----------------
    s2 = _add_slide_shell(
        prs,
        "01 | Executive Summary & Benchmark KPIs",
        f"{title}  •  {client}  •  As-Of {sched_mod.get('today_full_label', 'Baseline')}",
        is_draft,
        mode_label,
        footer_refs,
        title,
        rev_label=rev_label,
    )

    if cost_restricted:
        fourth_card = (
            "SITE LOGISTICS",
            f"{logi.get('recommended_site_office_sqm', 420)} m²",
            f"Supervision capacity: {logi.get('supervision_staff_capacity', 36)} staff",
        )
    else:
        c_mod = cost_mod or {}
        fourth_card = (
            "PRELIMINARY ESTIMATE",
            f"${c_mod.get('total_cost_millions', 48.6):.1f}M",
            f"±{c_mod.get('confidence_band_pct', 12)}% band (${c_mod.get('unit_cost_usd_per_sqm', 784):,.0f}/m²)",
        )

    kpi_cards = [
        ("OVERALL PROGRESS", f"{kpis.get('overall_progress_pct', 47)}%", f"As of {sched_mod.get('today_full_label', '')}"),
        ("SCHEDULE VARIANCE", f"{kpis.get('schedule_variance_days', -3):+d} days", f"{eff_dur}-month master duration"),
        ("EQUIPMENT UTILIZATION", f"{kpis.get('equipment_utilization_pct', 82)}%", f"Peak workforce: {man_mod.get('peak_workers', 246)} workers"),
        fourth_card,
    ]
    for idx, (lbl, val, sub) in enumerate(kpi_cards):
        left = 0.48 + idx * 3.13
        _add_card(s2, left, 1.18, 2.98, 1.45, fill_color=KPI_CARD_BG)
        bar_top = s2.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(1.18), Inches(2.98), Inches(0.06))
        bar_top.fill.solid()
        bar_top.fill.fore_color.rgb = NAVY if idx % 2 == 0 else SLATE_ACCENT
        bar_top.line.fill.background()

        ktb = s2.shapes.add_textbox(Inches(left + 0.16), Inches(1.30), Inches(2.66), Inches(1.25))
        ktf = ktb.text_frame
        ktf.word_wrap = True
        kp1 = ktf.paragraphs[0]
        kp1.text = lbl
        kp1.font.size = Pt(9.0)
        kp1.font.bold = True
        kp1.font.color.rgb = SLATE_ACCENT

        kp2 = ktf.add_paragraph()
        kp2.text = val
        kp2.font.size = Pt(23)
        kp2.font.bold = True
        kp2.font.color.rgb = NAVY

        kp3 = ktf.add_paragraph()
        kp3.text = sub
        kp3.font.size = Pt(9.0)
        kp3.font.color.rgb = TEAL

    _add_card(s2, 0.48, 2.82, 12.37, 4.05, fill_color=WHITE)
    btb = s2.shapes.add_textbox(Inches(0.72), Inches(2.98), Inches(11.9), Inches(3.75))
    btf = btb.text_frame
    btf.word_wrap = True
    bp0 = btf.paragraphs[0]
    bp0.text = "Historical SharePoint Benchmark Calibration & Engineering Review Notes"
    bp0.font.size = Pt(13.5)
    bp0.font.bold = True
    bp0.font.color.rgb = NAVY

    for b in dashboard_data.get("matched_benchmarks", [])[:3]:
        p_b = btf.add_paragraph()
        p_b.text = (
            f"• [{b.get('project_code')}] {b.get('name')} — {b.get('gfa_sqm', 0):,.0f} m², "
            f"{b.get('actual_duration_months')} mos, Similarity Match: {b.get('similarity_pct')}%"
        )
        p_b.font.size = Pt(11.0)
        p_b.font.color.rgb = TEXT_DARK

    assump = dashboard_data.get("assumptions", {})
    p_a = btf.add_paragraph()
    if cost_restricted:
        p_a.text = (
            f"\nActive Operational Parameters: Duration Buffer {assump.get('duration_buffer_pct', 0):+.1f}%  |  "
            f"Manpower Productivity Factor {assump.get('manpower_productivity_factor', 1.0):.2f}x  |  "
            f"Recommended Site Office: {logi.get('recommended_site_office_sqm', 420)} m²"
        )
    else:
        p_a.text = (
            f"\nActive Planning Parameters: Duration Buffer {assump.get('duration_buffer_pct', 0):+.1f}%  |  "
            f"Contingency {assump.get('cost_contingency_pct', 10):.1f}%  |  "
            f"Manpower Productivity Factor {assump.get('manpower_productivity_factor', 1.0):.2f}x  |  "
            f"Recommended Site Office: {logi.get('recommended_site_office_sqm', 420)} m²"
        )
    p_a.font.size = Pt(10.5)
    p_a.font.bold = True
    p_a.font.color.rgb = BLUE

    if isinstance(latest_review, dict) and latest_review.get("notes"):
        p_n = btf.add_paragraph()
        p_n.text = f"PM Sign-Off Notes ({latest_review.get('reviewer_name')}): \"{latest_review.get('notes')}\""
        p_n.font.size = Pt(10.5)
        p_n.font.color.rgb = EMERALD

    # ---------------- SLIDE 3: MASTER SCHEDULE & S-CURVE ----------------
    s3 = _add_slide_shell(
        prs,
        "02 | Master Schedule & S-Curve Trajectory",
        "Substructure, Superstructure, Façade & Finishing Work Package Breakdown",
        is_draft,
        mode_label,
        footer_refs,
        title,
        rev_label=rev_label,
    )
    _add_card(s3, 0.48, 1.16, 7.45, 5.72, fill_color=WHITE)
    scurve_png = _render_scurve_png(sched_mod)
    s3.shapes.add_picture(scurve_png, Inches(0.62), Inches(1.36), width=Inches(7.15))

    _add_card(s3, 8.12, 1.16, 4.73, 5.72, fill_color=KPI_CARD_BG)
    wtb = s3.shapes.add_textbox(Inches(8.32), Inches(1.32), Inches(4.35), Inches(5.35))
    wtf = wtb.text_frame
    wtf.word_wrap = True
    wp0 = wtf.paragraphs[0]
    wp0.text = "Work Package Completion"
    wp0.font.size = Pt(13)
    wp0.font.bold = True
    wp0.font.color.rgb = NAVY

    for wp in sched_mod.get("work_packages", [])[:8]:
        p_w = wtf.add_paragraph()
        p_w.text = f"\n• {wp['name']} ({wp['completion_pct']}%)\n   {wp['phase']}  |  {wp['window_label']}"
        p_w.font.size = Pt(10.0)
        p_w.font.color.rgb = TEXT_DARK

    # ---------------- SLIDE 4: EQUIPMENT & SITE LOGISTICS ----------------
    s4 = _add_slide_shell(
        prs,
        "03 | Equipment Schedule & Site Logistics Plan",
        "Heavy Plant Deployment Windows, Hook Utilization & Temporary Site Facilities",
        is_draft,
        mode_label,
        footer_refs,
        title,
        rev_label=rev_label,
    )
    _add_card(s4, 0.48, 1.16, 7.45, 5.72, fill_color=WHITE)
    equip_png = _render_equipment_png(equip_mod)
    s4.shapes.add_picture(equip_png, Inches(0.62), Inches(1.36), width=Inches(7.15))

    _add_card(s4, 8.12, 1.16, 4.73, 5.72, fill_color=KPI_CARD_BG)
    etb = s4.shapes.add_textbox(Inches(8.32), Inches(1.32), Inches(4.35), Inches(5.35))
    etf = etb.text_frame
    etf.word_wrap = True
    ep0 = etf.paragraphs[0]
    ep0.text = "Recommended Fleet & Site Office"
    ep0.font.size = Pt(13)
    ep0.font.bold = True
    ep0.font.color.rgb = NAVY

    for it in equip_mod.get("items", []):
        pe = etf.add_paragraph()
        pe.text = (
            f"\n• {it['name']}: {it['quantity']} unit(s) [{it['code']}]\n"
            f"   W{it['start_week']}–W{it['end_week']}  |  Utilization: {it['utilization_pct']}%"
        )
        pe.font.size = Pt(10.0)
        pe.font.color.rgb = TEXT_DARK

    pl = etf.add_paragraph()
    pl.text = (
        f"\nSite Facilities Sizing:\n"
        f"• Site Office: {logi.get('recommended_site_office_sqm', 420)} m² ({logi.get('supervision_staff_capacity', 36)} staff)\n"
        f"• Welfare & Canteen: {logi.get('worker_welfare_canteen_sqm', 340)} m²\n"
        f"• Rebar/Formwork Yard: {logi.get('rebar_laydown_yard_sqm', 930)} m²"
    )
    pl.font.size = Pt(10.0)
    pl.font.bold = True
    pl.font.color.rgb = TEAL

    # ---------------- SLIDE 5: MANPOWER HISTOGRAM ----------------
    s5 = _add_slide_shell(
        prs,
        "04 | Manpower Schedule (CSA & MEP Breakdown)",
        f"Peak Workforce: {man_mod.get('peak_workers', 246)} Workers ({man_mod.get('peak_month_label', '')})",
        is_draft,
        mode_label,
        footer_refs,
        title,
        rev_label=rev_label,
    )
    _add_card(s5, 0.48, 1.16, 7.45, 5.72, fill_color=WHITE)
    man_png = _render_manpower_png(man_mod)
    s5.shapes.add_picture(man_png, Inches(0.62), Inches(1.36), width=Inches(7.15))

    _add_card(s5, 8.12, 1.16, 4.73, 5.72, fill_color=KPI_CARD_BG)
    mtb = s5.shapes.add_textbox(Inches(8.32), Inches(1.32), Inches(4.35), Inches(5.35))
    mtf = mtb.text_frame
    mtf.word_wrap = True
    mp0 = mtf.paragraphs[0]
    mp0.text = "Workforce & Trade Allocation"
    mp0.font.size = Pt(13)
    mp0.font.bold = True
    mp0.font.color.rgb = NAVY

    mp_stats = mtf.add_paragraph()
    mp_stats.text = (
        f"\n• Peak Headcount: {man_mod.get('peak_workers', 246)} workers\n"
        f"• Monthly Average: {man_mod.get('average_workers', 142)} workers\n"
        f"• Total Effort: {man_mod.get('total_man_months', 3400):,} man-months\n"
        f"• Discipline Split: {man_mod.get('csa_share_pct', 66)}% CSA / {man_mod.get('mep_share_pct', 34)}% MEP\n\n"
        f"Cumulative Man-Months by Trade:"
    )
    mp_stats.font.size = Pt(10.0)
    mp_stats.font.color.rgb = TEXT_DARK

    for tr in man_mod.get("trade_summary", []):
        pt = mtf.add_paragraph()
        pt.text = f"• {tr['trade']}: {tr['man_months']:,} man-months"
        pt.font.size = Pt(10.0)
        pt.font.color.rgb = BLUE

    # ---------------- SLIDE 6: COST & CASH FLOW (STRICTLY OMITTED IN CM MODE) ----------------
    if not cost_restricted and cost_mod:
        s6 = _add_slide_shell(
            prs,
            "05 | Preliminary Cost & Cash Flow Projection",
            "Category Breakdown & Monthly Cumulative Outflow Curve",
            is_draft,
            mode_label,
            footer_refs,
            title,
            rev_label=rev_label,
        )
        _add_card(s6, 0.48, 1.16, 12.37, 5.72, fill_color=WHITE)
        cost_png = _render_cost_cashflow_png(cost_mod)
        s6.shapes.add_picture(cost_png, Inches(0.84), Inches(1.28), width=Inches(11.65))

        ctb = s6.shapes.add_textbox(Inches(0.84), Inches(6.22), Inches(11.65), Inches(0.50))
        cp = ctb.text_frame.paragraphs[0]
        summary_parts = [f"{c['name']}: ${c['amount_millions']:.2f}M ({c['share_pct']}%)" for c in cost_mod.get("categories", [])]
        cp.text = "  |  ".join(summary_parts)
        cp.alignment = PP_ALIGN.CENTER
        cp.font.size = Pt(9.5)
        cp.font.bold = True
        cp.font.color.rgb = NAVY

    # ---------------- OPTIONAL PAGINATED WBS SCHEDULE SLIDES ----------------
    effective_wbs = wbs_tasks if wbs_tasks is not None else dashboard_data.get("wbs_tasks")
    if isinstance(effective_wbs, list) and effective_wbs:
        _add_wbs_paginated_slides(
            prs,
            effective_wbs,
            project_title=title,
            schedule_source=str(dashboard_data.get("schedule_source", "benchmark_template")),
            is_draft=is_draft,
            mode_label=mode_label,
            footer_refs=footer_refs,
            rev_label=rev_label,
        )

    # Stamp accurate "Slide N of Total" across all content slides
    total_slides = len(prs.slides)
    for idx, (fp_ref, prefix) in enumerate(footer_refs, start=2):
        fp_ref.text = f"{prefix}   •   Slide {idx} of {total_slides}"

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
