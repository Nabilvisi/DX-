from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Literal

from defusedxml import ElementTree as DefusedET
import ezdxf
import pandas as pd
import pdfplumber
from PIL import Image
from pypdf import PdfReader
import pypdfium2 as pdfium

from backend.config import settings
from backend.services import vision_extractor

PHASE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Substructure": (
        "substructure",
        "mobilization",
        "pile",
        "piling",
        "diaphragm",
        "excavat",
        "basement",
        "mat foundation",
        "footing",
        "waterproof",
    ),
    "Superstructure": (
        "superstructure",
        "core wall",
        "jumpform",
        "slab",
        "column",
        "beam",
        "outrigger",
        "tower crane",
        "passenger hoist",
        "roof",
        "structural steel",
    ),
    "Façade": (
        "facade",
        "façade",
        "curtain wall",
        "glazing",
        "cladding",
        "louver",
        "window",
        "canopy",
        "mockup",
    ),
    "Finishing": (
        "finishing",
        "fit-out",
        "fitout",
        "mep",
        "rough-in",
        "hvac",
        "chiller",
        "substation",
        "switchgear",
        "elevator",
        "blockwork",
        "ceiling",
        "lobby",
        "commission",
        "handover",
    ),
}

SYSTEM_KEYWORDS: tuple[str, ...] = (
    "Diaphragm Wall",
    "Bored Pile",
    "Mat Foundation",
    "Hydraulic Jumpform",
    "Post-Tensioned",
    "Outrigger Belt Truss",
    "Unitized Curtain Wall",
    "Low-E Double Glazing",
    "Centrifugal Chiller",
    "20kV Switchgear",
    "Destination-Control Elevator",
    "C50/60 Concrete",
    "Tower Crane",
    "Passenger Hoist",
)


def classify_phase(raw_phase: str | None, task_name: str) -> str:
    combined = f"{raw_phase or ''} {task_name}".lower()
    if raw_phase:
        rp = raw_phase.strip().lower()
        if "sub" in rp:
            return "Substructure"
        if "super" in rp or "struct" in rp:
            return "Superstructure"
        if "facad" in rp or "façad" in rp or "envelop" in rp:
            return "Façade"
        if "finish" in rp or "mep" in rp or "fit" in rp:
            return "Finishing"

    for phase, keywords in PHASE_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            return phase
    return "Superstructure"


