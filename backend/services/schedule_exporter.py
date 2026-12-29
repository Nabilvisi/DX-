from __future__ import annotations

from datetime import datetime, timedelta
import io
from typing import Any
from xml.etree import ElementTree as ET

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.security import sanitize_spreadsheet_cell

MSPDI_NS = "http://schemas.microsoft.com/project"


def _parse_start_date(start_iso: str | None) -> datetime:
    if start_iso:
        try:
            return datetime.strptime(start_iso[:10], "%Y-%m-%d")
        except ValueError:
            pass
    return datetime(2026, 6, 1)


def _task_dates(
    base_dt: datetime,
    start_week: int,
    duration_weeks: float,
    is_milestone: bool = False,
) -> tuple[datetime, datetime]:
    offset_days = max(0, (max(1, int(start_week)) - 1) * 7)
    s_dt = base_dt + timedelta(days=offset_days)
    if is_milestone or float(duration_weeks) <= 0.0:
        return s_dt, s_dt
    span_days = max(1, round(max(0.5, float(duration_weeks)) * 7))
    f_dt = s_dt + timedelta(days=span_days)
    return s_dt, f_dt


_EXPORT_LINK_TYPE_CODES: dict[str, int] = {
    "FF": 0,
    "FS": 1,
    "SF": 2,
    "SS": 3,
}


def _format_predecessor_summary(predecessors: list[dict[str, Any]] | None) -> str:
    if not predecessors:
        return ""
    parts: list[str] = []
    for p in predecessors:
        wbs = str(p.get("predecessor_wbs") or "").strip()
        if not wbs:
            continue
        ltype = str(p.get("link_type") or "FS").upper()
        lag = float(p.get("lag_days") or 0.0)
        lag_str = f"{lag:+g}d" if lag != 0.0 else ""
        parts.append(f"{wbs} {ltype}{lag_str}".strip())
    return "; ".join(parts)


