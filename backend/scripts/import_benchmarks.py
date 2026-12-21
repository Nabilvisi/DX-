from __future__ import annotations

import argparse
from copy import deepcopy
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

# Ensure repo root is importable when executed directly as a script
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import settings
from backend.services.sharepoint_provider import BUILDING_TYPE_ALIASES, _normalize_building_type

DEFAULT_JSON_PATH = settings.HISTORICAL_JSON_PATH

CANONICAL_BUILDING_TYPES: tuple[str, ...] = (
    "high_rise_commercial",
    "mixed_use",
    "residential",
    "industrial_factory",
    "infrastructure",
)

TEMPLATE_COLUMNS: list[tuple[str, str, str, int]] = [
    ("project_code", "Project Code *", "Unique ID, e.g. SHZ-JKT-2026-01", 20),
    ("name", "Project Name *", "Full project title", 40),
    ("project_type", "Building Type *", "Select dropdown: high_rise_commercial / mixed_use / residential / industrial_factory / infrastructure", 24),
    ("location", "Location *", "City / Industrial Estate, Indonesia", 26),
    ("completion_year", "Completion Year *", "4-digit year (2000-2040)", 17),
    ("gfa_sqm", "GFA (m2) *", "Gross Floor Area in m2 (> 0)", 16),
    ("floors_above", "Floors Above", "Stories above ground (>= 0)", 14),
    ("basements", "Basements", "Basement levels (>= 0)", 12),
    ("actual_duration_months", "Actual Duration (Months) *", "Construction duration in months (>= 3)", 24),
    ("unit_cost_usd_per_sqm", "Unit Cost (USD/m2) *", "Total USD per m2 GFA (> 0)", 20),
    ("structural_system", "Structural System *", "e.g. RC Core Wall + Flat Slab", 38),
    ("facade_system", "Facade System", "e.g. Unitized Curtain Wall", 34),
    ("tower_cranes", "Tower Cranes (Count)", "Peak tower crane count (> 0, or fill Sqm/TC)", 20),
    ("sqm_per_tower_crane", "Sqm per Tower Crane", "GFA per Tower Crane in m2 (> 0)", 20),
    ("passenger_hoists", "Passenger Hoists (Count)", "Peak passenger hoist count", 22),
    ("concrete_pumps", "Concrete Pumps (Count)", "Peak concrete pump count", 21),
    ("excavators", "Excavators (Count)", "Peak excavator count", 18),
    ("mobile_cranes_base", "Mobile Cranes (Count)", "Base mobile crane count", 20),
    ("peak_csa_workers", "Peak CSA Workers *", "Peak civil/structural/architectural workers (>= 0)", 20),
    ("peak_mep_workers", "Peak MEP Workers *", "Peak MEP workers (>= 0; CSA+MEP > 0)", 20),
    ("structure_cost_pct", "Structure Cost (%)", "Share of total cost % (optional)", 18),
    ("mep_cost_pct", "MEP Cost (%)", "Share of total cost % (optional)", 15),
    ("temporary_works_cost_pct", "Temporary Works Cost (%)", "Share of total cost % (optional)", 22),
    ("equipment_cost_pct", "Equipment Cost (%)", "Share of total cost % (optional)", 18),
    ("preliminary_overheads_cost_pct", "Prelims & Overheads (%)", "Share of total cost % (optional)", 22),
]

SHAREPOINT_CSV_COLUMNS: list[str] = [
    "ProjectCode",
    "Title",
    "Location",
    "BuildingType",
    "CompletionYear",
    "GFA_sqm",
    "FloorsAbove",
    "Basements",
    "StructuralSystem",
    "FacadeSystem",
    "DurationMonths",
    "UnitCostUSDPerSqm",
    "TowerCranes",
    "PassengerHoists",
    "ConcretePumps",
    "Excavators",
    "MobileCranes",
    "PeakWorkers",
    "CsaSharePct",
    "BenchmarkPayloadJson",
]

DEFAULT_COST_DIST_BY_TYPE: dict[str, dict[str, float]] = {
    "high_rise_commercial": {"structure": 38.5, "mep": 29.5, "temporary_works": 9.5, "equipment": 11.0, "preliminary_overheads": 11.5},
    "mixed_use": {"structure": 37.5, "mep": 30.5, "temporary_works": 10.0, "equipment": 10.5, "preliminary_overheads": 11.5},
    "residential": {"structure": 40.0, "mep": 26.0, "temporary_works": 9.5, "equipment": 11.5, "preliminary_overheads": 13.0},
    "industrial_factory": {"structure": 35.0, "mep": 34.0, "temporary_works": 8.0, "equipment": 11.5, "preliminary_overheads": 11.5},
    "infrastructure": {"structure": 27.0, "mep": 51.0, "temporary_works": 6.5, "equipment": 7.5, "preliminary_overheads": 8.0},
}