def _find_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {col.strip().lower(): col for col in columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    for col in columns:
        cl = col.strip().lower()
        if any(cand in cl for cand in candidates):
            return col
    return None


def _parse_area_number(raw: str) -> float | None:
    cleaned = raw.strip().replace(" ", "")
    if not cleaned:
        return None
    # Handle Indonesian/European thousands separator like 78.500 or 1.250.000 (3-digit groups, no comma)
    if "." in cleaned and "," not in cleaned and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", cleaned):
        cleaned = cleaned.replace(".", "")
    else:
        cleaned = cleaned.replace(",", "")
    try:
        val = float(cleaned)
        if 1000 <= val <= 1_500_000:
            return val
    except ValueError:
        return None
    return None


def _extract_entities_from_text(full_text: str) -> dict[str, Any]:
    detected_gfa: float | None = None
    area_unit_re = r"(?:m2|m²|m\^2|sqm|sq\.?\s*m\.?)"
    num_re = r"([\d., ]{4,14})"

    gfa_patterns = [
        rf"(?:gross\s+floor\s+area|total\s+gfa|gfa)[^\d]{{0,25}}{num_re}\s*{area_unit_re}",
        rf"(?:gross\s+floor\s+area|total\s+gfa|gfa)\s*(?:\([^)]*{area_unit_re}[^)]*\))?[:|\s=-]{{1,12}}{num_re}",
        rf"{num_re}\s*{area_unit_re}",
    ]
    for pattern in gfa_patterns:
        for match in re.finditer(pattern, full_text, flags=re.IGNORECASE):
            parsed_val = _parse_area_number(match.group(1))
            if parsed_val is not None:
                detected_gfa = parsed_val
                break
        if detected_gfa is not None:
            break

    floors_match = re.search(r"(\d{1,3})\s*(?:storeys|stories|floors|levels\s+above)", full_text, re.IGNORECASE)
    basements_match = re.search(r"(\d{1,2})\s*(?:basements?|basement\s+levels?)", full_text, re.IGNORECASE)
    detected_systems = [kw for kw in SYSTEM_KEYWORDS if kw.lower() in full_text.lower()]
    for extra_sys in ("RC / SRC", "Composite Frame", "Reinforced Concrete", "Structural Steel", "Shear Wall"):
        if extra_sys.lower() in full_text.lower() and extra_sys not in detected_systems:
            detected_systems.append(extra_sys)

    struct_match = re.search(
        r"(?:structural\s+system|structure\s+type)\s*[:|\-]\s*([^\n\r|;]{3,80})",
        full_text,
        flags=re.IGNORECASE,
    )
    loc_match = re.search(
        r"(?:project\s+location|site\s+location|location)\s*[:|\-]\s*([^\n\r|;]{3,60})",
        full_text,
        flags=re.IGNORECASE,
    )
    detected_structural = struct_match.group(1).strip() if struct_match else None
    detected_location = loc_match.group(1).strip() if loc_match else None

    return {
        "detected_gfa_sqm": detected_gfa,
        "detected_floors": int(floors_match.group(1)) if floors_match else None,
        "detected_basements": int(basements_match.group(1)) if basements_match else None,
        "detected_systems": detected_systems,
        "detected_structural_system": detected_structural,
        "detected_location": detected_location,
    }


def _summarize_tasks(
    tasks: list[dict[str, Any]],
    filename: str,
    extraction_method: str,
    *,
    calendars: list[dict[str, Any]] | None = None,
    notice: str | None = None,
) -> dict[str, Any]:
    phase_buckets: dict[str, list[dict[str, Any]]] = {
        "Substructure": [],
        "Superstructure": [],
        "Façade": [],
        "Finishing": [],
    }
    parsed_starts: list[pd.Timestamp] = []
    parsed_finishes: list[pd.Timestamp] = []

    for task_item in tasks:
        phase = task_item.get("phase", "Superstructure")
        if phase not in phase_buckets:
            phase = "Superstructure"
        phase_buckets[phase].append(task_item)
        if task_item.get("start_date"):
            ts = pd.to_datetime(task_item["start_date"], errors="coerce")
            if pd.notna(ts):
                parsed_starts.append(ts)
        if task_item.get("finish_date"):
            tf = pd.to_datetime(task_item["finish_date"], errors="coerce")
            if pd.notna(tf):
                parsed_finishes.append(tf)

    detected_months: int | None = None
    project_start_iso: str | None = None
    project_finish_iso: str | None = None
    if parsed_starts and parsed_finishes:
        min_start = min(parsed_starts)
        max_finish = max(parsed_finishes)
        project_start_iso = min_start.strftime("%Y-%m-%d")
        project_finish_iso = max_finish.strftime("%Y-%m-%d")
        span_days = max(30, (max_finish - min_start).days)
        detected_months = max(6, round(span_days / 30.44))

    total_weight = sum(max(float(t.get("duration_days", 1.0)), 1.0) for t in tasks) or 1.0
    weighted_progress = (
        sum(float(t.get("percent_complete", 0.0)) * max(float(t.get("duration_days", 1.0)), 1.0) for t in tasks)
        / total_weight
    )

    phase_progress: dict[str, float] = {}
    for phase_name, p_tasks in phase_buckets.items():
        if p_tasks:
            pw = sum(max(float(t.get("duration_days", 1.0)), 1.0) for t in p_tasks) or 1.0
            phase_progress[phase_name] = round(
                sum(float(t.get("percent_complete", 0.0)) * max(float(t.get("duration_days", 1.0)), 1.0) for t in p_tasks) / pw,
                1,
            )
        else:
            phase_progress[phase_name] = 0.0

    cal_list = list(calendars or [])
    return {
        "file_type": "schedule",
        "filename": filename,
        "extraction_method": extraction_method,
        "pages_processed": 1,
        "ocr_confidence": 100.0,
        "task_count": len(tasks),
        "detected_duration_months": detected_months,
        "project_start_date": project_start_iso,
        "project_finish_date": project_finish_iso,
        "weighted_progress_pct": round(weighted_progress, 1),
        "phase_progress_pct": phase_progress,
        "tasks": tasks,
        "calendars": cal_list,
        "detected_entities": {
            "task_count": len(tasks),
            "detected_duration_months": detected_months,
            "project_start_date": project_start_iso,
            "project_finish_date": project_finish_iso,
            "calendars": cal_list,
        },
        "notice": notice,
    }


_PRED_TOKEN_RE = re.compile(
    r"^(?P<ref>[A-Za-z0-9._-]+?)(?:(?P<ltype>FS|SS|FF|SF)(?:\s*(?P<lag>[+-]?\d+(?:\.\d+)?)\s*(?:d|days?)?)?)?$",
    re.IGNORECASE,
)


def _parse_predecessor_string(raw: str, id_to_wbs: dict[str, str]) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    for part in re.split(r"[;,]", raw):
        token = part.strip()
        if not token or token.lower() == "nan":
            continue
        m = _PRED_TOKEN_RE.match(token)
        if not m:
            continue
        ref = m.group("ref").strip()
        pred_wbs = id_to_wbs.get(ref, ref)
        ltype = (m.group("ltype") or "FS").upper()
        lag_raw = m.group("lag")
        lag_days = round(float(lag_raw), 2) if lag_raw else 0.0
        links.append(
            {
                "predecessor_wbs": pred_wbs,
                "link_type": ltype,
                "lag_days": lag_days,
                "raw": token,
            }
        )
    return links


def _is_truthy_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val or "").strip().lower() in ("1", "true", "yes", "y")


