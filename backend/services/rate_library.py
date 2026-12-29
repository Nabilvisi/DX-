from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import re
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.models import AuditLog, PrivateRateItem, User
from backend.security import sanitize_spreadsheet_cell

ALLOWED_CURRENCIES: frozenset[str] = frozenset({"USD", "IDR", "JPY", "SGD", "EUR"})
_RATE_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")
MAX_IMPORT_ROWS = 2000

TEMPLATE_HEADERS: list[str] = [
    "rate_code",
    "section_code",
    "category",
    "name",
    "unit",
    "currency",
    "unit_rate_native",
    "tier_rules_json",
    "notes",
]


def _parse_tier_rules(raw: Any, row_label: str) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, list):
        parsed = raw
    else:
        text = str(raw).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise ValueError(f"{row_label}: invalid tier_rules_json ({exc}).") from exc
        if not isinstance(parsed, list):
            raise ValueError(f"{row_label}: tier_rules_json must be a JSON array.")

    cleaned: list[dict[str, Any]] = []
    for idx, entry in enumerate(parsed, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"{row_label}: tier rule #{idx} must be an object.")
        if "max_value" not in entry or "rate" not in entry:
            raise ValueError(f"{row_label}: tier rule #{idx} requires 'max_value' and 'rate'.")
        try:
            max_v = float(entry["max_value"])
            rate_v = float(entry["rate"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{row_label}: tier rule #{idx} max_value/rate must be numeric.") from exc
        if rate_v < 0:
            raise ValueError(f"{row_label}: tier rule #{idx} rate cannot be negative.")
        cleaned.append(
            {
                "max_value": max_v,
                "rate": round(rate_v, 4),
                "label": str(entry.get("label") or "").strip()[:80],
            }
        )
    cleaned.sort(key=lambda t: t["max_value"])
    return cleaned


def private_rate_to_dict(row: PrivateRateItem) -> dict[str, Any]:
    try:
        tiers = json.loads(row.tier_rules_json or "[]")
        if not isinstance(tiers, list):
            tiers = []
    except ValueError:
        tiers = []
    return {
        "id": row.id,
        "rate_code": row.rate_code,
        "section_code": row.section_code or "",
        "category": row.category or "Prelim: Temp. Works",
        "name": row.name,
        "unit": row.unit,
        "currency": (row.currency or "IDR").upper(),
        "unit_rate_native": float(row.unit_rate_native or 0.0),
        "tier_rules": tiers,
        "source_tag": row.source_tag or "manual",
        "notes": row.notes or "",
        "is_active": bool(row.is_active),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def resolve_tier_rate(row: PrivateRateItem, lookup_value: float) -> tuple[float, str]:
    """Resolve tiered rate for a numeric lookup_value (sorted ascending by max_value)."""
    try:
        tiers = json.loads(row.tier_rules_json or "[]")
        if not isinstance(tiers, list):
            tiers = []
    except ValueError:
        tiers = []

    if not tiers:
        return float(row.unit_rate_native or 0.0), "base_rate"

    sorted_tiers = sorted(
        (t for t in tiers if isinstance(t, dict) and "max_value" in t and "rate" in t),
        key=lambda t: float(t["max_value"]),
    )
    if not sorted_tiers:
        return float(row.unit_rate_native or 0.0), "base_rate"

    for tier in sorted_tiers:
        max_v = float(tier["max_value"])
        if lookup_value <= max_v:
            label = str(tier.get("label") or f"<= {max_v:g}")
            return float(tier["rate"]), label

    last = sorted_tiers[-1]
    max_v = float(last["max_value"])
    label = str(last.get("label") or f"> {max_v:g} (top tier)")
    return float(last["rate"]), label


def _normalize_header(raw: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")


def _extract_raw_rows(filename: str, raw_bytes: bytes) -> list[tuple[int, dict[str, Any]]]:
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1")
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV file is missing header row.")
        rows: list[tuple[int, dict[str, Any]]] = []
        for idx, row in enumerate(reader, start=2):
            norm = {_normalize_header(k): v for k, v in row.items() if k is not None}
            rows.append((idx, norm))
        return rows

    if ext == ".xlsx":
        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        try:
            ws = wb["Rates"] if "Rates" in wb.sheetnames else wb.active
            row_iter = ws.iter_rows(values_only=True)
            header_tuple = next(row_iter, None)
            if not header_tuple:
                raise ValueError("Excel workbook is missing header row.")
            headers = [_normalize_header(h) for h in header_tuple]
            rows = []
            for idx, vals in enumerate(row_iter, start=2):
                norm: dict[str, Any] = {}
                for c_i, h in enumerate(headers):
                    if h:
                        norm[h] = vals[c_i] if c_i < len(vals) else None
                rows.append((idx, norm))
            return rows
        finally:
            wb.close()

    raise ValueError(f"Unsupported file extension '{ext or 'none'}'. Upload a .csv or .xlsx file.")


def parse_rate_upload(filename: str, raw_bytes: bytes) -> list[dict[str, Any]]:
    """Parse and validate CSV/Excel rate rows without mutating DB state."""
    raw_rows = _extract_raw_rows(filename, raw_bytes)
    parsed: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_codes: set[str] = set()

    for line_no, row in raw_rows:
        # Skip completely empty rows
        if all(v is None or str(v).strip() == "" for v in row.values()):
            continue
        if len(parsed) >= MAX_IMPORT_ROWS:
            raise ValueError(f"Import exceeds maximum allowed {MAX_IMPORT_ROWS} rows.")

        row_label = f"Row {line_no}"
        code = str(row.get("rate_code") or "").strip()
        if not code or not _RATE_CODE_RE.match(code):
            errors.append(f"{row_label}: invalid or missing rate_code '{code}'.")
            continue
        if code in seen_codes:
            errors.append(f"{row_label}: duplicate rate_code '{code}' inside uploaded file.")
            continue
        seen_codes.add(code)

        name = str(row.get("name") or "").strip()
        if not name:
            errors.append(f"{row_label}: missing required name for '{code}'.")
            continue

        cur = str(row.get("currency") or "IDR").strip().upper()
        if cur not in ALLOWED_CURRENCIES:
            errors.append(f"{row_label}: unsupported currency '{cur}' (allowed: USD, IDR, JPY, SGD, EUR).")
            continue

        rate_raw = row.get("unit_rate_native")
        if rate_raw is None or str(rate_raw).strip() == "":
            rate_raw = row.get("unit_rate")
        try:
            rate_str = str(rate_raw if rate_raw is not None else "0").replace(",", "").strip()
            rate_val = float(rate_str) if rate_str != "" else 0.0
        except (TypeError, ValueError):
            errors.append(f"{row_label}: unit_rate_native must be numeric for '{code}'.")
            continue
        if rate_val < 0:
            errors.append(f"{row_label}: unit_rate_native cannot be negative for '{code}'.")
            continue

        try:
            tiers = _parse_tier_rules(row.get("tier_rules_json"), row_label)
        except ValueError as exc:
            errors.append(str(exc))
            continue

        parsed.append(
            {
                "rate_code": code,
                "section_code": str(row.get("section_code") or "").strip()[:24],
                "category": str(row.get("category") or "Prelim: Temp. Works").strip()[:40],
                "name": name[:160],
                "unit": (str(row.get("unit") or "unit").strip() or "unit")[:24],
                "currency": cur,
                "unit_rate_native": round(rate_val, 4),
                "tier_rules": tiers,
                "notes": str(row.get("notes") or "").strip()[:1000],
            }
        )

    if errors:
        preview = "\n".join(f"- {e}" for e in errors[:20])
        suffix = f"\n- ... ({len(errors) - 20} more error(s))" if len(errors) > 20 else ""
        raise ValueError(f"Rate import validation failed:\n{preview}{suffix}")

    if not parsed:
        raise ValueError("Uploaded file contains no valid rate rows.")

    return parsed


def upsert_private_rates(
    db: Session,
    parsed_rows: list[dict[str, Any]],
    user: User,
    source_tag: str,
) -> dict[str, Any]:
    """Atomically upsert validated private rates and log metadata-only audit entry (no rate amounts)."""
    codes = [r["rate_code"] for r in parsed_rows]
    existing_map = {
        item.rate_code: item
        for item in db.query(PrivateRateItem).filter(PrivateRateItem.rate_code.in_(codes)).all()
    }

    created = 0
    updated = 0
    touched_items: list[PrivateRateItem] = []

    for r in parsed_rows:
        existing = existing_map.get(r["rate_code"])
        if existing is None:
            item = PrivateRateItem(
                rate_code=r["rate_code"],
                section_code=r["section_code"],
                category=r["category"],
                name=r["name"],
                unit=r["unit"],
                currency=r["currency"],
                unit_rate_native=r["unit_rate_native"],
                tier_rules_json=json.dumps(r["tier_rules"]),
                source_tag=source_tag[:80],
                notes=r["notes"],
                is_active=True,
                updated_by_id=user.id,
            )
            db.add(item)
            touched_items.append(item)
            created += 1
        else:
            existing.section_code = r["section_code"]
            existing.category = r["category"]
            existing.name = r["name"]
            existing.unit = r["unit"]
            existing.currency = r["currency"]
            existing.unit_rate_native = r["unit_rate_native"]
            existing.tier_rules_json = json.dumps(r["tier_rules"])
            existing.source_tag = source_tag[:80]
            existing.notes = r["notes"]
            existing.is_active = True
            existing.updated_by_id = user.id
            touched_items.append(existing)
            updated += 1

    # Confidentiality rule: audit logs store counts & codes ONLY, never monetary rate values.
    db.add(
        AuditLog(
            project_id=None,
            user_id=user.id,
            user_name=user.full_name,
            action="PRIVATE_RATES_IMPORTED",
            details_json=json.dumps(
                {
                    "source_tag": source_tag[:80],
                    "created": created,
                    "updated": updated,
                    "total": len(parsed_rows),
                    "rate_codes": codes[:50],
                }
            ),
        )
    )
    db.commit()
    for it in touched_items:
        db.refresh(it)

    return {
        "source_tag": source_tag[:80],
        "created": created,
        "updated": updated,
        "total": len(parsed_rows),
        "items": [private_rate_to_dict(it) for it in touched_items],
    }


def _example_template_rows() -> list[list[Any]]:
    return [
        [
            "EX-CONT-20FT",
            "A-4",
            "Prelim: Temp. Works",
            "Site Office Container 20ft (EXAMPLE — replace with internal rate)",
            "unit.month",
            "IDR",
            0,
            "",
            "Synthetic placeholder — zero value until filled internally",
        ],
        [
            "EX-HOIST-TIER",
            "A-7",
            "Prelim: Temp. Works",
            "Passenger Hoist Tiered by Height (EXAMPLE — replace with internal rate)",
            "unit.month",
            "IDR",
            0,
            json.dumps([{"max_value": 40, "rate": 0, "label": "Low-rise <=40m"}, {"max_value": 100, "rate": 0, "label": "High-rise <=100m"}]),
            "Example tier_rules_json format — do NOT commit real rates to Git",
        ],
    ]


def generate_rate_template_csv() -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_HEADERS)
    for row in _example_template_rows():
        writer.writerow([sanitize_spreadsheet_cell(v) for v in row])
    return buf.getvalue().encode("utf-8")


def generate_rate_template_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rates"

    navy = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    yellow = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="1E293B")
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for c_i, h in enumerate(TEMPLATE_HEADERS, start=1):
        cell = ws.cell(row=1, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center")

    for r_i, row in enumerate(_example_template_rows(), start=2):
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(row=r_i, column=c_i, value=sanitize_spreadsheet_cell(val))
            cell.font = body_font
            cell.border = border
            if c_i in (6, 7):
                cell.fill = yellow

    widths = [18, 12, 24, 48, 14, 10, 18, 42, 42]
    for c_i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c_i)].width = w

    ws_guide = wb.create_sheet("Guide")
    ws_guide["A1"] = "PLANIE Private Rate Library Import Template"
    ws_guide["A1"].font = Font(name="Calibri", size=12, bold=True, color="0F2942")
    ws_guide["A3"] = "CONFIDENTIALITY NOTICE: Upload this workbook inside PLANIE (PM only). Do NOT commit filled rates to GitHub."
    ws_guide["A4"] = "Allowed currencies: USD, IDR, JPY, SGD, EUR"
    ws_guide["A5"] = "tier_rules_json: optional JSON array of {max_value, rate, label} objects sorted ascending by max_value."
    ws_guide.column_dimensions["A"].width = 96

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