def export_mspdi_xml(
    dashboard_data: dict[str, Any],
    wbs_tasks: list[dict[str, Any]],
    project_start_date: str | None = None,
    calendars: list[dict[str, Any]] | None = None,
) -> bytes:
    """Serialize project tasks into valid Microsoft Project MSPDI XML (.xml) preserving real links, milestones, and calendars."""
    base_dt = _parse_start_date(project_start_date)
    title = str(dashboard_data.get("title") or "PLANIE Project Schedule")
    is_draft = str(dashboard_data.get("review_status") or "draft").lower() != "approved"
    status_label = "DRAFT" if is_draft else "APPROVED"
    task_version = int(dashboard_data.get("task_version") or 1)

    ET.register_namespace("", MSPDI_NS)
    root = ET.Element(f"{{{MSPDI_NS}}}Project")

    def _sub(parent: ET.Element, tag: str, text: Any = None) -> ET.Element:
        el = ET.SubElement(parent, f"{{{MSPDI_NS}}}{tag}")
        if text is not None:
            el.text = str(text)
        return el

    task_spans = [
        _task_dates(
            base_dt,
            int(t.get("start_week", 1)),
            float(t.get("duration_weeks", 1.0)),
            is_milestone=bool(t.get("is_milestone")) or float(t.get("duration_weeks", 0.0)) <= 0.0,
        )
        for t in wbs_tasks
    ]
    proj_start = min((s for s, _ in task_spans), default=base_dt)
    proj_finish = max((f for _, f in task_spans), default=base_dt + timedelta(days=180))

    _sub(root, "SaveVersion", 14)
    _sub(root, "Name", title)
    _sub(root, "Title", title)
    _sub(root, "Subject", f"{status_label} v{task_version}")
    _sub(root, "Author", "PLANIE — Shimizu Corporation Indonesia")
    _sub(root, "ScheduleFromStart", 1)
    _sub(root, "StartDate", proj_start.strftime("%Y-%m-%dT08:00:00"))
    _sub(root, "FinishDate", proj_finish.strftime("%Y-%m-%dT17:00:00"))
    _sub(root, "MinutesPerDay", 480)
    _sub(root, "MinutesPerWeek", 2400)
    _sub(root, "DaysPerMonth", 20)
    _sub(root, "DurationFormat", 7)

    cal_name_to_uid: dict[str, int] = {}
    if calendars:
        cals_el = _sub(root, "Calendars")
        used_cal_uids: set[int] = set()
        for idx, cal in enumerate(calendars, start=1):
            raw_uid = cal.get("uid")
            cal_uid = int(raw_uid) if str(raw_uid or "").isdigit() and int(raw_uid) not in used_cal_uids else idx
            while cal_uid in used_cal_uids:
                cal_uid += 1
            used_cal_uids.add(cal_uid)
            cal_name = str(cal.get("name") or f"Calendar {cal_uid}")
            cal_name_to_uid[cal_name] = cal_uid

            c_el = _sub(cals_el, "Calendar")
            _sub(c_el, "UID", cal_uid)
            _sub(c_el, "Name", cal_name)
            _sub(c_el, "IsBaseCalendar", 1 if cal.get("is_base_calendar", True) else 0)

            working_days = set(int(d) for d in (cal.get("working_days") or [2, 3, 4, 5, 6, 7]))
            wds_el = _sub(c_el, "WeekDays")
            for day_type in range(1, 8):
                wd_el = _sub(wds_el, "WeekDay")
                _sub(wd_el, "DayType", day_type)
                _sub(wd_el, "DayWorking", 1 if day_type in working_days else 0)
                if day_type in working_days:
                    times_el = _sub(wd_el, "WorkingTimes")
                    for from_time, to_time in (("08:00:00", "12:00:00"), ("13:00:00", "17:00:00")):
                        time_el = _sub(times_el, "WorkingTime")
                        _sub(time_el, "FromTime", from_time)
                        _sub(time_el, "ToTime", to_time)

            exceptions = cal.get("exceptions") or []
            if exceptions:
                excs_el = _sub(c_el, "Exceptions")
                for ex in exceptions:
                    ex_el = _sub(excs_el, "Exception")
                    _sub(ex_el, "EnteredByOccurrences", 0)
                    tp_el = _sub(ex_el, "TimePeriod")
                    f_dt = str(ex.get("from_date") or "")[:10]
                    t_dt = str(ex.get("to_date") or f_dt)[:10]
                    _sub(tp_el, "FromDate", f"{f_dt}T00:00:00" if f_dt else "")
                    _sub(tp_el, "ToDate", f"{t_dt}T23:59:00" if t_dt else "")
                    _sub(ex_el, "Name", str(ex.get("name") or "Exception"))
                    _sub(ex_el, "DayWorking", 1 if ex.get("day_working") else 0)

        first_cal_uid = next(iter(cal_name_to_uid.values()), None)
        if first_cal_uid is not None:
            _sub(root, "CalendarUID", first_cal_uid)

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
    _sub(root_task, "Notes", f"PLANIE Export | Status: {status_label} | Revision: v{task_version}")

    # Group by work package and order packages chronologically by earliest task start/sort_order
    grouped: dict[str, list[dict[str, Any]]] = {}
    for t in wbs_tasks:
        pkg = str(t.get("work_package") or "Superstructure")
        grouped.setdefault(pkg, []).append(t)

    ordered_groups = sorted(
        grouped.items(),
        key=lambda item: (
            min(int(r.get("start_week", 1)) for r in item[1]),
            min(int(r.get("sort_order", 0)) for r in item[1]),
        ),
    )

    # Pass 1: assign sequential UIDs & IDs and map WBS -> UID for predecessor resolution
    next_uid = 1
    task_id = 1
    wbs_to_uid: dict[str, int] = {}
    plan_groups: list[tuple[int, str, int, int, list[tuple[int, int, int, dict[str, Any]]]]] = []
    for pkg_idx, (pkg_name, pkg_rows) in enumerate(ordered_groups, start=1):
        sum_uid = next_uid
        sum_id = task_id
        next_uid += 1
        task_id += 1
        leaf_entries: list[tuple[int, int, int, dict[str, Any]]] = []
        for idx_in_pkg, t in enumerate(pkg_rows, start=1):
            uid = next_uid
            tid = task_id
            next_uid += 1
            task_id += 1
            wbs_code = str(t.get("wbs_code") or f"{pkg_idx}.{idx_in_pkg}")
            wbs_to_uid.setdefault(wbs_code, uid)
            leaf_entries.append((uid, tid, idx_in_pkg, t))
        plan_groups.append((pkg_idx, pkg_name, sum_uid, sum_id, leaf_entries))

    # Pass 2: emit summary and leaf tasks with preserved links, milestones, and calendars
    for pkg_idx, pkg_name, sum_uid, sum_id, leaf_entries in plan_groups:
        pkg_rows = [entry[3] for entry in leaf_entries]
        pkg_spans = [
            _task_dates(
                base_dt,
                int(t.get("start_week", 1)),
                float(t.get("duration_weeks", 1.0)),
                is_milestone=bool(t.get("is_milestone")) or float(t.get("duration_weeks", 0.0)) <= 0.0,
            )
            for t in pkg_rows
        ]
        p_start = min(s for s, _ in pkg_spans)
        p_finish = max(f for _, f in pkg_spans)
        p_hours = max(8, int(round(((p_finish - p_start).days / 7.0) * 40)))

        sum_task = _sub(tasks_el, "Task")
        _sub(sum_task, "UID", sum_uid)
        _sub(sum_task, "ID", sum_id)
        _sub(sum_task, "Name", f"{pkg_name} Package")
        _sub(sum_task, "WBS", str(pkg_idx))
        _sub(sum_task, "OutlineNumber", str(pkg_idx))
        _sub(sum_task, "OutlineLevel", 1)
        _sub(sum_task, "Start", p_start.strftime("%Y-%m-%dT08:00:00"))
        _sub(sum_task, "Finish", p_finish.strftime("%Y-%m-%dT17:00:00"))
        _sub(sum_task, "Duration", f"PT{p_hours}H0M0S")
        _sub(sum_task, "DurationFormat", 7)
        _sub(sum_task, "Summary", 1)

        for uid, tid, idx_in_pkg, t in leaf_entries:
            is_ms = bool(t.get("is_milestone")) or float(t.get("duration_weeks", 0.0)) <= 0.0
            s_dt, f_dt = _task_dates(base_dt, int(t.get("start_week", 1)), float(t.get("duration_weeks", 1.0)), is_milestone=is_ms)
            work_hours = 0 if is_ms else max(8, int(round(float(t.get("duration_weeks", 1.0)) * 5.0 * 8.0)))
            wbs_code = str(t.get("wbs_code") or f"{pkg_idx}.{idx_in_pkg}")
            pct = min(100, max(0, int(round(float(t.get("percent_complete", 0.0))))))

            t_el = _sub(tasks_el, "Task")
            _sub(t_el, "UID", uid)
            _sub(t_el, "ID", tid)
            _sub(t_el, "Name", str(t.get("task_name") or f"Activity {wbs_code}"))
            _sub(t_el, "WBS", wbs_code)
            _sub(t_el, "OutlineNumber", wbs_code)
            _sub(t_el, "OutlineLevel", 2)
            _sub(t_el, "Start", s_dt.strftime("%Y-%m-%dT08:00:00"))
            _sub(t_el, "Finish", f_dt.strftime("%Y-%m-%dT17:00:00"))
            _sub(t_el, "Duration", f"PT{work_hours}H0M0S")
            _sub(t_el, "DurationFormat", 7)
            _sub(t_el, "PercentComplete", pct)
            _sub(t_el, "Milestone", 1 if is_ms else 0)
            _sub(t_el, "Summary", 0)
            cal_name = str(t.get("calendar_name") or "")
            if cal_name and cal_name in cal_name_to_uid:
                _sub(t_el, "CalendarUID", cal_name_to_uid[cal_name])
            _sub(t_el, "Notes", f"Work Package: {pkg_name} | Weight: {float(t.get('weight_pct', 0.0)):.2f}%")

            seen_links: set[tuple[int, int, int]] = set()
            for link in t.get("predecessors") or []:
                pred_wbs = str(link.get("predecessor_wbs") or "").strip()
                pred_uid = wbs_to_uid.get(pred_wbs)
                if pred_uid is None or pred_uid == uid:
                    continue
                ltype = str(link.get("link_type") or "FS").upper()
                type_code = _EXPORT_LINK_TYPE_CODES.get(ltype, 1)
                lag_tenths = int(round(float(link.get("lag_days") or 0.0) * 4800))
                link_key = (pred_uid, type_code, lag_tenths)
                if link_key in seen_links:
                    continue
                seen_links.add(link_key)
                pred = _sub(t_el, "PredecessorLink")
                _sub(pred, "PredecessorUID", pred_uid)
                _sub(pred, "Type", type_code)
                _sub(pred, "CrossProject", 0)
                _sub(pred, "LinkLag", lag_tenths)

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
    is_draft = str(dashboard_data.get("review_status") or "draft").lower() != "approved"
    rev_tag = f"{'DRAFT' if is_draft else 'APPROVED'} | v{int(dashboard_data.get('task_version') or 1)}"
    t_cell.value = f"PLANIE — {dashboard_data.get('title', 'Project Estimation')} ({active_mode.upper()} Mode | {rev_tag})"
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
            c = ws_kpi.cell(row=idx, column=c_idx, value=sanitize_spreadsheet_cell(cell_val))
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
        "Predecessors",
        "Milestone",
        "Calendar",
    ]
    _style_header(ws_wbs, wbs_headers, row_idx=1)
    ws_wbs.freeze_panes = "A2"

    for r_idx, t in enumerate(wbs_tasks, start=2):
        ws_wbs.row_dimensions[r_idx].height = 20
        s_w = int(t.get("start_week", 1))
        is_ms = bool(t.get("is_milestone")) or float(t.get("duration_weeks", 0.0)) <= 0.0
        d_w = 0.0 if is_ms else float(t.get("duration_weeks", 1.0))
        s_dt, f_dt = _task_dates(base_dt, s_w, d_w, is_milestone=is_ms)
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
            _format_predecessor_summary(t.get("predecessors")),
            "Yes" if is_ms else "No",
            str(t.get("calendar_name") or ""),
        ]
        for c_idx, v in enumerate(row_vals, start=1):
            c = ws_wbs.cell(row=r_idx, column=c_idx, value=sanitize_spreadsheet_cell(v))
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
            c = ws_sc.cell(row=r_idx, column=c_idx, value=sanitize_spreadsheet_cell(v))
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
                c = ws_cost.cell(row=r_idx, column=c_idx, value=sanitize_spreadsheet_cell(v))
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