def parse_schedule_dataframe(
    df: pd.DataFrame,
    filename: str,
    extraction_method: str = "tabular_excel",
) -> dict[str, Any]:
    df = df.dropna(how="all").copy()
    cols = [str(c) for c in df.columns]

    id_col = _find_column(cols, ("task_id", "task id", "activity_id", "activity id", "id"))
    task_col = _find_column(cols, ("task_name", "task name", "activity", "name", "description"))
    wbs_col = _find_column(cols, ("wbs", "wbs_code"))
    phase_col = _find_column(cols, ("phase", "section", "category", "discipline"))
    dur_col = _find_column(cols, ("duration_days", "duration", "days"))
    start_col = _find_column(cols, ("start_date", "start", "baseline start"))
    finish_col = _find_column(cols, ("finish_date", "finish", "end_date", "end", "baseline finish"))
    pct_col = _find_column(cols, ("percent_complete", "% complete", "progress", "completion"))
    res_col = _find_column(cols, ("resource_group", "resource", "team", "trade"))
    pred_col = _find_column(cols, ("predecessors", "predecessor", "pred", "dependencies"))
    ms_col = _find_column(cols, ("is_milestone", "milestone"))
    cal_col = _find_column(cols, ("calendar_name", "calendar"))

    # Pass 1: collect active rows and Task_ID -> WBS mapping for predecessor resolution
    staged_rows: list[tuple[int, Any, str, str]] = []
    id_to_wbs: dict[str, str] = {}
    for idx, row in df.iterrows():
        t_name = str(row[task_col]).strip() if task_col and pd.notna(row[task_col]) else f"Task {idx + 1}"
        if not t_name or t_name.lower() == "nan":
            continue
        wbs_val = str(row[wbs_col]).strip() if wbs_col and pd.notna(row[wbs_col]) else str(len(staged_rows) + 1)
        if id_col and pd.notna(row[id_col]):
            raw_id = str(row[id_col]).strip()
            if raw_id.endswith(".0") and raw_id[:-2].isdigit():
                raw_id = raw_id[:-2]
            if raw_id:
                id_to_wbs[raw_id] = wbs_val
        id_to_wbs[wbs_val] = wbs_val
        staged_rows.append((len(staged_rows), row, t_name, wbs_val))

    if not staged_rows:
        raise ValueError(f"Schedule file '{filename}' contained zero valid task rows.")

    tasks: list[dict[str, Any]] = []
    seen_calendars: list[str] = []
    for _seq, row, t_name, wbs_val in staged_rows:
        raw_phase = str(row[phase_col]).strip() if phase_col and pd.notna(row[phase_col]) else None
        phase = classify_phase(raw_phase, t_name)

        dur_val = 30.0
        if dur_col and pd.notna(row[dur_col]):
            m = re.search(r"(\d+(?:\.\d+)?)", str(row[dur_col]))
            if m:
                dur_val = float(m.group(1))

        is_milestone = bool(ms_col and pd.notna(row[ms_col]) and _is_truthy_flag(row[ms_col]))
        if dur_val == 0.0:
            is_milestone = True
        if is_milestone:
            dur_val = 0.0

        pct_val = 0.0
        if pct_col and pd.notna(row[pct_col]):
            m = re.search(r"(\d+(?:\.\d+)?)", str(row[pct_col]))
            if m:
                pct_val = min(100.0, max(0.0, float(m.group(1))))

        start_iso: str | None = None
        finish_iso: str | None = None
        if start_col and pd.notna(row[start_col]):
            ts = pd.to_datetime(row[start_col], errors="coerce")
            if pd.notna(ts):
                start_iso = ts.strftime("%Y-%m-%d")
        if finish_col and pd.notna(row[finish_col]):
            tf = pd.to_datetime(row[finish_col], errors="coerce")
            if pd.notna(tf):
                finish_iso = tf.strftime("%Y-%m-%d")

        resource_group = (
            str(row[res_col]).strip() if res_col and pd.notna(row[res_col]) else ("MEP" if "mep" in t_name.lower() else "CSA")
        )
        preds = (
            _parse_predecessor_string(str(row[pred_col]), id_to_wbs)
            if pred_col and pd.notna(row[pred_col])
            else []
        )
        cal_name = (
            str(row[cal_col]).strip()
            if cal_col and pd.notna(row[cal_col]) and str(row[cal_col]).strip()
            else None
        )
        if cal_name and cal_name not in seen_calendars:
            seen_calendars.append(cal_name)

        tasks.append(
            {
                "wbs": wbs_val,
                "name": t_name,
                "phase": phase,
                "duration_days": round(dur_val, 1),
                "start_date": start_iso,
                "finish_date": finish_iso,
                "percent_complete": round(pct_val, 1),
                "resource_group": resource_group,
                "is_milestone": is_milestone,
                "calendar_name": cal_name,
                "predecessors": preds,
            }
        )

    cal_objs = [{"name": c, "source": extraction_method} for c in seen_calendars]
    return _summarize_tasks(tasks, filename, extraction_method, calendars=cal_objs)


