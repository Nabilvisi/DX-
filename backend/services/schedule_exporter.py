from __future__ import annotations

from datetime import datetime, timedelta
import io
from typing import Any
from xml.etree import ElementTree as ET

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MSPDI_NS = "http://schemas.microsoft.com/project"


def _parse_start_date(start_iso: str | None) -> datetime:
    if start_iso:
        try:
            return datetime.strptime(start_iso[:10], "%Y-%m-%d")
        except ValueError:
            pass
    return datetime(2026, 6, 1)


def _task_dates(base_dt: datetime, start_week: int, duration_weeks: float) -> tuple[datetime, datetime]:
    offset_days = max(0, (max(1, int(start_week)) - 1) * 7)
    span_days = max(1, round(max(0.5, float(duration_weeks)) * 7))
    s_dt = base_dt + timedelta(days=offset_days)
    f_dt = s_dt + timedelta(days=span_days)
    return s_dt, f_dt


def export_mspdi_xml(
    dashboard_data: dict[str, Any],
    wbs_tasks: list[dict[str, Any]],
    project_start_date: str | None = None,
) -> bytes:
    """Serialize project tasks into valid Microsoft Project MSPDI XML (.xml)."""
    base_dt = _parse_start_date(project_start_date)
    title = str(dashboard_data.get("title") or "PLANIE Project Schedule")

    ET.register_namespace("", MSPDI_NS)
    root = ET.Element(f"{{{MSPDI_NS}}}Project")

    def _sub(parent: ET.Element, tag: str, text: Any = None) -> ET.Element:
        el = ET.SubElement(parent, f"{{{MSPDI_NS}}}{tag}")
        if text is not None:
            el.text = str(text)
        return el

    task_spans = [
        _task_dates(base_dt, int(t.get("start_week", 1)), float(t.get("duration_weeks", 1.0)))
        for t in wbs_tasks
    ]
    proj_start = min((s for s, _ in task_spans), default=base_dt)
    proj_finish = max((f for _, f in task_spans), default=base_dt + timedelta(days=180))

    _sub(root, "SaveVersion", 14)
    _sub(root, "Name", title)
    _sub(root, "Title", title)
    _sub(root, "Author", "PLANIE — Shimizu Corporation Indonesia")
    _sub(root, "ScheduleFromStart", 1)
    _sub(root, "StartDate", proj_start.strftime("%Y-%m-%dT08:00:00"))
    _sub(root, "FinishDate", proj_finish.strftime("%Y-%m-%dT17:00:00"))
    _sub(root, "MinutesPerDay", 480)
    _sub(root, "MinutesPerWeek", 2400)
    _sub(root, "DaysPerMonth", 20)
    _sub(root, "DurationFormat", 7)

    tasks_el = _sub(root, "Tasks")

    # UID=0 Project Root Summary
    proj_hours = max(8, int(round(((proj_finish - proj_start).days / 7.0) * 40)))
    root_task = _sub(tasks_el, "Task")
    _sub(root_task, "UID", 0)
    _sub(root_task, "ID", 0)
    _sub(root_task, "Name", title)
    _sub(root_task, "WBS", "0")
    _sub(root_task, "OutlineLevel", 0)
    _sub(root_task, "Start", proj_start.strftime("%Y-%m-%dT08:00:00"))
    _sub(root_task, "Finish", proj_finish.strftime("%Y-%m-%dT17:00:00"))
    _sub(root_task, "Duration", f"PT{proj_hours}H0M0S")
    _sub(root_task, "DurationFormat", 7)
    _sub(root_task, "Summary", 1)

    next_uid = 1
    task_id = 1
    # Group under work package Summary=1 headers while assigning clean sequential UIDs
    ordered_pkgs = ["Substructure", "Superstructure", "Façade", "Finishing", "MEP"]
    grouped: dict[str, list[dict[str, Any]]] = {p: [] for p in ordered_pkgs}
    for t in wbs_tasks:
        pkg = str(t.get("work_package") or "Superstructure")
        if pkg not in grouped:
            grouped[pkg] = []
        grouped[pkg].append(t)

    last_leaf_uid: int | None = None
    pkg_counter = 0
    for pkg_name, pkg_rows in grouped.items():
        if not pkg_rows:
            continue
        pkg_counter += 1
        pkg_spans = [
            _task_dates(base_dt, int(t.get("start_week", 1)), float(t.get("duration_weeks", 1.0)))
            for t in pkg_rows
        ]
        p_start = min(s for s, _ in pkg_spans)
        p_finish = max(f for _, f in pkg_spans)
        p_hours = max(8, int(round(((p_finish - p_start).days / 7.0) * 40)))

        sum_uid = next_uid
        next_uid += 1
        sum_task = _sub(tasks_el, "Task")
        _sub(sum_task, "UID", sum_uid)
        _sub(sum_task, "ID", task_id)
        task_id += 1
        _sub(sum_task, "Name", f"{pkg_name} Package")
        _sub(sum_task, "WBS", str(pkg_counter))
        _sub(sum_task, "OutlineNumber", str(pkg_counter))
        _sub(sum_task, "OutlineLevel", 1)
        _sub(sum_task, "Start", p_start.strftime("%Y-%m-%dT08:00:00"))
        _sub(sum_task, "Finish", p_finish.strftime("%Y-%m-%dT17:00:00"))
        _sub(sum_task, "Duration", f"PT{p_hours}H0M0S")
        _sub(sum_task, "DurationFormat", 7)
        _sub(sum_task, "Summary", 1)

        prev_pkg_leaf_uid: int | None = None
        for idx_in_pkg, t in enumerate(pkg_rows, start=1):
            s_dt, f_dt = _task_dates(base_dt, int(t.get("start_week", 1)), float(t.get("duration_weeks", 1.0)))
            work_hours = max(8, int(round(float(t.get("duration_weeks", 1.0)) * 5.0 * 8.0)))
            wbs_code = str(t.get("wbs_code") or f"{pkg_counter}.{idx_in_pkg}")
            pct = min(100, max(0, int(round(float(t.get("percent_complete", 0.0))))))

            uid = next_uid
            next_uid += 1
            t_el = _sub(tasks_el, "Task")
            _sub(t_el, "UID", uid)
            _sub(t_el, "ID", task_id)
            task_id += 1
            _sub(t_el, "Name", str(t.get("task_name") or f"Activity {wbs_code}"))
            _sub(t_el, "WBS", wbs_code)
            _sub(t_el, "OutlineNumber", wbs_code)
            _sub(t_el, "OutlineLevel", 2)
            _sub(t_el, "Start", s_dt.strftime("%Y-%m-%dT08:00:00"))
            _sub(t_el, "Finish", f_dt.strftime("%Y-%m-%dT17:00:00"))
            _sub(t_el, "Duration", f"PT{work_hours}H0M0S")
            _sub(t_el, "DurationFormat", 7)
            _sub(t_el, "PercentComplete", pct)
            _sub(t_el, "Summary", 0)
            _sub(t_el, "Notes", f"Work Package: {pkg_name} | Weight: {float(t.get('weight_pct', 0.0)):.2f}%")

            pred_uid = prev_pkg_leaf_uid if prev_pkg_leaf_uid is not None else last_leaf_uid
            if pred_uid is not None:
                pred = _sub(t_el, "PredecessorLink")
                _sub(pred, "PredecessorUID", pred_uid)
                _sub(pred, "Type", 1)
                _sub(pred, "CrossProject", 0)
                _sub(pred, "LinkLag", 0)

            prev_pkg_leaf_uid = uid
            last_leaf_uid = uid

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def export_schedule_excel(
    dashboard_data: dict[str, Any],
    wbs_tasks: list[dict[str, Any]],
    project_start_date: str | None = None,
) -> bytes:
    """Build a styled Excel workbook containing KPIs, WBS Schedule, and S-Curve (with strict CM redaction)."""
    base_dt = _parse_start_date(project_start_date)
    active_mode = str(dashboard_data.get("active_mode") or "pm")
    cost_restricted = bool(dashboard_data.get("cost_restricted", False)) or (active_mode == "construction")
    cost_mod = None if cost_restricted else (dashboard_data.get("cost_module") or None)
    kpis = dashboard_data.get("kpis") or {}
    sched_mod = dashboard_data.get("schedule_module") or {}
    equip_mod = dashboard_data.get("equipment_module") or {}
    man_mod = dashboard_data.get("manpower_module") or {}
    logi = equip_mod.get("site_logistics") or {}

    wb = Workbook()
    navy_fill = PatternFill(start_color="0F2744", end_color="0F2744", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _style_header(ws: Any, headers: list[str], row_idx: int = 1) -> None:
        ws.row_dimensions[row_idx].height = 24
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=c_idx, value=h)
            cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            cell.fill = navy_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border

    def _autosize(ws: Any, min_w: int = 12, max_w: int = 48) -> None:
        for col in ws.columns:
            col_letter = get_column_letter(col[0].column)
            longest = max((len(str(c.value or "")) for c in col), default=min_w)
            ws.column_dimensions[col_letter].width = max(min_w, min(max_w, longest + 4))

    # ---------------- Sheet 1: Project KPIs ----------------
    ws_kpi = wb.active
    ws_kpi.title = "Project KPIs"
    ws_kpi.merge_cells("A1:C1")
    t_cell = ws_kpi["A1"]
    t_cell.value = f"PLANIE — {dashboard_data.get('title', 'Project Estimation')} ({active_mode.upper()} Mode)"
    t_cell.font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
    t_cell.fill = navy_fill
    t_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_kpi.row_dimensions[1].height = 26

    _style_header(ws_kpi, ["Metric / Parameter", "Value", "Context / Notes"], row_idx=2)

    kpi_rows: list[tuple[str, Any, str]] = [
        ("Project Title", dashboard_data.get("title"), "Client-configured scope"),
        ("Client / Stakeholder", dashboard_data.get("client_name"), "Prepared by Shimizu Engineering Dept."),
        ("Building Typology", dashboard_data.get("project_type_label"), dashboard_data.get("project_type")),
        ("Gross Floor Area (m2)", float(dashboard_data.get("gfa_sqm", 0)), "Normalized m2"),
        ("Effective Duration (Months)", int(dashboard_data.get("effective_duration_months", 24)), f"Target: {dashboard_data.get('target_duration_months', 24)} mos"),
        ("Review Governance Status", str(dashboard_data.get("review_status", "draft")).upper(), "PM Human Review Gate"),
        ("Schedule Source", dashboard_data.get("schedule_source", "benchmark_template"), f"Task Version v{dashboard_data.get('task_version', 1)}"),
        ("Overall Progress (%)", kpis.get("overall_progress_pct"), f"As-Of {sched_mod.get('today_full_label', '')}"),
        ("Schedule Variance (days)", kpis.get("schedule_variance_days"), "Projected vs. Planned S-Curve"),
        ("Equipment Utilization (%)", kpis.get("equipment_utilization_pct"), "Heavy plant average utilization"),
        ("Peak Site Workforce (Workers)", man_mod.get("peak_workers"), f"Peak month: {man_mod.get('peak_month_label', '')}"),
        ("Recommended Site Office (m2)", logi.get("recommended_site_office_sqm"), f"Supervision capacity: {logi.get('supervision_staff_capacity', 0)} staff"),
    ]
    if not cost_restricted and cost_mod:
        kpi_rows.extend(
            [
                ("Estimated Preliminary Cost ($M)", cost_mod.get("total_cost_millions"), f"±{cost_mod.get('confidence_band_pct', 12)}% confidence band"),
                ("Estimated Unit Rate (USD/m2)", cost_mod.get("unit_cost_usd_per_sqm"), "Benchmark-calibrated USD per m2"),
            ]
        )

    for idx, (label, val, note) in enumerate(kpi_rows, start=3):
        ws_kpi.row_dimensions[idx].height = 20
        for c_idx, cell_val in enumerate((label, val, note), start=1):
            c = ws_kpi.cell(row=idx, column=c_idx, value=cell_val)
            c.font = Font(name="Calibri", size=10, bold=(c_idx == 1), color="0F172A")
            c.border = border
            if idx % 2 == 0:
                c.fill = zebra_fill
            if c_idx == 2 and isinstance(cell_val, (int, float)):
                c.number_format = "#,##0.0" if isinstance(cell_val, float) and cell_val % 1 else "#,##0"
    _autosize(ws_kpi, min_w=18, max_w=46)

    # ---------------- Sheet 2: WBS Schedule ----------------
    ws_wbs = wb.create_sheet("WBS Schedule")
    wbs_headers = [
        "WBS Code",
        "Activity / Task Name",
        "Work Package",
        "Start Week",
        "Start Date",
        "Finish Date",
        "Duration (Weeks)",
        "Weight (%)",
        "% Complete",
    ]
    _style_header(ws_wbs, wbs_headers, row_idx=1)
    ws_wbs.freeze_panes = "A2"

    for r_idx, t in enumerate(wbs_tasks, start=2):
        ws_wbs.row_dimensions[r_idx].height = 20
        s_w = int(t.get("start_week", 1))
        d_w = float(t.get("duration_weeks", 1.0))
        s_dt, f_dt = _task_dates(base_dt, s_w, d_w)
        row_vals = [
            str(t.get("wbs_code") or r_idx - 1),
            str(t.get("task_name") or ""),
            str(t.get("work_package") or "Superstructure"),
            s_w,
            s_dt.strftime("%Y-%m-%d"),
            f_dt.strftime("%Y-%m-%d"),
            round(d_w, 1),
            round(float(t.get("weight_pct", 0.0)), 2),
            round(float(t.get("percent_complete", 0.0)), 1),
        ]
        for c_idx, v in enumerate(row_vals, start=1):
            c = ws_wbs.cell(row=r_idx, column=c_idx, value=v)
            c.font = Font(name="Calibri", size=10, color="0F172A")
            c.border = border
            if r_idx % 2 == 1:
                c.fill = zebra_fill
            if c_idx in (7, 8, 9):
                c.number_format = "0.0"
    _autosize(ws_wbs, min_w=12, max_w=52)

    # ---------------- Sheet 3: S-Curve (& Cash Flow for non-CM) ----------------
    ws_sc = wb.create_sheet("S-Curve Trajectory" if cost_restricted else "S-Curve & Cash Flow")
    sc_pts = sched_mod.get("scurve") or []
    cf_pts = (cost_mod.get("cash_flow_monthly") or []) if (not cost_restricted and cost_mod) else []
    cf_by_month = {int(c.get("month_index", 0)): c for c in cf_pts}

    sc_headers = ["Month #", "Month", "Planned Cum. (%)", "Projected Cum. (%)", "Monthly Planned (%)"]
    if not cost_restricted and cost_mod:
        sc_headers.extend(["Monthly Outflow ($M)", "Cumulative Outflow ($M)"])
    _style_header(ws_sc, sc_headers, row_idx=1)
    ws_sc.freeze_panes = "A2"

    for r_idx, pt in enumerate(sc_pts, start=2):
        ws_sc.row_dimensions[r_idx].height = 19
        m_idx = int(pt.get("month_index", r_idx - 1))
        row_vals: list[Any] = [
            m_idx,
            pt.get("full_label") or pt.get("month"),
            pt.get("planned_pct"),
            pt.get("projected_pct"),
            pt.get("monthly_planned_pct"),
        ]
        if not cost_restricted and cost_mod:
            cf = cf_by_month.get(m_idx, {})
            row_vals.extend([cf.get("monthly_outflow_millions", 0.0), cf.get("cumulative_cash_millions", 0.0)])
        for c_idx, v in enumerate(row_vals, start=1):
            c = ws_sc.cell(row=r_idx, column=c_idx, value=v)
            c.font = Font(name="Calibri", size=10, color="0F172A")
            c.border = border
            if r_idx % 2 == 1:
                c.fill = zebra_fill
            if c_idx >= 3 and isinstance(v, (int, float)):
                c.number_format = "0.00"
    _autosize(ws_sc, min_w=13, max_w=28)

    # ---------------- Sheet 4: Cost Breakdown (Non-CM Only) ----------------
    if not cost_restricted and cost_mod and cost_mod.get("categories"):
        ws_cost = wb.create_sheet("Cost Breakdown")
        _style_header(ws_cost, ["Division / Category", "Share (%)", "Amount ($M)", "Amount (USD)"], row_idx=1)
        for r_idx, cat in enumerate(cost_mod["categories"], start=2):
            ws_cost.row_dimensions[r_idx].height = 20
            vals = [
                cat.get("name"),
                cat.get("share_pct"),
                cat.get("amount_millions"),
                cat.get("amount_usd"),
            ]
            for c_idx, v in enumerate(vals, start=1):
                c = ws_cost.cell(row=r_idx, column=c_idx, value=v)
                c.font = Font(name="Calibri", size=10, color="0F172A")
                c.border = border
                if r_idx % 2 == 1:
                    c.fill = zebra_fill
                if c_idx == 2:
                    c.number_format = "0.0"
                elif c_idx == 3:
                    c.number_format = "#,##0.00"
                elif c_idx == 4:
                    c.number_format = "#,##0"
        _autosize(ws_cost, min_w=16, max_w=36)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
