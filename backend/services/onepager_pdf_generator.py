from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from backend.services.rbac_sanitizer import (
    is_cost_restricted,
    redact_commercial_text,
    sanitize_dashboard_payload,
)

# Shimizu Corporation Indonesia / PLANIE Corporate Palette
NAVY = colors.HexColor("#0F2744")
TEAL = colors.HexColor("#0D9488")
SLATE = colors.HexColor("#334155")
SLATE_LIGHT = colors.HexColor("#64748B")
BLUE = colors.HexColor("#2563EB")
AMBER = colors.HexColor("#D97706")
AMBER_BG = colors.HexColor("#FEF3C7")
EMERALD = colors.HexColor("#059669")
TEAL_BG = colors.HexColor("#CCFBF1")
CARD_BG = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")
BORDER_SOFT = colors.HexColor("#E2E8F0")
WHITE = colors.white
TEXT_DARK = colors.HexColor("#0F172A")

PAGE_W, PAGE_H = A4  # 595.28 x 841.89 pt
MARGIN = 24.0
CONTENT_W = PAGE_W - 2 * MARGIN

WIB_TZ = timezone(timedelta(hours=7))

_MODE_BADGES: dict[str, str] = {
    "pm": "PROJECT MANAGEMENT MODE",
    "construction": "CONSTRUCTION MODE (OPERATIONAL)",
    "procurement": "PROCUREMENT MODE",
}

_GLYPH_MAP = str.maketrans(
    {
        "\u2192": "->",
        "\u2190": "<-",
        "\u2713": "OK",
        "\u2714": "OK",
        "\u2014": "--",
        "\u2013": "-",
        "\u2022": "|",
        "\u2265": ">=",
        "\u2264": "<=",
    }
)


def _pdf_safe(value: Any, *, max_len: int | None = None, cost_restricted: bool = False) -> str:
    txt = str(value if value is not None else "").translate(_GLYPH_MAP)
    if cost_restricted:
        txt = redact_commercial_text(txt)
    txt = " ".join(txt.split())
    if max_len is not None and len(txt) > max_len:
        txt = txt[: max(1, max_len - 3)].rstrip() + "..."
    return txt.encode("latin-1", errors="replace").decode("latin-1")


def _truncate_for_width(
    c: canvas.Canvas,
    text: str,
    font_name: str,
    font_size: float,
    max_width: float,
) -> str:
    if c.stringWidth(text, font_name, font_size) <= max_width:
        return text
    ellipsis = "..."
    s = text
    while len(s) > 1 and c.stringWidth(s + ellipsis, font_name, font_size) > max_width:
        s = s[:-1]
    return s.rstrip() + ellipsis


def _draw_rounded_card(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: Any = WHITE,
    stroke: Any = BORDER,
    radius: float = 5.0,
    stroke_w: float = 0.7,
) -> None:
    c.saveState()
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(stroke_w)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=1 if stroke_w > 0 else 0)
    c.restoreState()