def _sheet_looks_like_schedule(df: pd.DataFrame) -> bool:
    cols = [str(c) for c in df.columns]
    task_col = _find_column(cols, ("task_name", "task name", "activity", "name", "description"))
    if not task_col:
        return False
    dur_col = _find_column(cols, ("duration_days", "duration", "days"))
    start_col = _find_column(cols, ("start_date", "start", "baseline start"))
    finish_col = _find_column(cols, ("finish_date", "finish", "end_date", "end", "baseline finish"))
    wbs_col = _find_column(cols, ("wbs", "wbs_code"))
    phase_col = _find_column(cols, ("phase", "section", "category", "discipline"))
    return any(col is not None for col in (dur_col, start_col, finish_col, wbs_col, phase_col))


XLSX_TEXT_MAX_ROWS_PER_SHEET = 2000


def _extract_workbook_text(raw_bytes: bytes) -> tuple[str, list[str], bool]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
    lines: list[str] = []
    sheet_names = list(wb.sheetnames)
    truncated = False
    try:
        for s_name in sheet_names:
            ws = wb[s_name]
            lines.append(f"[Sheet: {s_name}]")
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= XLSX_TEXT_MAX_ROWS_PER_SHEET:
                    truncated = True
                    break
                vals = [str(c).strip() for c in row if c is not None and str(c).strip() != ""]
                if vals:
                    lines.append(" | ".join(vals))
    finally:
        wb.close()
    return "\n".join(lines), sheet_names, truncated


def parse_schedule_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    lower = filename.lower()
    if lower.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(raw_bytes))
        return parse_schedule_dataframe(df, filename, extraction_method="tabular_excel")
    if lower.endswith(".xlsx") or lower.endswith(".xls"):
        combined_text = ""
        sheet_names: list[str] = []
        xlsx_truncated = False
        if lower.endswith(".xlsx"):
            try:
                combined_text, sheet_names, xlsx_truncated = _extract_workbook_text(raw_bytes)
            except Exception:
                combined_text = ""

        trunc_notice = (
            f"Workbook '{filename}' exceeded {XLSX_TEXT_MAX_ROWS_PER_SHEET} rows in text extraction; remaining text rows were truncated."
            if xlsx_truncated
            else None
        )

        entities = _extract_entities_from_text(combined_text) if combined_text else {
            "detected_gfa_sqm": None,
            "detected_floors": None,
            "detected_basements": None,
            "detected_systems": [],
            "detected_structural_system": None,
            "detected_location": None,
        }

        xls = pd.ExcelFile(io.BytesIO(raw_bytes), engine="openpyxl" if lower.endswith(".xlsx") else None)
        if not sheet_names:
            sheet_names = list(xls.sheet_names)

        for s_name in sheet_names:
            candidate_df = pd.read_excel(xls, sheet_name=s_name)
            if _sheet_looks_like_schedule(candidate_df):
                sched_res = parse_schedule_dataframe(candidate_df, filename, extraction_method="tabular_excel")
                sched_res["pages_processed"] = len(sheet_names)
                if trunc_notice and not sched_res.get("notice"):
                    sched_res["notice"] = trunc_notice
                for k, v in entities.items():
                    if v is not None and v != []:
                        sched_res[k] = v
                        sched_res["detected_entities"][k] = v
                return sched_res

        # Non-schedule Excel workbook (e.g. Area Breakdown & BOQ Cost Summary)
        return {
            "file_type": "quantity_survey",
            "filename": filename,
            "extraction_method": "tabular_boq_xlsx",
            "pages_processed": max(1, len(sheet_names)),
            "page_count": max(1, len(sheet_names)),
            "character_count": len(combined_text),
            "ocr_confidence": 99.0,
            **entities,
            "detected_entities": {**entities, "sheets": sheet_names},
            "excerpt": combined_text[:2400].strip(),
            "notice": trunc_notice,
        }

    raise ValueError(f"Unsupported schedule format: {filename}")


def _parse_iso_duration_days(dur_str: str | None, *, allow_zero: bool = False) -> float:
    if not dur_str:
        return 0.0 if allow_zero else 10.0
    m = re.match(
        r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?",
        dur_str.strip().upper(),
    )
    if not m:
        return 0.0 if allow_zero else 10.0
    years, months, weeks, days, hours, mins = (int(g or 0) for g in m.groups())
    total_days = years * 260 + months * 22 + weeks * 5 + days + (hours / 8.0) + (mins / 480.0)
    if total_days == 0.0:
        return 0.0
    return round(max(1.0, total_days), 1)


_MSPDI_LINK_TYPES: dict[str, Literal["FF", "FS", "SF", "SS"]] = {
    "0": "FF",
    "1": "FS",
    "2": "SF",
    "3": "SS",
}