DEFAULT_PHASE_WINDOWS_BY_TYPE: dict[str, dict[str, list[float]]] = {
    "high_rise_commercial": {"substructure": [0.0, 0.28], "superstructure": [0.20, 0.72], "facade": [0.42, 0.86], "finishing": [0.52, 1.0]},
    "mixed_use": {"substructure": [0.0, 0.30], "superstructure": [0.22, 0.74], "facade": [0.44, 0.87], "finishing": [0.54, 1.0]},
    "residential": {"substructure": [0.0, 0.25], "superstructure": [0.20, 0.70], "facade": [0.38, 0.84], "finishing": [0.46, 1.0]},
    "industrial_factory": {"substructure": [0.0, 0.25], "superstructure": [0.18, 0.62], "facade": [0.40, 0.78], "finishing": [0.50, 1.0]},
    "infrastructure": {"substructure": [0.0, 0.24], "superstructure": [0.18, 0.58], "facade": [0.38, 0.74], "finishing": [0.42, 1.0]},
}

DEFAULT_TRADE_SHARES_BY_TYPE: dict[str, dict[str, float]] = {
    "high_rise_commercial": {"formwork": 25.0, "rebar": 21.0, "concrete": 13.0, "mep": 28.0, "steel": 13.0},
    "mixed_use": {"formwork": 24.0, "rebar": 20.0, "concrete": 13.0, "mep": 29.0, "steel": 14.0},
    "residential": {"formwork": 27.0, "rebar": 22.0, "concrete": 14.0, "mep": 26.0, "steel": 11.0},
    "industrial_factory": {"formwork": 16.0, "rebar": 15.0, "concrete": 15.0, "mep": 32.0, "steel": 22.0},
    "infrastructure": {"formwork": 16.0, "rebar": 15.0, "concrete": 11.0, "mep": 46.0, "steel": 12.0},
}


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text:
        return None
    text = text.replace(",", "").replace("$", "").replace("USD", "").strip()
    return float(text)


def _to_int(val: Any) -> int | None:
    num = _to_float(val)
    if num is None:
        return None
    return int(round(num))