def _render_compact_dual_chart(
    schedule_module: dict[str, Any],
    manpower_module: dict[str, Any],
    equipment_module: dict[str, Any],
) -> io.BytesIO:
    """Render compact S-Curve (left) + Monthly Manpower & Plant summary (right) via matplotlib Agg."""
    scurve = schedule_module.get("scurve") or []
    monthly = manpower_module.get("monthly") or []
    equip_items = equipment_module.get("items") or []
    logistics = equipment_module.get("site_logistics") or {}

    tc = equip_items[0] if len(equip_items) > 0 else {"quantity": 2, "utilization_pct": 85}
    ph = equip_items[1] if len(equip_items) > 1 else {"quantity": 2, "utilization_pct": 80}
    office_sqm = logistics.get("recommended_site_office_sqm", 420)

    fig, (ax1, ax2) = plt.subplots(
        1,
        2,
        figsize=(9.2, 3.15),
        dpi=200,
        gridspec_kw={"width_ratios": [1.05, 1.0]},
    )
    try:
        fig.patch.set_facecolor("#FFFFFF")

        # Left subplot: S-Curve
        ax1.set_facecolor("#F8FAFC")
        xs = [str(p.get("month", f"M{i+1}")) for i, p in enumerate(scurve)]
        planned = [float(p.get("planned_pct") or 0.0) for p in scurve]
        projected = [float(p.get("projected_pct") or 0.0) for p in scurve]
        idx_s = list(range(len(xs)))
        if idx_s:
            ax1.plot(idx_s, planned, color="#2563EB", linewidth=2.0, label="Planned %")
            ax1.fill_between(idx_s, planned, color="#2563EB", alpha=0.08)
            ax1.plot(idx_s, projected, color="#0D9488", linewidth=1.9, linestyle="--", label="Projected %")
            today_idx = min(max(0, int(schedule_module.get("today_month_index", 1)) - 1), len(idx_s) - 1)
            ax1.axvline(today_idx, color="#D97706", linestyle=":", linewidth=1.5, label=f"As-Of {xs[today_idx]}")
            step = max(1, len(xs) // 6)
            ax1.set_xticks(idx_s[::step])
            ax1.set_xticklabels(xs[::step], fontsize=6.5, color="#334155")
        ax1.set_ylim(0, 112)
        ax1.set_yticks([0, 25, 50, 75, 100])
        ax1.tick_params(axis="y", labelsize=6.5, colors="#334155")
        ax1.set_ylabel("Cumulative (%)", fontsize=7.2, fontweight="bold", color="#0F2744")
        ax1.set_title("Master Schedule S-Curve", fontsize=8.8, fontweight="bold", color="#0F2744", pad=15)
        ax1.grid(True, linestyle="--", alpha=0.35, color="#CBD5E1")
        ax1.spines["top"].set_visible(False)
        ax1.spines["right"].set_visible(False)
        if idx_s:
            ax1.legend(
                loc="upper center",
                bbox_to_anchor=(0.5, 1.09),
                ncol=3,
                fontsize=6.2,
                frameon=False,
            )

        # Right subplot: Manpower stacked histogram
        ax2.set_facecolor("#F8FAFC")
        mx = [str(m.get("month", f"M{i+1}")) for i, m in enumerate(monthly)]
        csa = [float(m.get("csa_team") or 0.0) for m in monthly]
        mep = [float(m.get("mep_team") or 0.0) for m in monthly]
        idx_m = list(range(len(mx)))
        if idx_m:
            ax2.bar(idx_m, csa, color="#0D9488", label="CSA")
            ax2.bar(idx_m, mep, bottom=csa, color="#2563EB", label="MEP")
            peak_w = float(manpower_module.get("peak_workers") or 0.0)
            max_bar = max((a + b for a, b in zip(csa, mep)), default=peak_w)
            ax2.set_ylim(0, max(peak_w, max_bar, 10.0) * 1.24)
            if peak_w > 0:
                ax2.axhline(peak_w, color="#D97706", linestyle="--", linewidth=1.2, label=f"Peak {int(peak_w)}")
            step_m = max(1, len(mx) // 6)
            ax2.set_xticks(idx_m[::step_m])
            ax2.set_xticklabels(mx[::step_m], fontsize=6.5, color="#334155")
        ax2.tick_params(axis="y", labelsize=6.5, colors="#334155")
        ax2.set_ylabel("Workers", fontsize=7.2, fontweight="bold", color="#0F2744")
        ax2.set_title(
            f"Peak Manpower & Plant ({tc.get('quantity', 2)}x TC {tc.get('utilization_pct', 85)}% | "
            f"{ph.get('quantity', 2)}x Hoists | Office {office_sqm} m2)",
            fontsize=7.6,
            fontweight="bold",
            color="#0F2744",
            pad=15,
        )
        ax2.grid(True, axis="y", linestyle="--", alpha=0.35, color="#CBD5E1")
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)
        if idx_m:
            ax2.legend(
                loc="upper center",
                bbox_to_anchor=(0.5, 1.09),
                ncol=3,
                fontsize=6.2,
                frameon=False,
            )

        fig.tight_layout(pad=1.05, w_pad=1.8)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=200)
        buf.seek(0)
        return buf
    finally:
        plt.close(fig)