def _parse_mspdi_calendars(root: Any, ns: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    calendars: list[dict[str, Any]] = []
    uid_to_name: dict[str, str] = {}
    cal_parent = root.find(f"{ns}Calendars")
    if cal_parent is None:
        return calendars, uid_to_name

    for c_el in cal_parent.findall(f"{ns}Calendar"):
        uid = (c_el.findtext(f"{ns}UID") or "").strip()
        name = (c_el.findtext(f"{ns}Name") or (f"Calendar {uid}" if uid else "Standard")).strip()
        is_base = (c_el.findtext(f"{ns}IsBaseCalendar") or "0").strip() == "1"

        working_days: list[int] = []
        wd_parent = c_el.find(f"{ns}WeekDays")
        if wd_parent is not None:
            for wd in wd_parent.findall(f"{ns}WeekDay"):
                day_type = (wd.findtext(f"{ns}DayType") or "").strip()
                day_working = (wd.findtext(f"{ns}DayWorking") or "0").strip() == "1"
                if day_type.isdigit() and day_working:
                    working_days.append(int(day_type))

        exceptions: list[dict[str, Any]] = []
        exc_parent = c_el.find(f"{ns}Exceptions")
        if exc_parent is not None:
            for ex in exc_parent.findall(f"{ns}Exception"):
                tp = ex.find(f"{ns}TimePeriod")
                from_dt = (tp.findtext(f"{ns}FromDate") or "").strip()[:10] if tp is not None else ""
                to_dt = (tp.findtext(f"{ns}ToDate") or "").strip()[:10] if tp is not None else ""
                exceptions.append(
                    {
                        "name": (ex.findtext(f"{ns}Name") or "Exception").strip(),
                        "from_date": from_dt,
                        "to_date": to_dt,
                        "day_working": (ex.findtext(f"{ns}DayWorking") or "0").strip() == "1",
                    }
                )

        if uid:
            uid_to_name[uid] = name
        calendars.append(
            {
                "uid": uid or None,
                "name": name,
                "is_base_calendar": is_base,
                "working_days": working_days,
                "exceptions": exceptions,
            }
        )
    return calendars, uid_to_name


def _safe_iso_date(raw: str) -> str | None:
    if not raw:
        return None
    ts = pd.to_datetime(raw, errors="coerce")
    return ts.strftime("%Y-%m-%d") if pd.notna(ts) else None


def parse_mspdi_xml_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    try:
        root = DefusedET.fromstring(raw_bytes)
    except Exception as exc:
        raise ValueError(f"Invalid XML file '{filename}': {type(exc).__name__}") from exc

    local_tag = root.tag.split("}", 1)[-1]
    if local_tag != "Project":
        raise ValueError(f"XML file '{filename}' is not a Microsoft Project MSPDI document (root tag '{local_tag}').")

    ns_match = re.match(r"^\{([^}]+)\}", root.tag)
    ns = f"{{{ns_match.group(1)}}}" if ns_match else ""

    tasks_parent = root.find(f"{ns}Tasks")
    if tasks_parent is None:
        raise ValueError(f"MSPDI XML '{filename}' contains no <Tasks> element.")

    minutes_per_day_raw = (root.findtext(f"{ns}MinutesPerDay") or "480").strip()
    try:
        minutes_per_day = max(60, int(float(minutes_per_day_raw)))
    except ValueError:
        minutes_per_day = 480

    default_cal_uid = (root.findtext(f"{ns}CalendarUID") or "").strip()
    calendars, cal_uid_to_name = _parse_mspdi_calendars(root, ns)

    leaf_elements: list[tuple[Any, str, str, str]] = []
    uid_to_wbs: dict[str, str] = {}
    for t_el in tasks_parent.findall(f"{ns}Task"):
        uid = (t_el.findtext(f"{ns}UID") or "").strip()
        summary = (t_el.findtext(f"{ns}Summary") or "0").strip()
        name = (t_el.findtext(f"{ns}Name") or "").strip()
        if uid == "0" or summary == "1" or not name:
            continue
        wbs = (t_el.findtext(f"{ns}WBS") or uid or str(len(leaf_elements) + 1)).strip()
        if uid:
            uid_to_wbs[uid] = wbs
        leaf_elements.append((t_el, uid, wbs, name))

    if not leaf_elements:
        raise ValueError(f"MSPDI XML '{filename}' contained zero non-summary tasks.")

    tasks: list[dict[str, Any]] = []
    for t_el, uid, wbs, name in leaf_elements:
        outline_raw = (t_el.findtext(f"{ns}OutlineLevel") or "1").strip()
        outline_level = int(outline_raw) if outline_raw.isdigit() else 1

        start_iso = _safe_iso_date((t_el.findtext(f"{ns}Start") or "").strip())
        finish_iso = _safe_iso_date((t_el.findtext(f"{ns}Finish") or "").strip())

        ms_raw = (t_el.findtext(f"{ns}Milestone") or "0").strip().lower()
        is_milestone = ms_raw in ("1", "true")
        dur_days = _parse_iso_duration_days(t_el.findtext(f"{ns}Duration"), allow_zero=is_milestone)
        if dur_days == 0.0:
            is_milestone = True

        pct_raw = (t_el.findtext(f"{ns}PercentComplete") or "0").strip()
        try:
            pct_val = min(100.0, max(0.0, float(pct_raw)))
        except ValueError:
            pct_val = 0.0

        task_cal_uid = (t_el.findtext(f"{ns}CalendarUID") or default_cal_uid).strip()
        cal_name = cal_uid_to_name.get(task_cal_uid) or (calendars[0]["name"] if calendars else None)

        predecessors: list[dict[str, Any]] = []
        for pred_el in t_el.findall(f"{ns}PredecessorLink"):
            pred_uid = (pred_el.findtext(f"{ns}PredecessorUID") or "").strip()
            if not pred_uid:
                continue
            pred_wbs = uid_to_wbs.get(pred_uid, pred_uid)
            type_code = (pred_el.findtext(f"{ns}Type") or "1").strip()
            link_type = _MSPDI_LINK_TYPES.get(type_code, "FS")
            lag_raw = (pred_el.findtext(f"{ns}LinkLag") or "0").strip()
            try:
                lag_tenths = int(float(lag_raw))
            except ValueError:
                lag_tenths = 0
            lag_days = round(lag_tenths / (minutes_per_day * 10.0), 2)
            predecessors.append(
                {
                    "predecessor_wbs": pred_wbs,
                    "link_type": link_type,
                    "lag_days": lag_days,
                    "raw": f"UID:{pred_uid}:{link_type}:{lag_tenths}",
                }
            )

        phase = classify_phase(None, name)
        resource_group = "MEP" if ("mep" in name.lower() or "chiller" in name.lower() or "switchgear" in name.lower()) else "CSA"
        tasks.append(
            {
                "wbs": wbs,
                "outline_level": outline_level,
                "name": name,
                "phase": phase,
                "duration_days": dur_days,
                "start_date": start_iso,
                "finish_date": finish_iso,
                "percent_complete": round(pct_val, 1),
                "resource_group": resource_group,
                "is_milestone": is_milestone,
                "calendar_name": cal_name,
                "predecessors": predecessors,
            }
        )

    return _summarize_tasks(tasks, filename, extraction_method="mspdi_xml", calendars=calendars)


def _local_ocr_available() -> bool:
    if importlib.util.find_spec("pytesseract") is None:
        return False
    if settings.TESSERACT_CMD and shutil.which(settings.TESSERACT_CMD):
        return True
    return shutil.which("tesseract") is not None


def _rasterize_pdf(raw_bytes: bytes, max_pages: int) -> list[tuple[bytes, str]]:
    images: list[tuple[bytes, str]] = []
    doc = pdfium.PdfDocument(raw_bytes)
    try:
        limit = min(len(doc), max(1, max_pages))
        for idx in range(limit):
            page = doc[idx]
            pil_img = page.render(scale=2.0).to_pil()
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            images.append((buf.getvalue(), "image/png"))
    finally:
        doc.close()
    return images


def _run_local_tesseract(images: list[tuple[bytes, str]]) -> tuple[str, float | None]:
    import pytesseract

    if settings.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD

    texts: list[str] = []
    confs: list[float] = []
    for img_bytes, _ in images:
        pil_img = Image.open(io.BytesIO(img_bytes))
        data = pytesseract.image_to_data(pil_img, output_type=pytesseract.Output.DICT)
        words: list[str] = []
        for word, conf_raw in zip(data.get("text", []), data.get("conf", [])):
            w = str(word).strip()
            if w:
                words.append(w)
            try:
                c = float(conf_raw)
                if c >= 0:
                    confs.append(c)
            except (TypeError, ValueError):
                pass
        if words:
            texts.append(" ".join(words))

    mean_conf = round(sum(confs) / len(confs), 1) if confs else None
    return "\n".join(texts), mean_conf


def _process_images_stage_b(
    images: list[tuple[bytes, str]],
    filename: str,
    file_type: str,
    total_pages: int,
) -> dict[str, Any]:
    # 1. Multimodal Vision AI (Gemini or OpenAI)
    vision_data = vision_extractor.extract_with_vision(images, filename)
    if vision_data is not None:
        systems: list[str] = []
        if vision_data.get("structural_system"):
            systems.append(str(vision_data["structural_system"]))
        for key in ("equipment_hints", "long_lead_items"):
            for entry in vision_data.get(key) or []:
                s = str(entry).strip()
                if s and s not in systems:
                    systems.append(s)

        gfa_val = vision_data.get("gfa_sqm")
        try:
            detected_gfa = float(gfa_val) if gfa_val is not None else None
        except (TypeError, ValueError):
            detected_gfa = None

        conf_val = vision_data.get("confidence_0_to_100")
        try:
            ocr_conf = round(float(conf_val), 1) if conf_val is not None else 88.0
        except (TypeError, ValueError):
            ocr_conf = 88.0

        excerpt_summary = json.dumps(vision_data, indent=2)[:2400]
        return {
            "file_type": file_type,
            "filename": filename,
            "extraction_method": "vision_ai",
            "pages_processed": len(images),
            "page_count": total_pages,
            "character_count": len(excerpt_summary),
            "ocr_confidence": ocr_conf,
            "detected_gfa_sqm": detected_gfa,
            "detected_floors": vision_data.get("floors_above"),
            "detected_basements": vision_data.get("basements"),
            "detected_systems": systems,
            "detected_entities": vision_data,
            "excerpt": excerpt_summary,
            "notice": None,
        }

    # 2. Local Tesseract OCR
    if _local_ocr_available():
        try:
            ocr_text, mean_conf = _run_local_tesseract(images)
            entities = _extract_entities_from_text(ocr_text)
            return {
                "file_type": file_type,
                "filename": filename,
                "extraction_method": "local_ocr",
                "pages_processed": len(images),
                "page_count": total_pages,
                "character_count": len(ocr_text),
                "ocr_confidence": mean_conf,
                **entities,
                "detected_entities": entities,
                "excerpt": ocr_text[:2400].strip(),
                "notice": None,
            }
        except Exception:
            pass

    # 3. Graceful Fallback when neither Vision AI nor local Tesseract is available
    return {
        "file_type": file_type,
        "filename": filename,
        "extraction_method": "ocr_unavailable_fallback",
        "pages_processed": len(images),
        "page_count": total_pages,
        "character_count": 0,
        "ocr_confidence": None,
        "detected_gfa_sqm": None,
        "detected_floors": None,
        "detected_basements": None,
        "detected_systems": [],
        "detected_entities": {},
        "excerpt": "",
        "notice": "Scanned PDF or image drawing uploaded without Vision API key or Tesseract OCR binary; metadata estimation applied.",
    }


def parse_pdf_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    pages_text: list[str] = []
    page_count = 0

    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            page_count = len(pdf.pages)
            for page in pdf.pages[:25]:
                txt = page.extract_text() or ""
                if txt.strip():
                    pages_text.append(txt)
    except Exception:
        reader = PdfReader(io.BytesIO(raw_bytes))
        page_count = len(reader.pages)
        for page in reader.pages[:25]:
            txt = page.extract_text() or ""
            if txt.strip():
                pages_text.append(txt)

    full_text = "\n".join(pages_text).strip()
    chars_per_page = len(full_text) / max(1, page_count)

    # Stage A: Selectable PDF text fast path
    if chars_per_page >= float(settings.OCR_TEXT_DENSITY_THRESHOLD):
        entities = _extract_entities_from_text(full_text)
        return {
            "file_type": "specification_pdf",
            "filename": filename,
            "extraction_method": "native_text",
            "pages_processed": page_count,
            "page_count": page_count,
            "character_count": len(full_text),
            "ocr_confidence": 99.0,
            **entities,
            "detected_entities": entities,
            "excerpt": full_text[:2400].strip(),
            "notice": None,
        }

    # Stage B: Rasterize scanned PDF and extract via Vision AI / Local OCR / Graceful Fallback
    try:
        images = _rasterize_pdf(raw_bytes, max_pages=int(settings.OCR_MAX_PAGES))
    except Exception:
        images = []
    return _process_images_stage_b(images, filename, file_type="specification_pdf", total_pages=max(1, page_count))


def parse_image_drawing_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    lower = filename.lower()
    mime = "image/png" if lower.endswith(".png") else "image/jpeg"
    return _process_images_stage_b([(raw_bytes, mime)], filename, file_type="drawing", total_pages=1)


def parse_dxf_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".dxf") as tf:
            tf.write(raw_bytes)
            tmp_path = tf.name
        doc = ezdxf.readfile(tmp_path)
    except Exception as exc:
        raise ValueError(f"Failed to parse DXF drawing '{filename}': {type(exc).__name__}") from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    texts: list[str] = []
    layers = sorted({layer.dxf.name for layer in doc.layers if layer.dxf.name})
    blocks = sorted({blk.name for blk in doc.blocks if blk.name and not blk.name.startswith("*")})
    title_block_attrs: dict[str, str] = {}

    msp = doc.modelspace()
    for entity in msp:
        etype = entity.dxftype()
        if etype == "TEXT":
            txt = str(entity.dxf.text or "").strip()
            if txt:
                texts.append(txt)
        elif etype == "MTEXT":
            txt = str(entity.plain_text() or "").strip()
            if txt:
                texts.append(txt)
        elif etype == "INSERT":
            for attrib in getattr(entity, "attribs", []):
                tag = str(attrib.dxf.tag or "").strip()
                val = str(attrib.dxf.text or "").strip()
                if val:
                    texts.append(f"{tag}: {val}" if tag else val)
                    if tag:
                        title_block_attrs[tag] = val

    combined = "\n".join(texts)
    entities = _extract_entities_from_text(combined)
    detected_entities = {
        **entities,
        "layers": layers[:40],
        "blocks": blocks[:30],
        "title_block": title_block_attrs,
    }
    return {
        "file_type": "drawing",
        "filename": filename,
        "extraction_method": "dxf_parser",
        "pages_processed": 1,
        "page_count": 1,
        "character_count": len(combined),
        "ocr_confidence": 95.0,
        **entities,
        "detected_entities": detected_entities,
        "excerpt": combined[:2400].strip(),
        "notice": None,
    }