class BenchmarkRowInput(BaseModel):
    """Pydantic row validator for Excel historical benchmark rows."""

    project_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=3, max_length=200)
    project_type: str
    location: str = Field(..., min_length=2, max_length=160)
    completion_year: int = Field(2024, ge=2000, le=2040)
    gfa_sqm: float = Field(..., gt=0, le=5_000_000)
    floors_above: int = Field(1, ge=0, le=200)
    basements: int = Field(0, ge=0, le=20)
    actual_duration_months: int = Field(..., ge=3, le=180)
    unit_cost_usd_per_sqm: float = Field(..., gt=0, le=50_000)
    structural_system: str = Field(..., min_length=2, max_length=300)
    facade_system: str = Field("Standard Architectural Facade", max_length=300)

    tower_cranes: float | None = Field(default=None, gt=0, le=50)
    sqm_per_tower_crane: float | None = Field(default=None, gt=0, le=500_000)
    passenger_hoists: float | None = Field(default=None, ge=0, le=50)
    concrete_pumps: float | None = Field(default=None, ge=0, le=50)
    excavators: float | None = Field(default=None, ge=0, le=100)
    mobile_cranes_base: int = Field(1, ge=0, le=50)

    peak_csa_workers: float = Field(..., ge=0, le=20_000)
    peak_mep_workers: float = Field(..., ge=0, le=20_000)

    structure_cost_pct: float | None = Field(default=None, gt=0, le=100)
    mep_cost_pct: float | None = Field(default=None, gt=0, le=100)
    temporary_works_cost_pct: float | None = Field(default=None, gt=0, le=100)
    equipment_cost_pct: float | None = Field(default=None, gt=0, le=100)
    preliminary_overheads_cost_pct: float | None = Field(default=None, gt=0, le=100)

    @field_validator("project_code", "name", "location", "structural_system", "facade_system", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        if value is None:
            return value
        return str(value).strip()

    @field_validator("project_type", mode="before")
    @classmethod
    def _validate_building_type(cls, value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("Building Type is required.")
        norm = _normalize_building_type(raw) or BUILDING_TYPE_ALIASES.get(raw.lower())
        if not norm or norm not in CANONICAL_BUILDING_TYPES:
            raise ValueError(
                f"Unsupported Building Type '{raw}'. Allowed values: {', '.join(CANONICAL_BUILDING_TYPES)}"
            )
        return norm

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> "BenchmarkRowInput":
        if self.tower_cranes is None and self.sqm_per_tower_crane is None:
            raise ValueError("Provide either 'Tower Cranes (Count)' or 'Sqm per Tower Crane'.")
        if (self.peak_csa_workers + self.peak_mep_workers) <= 0:
            raise ValueError("Total peak manpower (Peak CSA Workers + Peak MEP Workers) must be > 0.")

        pcts = [
            self.structure_cost_pct,
            self.mep_cost_pct,
            self.temporary_works_cost_pct,
            self.equipment_cost_pct,
            self.preliminary_overheads_cost_pct,
        ]
        if any(p is not None for p in pcts):
            if not all(p is not None for p in pcts):
                raise ValueError("Provide either all 5 cost distribution percentages or leave all 5 blank for type defaults.")
            total_pct = sum(float(p) for p in pcts if p is not None)
            if abs(total_pct - 100.0) > 1.5:
                raise ValueError(f"Cost distribution percentages must sum to ~100% (got {total_pct:.1f}%).")
        return self

    def to_canonical_dict(self, existing: dict[str, Any] | None = None) -> dict[str, Any]:
        defaulted_fields: list[str] = []
        gfa = float(self.gfa_sqm)
        tc_sqm = (
            round(float(self.sqm_per_tower_crane), 1)
            if self.sqm_per_tower_crane is not None
            else round(gfa / float(self.tower_cranes or 1.0), 1)
        )
        base_ratios = dict((existing or {}).get("equipment_ratios") or {})
        if self.passenger_hoists and self.passenger_hoists > 0:
            sqm_per_hoist = round(gfa / float(self.passenger_hoists), 1)
        else:
            sqm_per_hoist = float(base_ratios.get("sqm_per_passenger_hoist", 32000))
            if "sqm_per_passenger_hoist" not in base_ratios:
                defaulted_fields.append("equipment_ratios.sqm_per_passenger_hoist")

        if self.concrete_pumps and self.concrete_pumps > 0:
            sqm_per_pump = round(gfa / float(self.concrete_pumps), 1)
        else:
            sqm_per_pump = float(base_ratios.get("sqm_per_concrete_pump", 30000))
            if "sqm_per_concrete_pump" not in base_ratios:
                defaulted_fields.append("equipment_ratios.sqm_per_concrete_pump")

        if self.excavators is not None:
            exc_per_20k = round(float(self.excavators) / (gfa / 20000.0), 2)
        else:
            exc_per_20k = float(base_ratios.get("excavators_per_20k_sqm", 1.0))
            if "excavators_per_20k_sqm" not in base_ratios:
                defaulted_fields.append("equipment_ratios.excavators_per_20k_sqm")

        total_peak = float(self.peak_csa_workers + self.peak_mep_workers)
        peak_per_10k = round(total_peak / (gfa / 10000.0), 2)
        csa_share = round((float(self.peak_csa_workers) / total_peak) * 100.0, 1)
        mep_share = round(100.0 - csa_share, 1)

        if self.structure_cost_pct is not None:
            cost_dist = {
                "structure": round(float(self.structure_cost_pct), 1),
                "mep": round(float(self.mep_cost_pct or 0.0), 1),
                "temporary_works": round(float(self.temporary_works_cost_pct or 0.0), 1),
                "equipment": round(float(self.equipment_cost_pct or 0.0), 1),
                "preliminary_overheads": round(float(self.preliminary_overheads_cost_pct or 0.0), 1),
            }
        else:
            if (existing or {}).get("cost_distribution_pct"):
                cost_dist = dict((existing or {})["cost_distribution_pct"])
            else:
                cost_dist = dict(
                    DEFAULT_COST_DIST_BY_TYPE.get(self.project_type, DEFAULT_COST_DIST_BY_TYPE["high_rise_commercial"])
                )
                defaulted_fields.append("cost_distribution_pct")

        existing_trade_shares = ((existing or {}).get("manpower_benchmarks") or {}).get("trade_shares_pct")
        if existing_trade_shares:
            trade_shares = dict(existing_trade_shares)
        else:
            trade_shares = dict(
                DEFAULT_TRADE_SHARES_BY_TYPE.get(self.project_type, DEFAULT_TRADE_SHARES_BY_TYPE["high_rise_commercial"])
            )
            defaulted_fields.append("manpower_benchmarks.trade_shares_pct")

        existing_phase_windows = (existing or {}).get("phase_windows_norm")
        if existing_phase_windows:
            phase_windows = dict(existing_phase_windows)
        else:
            phase_windows = dict(
                DEFAULT_PHASE_WINDOWS_BY_TYPE.get(self.project_type, DEFAULT_PHASE_WINDOWS_BY_TYPE["high_rise_commercial"])
            )
            defaulted_fields.append("phase_windows_norm")

        lead_times = list((existing or {}).get("procurement_lead_times_weeks") or [])
        if not lead_times:
            defaulted_fields.append("procurement_lead_times_weeks")

        facade_val = self.facade_system
        if not facade_val or "facade_system" not in self.model_fields_set:
            facade_val = facade_val or "Standard Architectural Facade"
            defaulted_fields.append("facade_system")

        provenance_status = "imported_with_defaults" if defaulted_fields else "imported_complete"

        return {
            "project_code": self.project_code,
            "name": self.name,
            "location": self.location,
            "project_type": self.project_type,
            "completion_year": int(self.completion_year),
            "gfa_sqm": round(gfa, 1) if gfa % 1 else int(gfa),
            "floors_above": int(self.floors_above),
            "basements": int(self.basements),
            "structural_system": self.structural_system,
            "facade_system": facade_val,
            "actual_duration_months": int(self.actual_duration_months),
            "unit_cost_usd_per_sqm": round(float(self.unit_cost_usd_per_sqm), 2),
            "cost_distribution_pct": cost_dist,
            "phase_windows_norm": phase_windows,
            "equipment_ratios": {
                "sqm_per_tower_crane": tc_sqm,
                "sqm_per_passenger_hoist": sqm_per_hoist,
                "sqm_per_concrete_pump": sqm_per_pump,
                "excavators_per_20k_sqm": exc_per_20k,
                "mobile_cranes_base": int(self.mobile_cranes_base),
            },
            "manpower_benchmarks": {
                "peak_workers_per_10k_sqm": peak_per_10k,
                "csa_share_pct": csa_share,
                "mep_share_pct": mep_share,
                "trade_shares_pct": trade_shares,
            },
            "procurement_lead_times_weeks": lead_times,
            "defaulted_fields": defaulted_fields,
            "provenance_status": provenance_status,
        }


def load_historical_payload(json_path: Path = DEFAULT_JSON_PATH) -> dict[str, Any]:
    with json_path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    if not isinstance(payload, dict) or not isinstance(payload.get("projects"), list):
        raise ValueError(f"Invalid historical benchmark JSON structure at {json_path}")
    return payload


def _project_to_template_row(project: dict[str, Any]) -> list[Any]:
    gfa = float(project.get("gfa_sqm") or 0)
    equip = project.get("equipment_ratios") or {}
    man = project.get("manpower_benchmarks") or {}
    cost = project.get("cost_distribution_pct") or {}

    sqm_per_tc = float(equip.get("sqm_per_tower_crane") or 30000)
    sqm_per_ph = float(equip.get("sqm_per_passenger_hoist") or 30000)
    sqm_per_cp = float(equip.get("sqm_per_concrete_pump") or 30000)
    exc_rate = float(equip.get("excavators_per_20k_sqm") or 1.0)
    mc_base = int(equip.get("mobile_cranes_base") or 1)

    tc_count = max(1, round(gfa / sqm_per_tc)) if gfa > 0 and sqm_per_tc > 0 else 1
    ph_count = max(1, round(gfa / sqm_per_ph)) if gfa > 0 and sqm_per_ph > 0 else 1
    cp_count = max(1, round(gfa / sqm_per_cp)) if gfa > 0 and sqm_per_cp > 0 else 1
    ex_count = max(1, round((gfa / 20000.0) * exc_rate)) if gfa > 0 else 1

    peak_per_10k = float(man.get("peak_workers_per_10k_sqm") or 40.0)
    total_peak = round((gfa / 10000.0) * peak_per_10k)
    csa_pct = float(man.get("csa_share_pct") or 65.0)
    peak_csa = round(total_peak * (csa_pct / 100.0))
    peak_mep = max(0, total_peak - peak_csa)

    return [
        project.get("project_code", ""),
        project.get("name", ""),
        project.get("project_type", "high_rise_commercial"),
        project.get("location", "Indonesia"),
        int(project.get("completion_year") or 2024),
        gfa,
        int(project.get("floors_above") or 1),
        int(project.get("basements") or 0),
        int(project.get("actual_duration_months") or 24),
        float(project.get("unit_cost_usd_per_sqm") or 750.0),
        project.get("structural_system", ""),
        project.get("facade_system", ""),
        tc_count,
        sqm_per_tc,
        ph_count,
        cp_count,
        ex_count,
        mc_base,
        peak_csa,
        peak_mep,
        cost.get("structure"),
        cost.get("mep"),
        cost.get("temporary_works"),
        cost.get("equipment"),
        cost.get("preliminary_overheads"),
    ]


def generate_template(
    output_xlsx: Path,
    json_path: Path = DEFAULT_JSON_PATH,
) -> Path:
    """Create a formatted Excel template pre-populated with seed benchmarks."""
    payload = load_historical_payload(json_path)
    projects = payload.get("projects", [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Benchmarks"
    ws.views.sheetView[0].showGridLines = True

    navy_fill = PatternFill(start_color="0F2744", end_color="0F2744", fill_type="solid")
    sub_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    last_col_letter = get_column_letter(len(TEMPLATE_COLUMNS))
    ws.merge_cells(f"A1:{last_col_letter}1")
    title_cell = ws["A1"]
    title_cell.value = "SHIMIZU CORPORATION INDONESIA — PLANIE HISTORICAL PROJECT BENCHMARKS TEMPLATE"
    title_cell.font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
    title_cell.fill = navy_fill
    title_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    # Header row (Row 2) & Hints row (Row 3)
    ws.row_dimensions[2].height = 28
    ws.row_dimensions[3].height = 30
    for idx, (_key, header, hint, width) in enumerate(TEMPLATE_COLUMNS, start=1):
        col_letter = get_column_letter(idx)
        ws.column_dimensions[col_letter].width = width

        h_cell = ws.cell(row=2, column=idx, value=header)
        h_cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        h_cell.fill = navy_fill
        h_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        h_cell.border = cell_border

        n_cell = ws.cell(row=3, column=idx, value=hint)
        n_cell.font = Font(name="Calibri", size=9, italic=True, color="334155")
        n_cell.fill = sub_fill
        n_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        n_cell.border = cell_border

    for r_offset, proj in enumerate(projects):
        row_num = 4 + r_offset
        row_values = _project_to_template_row(proj)
        ws.row_dimensions[row_num].height = 22
        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name="Calibri", size=10, color="0F172A")
            cell.border = cell_border
            if r_offset % 2 == 1:
                cell.fill = zebra_fill
            if c_idx in {6, 14}:
                cell.number_format = "#,##0"
            elif c_idx in {10, 21, 22, 23, 24, 25}:
                cell.number_format = "#,##0.0"

    ws.freeze_panes = "C4"

    # Excel Data Validations across rows 4..200
    type_formula = '"' + ",".join(CANONICAL_BUILDING_TYPES) + '"'
    dv_type = DataValidation(type="list", formula1=type_formula, allow_blank=False)
    dv_type.errorTitle = "Invalid Building Type"
    dv_type.error = f"Select one of: {', '.join(CANONICAL_BUILDING_TYPES)}"
    ws.add_data_validation(dv_type)
    dv_type.add("C4:C200")

    dv_year = DataValidation(type="whole", operator="between", formula1="2000", formula2="2040")
    dv_year.errorTitle = "Invalid Year"
    dv_year.error = "Enter a 4-digit completion year between 2000 and 2040."
    ws.add_data_validation(dv_year)
    dv_year.add("E4:E200")

    dv_gfa = DataValidation(type="decimal", operator="greaterThan", formula1="0")
    dv_gfa.errorTitle = "Invalid GFA"
    dv_gfa.error = "GFA (m2) must be greater than 0."
    ws.add_data_validation(dv_gfa)
    dv_gfa.add("F4:F200")

    dv_dur = DataValidation(type="whole", operator="greaterThanOrEqual", formula1="3")
    dv_dur.errorTitle = "Invalid Duration"
    dv_dur.error = "Actual duration must be at least 3 months."
    ws.add_data_validation(dv_dur)
    dv_dur.add("I4:I200")

    # Instructions sheet
    ws_info = wb.create_sheet("Instructions & Reference")
    info_rows = [
        ("PLANIE Benchmark Import Guide", ""),
        ("Required Columns (*)", "Project Code, Project Name, Building Type, Location, Completion Year, GFA (m2), Actual Duration (Months), Unit Cost (USD/m2), Structural System, Peak CSA Workers, Peak MEP Workers, plus Tower Cranes OR Sqm per Tower Crane."),
        ("Building Type Codes", ", ".join(CANONICAL_BUILDING_TYPES)),
        ("Deduplication Rule", "Rows matching an existing Project Code (case-insensitive) or Project Name update that record in-place instead of creating duplicates."),
        ("Atomic Validation", "If any non-blank row fails validation, NO changes are written to historical_projects.json."),
        ("CLI Import Command", "backend\\.venv\\Scripts\\python.exe backend\\scripts\\import_benchmarks.py --import backend\\data\\shimizu_benchmarks_template.xlsx"),
        ("SharePoint CSV Command", "backend\\.venv\\Scripts\\python.exe backend\\scripts\\import_benchmarks.py --export-sharepoint-csv backend\\data\\sharepoint_benchmarks_export.csv"),
    ]
    ws_info.column_dimensions["A"].width = 28
    ws_info.column_dimensions["B"].width = 96
    for idx, (k, v) in enumerate(info_rows, start=1):
        c1 = ws_info.cell(row=idx, column=1, value=k)
        c2 = ws_info.cell(row=idx, column=2, value=v)
        c1.font = Font(name="Calibri", size=10, bold=True, color="0F2744")
        c2.font = Font(name="Calibri", size=10, color="1E293B")
        c2.alignment = Alignment(wrap_text=True)

    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_xlsx)
    return output_xlsx


def _build_header_map(row_values: tuple[Any, ...]) -> dict[str, int]:
    """Map header text or canonical field key to 0-based column index."""
    lookup: dict[str, str] = {}
    for key, label, _hint, _w in TEMPLATE_COLUMNS:
        lookup[key.lower()] = key
        lookup[label.lower()] = key
        lookup[label.rstrip("*").strip().lower()] = key

    col_map: dict[str, int] = {}
    for idx, raw in enumerate(row_values):
        if raw is None:
            continue
        cleaned = str(raw).strip().lower()
        canonical = lookup.get(cleaned) or lookup.get(cleaned.rstrip("*").strip())
        if canonical:
            col_map[canonical] = idx
    return col_map


def _is_hints_row(row_values: tuple[Any, ...], col_map: dict[str, int]) -> bool:
    code_idx = col_map.get("project_code", 0)
    gfa_idx = col_map.get("gfa_sqm", 5)
    code_val = str(row_values[code_idx] or "").strip().lower() if code_idx < len(row_values) else ""
    gfa_val = str(row_values[gfa_idx] or "").strip().lower() if gfa_idx < len(row_values) else ""
    return ("unique id" in code_val) or ("gross floor area" in gfa_val) or ("e.g." in code_val)


def parse_and_validate_excel_rows(input_xlsx: Path) -> list[BenchmarkRowInput]:
    """Read and validate benchmark rows from an Excel workbook using BenchmarkRowInput."""
    if not input_xlsx.exists():
        raise FileNotFoundError(f"Excel file not found: {input_xlsx}")

    wb = load_workbook(input_xlsx, data_only=True)
    try:
        ws = wb["Benchmarks"] if "Benchmarks" in wb.sheetnames else wb.active

        header_row_idx: int | None = None
        col_map: dict[str, int] = {}
        for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            candidate = _build_header_map(row)
            if len(candidate) >= 6 and {"project_code", "name", "project_type", "gfa_sqm"}.issubset(candidate.keys()):
                header_row_idx = r_idx
                col_map = candidate
                break

        if header_row_idx is None:
            raise ValueError(
                "Could not locate required benchmark header row (Project Code *, Project Name *, Building Type *, GFA (m2) *)."
            )

        parsed_rows: list[BenchmarkRowInput] = []
        errors: list[str] = []

        float_fields = {
            "gfa_sqm",
            "unit_cost_usd_per_sqm",
            "tower_cranes",
            "sqm_per_tower_crane",
            "passenger_hoists",
            "concrete_pumps",
            "excavators",
            "peak_csa_workers",
            "peak_mep_workers",
            "structure_cost_pct",
            "mep_cost_pct",
            "temporary_works_cost_pct",
            "equipment_cost_pct",
            "preliminary_overheads_cost_pct",
        }
        int_fields = {"completion_year", "floors_above", "basements", "actual_duration_months", "mobile_cranes_base"}

        for r_idx, row in enumerate(ws.iter_rows(min_row=header_row_idx + 1, values_only=True), start=header_row_idx + 1):
            if all(cell is None or str(cell).strip() == "" for cell in row):
                continue
            if r_idx == header_row_idx + 1 and _is_hints_row(row, col_map):
                continue

            raw_dict: dict[str, Any] = {}
            for key, c_idx in col_map.items():
                raw_dict[key] = row[c_idx] if c_idx < len(row) else None

            row_label = str(raw_dict.get("project_code") or raw_dict.get("name") or f"row {r_idx}")
            try:
                for field in float_fields:
                    if field in raw_dict:
                        raw_dict[field] = _to_float(raw_dict[field])
                for field in int_fields:
                    if field in raw_dict:
                        conv = _to_int(raw_dict[field])
                        if conv is not None:
                            raw_dict[field] = conv
                        else:
                            raw_dict.pop(field, None)
                for opt_default_field in ("completion_year", "floors_above", "basements", "mobile_cranes_base", "facade_system"):
                    if raw_dict.get(opt_default_field) is None or raw_dict.get(opt_default_field) == "":
                        raw_dict.pop(opt_default_field, None)

                validated = BenchmarkRowInput.model_validate(raw_dict)
                parsed_rows.append(validated)
            except ValidationError as exc:
                msgs = "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'row'}: {err['msg']}" for err in exc.errors())
                errors.append(f"Row {r_idx} [{row_label}]: {msgs}")
            except Exception as exc:
                errors.append(f"Row {r_idx} [{row_label}]: {exc}")

        if errors:
            raise ValueError("Excel validation failed (existing JSON untouched):\n - " + "\n - ".join(errors))
        if not parsed_rows:
            raise ValueError("No non-empty benchmark rows found to import.")
        return parsed_rows
    finally:
        wb.close()


def merge_benchmark_rows(
    parsed_rows: list[BenchmarkRowInput],
    base_projects: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Deduplicate validated rows and merge them into a benchmark project list."""
    existing_projects = deepcopy(base_projects)
    by_code: dict[str, int] = {
        str(p.get("project_code", "")).strip().lower(): i
        for i, p in enumerate(existing_projects)
        if str(p.get("project_code", "")).strip()
    }
    by_name: dict[str, int] = {
        str(p.get("name", "")).strip().lower(): i
        for i, p in enumerate(existing_projects)
        if str(p.get("name", "")).strip()
    }

    deduped_batch: list[BenchmarkRowInput] = []
    batch_code_idx: dict[str, int] = {}
    batch_name_idx: dict[str, int] = {}
    batch_deduplicated = 0

    for item in parsed_rows:
        c_key = item.project_code.lower()
        n_key = item.name.lower()
        existing_batch_pos = batch_code_idx.get(c_key)
        if existing_batch_pos is None:
            existing_batch_pos = batch_name_idx.get(n_key)
        if existing_batch_pos is not None:
            deduped_batch[existing_batch_pos] = item
            batch_code_idx[c_key] = existing_batch_pos
            batch_name_idx[n_key] = existing_batch_pos
            batch_deduplicated += 1
        else:
            pos = len(deduped_batch)
            deduped_batch.append(item)
            batch_code_idx[c_key] = pos
            batch_name_idx[n_key] = pos

    inserted = 0
    updated = 0
    for item in deduped_batch:
        c_key = item.project_code.lower()
        n_key = item.name.lower()
        match_idx = by_code.get(c_key)
        if match_idx is None:
            match_idx = by_name.get(n_key)

        if match_idx is not None:
            canonical = item.to_canonical_dict(existing=existing_projects[match_idx])
            existing_projects[match_idx] = canonical
            by_code[c_key] = match_idx
            by_name[n_key] = match_idx
            updated += 1
        else:
            canonical = item.to_canonical_dict(existing=None)
            pos = len(existing_projects)
            existing_projects.append(canonical)
            by_code[c_key] = pos
            by_name[n_key] = pos
            inserted += 1

    return existing_projects, {
        "rows_validated": len(parsed_rows),
        "batch_deduplicated": batch_deduplicated,
        "inserted": inserted,
        "updated": updated,
    }


def import_benchmarks_from_excel(
    input_xlsx: Path,
    json_path: Path = DEFAULT_JSON_PATH,
) -> dict[str, Any]:
    """
    Validate Excel rows and merge them into historical_projects.json atomically.
    Raises ValueError with detailed row-level diagnostics if any row fails validation,
    without modifying json_path.
    """
    parsed_rows = parse_and_validate_excel_rows(input_xlsx)
    payload = load_historical_payload(json_path)
    existing_projects, stats = merge_benchmark_rows(parsed_rows, payload.get("projects", []))

    new_payload = deepcopy(payload)
    meta = dict(new_payload.get("repository_metadata") or {})
    meta["benchmark_count"] = len(existing_projects)
    meta["last_synced_utc"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    new_payload["repository_metadata"] = meta
    new_payload["projects"] = existing_projects

    tmp_path = json_path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(new_payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    tmp_path.replace(json_path)

    return {
        **stats,
        "total_benchmarks": len(existing_projects),
        "json_path": str(json_path),
    }


def export_sharepoint_csv(
    output_csv: Path,
    json_path: Path = DEFAULT_JSON_PATH,
) -> dict[str, Any]:
    """Export historical_projects.json into a SharePoint Graph List-ready CSV."""
    payload = load_historical_payload(json_path)
    projects = payload.get("projects", [])
    output_csv.parent.mkdir(parents=True, exist_ok=True)

    with output_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SHAREPOINT_CSV_COLUMNS)
        writer.writeheader()
        for proj in projects:
            gfa = float(proj.get("gfa_sqm") or 0.0)
            equip = proj.get("equipment_ratios") or {}
            man = proj.get("manpower_benchmarks") or {}

            tc = max(1, round(gfa / float(equip.get("sqm_per_tower_crane") or 30000))) if gfa > 0 else 1
            ph = max(1, round(gfa / float(equip.get("sqm_per_passenger_hoist") or 30000))) if gfa > 0 else 1
            cp = max(1, round(gfa / float(equip.get("sqm_per_concrete_pump") or 30000))) if gfa > 0 else 1
            ex = max(1, round((gfa / 20000.0) * float(equip.get("excavators_per_20k_sqm") or 1.0))) if gfa > 0 else 1
            mc = int(equip.get("mobile_cranes_base") or 1)
            peak_workers = max(1, round((gfa / 10000.0) * float(man.get("peak_workers_per_10k_sqm") or 40.0)))

            writer.writerow(
                {
                    "ProjectCode": proj.get("project_code", ""),
                    "Title": proj.get("name", ""),
                    "Location": proj.get("location", ""),
                    "BuildingType": proj.get("project_type", ""),
                    "CompletionYear": proj.get("completion_year", ""),
                    "GFA_sqm": proj.get("gfa_sqm", ""),
                    "FloorsAbove": proj.get("floors_above", ""),
                    "Basements": proj.get("basements", ""),
                    "StructuralSystem": proj.get("structural_system", ""),
                    "FacadeSystem": proj.get("facade_system", ""),
                    "DurationMonths": proj.get("actual_duration_months", ""),
                    "UnitCostUSDPerSqm": proj.get("unit_cost_usd_per_sqm", ""),
                    "TowerCranes": tc,
                    "PassengerHoists": ph,
                    "ConcretePumps": cp,
                    "Excavators": ex,
                    "MobileCranes": mc,
                    "PeakWorkers": peak_workers,
                    "CsaSharePct": man.get("csa_share_pct", 65.0),
                    "BenchmarkPayloadJson": json.dumps(proj, ensure_ascii=False, separators=(",", ":")),
                }
            )

    return {"exported_count": len(projects), "output_csv": str(output_csv)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PLANIE Historical Benchmarks Excel Template Generator, Importer & SharePoint CSV Exporter"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate-template", type=Path, metavar="OUTPUT_XLSX", help="Generate Excel benchmark template")
    mode.add_argument("--import", dest="import_xlsx", type=Path, metavar="INPUT_XLSX", help="Validate & import Excel benchmarks")
    mode.add_argument("--export-sharepoint-csv", type=Path, metavar="OUTPUT_CSV", help="Export SharePoint-ready CSV")
    parser.add_argument(
        "--json-path",
        type=Path,
        default=DEFAULT_JSON_PATH,
        help=f"Target historical_projects.json path (default: {DEFAULT_JSON_PATH})",
    )

    args = parser.parse_args(argv)
    try:
        if args.generate_template:
            out = generate_template(args.generate_template, json_path=args.json_path)
            print(f"[OK] Generated benchmark Excel template: {out}")
            return 0
        if args.import_xlsx:
            summary = import_benchmarks_from_excel(args.import_xlsx, json_path=args.json_path)
            print(f"[OK] Imported benchmarks: {json.dumps(summary)}")
            return 0
        if args.export_sharepoint_csv:
            summary = export_sharepoint_csv(args.export_sharepoint_csv, json_path=args.json_path)
            print(f"[OK] Exported SharePoint CSV: {json.dumps(summary)}")
            return 0
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