def build_onepager_pdf(
    dashboard_data: dict[str, Any],
    *,
    force_draft_watermark: bool = False,
    wbs_report: dict[str, Any] | None = None,
    estimate_version_id: str | None = None,
) -> bytes:
    """Generate a single-page A4 Executive Summary PDF using ReportLab + matplotlib Agg."""
    raw_mode = str(dashboard_data.get("active_mode") or "pm")
    raw_restricted = bool(dashboard_data.get("cost_restricted", False))
    cost_restricted = is_cost_restricted(
        "cm" if raw_restricted else raw_mode,
        raw_mode,
        dashboard_data,
    )
    data = (
        sanitize_dashboard_payload(dashboard_data, role="cm", active_mode="construction")
        if cost_restricted
        else dict(dashboard_data)
    )

    is_draft = bool(force_draft_watermark) or (str(data.get("review_status") or "draft") != "approved")
    title = _pdf_safe(data.get("title") or "Technical Estimation Run", max_len=72, cost_restricted=cost_restricted)
    client = _pdf_safe(data.get("client_name") or "Client Executive Board", max_len=56, cost_restricted=cost_restricted)
    proj_type = _pdf_safe(data.get("project_type_label") or data.get("project_type") or "Commercial", max_len=36, cost_restricted=cost_restricted)
    gfa = float(data.get("gfa_sqm") or 0.0)
    eff_dur = int(data.get("effective_duration_months") or data.get("target_duration_months") or 24)
    target_dur = int(data.get("target_duration_months") or eff_dur)
    task_version = int(data.get("task_version") or 1)
    est_ver_label = _pdf_safe(estimate_version_id or f"v{task_version}", max_len=42, cost_restricted=cost_restricted)
    project_id = _pdf_safe(data.get("id") or "N/A", max_len=42)
    raw_source = data.get("sharepoint_source")
    if isinstance(raw_source, dict):
        source_val = raw_source.get("source") or raw_source.get("provider") or "local_excel_sync"
        if raw_source.get("record_count"):
            source_val = f"{source_val} ({raw_source['record_count']} projects)"
    else:
        source_val = raw_source or "local_json_mirror"
    source_name = _pdf_safe(source_val, max_len=56, cost_restricted=cost_restricted)

    mode_label = _MODE_BADGES["construction"] if cost_restricted else _MODE_BADGES.get(raw_mode, _MODE_BADGES["pm"])

    kpis = data.get("kpis") or {}
    sched_mod = data.get("schedule_module") or {}
    equip_mod = data.get("equipment_module") or {}
    man_mod = data.get("manpower_module") or {}
    ops_mod = data.get("construction_ops_module") or {}
    cost_mod = None if cost_restricted else (data.get("cost_module") or None)
    proc_mod = None if cost_restricted else (data.get("procurement_module") or None)
    assumptions = data.get("assumptions") or {}
    benchmarks = list(data.get("matched_benchmarks") or [])[:3]
    latest_review = data.get("latest_review") if isinstance(data.get("latest_review"), dict) else None
    logistics = equip_mod.get("site_logistics") or {}
    equip_items = equip_mod.get("items") or []
    tc_item = equip_items[0] if equip_items else {"quantity": 2, "utilization_pct": 85}

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"PLANIE Executive One-Pager - {title}")
    c.setAuthor("Shimizu Corporation Indonesia - PLANIE v2.0")

    # Background canvas
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)

    # ------------------------------------------------------------------
    # 1. HEADER BANNER (y = 758..842) + Teal Accent Rule (y = 755..758)
    # ------------------------------------------------------------------
    c.setFillColor(NAVY)
    c.rect(0, 758, PAGE_W, PAGE_H - 758, fill=1, stroke=0)
    c.setFillColor(TEAL)
    c.rect(0, 755, PAGE_W, 3, fill=1, stroke=0)

    c.setFillColor(colors.HexColor("#5EEAD4"))
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(MARGIN, 824, "SHIMIZU CORPORATION INDONESIA  |  PLANIE v2.0 EXECUTIVE ONE-PAGER")

    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 15.5)
    c.drawString(MARGIN, 801, _truncate_for_width(c, title, "Helvetica-Bold", 15.5, 360))

    meta_line = (
        f"Client: {client}  |  {proj_type}  |  GFA: {gfa:,.0f} m2  |  "
        f"Target: {target_dur} mos (Eff: {eff_dur} mos)"
    )
    c.setFillColor(colors.HexColor("#CBD5E1"))
    c.setFont("Helvetica", 7.1)
    c.drawString(MARGIN, 783, _truncate_for_width(c, _pdf_safe(meta_line, cost_restricted=cost_restricted), "Helvetica", 7.1, 385))

    as_of_lbl = _pdf_safe(sched_mod.get("today_full_label") or "Baseline", max_len=28, cost_restricted=cost_restricted)
    c.setFont("Helvetica", 7.0)
    c.setFillColor(colors.HexColor("#94A3B8"))
    c.drawString(MARGIN, 769, f"As-Of Period: {as_of_lbl}  |  Deterministic Core Engine  |  AI Advisory Only")

    # Right header pills: Role Mode + Status Badge
    pill_w = 162.0
    pill_x = PAGE_W - MARGIN - pill_w
    c.setFillColor(SLATE)
    c.setStrokeColor(colors.HexColor("#64748B"))
    c.setLineWidth(0.6)
    c.roundRect(pill_x, 807, pill_w, 19, 4, fill=1, stroke=1)
    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 6.5)
    c.drawCentredString(pill_x + pill_w / 2.0, 814, mode_label)

    status_color = AMBER if is_draft else EMERALD
    status_text = "DRAFT -- PENDING REVIEW" if is_draft else "APPROVED FOR RELEASE"
    c.setFillColor(status_color)
    c.roundRect(pill_x, 780, pill_w, 20, 4, fill=1, stroke=0)
    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawCentredString(pill_x + pill_w / 2.0, 787.5, status_text)

    # ------------------------------------------------------------------
    # 2. TOP 4 KPI CARDS (y = 678..744)
    # ------------------------------------------------------------------
    gap = 9.0
    card_w = (CONTENT_W - 3 * gap) / 4.0
    card_h = 66.0
    card_y = 678.0

    prog_pct = int(round(float(kpis.get("overall_progress_pct") or 0)))
    plan_pct = float(kpis.get("planned_progress_pct") or 0.0)
    var_days = int(kpis.get("schedule_variance_days") or 0)
    eq_util = float(kpis.get("equipment_utilization_pct") or 0.0)
    peak_w = int(man_mod.get("peak_workers") or kpis.get("peak_workers") or 0)
    tc_qty = int(tc_item.get("quantity") or 0)
    office_sqm = int(logistics.get("recommended_site_office_sqm") or 420)

    if cost_restricted:
        slab_cycle = float(ops_mod.get("typical_slab_cycle_days") or 5.0)
        conc_m3 = int(ops_mod.get("monthly_concrete_target_m3") or 1650)
        card_4 = (
            "SITE LOGISTICS & CYCLE",
            f"{slab_cycle:.1f} d/flr",
            f"Office {office_sqm:,} m2 | {conc_m3:,} m3/mo",
            TEAL,
        )
    else:
        c_dict = cost_mod or {}
        tot_m = float(c_dict.get("total_cost_millions") or kpis.get("preliminary_cost_millions") or 0.0)
        band = int(c_dict.get("confidence_band_pct") or kpis.get("confidence_band_pct") or 12)
        unit_rate = float(c_dict.get("unit_cost_usd_per_sqm") or kpis.get("unit_cost_usd_per_sqm") or 0.0)
        card_4 = (
            "PRELIMINARY ESTIMATE",
            f"${tot_m:.1f}M",
            f"+/-{band}% | ${unit_rate:,.0f}/m2",
            NAVY,
        )

    kpi_specs = [
        ("OVERALL PROGRESS", f"{prog_pct}%", f"Plan {plan_pct:.1f}% | {as_of_lbl[:18]}", TEAL),
        ("SCHEDULE VARIANCE", f"{var_days:+d} days", f"{eff_dur}-month master duration", AMBER if var_days < 0 else EMERALD),
        ("PLANT & WORKFORCE", f"{eq_util:.0f}% Util", f"{tc_qty}x TC | {peak_w:,} peak workers", BLUE),
        card_4,
    ]

    for i, (label, big_val, sub_val, accent_color) in enumerate(kpi_specs):
        cx = MARGIN + i * (card_w + gap)
        _draw_rounded_card(c, cx, card_y, card_w, card_h, fill=WHITE, stroke=BORDER, radius=5.0)
        c.setFillColor(accent_color)
        c.roundRect(cx, card_y + card_h - 4, card_w, 4, 2, fill=1, stroke=0)

        c.setFillColor(SLATE_LIGHT)
        c.setFont("Helvetica-Bold", 6.2)
        c.drawString(cx + 8, card_y + card_h - 16, label)

        c.setFillColor(NAVY)
        c.setFont("Helvetica-Bold", 16.5)
        c.drawString(cx + 8, card_y + 24, _pdf_safe(big_val, cost_restricted=cost_restricted))

        c.setFillColor(SLATE)
        c.setFont("Helvetica", 6.4)
        c.drawString(
            cx + 8,
            card_y + 9,
            _truncate_for_width(c, _pdf_safe(sub_val, cost_restricted=cost_restricted), "Helvetica", 6.4, card_w - 16),
        )

    # ------------------------------------------------------------------
    # 3. TOP-3 MATCHED SHIMIZU HISTORICAL BENCHMARKS TABLE (y = 548..666)
    # ------------------------------------------------------------------
    tbl_card_y = 548.0
    tbl_card_h = 118.0
    _draw_rounded_card(c, MARGIN, tbl_card_y, CONTENT_W, tbl_card_h, fill=WHITE, stroke=BORDER, radius=5.0)

    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(MARGIN + 10, tbl_card_y + tbl_card_h - 15, "TOP-3 MATCHED SHIMIZU HISTORICAL BENCHMARKS")
    c.setFillColor(SLATE_LIGHT)
    c.setFont("Helvetica", 6.6)
    c.drawRightString(
        MARGIN + CONTENT_W - 10,
        tbl_card_y + tbl_card_h - 15,
        "Similarity Weights: 56% Type / 29% Log-GFA / 15% Duration  |  <70% Flagged for PM Review",
    )

    if cost_restricted:
        cols: list[tuple[str, float, str]] = [
            ("Ref", 28, "center"),
            ("Project Code & Name", 190, "left"),
            ("Typology", 84, "left"),
            ("GFA (m2)", 54, "right"),
            ("Dur", 36, "right"),
            ("Sim %", 38, "right"),
            ("Cov %", 38, "right"),
            ("Flag", 79, "center"),
        ]
    else:
        cols = [
            ("Ref", 28, "center"),
            ("Project Code & Name", 196, "left"),
            ("GFA (m2)", 56, "right"),
            ("Dur", 38, "right"),
            ("Unit ($/m2)", 64, "right"),
            ("Sim %", 42, "right"),
            ("Cov %", 42, "right"),
            ("Flag", 81, "center"),
        ]

    tx0 = MARGIN + 0.0
    hdr_y = tbl_card_y + tbl_card_h - 38
    hdr_h = 16.0
    c.setFillColor(NAVY)
    c.rect(tx0 + 6, hdr_y, CONTENT_W - 12, hdr_h, fill=1, stroke=0)

    col_x = tx0 + 6
    scale = (CONTENT_W - 12) / sum(cw for _, cw, _ in cols)
    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 6.6)
    for col_title, cw_raw, align in cols:
        cw = cw_raw * scale
        if align == "center":
            c.drawCentredString(col_x + cw / 2.0, hdr_y + 5.2, col_title)
        elif align == "right":
            c.drawRightString(col_x + cw - 4, hdr_y + 5.2, col_title)
        else:
            c.drawString(col_x + 4, hdr_y + 5.2, col_title)
        col_x += cw

    row_h = 21.0
    if not benchmarks:
        c.setFillColor(SLATE_LIGHT)
        c.setFont("Helvetica-Oblique", 7.2)
        c.drawCentredString(PAGE_W / 2.0, hdr_y - 26, "No historical benchmarks matched for this run.")
    else:
        for r_idx, b in enumerate(benchmarks[:3]):
            ry = hdr_y - (r_idx + 1) * row_h
            bg = CARD_BG if r_idx % 2 == 1 else WHITE
            c.setFillColor(bg)
            c.rect(tx0 + 6, ry, CONTENT_W - 12, row_h, fill=1, stroke=0)
            c.setStrokeColor(BORDER_SOFT)
            c.setLineWidth(0.4)
            c.line(tx0 + 6, ry, tx0 + CONTENT_W - 6, ry)

            code = _pdf_safe(b.get("project_code") or f"B{r_idx+1}", cost_restricted=cost_restricted)
            bname = _pdf_safe(b.get("name") or "Historical Reference", cost_restricted=cost_restricted)
            btype = _pdf_safe(str(b.get("project_type") or "").replace("_", " ").title(), cost_restricted=cost_restricted)
            bgfa = f"{float(b.get('gfa_sqm') or 0):,.0f}" if b.get("gfa_sqm") is not None else "N/A"
            bdur = f"{int(b.get('actual_duration_months') or 0)}m" if b.get("actual_duration_months") is not None else "N/A"
            sim_pct = float(b.get("similarity_pct") if b.get("similarity_pct") is not None else b.get("similarity_score") or 0.0)
            cov_pct = float(b.get("weight_coverage") if b.get("weight_coverage") is not None else 100.0)
            weak = bool(b.get("is_weak_match")) or sim_pct < 70.0 or cov_pct < 70.0
            flag_lbl = "LESS SIMILAR (PM)" if weak else "SIMILAR"

            if cost_restricted:
                row_vals = [f"B{r_idx+1}", f"{code} -- {bname}", btype, bgfa, bdur, f"{sim_pct:.1f}%", f"{cov_pct:.0f}%", flag_lbl]
            else:
                unit_raw = b.get("unit_cost_usd_per_sqm")
                unit_str = f"${float(unit_raw):,.0f}/m2" if unit_raw is not None else "N/A"
                row_vals = [f"B{r_idx+1}", f"{code} -- {bname}", bgfa, bdur, unit_str, f"{sim_pct:.1f}%", f"{cov_pct:.0f}%", flag_lbl]

            col_x = tx0 + 6
            for c_i, ((_, cw_raw, align), val_txt) in enumerate(zip(cols, row_vals)):
                cw = cw_raw * scale
                if c_i == len(cols) - 1:
                    badge_bg = AMBER_BG if weak else TEAL_BG
                    badge_fg = colors.HexColor("#92400E") if weak else colors.HexColor("#115E59")
                    c.setFillColor(badge_bg)
                    c.roundRect(col_x + 2, ry + 4.0, cw - 4, row_h - 8.0, 3, fill=1, stroke=0)
                    c.setFillColor(badge_fg)
                    c.setFont("Helvetica-Bold", 5.2)
                    c.drawCentredString(col_x + cw / 2.0, ry + 8.0, val_txt)
                else:
                    c.setFillColor(NAVY if c_i == 0 else TEXT_DARK)
                    c.setFont("Helvetica-Bold" if c_i == 0 else "Helvetica", 6.5)
                    clipped = _truncate_for_width(c, val_txt, "Helvetica-Bold" if c_i == 0 else "Helvetica", 6.5, cw - 7)
                    if align == "center":
                        c.drawCentredString(col_x + cw / 2.0, ry + 7.5, clipped)
                    elif align == "right":
                        c.drawRightString(col_x + cw - 4, ry + 7.5, clipped)
                    else:
                        c.drawString(col_x + 4, ry + 7.5, clipped)
                col_x += cw

    # Footnote inside benchmark card if any match is weak
    any_weak = any(
        bool(b.get("is_weak_match"))
        or float(b.get("similarity_pct") if b.get("similarity_pct") is not None else 100.0) < 70.0
        or float(b.get("weight_coverage") if b.get("weight_coverage") is not None else 100.0) < 70.0
        for b in benchmarks
    )
    c.setFont("Helvetica-Oblique", 6.0)
    c.setFillColor(AMBER if any_weak else SLATE_LIGHT)
    note_txt = (
        "Warning: One or more benchmarks show <70% similarity or weight coverage (LESS SIMILAR - PM Review required)."
        if any_weak
        else "All Top-3 matched historical projects satisfy >=70% similarity & weight coverage threshold."
    )
    c.drawString(MARGIN + 10, tbl_card_y + 5.5, note_txt)

    # ------------------------------------------------------------------
    # 4. EMBEDDED COMPACT S-CURVE & MANPOWER/EQUIPMENT CHART (y = 324..536)
    # ------------------------------------------------------------------
    chart_y = 324.0
    chart_h = 212.0
    _draw_rounded_card(c, MARGIN, chart_y, CONTENT_W, chart_h, fill=WHITE, stroke=BORDER, radius=5.0)
    chart_buf = _render_compact_dual_chart(sched_mod, man_mod, equip_mod)
    c.drawImage(
        ImageReader(chart_buf),
        MARGIN + 6,
        chart_y + 8,
        width=CONTENT_W - 12,
        height=chart_h - 16,
        preserveAspectRatio=True,
        anchor="c",
    )

    # ------------------------------------------------------------------
    # 5. LOWER TWO-COLUMN SECTION (y = 92..312)
    # ------------------------------------------------------------------
    low_y = 92.0
    low_h = 220.0
    col_gap = 10.0
    panel_w = (CONTENT_W - col_gap) / 2.0

    # Left Panel: Engineering Risks & WBS Review Highlights
    _draw_rounded_card(c, MARGIN, low_y, panel_w, low_h, fill=WHITE, stroke=BORDER, radius=5.0)
    c.setFillColor(NAVY)
    c.rect(MARGIN, low_y + low_h - 20, panel_w, 20, fill=1, stroke=0)
    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 7.4)
    c.drawString(MARGIN + 9, low_y + low_h - 13, "ENGINEERING RISKS & WBS REVIEW HIGHLIGHTS")

    cur_y = low_y + low_h - 34
    rep = wbs_report or {}
    rep_status = str(rep.get("assessment_status") or "not_evaluated").upper().replace("_", " ")
    rule_ids = [str(r) for r in (rep.get("rule_ids") or [])]
    rep_findings = list(rep.get("findings") or [])

    pill_bg = TEAL_BG if rep_status == "PASS" else AMBER_BG
    pill_fg = colors.HexColor("#115E59") if rep_status == "PASS" else colors.HexColor("#92400E")
    c.setFillColor(pill_bg)
    c.roundRect(MARGIN + 9, cur_y - 3, panel_w - 18, 16, 3, fill=1, stroke=0)
    c.setFillColor(pill_fg)
    c.setFont("Helvetica-Bold", 6.5)
    if rule_ids:
        rule_str = f"Rules: {', '.join(rule_ids)}"
    elif rep_status == "PASS":
        rule_str = "Rules: WBS-R01/R02/R03 Clear"
    else:
        rule_str = "Insufficient WBS milestone inputs"
    c.drawString(MARGIN + 14, cur_y + 2.5, _truncate_for_width(c, f"WBS CHECK: {rep_status}  |  {rule_str}", "Helvetica-Bold", 6.5, panel_w - 28))
    cur_y -= 17

    c.setFont("Helvetica", 6.5)
    if rep_findings:
        for f_item in rep_findings[:3]:
            fid = _pdf_safe(f_item.get("rule_id") or "WBS", cost_restricted=cost_restricted)
            act = _pdf_safe(f_item.get("activity_id") or "-", cost_restricted=cost_restricted)
            exp = _pdf_safe(f_item.get("explanation") or "", max_len=145, cost_restricted=cost_restricted)
            line = _truncate_for_width(c, f"[{fid} #{act}] {exp}", "Helvetica", 6.4, panel_w - 22)
            c.setFillColor(TEXT_DARK)
            c.drawString(MARGIN + 11, cur_y, line)
            cur_y -= 12.5
    else:
        c.setFillColor(SLATE)
        c.drawString(MARGIN + 11, cur_y, "- No blocking WBS dependency, milestone, or duration anomalies detected.")
        cur_y -= 13.5

    cur_y -= 4
    c.setStrokeColor(BORDER_SOFT)
    c.setLineWidth(0.5)
    c.line(MARGIN + 9, cur_y + 6, MARGIN + panel_w - 9, cur_y + 6)
    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 6.8)
    c.drawString(MARGIN + 10, cur_y - 4, "FIELD EXECUTION & CRITICAL PATH PRIORITIES")
    cur_y -= 16

    priorities = list(ops_mod.get("field_priorities") or [])
    if not priorities:
        priorities = [
            f"Maintain {tc_qty}x Tower Crane hook allocation across core jumpform and rebar lifts.",
            "Coordinate facade bracket embedment ahead of lower-zone MEP rough-in handover.",
            "Track long-lead MEP equipment fabrication & FAT milestones on critical path.",
        ]
    c.setFont("Helvetica", 6.4)
    c.setFillColor(TEXT_DARK)
    for pr_txt in priorities[:3]:
        safe_pr = _pdf_safe(pr_txt, max_len=150, cost_restricted=cost_restricted)
        words = safe_pr.split()
        ln1, ln2 = "", ""
        for w in words:
            cand = f"{ln1} {w}".strip()
            if c.stringWidth(f"- {cand}", "Helvetica", 6.4) <= panel_w - 24:
                ln1 = cand
            else:
                ln2 = f"{ln2} {w}".strip()
        c.drawString(MARGIN + 11, cur_y, f"- {ln1}")
        cur_y -= 10.5
        if ln2 and cur_y > low_y + 10:
            c.drawString(MARGIN + 17, cur_y, _truncate_for_width(c, ln2, "Helvetica", 6.4, panel_w - 30))
            cur_y -= 11.5

    # Right Panel: Key Assumptions & Data Basis
    rx = MARGIN + panel_w + col_gap
    _draw_rounded_card(c, rx, low_y, panel_w, low_h, fill=WHITE, stroke=BORDER, radius=5.0)
    c.setFillColor(SLATE)
    c.rect(rx, low_y + low_h - 20, panel_w, 20, fill=1, stroke=0)
    c.setFillColor(WHITE)
    c.setFont("Helvetica-Bold", 7.4)
    c.drawString(rx + 9, low_y + low_h - 13, "KEY ASSUMPTIONS & DATA BASIS")

    kv_rows: list[tuple[str, str]] = [
        ("Tower Cranes Override", f"{assumptions['tower_cranes_override']} units" if assumptions.get("tower_cranes_override") else f"Auto ({tc_qty} units calibrated)"),
        ("Duration Buffer", f"{float(assumptions.get('duration_buffer_pct') or 0.0):+.1f}%"),
        ("Manpower Productivity", f"{float(assumptions.get('manpower_productivity_factor') or 1.0):.2f}x"),
        ("Schedule Source / Rev", f"{_pdf_safe(data.get('schedule_source') or 'benchmark', max_len=24)} (v{task_version})"),
        ("Peak Workforce (CSA/MEP)", f"{peak_w:,} ({man_mod.get('csa_share_pct', 66)}% / {man_mod.get('mep_share_pct', 34)}%)"),
        ("Site Office / Welfare", f"{office_sqm:,} m2 / {logistics.get('worker_welfare_canteen_sqm', 340):,} m2"),
    ]

    if cost_restricted:
        kv_rows.extend(
            [
                ("Typical Slab Cycle", f"{float(ops_mod.get('typical_slab_cycle_days') or 5.0):.1f} days / floor"),
                ("Monthly Concrete Target", f"{int(ops_mod.get('monthly_concrete_target_m3') or 1650):,} m3 / month"),
                ("Safe Manhours Target", f"{int(ops_mod.get('safe_manhours_target') or 0):,} hrs"),
            ]
        )
    else:
        cont_val = assumptions.get("cost_contingency_pct")
        cont_str = f"{float(cont_val):.1f}%" if cont_val is not None else "10.0%"
        kv_rows.append(("Cost Contingency", cont_str))
        lead_items = list((proc_mod or {}).get("lead_time_schedule") or [])[:2]
        for li in lead_items:
            li_name = _pdf_safe(li.get("item") or "Long-Lead Package", max_len=24)
            kv_rows.append((f"PO: {li_name}", f"{li.get('lead_weeks', '-')} wks | {li.get('order_by_label', '-')}"))

    ry_cur = low_y + low_h - 36
    for idx_k, (k_lbl, v_lbl) in enumerate(kv_rows):
        if ry_cur < low_y + 12:
            break
        if idx_k % 2 == 1:
            c.setFillColor(CARD_BG)
            c.rect(rx + 6, ry_cur - 4, panel_w - 12, 16, fill=1, stroke=0)
        c.setFillColor(SLATE_LIGHT)
        c.setFont("Helvetica-Bold", 6.4)
        c.drawString(rx + 10, ry_cur + 1, _truncate_for_width(c, k_lbl, "Helvetica-Bold", 6.4, 118))
        c.setFillColor(TEXT_DARK)
        c.setFont("Helvetica", 6.5)
        c.drawRightString(
            rx + panel_w - 10,
            ry_cur + 1,
            _truncate_for_width(c, _pdf_safe(v_lbl, cost_restricted=cost_restricted), "Helvetica", 6.5, panel_w - 135),
        )
        ry_cur -= 17.5

    # ------------------------------------------------------------------
    # 6. AUDIT FOOTER (y = 22..80)
    # ------------------------------------------------------------------
    foot_y = 22.0
    foot_h = 58.0
    _draw_rounded_card(c, MARGIN, foot_y, CONTENT_W, foot_h, fill=WHITE, stroke=NAVY, radius=4.0, stroke_w=0.9)
    c.setFillColor(TEAL)
    c.rect(MARGIN, foot_y + foot_h - 3, CONTENT_W, 3, fill=1, stroke=0)

    now_wib = datetime.now(WIB_TZ).strftime("%d %b %Y %H:%M WIB")
    if is_draft:
        signoff_text = "PENDING PM SIGN-OFF (DRAFT)"
    else:
        reviewer_raw = latest_review.get("reviewer_name") if latest_review else "Project Manager"
        signoff_text = f"Approved by {_pdf_safe(reviewer_raw or 'Project Manager', max_len=36)}"

    # Row 1
    c.setFont("Helvetica-Bold", 6.4)
    c.setFillColor(NAVY)
    c.drawString(MARGIN + 10, foot_y + 39, f"Project ID: {project_id}")
    c.drawString(MARGIN + 225, foot_y + 39, f"Estimate Version ID: {est_ver_label}")
    c.drawRightString(MARGIN + CONTENT_W - 10, foot_y + 39, f"Generated: {now_wib}")

    # Row 2
    c.setFont("Helvetica", 6.3)
    c.setFillColor(SLATE)
    c.drawString(MARGIN + 10, foot_y + 23, f"Data Bank Source: {source_name}")
    c.setFillColor(AMBER if is_draft else EMERALD)
    c.setFont("Helvetica-Bold", 6.4)
    c.drawRightString(MARGIN + CONTENT_W - 10, foot_y + 23, f"Reviewer Sign-Off: {signoff_text}")

    # Row 3 disclaimer
    c.setStrokeColor(BORDER_SOFT)
    c.setLineWidth(0.5)
    c.line(MARGIN + 10, foot_y + 15, MARGIN + CONTENT_W - 10, foot_y + 15)
    c.setFillColor(SLATE_LIGHT)
    c.setFont("Helvetica-Oblique", 5.8)
    disclaimer = (
        "PLANIE v2.0 (Shimizu Corporation Indonesia) -- Operational Construction View (commercial figures restricted)."
        if cost_restricted
        else "PLANIE v2.0 (Shimizu Corporation Indonesia) -- Deterministic Python calculations; AI Genie output is advisory only."
    )
    c.drawString(MARGIN + 10, foot_y + 6.5, disclaimer)
    c.drawRightString(MARGIN + CONTENT_W - 10, foot_y + 6.5, "Page 1 of 1")

    # ------------------------------------------------------------------
    # 7. DRAFT WATERMARK (when unapproved or draft preview requested)
    # ------------------------------------------------------------------
    if is_draft:
        c.saveState()
        c.setFillColor(colors.HexColor("#B45309"))
        try:
            c.setFillAlpha(0.14)
        except Exception:
            pass
        c.translate(PAGE_W / 2.0, PAGE_H / 2.0)
        c.rotate(34)
        c.setFont("Helvetica-Bold", 34)
        c.drawCentredString(0, 8, "DRAFT -- FOR INTERNAL REVIEW ONLY")
        c.restoreState()

    c.showPage()
    c.save()
    return buf.getvalue()