def parse_uploaded_file(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return parse_pdf_bytes(raw_bytes, filename)
    if lower.endswith((".csv", ".xlsx", ".xls")):
        return parse_schedule_bytes(raw_bytes, filename)
    if lower.endswith(".xml"):
        return parse_mspdi_xml_bytes(raw_bytes, filename)
    if lower.endswith((".png", ".jpg", ".jpeg")):
        return parse_image_drawing_bytes(raw_bytes, filename)
    if lower.endswith(".dxf"):
        return parse_dxf_bytes(raw_bytes, filename)
    raise ValueError(
        f"Unsupported file format '{filename}'. Upload .pdf, .xlsx, .csv, .xml, .dxf, .png, or .jpg files."
    )


def ensure_sample_spec_pdf(target_path: Path) -> Path:
    """Generates a realistic 2-page Consultant Technical Specification PDF if not already present."""
    if target_path.exists() and target_path.stat().st_size > 1000:
        return target_path

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    target_path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(target_path), pagesize=A4)
    width, height = A4

    # Page 1
    c.setFont("Helvetica-Bold", 15)
    c.drawString(48, height - 55, "CONSULTANT TECHNICAL SPECIFICATION & DESIGN BRIEF")
    c.setFont("Helvetica", 10)
    c.drawString(48, height - 73, "Project: Commercial Tower Development | Employer: Client Executive Board")
    c.line(48, height - 82, width - 48, height - 82)

    lines_p1 = [
        "1. GENERAL BUILDING PARAMETERS",
        "   - Project Classification: Grade-A High-Rise Commercial Office Tower",
        "   - Gross Floor Area (GFA): 62,000 sqm across 32 storeys above grade + 3 basement levels",
        "   - Target Construction Duration: 24 Months from Notice to Proceed to TOP Handover",
        "   - Site Footprint & Logistics: Urban CBD plot requiring dual Luffing Tower Cranes and 420 sqm site office",
        "",
        "2. SUBSTRUCTURE & GEOTECHNICAL SPECIFICATION",
        "   - Bored Foundation Piling: 280 nos. rotary bored piles (D1000mm - D1200mm) socketed into bedrock",
        "   - Earth Retaining System: 800mm thick Perimeter Diaphragm Wall with 3 levels of ground anchors",
        "   - Bulk Excavation: 88,000 m3 basement excavation to -13.8m EL with Mat Foundation (4,200 m3 C50/60 concrete)",
        "",
        "3. SUPERSTRUCTURE & FACADE ENVELOPE",
        "   - Core System: Central RC Shear Core constructed via Hydraulic Self-Climbing Jumpform (C50/60 Concrete)",
        "   - Floor Framing: Post-Tensioned (PT) flat slab system (typical 5-day floor cycle Levels 3 to 32)",
        "   - Lateral Stability: Structural Steel Outrigger Belt Truss at Level 16 Mechanical Floor and Roof Crown",
        "   - External Envelope: Unitized Curtain Wall system with Low-E Double Glazing (28,500 sqm facade area)",
    ]
    y = height - 108
    for line in lines_p1:
        c.setFont("Helvetica-Bold" if line[:2].strip().endswith(".") else "Helvetica", 10)
        c.drawString(48, y, line)
        y -= 18

    c.showPage()

    # Page 2
    c.setFont("Helvetica-Bold", 13)
    c.drawString(48, height - 55, "SECTION 4 — MEP SYSTEMS, VERTICAL TRANSPORT & PROCUREMENT LEAD TIMES")
    c.line(48, height - 65, width - 48, height - 65)
    lines_p2 = [
        "4.1 Electrical & Power Distribution",
        "   - Incoming 20kV Switchgear substation, 3 x 2,500 kVA Cast-Resin Transformers, and 2 x 2,000 kVA Gensets.",
        "   - Busduct risers serving Levels 1-32 with smart sub-metering.",
        "",
        "4.2 HVAC & Mechanical Plant",
        "   - Central chilled water plant comprising 3 x 650 TR High-Efficiency Centrifugal Chillers.",
        "   - Variable Air Volume (VAV) AHU distribution per floor with CO2 demand control ventilation.",
        "",
        "4.3 Vertical Transportation & Construction Plant Requirements",
        "   - Permanent: 12 Destination-Control Gearless Passenger Elevators + 2 Firemen/Service Lifts.",
        "   - Temporary Plant: Minimum 2 Tower Cranes, 2 Twin-Cage Passenger Hoists, and 2 Stationary Concrete Pumps.",
    ]
    y = height - 92
    for line in lines_p2:
        c.setFont("Helvetica-Bold" if line.startswith("4.") else "Helvetica", 10)
        c.drawString(48, y, line)
        y -= 18

    c.save()
    return target_path
