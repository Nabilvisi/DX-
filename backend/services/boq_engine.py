from __future__ import annotations

import io
import json
import math
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.models import BOQItem, FormulaTemplate, ProjectRun
from backend.schemas import BOQItemInput, BOQOutlineParams
from backend.security import sanitize_spreadsheet_cell
from backend.services.formula_evaluator import (
    FormulaEvaluationError,
    FormulaSyntaxError,
    ParsedRef,
    apply_rounding,
    evaluate_expression,
    inspect_formula_details,
    resolve_evaluation_order,
    translate_expression_to_excel,
    validate_formula_definition,
)

CANONICAL_WORK_PACKAGES: tuple[str, ...] = (
    "Substructure",
    "Superstructure",
    "Façade",
    "Finishing",
    "MEP",
)

PRELIM_WORK_PACKAGES: tuple[str, ...] = (
    "Prelim: Temp. Works",
    "Prelim: Worker's Facility",
    "Prelim: Site Expenses",
)

ALL_BOQ_WORK_PACKAGES: tuple[str, ...] = CANONICAL_WORK_PACKAGES + PRELIM_WORK_PACKAGES

DEFAULT_FORMULA_TEMPLATES: list[dict[str, Any]] = [
    # --- Permanent BOQ Quantity Templates ---
    {
        "code": "QTY_RECT_VOLUME",
        "name": "Rectangular Concrete / Excavation Volume",
        "description": "Calculates volume (m3) for rectangular elements (beams, columns, footings, trench excavation) with waste factor.",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "length * width * height * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "length", "label": "Length", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "width", "label": "Width", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "height", "label": "Height / Depth", "unit": "m", "default": 1.0, "min": 0.0, "required": True},
            {"name": "count", "label": "Element Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_SLAB_VOLUME",
        "name": "Slab Concrete Volume (Area x Thickness)",
        "description": "Calculates slab concrete volume (m3) from floor area, thickness in meters, and waste percentage.",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "area_m2 * thickness_m * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "area_m2", "label": "Slab Area", "unit": "m2", "default": 100.0, "min": 0.0, "required": True},
            {"name": "thickness_m", "label": "Slab Thickness", "unit": "m", "default": 0.15, "min": 0.0, "required": True},
            {"name": "count", "label": "Typical Floors", "unit": "floors", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_CYLINDER_PILE",
        "name": "Bored Pile / Circular Column Volume",
        "description": "Calculates cylindrical concrete volume (m3) from diameter, depth/length, and pile count.",
        "category": "Substructure",
        "calc_type": "quantity",
        "expression": "pi * ((diameter_m / 2) ** 2) * depth_m * count * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "diameter_m", "label": "Diameter", "unit": "m", "default": 0.8, "min": 0.0, "required": True},
            {"name": "depth_m", "label": "Depth / Length", "unit": "m", "default": 24.0, "min": 0.0, "required": True},
            {"name": "count", "label": "Pile Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Overbreak / Waste", "unit": "%", "default": 5.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m3",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_REBAR_RATIO",
        "name": "Reinforcement Steel by Concrete Ratio",
        "description": "Derives reinforcement weight (kg) from concrete volume (m3) and steel ratio (kg/m3).",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "concrete_m3 * rebar_kg_per_m3 * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "concrete_m3", "label": "Concrete Volume", "unit": "m3", "default": 1.0, "min": 0.0, "required": True},
            {"name": "rebar_kg_per_m3", "label": "Rebar Ratio", "unit": "kg/m3", "default": 135.0, "min": 0.0, "required": True},
            {"name": "waste_pct", "label": "Lap & Cutting Waste", "unit": "%", "default": 4.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "kg",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_FORMWORK_BEAM_COL",
        "name": "Beam / Column Formwork Contact Area",
        "description": "Calculates formwork contact area (m2) for rectangular beams (sides+soffit) or columns (perimeter).",
        "category": "Superstructure",
        "calc_type": "quantity",
        "expression": "((2 * height) + (width * soffit_sides)) * length * count",
        "variables_schema": [
            {"name": "length", "label": "Length / Height", "unit": "m", "default": 4.0, "min": 0.0, "required": True},
            {"name": "width", "label": "Section Width", "unit": "m", "default": 0.4, "min": 0.0, "required": True},
            {"name": "height", "label": "Section Depth", "unit": "m", "default": 0.6, "min": 0.0, "required": True},
            {"name": "soffit_sides", "label": "Soffit Factor (1=beam, 2=column)", "unit": "factor", "default": 1.0, "min": 0.0, "max": 2.0, "required": True},
            {"name": "count", "label": "Element Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
        ],
        "output_unit": "m2",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_WALL_NET_AREA",
        "name": "Wall / Facade Net Area (Less Openings)",
        "description": "Calculates net wall or facade cladding area (m2) subtracting door/window opening deductions.",
        "category": "Façade",
        "calc_type": "quantity",
        "expression": "max(0, (length * height * count) - opening_deduction_m2) * (1 + waste_pct / 100)",
        "variables_schema": [
            {"name": "length", "label": "Wall Length", "unit": "m", "default": 10.0, "min": 0.0, "required": True},
            {"name": "height", "label": "Wall Height", "unit": "m", "default": 3.5, "min": 0.0, "required": True},
            {"name": "count", "label": "Wall / Floor Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "opening_deduction_m2", "label": "Opening Deduction", "unit": "m2", "default": 0.0, "min": 0.0, "required": False},
            {"name": "waste_pct", "label": "Waste Factor", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m2",
        "rounding_mode": "round_2",
    },
    {
        "code": "QTY_LINEAR_RUN",
        "name": "Linear Pipe / Cable / Duct Run",
        "description": "Calculates total linear meter run (m) for MEP conduits, pipes, or perimeter trims with fittings allowance.",
        "category": "MEP",
        "calc_type": "quantity",
        "expression": "(run_length + riser_drop) * count * (1 + allowance_pct / 100)",
        "variables_schema": [
            {"name": "run_length", "label": "Horizontal Run", "unit": "m", "default": 10.0, "min": 0.0, "required": True},
            {"name": "riser_drop", "label": "Vertical Drop / Riser", "unit": "m", "default": 0.0, "min": 0.0, "required": False},
            {"name": "count", "label": "Circuit / Branch Count", "unit": "nos", "default": 1.0, "min": 0.0, "required": True},
            {"name": "allowance_pct", "label": "Bends & Slack Allowance", "unit": "%", "default": 5.0, "min": 0.0, "max": 50.0, "required": False},
        ],
        "output_unit": "m",
        "rounding_mode": "round_2",
    },
    # --- Preliminaries (T&E) Structure Templates (zero confidential rates/coefficients) ---
    {
        "code": "PRELIM_CONCRETE_INDEX",
        "name": "Preliminary Concrete Volume Index",
        "description": "Rule-of-thumb concrete volume (m3) derived from 01_OUTLINE GFA and user-entered equivalent thickness, rounded up to nearest 100.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": 'roundup(param("gfa_sqm") * equiv_thickness_m, -2)',
        "variables_schema": [
            {"name": "equiv_thickness_m", "label": "Equivalent Thickness Factor", "unit": "m3/m2", "default": 0.3, "min": 0.0, "max": 2.0, "required": True},
        ],
        "output_unit": "m3",
        "rounding_mode": "roundup_neg2",
    },
    {
        "code": "PRELIM_REBAR_INDEX",
        "name": "Preliminary Rebar Tonnage Index",
        "description": "Rule-of-thumb reinforcement tonnage (ton) derived from concrete volume and steel ratio, rounded up to nearest 10.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "roundup((concrete_m3 * steel_ratio_kg_m3) / 1000, -1)",
        "variables_schema": [
            {"name": "concrete_m3", "label": "Concrete Volume", "unit": "m3", "default": 1000.0, "min": 0.0, "required": True},
            {"name": "steel_ratio_kg_m3", "label": "Steel Ratio", "unit": "kg/m3", "default": 120.0, "min": 0.0, "max": 400.0, "required": True},
        ],
        "output_unit": "ton",
        "rounding_mode": "roundup_neg1",
    },
    {
        "code": "PRELIM_MATERIAL_TESTS",
        "name": "Material Testing Lots & Samples",
        "description": "Calculates required test sample sets based on lot sampling interval, or 0 when included in direct cost.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "if_else(included_in_direct == 1, 0, roundup(volume_qty / lot_interval, 0) * samples_per_lot)",
        "variables_schema": [
            {
                "name": "included_in_direct",
                "label": "Scope Allocation",
                "unit": "",
                "default": 0.0,
                "required": True,
                "options": [
                    {"label": "Prelim Scope", "value": 0.0},
                    {"label": "Included in Direct Cost", "value": 1.0},
                ],
            },
            {"name": "volume_qty", "label": "Material Volume / Weight", "unit": "qty", "default": 500.0, "min": 0.0, "required": True},
            {"name": "lot_interval", "label": "Lot Sampling Interval", "unit": "qty/lot", "default": 50.0, "min": 0.1, "required": True},
            {"name": "samples_per_lot", "label": "Samples per Lot", "unit": "set", "default": 3.0, "min": 1.0, "required": True},
        ],
        "output_unit": "set",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_SITE_FENCE",
        "name": "Temporary Site Perimeter Fence",
        "description": "Net perimeter fencing length (m) from site rectangle dimensions less gate openings.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "max(0, 2 * (site_length_m + site_width_m) - gate_openings_m)",
        "variables_schema": [
            {"name": "site_length_m", "label": "Site Length", "unit": "m", "default": 100.0, "min": 0.0, "required": True},
            {"name": "site_width_m", "label": "Site Width", "unit": "m", "default": 80.0, "min": 0.0, "required": True},
            {"name": "gate_openings_m", "label": "Gate Openings", "unit": "m", "default": 12.0, "min": 0.0, "required": False},
        ],
        "output_unit": "m",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_CONTAINER_BUY_RENT",
        "name": "Site Office / Container (Buy vs Rent vs Direct)",
        "description": "Supports procurement mode dropdown: rental (unit x months), purchase net of buyback salvage ratio, or excluded.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "if_else(proc_mode == 0, 0, if_else(proc_mode == 1, unit_count * active_months, unit_count * (1 - buyback_ratio)))",
        "variables_schema": [
            {
                "name": "proc_mode",
                "label": "Procurement Mode",
                "unit": "",
                "default": 1.0,
                "required": True,
                "options": [
                    {"label": "Rental (Unit x Month)", "value": 1.0},
                    {"label": "Buy Net of Buyback", "value": 2.0},
                    {"label": "Included in Direct Cost", "value": 0.0},
                ],
            },
            {"name": "unit_count", "label": "Unit Count", "unit": "units", "default": 2.0, "min": 0.0, "required": True},
            {"name": "active_months", "label": "Rental Duration", "unit": "months", "default": 12.0, "min": 0.0, "required": True},
            {"name": "buyback_ratio", "label": "Buyback Salvage Ratio", "unit": "0-1", "default": 0.5, "min": 0.0, "max": 1.0, "required": False},
        ],
        "output_unit": "unit.month",
        "rounding_mode": "round_2",
    },
    {
        "code": "PRELIM_SCAFFOLD_AREA_MTH",
        "name": "Exterior Scaffolding (Area x Superstructure Months)",
        "description": "Calculates scaffolding area-months linked dynamically to 01_OUTLINE superstructure phase duration.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": 'roundup(perimeter_m * height_m * elevation_coverage, 0) * param("superstructure_months")',
        "variables_schema": [
            {"name": "perimeter_m", "label": "Building Perimeter", "unit": "m", "default": 120.0, "min": 0.0, "required": True},
            {"name": "height_m", "label": "Scaffold Height", "unit": "m", "default": 40.0, "min": 0.0, "required": True},
            {"name": "elevation_coverage", "label": "Coverage Factor", "unit": "0-1", "default": 1.0, "min": 0.0, "max": 2.0, "required": True},
        ],
        "output_unit": "m2.month",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_EQUIP_UNIT_MONTH",
        "name": "Equipment / Machinery Unit-Months",
        "description": "Calculates active rental or utilization unit-months for cranes, hoists, or heavy plant.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "unit_count * active_months",
        "variables_schema": [
            {"name": "unit_count", "label": "Equipment Count", "unit": "units", "default": 1.0, "min": 0.0, "required": True},
            {"name": "active_months", "label": "Active Duration", "unit": "months", "default": 10.0, "min": 0.0, "required": True},
        ],
        "output_unit": "unit.month",
        "rounding_mode": "round_2",
    },
    {
        "code": "PRELIM_FUEL_LITERS",
        "name": "Fuel Consumption from Equipment Unit-Months",
        "description": "Derives total fuel liters from equipment unit-months, burn rate per hour, daily hours, and monthly workdays.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "roundup(equip_unit_months * liters_per_hr * hrs_per_day * workdays_per_month, 0)",
        "variables_schema": [
            {"name": "equip_unit_months", "label": "Equipment Unit-Months", "unit": "unit.month", "default": 10.0, "min": 0.0, "required": True},
            {"name": "liters_per_hr", "label": "Fuel Burn Rate", "unit": "L/hr", "default": 10.0, "min": 0.0, "required": True},
            {"name": "hrs_per_day", "label": "Operating Hours / Day", "unit": "hr/day", "default": 8.0, "min": 0.0, "max": 24.0, "required": True},
            {"name": "workdays_per_month", "label": "Workdays / Month", "unit": "days", "default": 26.0, "min": 0.0, "max": 31.0, "required": True},
        ],
        "output_unit": "liter",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_POWER_KWH",
        "name": "Temporary Power Consumption (kWh)",
        "description": "Combines connected site load and average-worker office load across 01_OUTLINE total duration.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": 'roundup(((connected_kw * load_factor * hrs_per_day * days_per_month) + (param("workers_avg") * office_kwh_per_worker)) * param("duration_months"), 0)',
        "variables_schema": [
            {"name": "connected_kw", "label": "Connected Load", "unit": "kW", "default": 100.0, "min": 0.0, "required": True},
            {"name": "load_factor", "label": "Demand / Load Factor", "unit": "0-1", "default": 0.6, "min": 0.0, "max": 1.0, "required": True},
            {"name": "hrs_per_day", "label": "Hours / Day", "unit": "hr/day", "default": 10.0, "min": 0.0, "max": 24.0, "required": True},
            {"name": "days_per_month", "label": "Days / Month", "unit": "days", "default": 26.0, "min": 0.0, "max": 31.0, "required": True},
            {"name": "office_kwh_per_worker", "label": "Office/Camp kWh / Worker / Mth", "unit": "kWh", "default": 20.0, "min": 0.0, "required": False},
        ],
        "output_unit": "kWh",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_PLUMBING_ACCESSORIES",
        "name": "Water Plumbing Accessories Allowance (Cost %)",
        "description": "Calculates fittings/accessories allowance cost as a percentage of referenced piping subtotal with IFERROR safety.",
        "category": "Prelim: Temp. Works",
        "calc_type": "cost",
        "expression": "iferror(pipe_subtotal * (allowance_pct / 100), 0)",
        "variables_schema": [
            {"name": "pipe_subtotal", "label": "Piping Subtotal Cost", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
            {"name": "allowance_pct", "label": "Accessories Allowance", "unit": "%", "default": 20.0, "min": 0.0, "max": 100.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
    {
        "code": "PRELIM_WORKERS_FACILITY_SQM",
        "name": "Worker's Facility (Bedeng) Floor Area",
        "description": "Calculates accommodation area (m2) from 01_OUTLINE facility capacity, space per worker, and common facilities.",
        "category": "Prelim: Worker's Facility",
        "calc_type": "quantity",
        "expression": 'roundup(param("facility_capacity_workers") * sqm_per_worker + common_facility_sqm, 0)',
        "variables_schema": [
            {"name": "sqm_per_worker", "label": "Area per Worker", "unit": "m2/worker", "default": 2.0, "min": 0.0, "required": True},
            {"name": "common_facility_sqm", "label": "Common / Ablution Area", "unit": "m2", "default": 100.0, "min": 0.0, "required": False},
        ],
        "output_unit": "m2",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_STAFF_MANMONTH",
        "name": "Site Staff Man-Months (with Effective Rate)",
        "description": "Calculates effective man-months including pre-construction mobilization lead and effective billing factor.",
        "category": "Prelim: Site Expenses",
        "calc_type": "quantity",
        "expression": "headcount * (active_months + precon_lead_months) * effective_rate",
        "variables_schema": [
            {"name": "headcount", "label": "Staff Headcount", "unit": "persons", "default": 1.0, "min": 0.0, "required": True},
            {"name": "active_months", "label": "Active Months", "unit": "months", "default": 12.0, "min": 0.0, "required": True},
            {"name": "precon_lead_months", "label": "Pre-Con Lead", "unit": "months", "default": 0.0, "min": 0.0, "required": False},
            {"name": "effective_rate", "label": "Effective Rate Factor", "unit": "0-1.5", "default": 1.0, "min": 0.0, "max": 2.0, "required": True},
        ],
        "output_unit": "man.month",
        "rounding_mode": "round_2",
    },
    {
        "code": "PRELIM_IT_WORKSTATIONS",
        "name": "IT Workstations / Licenses (Staff x Duration)",
        "description": "Derives IT device or license unit-months from staff headcount and 01_OUTLINE project duration.",
        "category": "Prelim: Site Expenses",
        "calc_type": "quantity",
        "expression": 'roundup(staff_headcount * devices_per_staff, 0) * roundup(param("duration_months"), 0)',
        "variables_schema": [
            {"name": "staff_headcount", "label": "Staff Headcount", "unit": "persons", "default": 10.0, "min": 0.0, "required": True},
            {"name": "devices_per_staff", "label": "Devices per Staff", "unit": "unit/staff", "default": 1.0, "min": 0.0, "required": True},
        ],
        "output_unit": "unit.month",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_MONTHLY_MATRIX_SUM",
        "name": "Monthly Matrix Allocation (Staff / Equipment)",
        "description": "Multiplies total man-months or unit-months summed from the Monthly Schedule Matrix (M1..MN) by effective rate factor.",
        "category": "Prelim: Site Expenses",
        "calc_type": "quantity",
        "expression": "matrix_sum * effective_rate",
        "variables_schema": [
            {"name": "matrix_sum", "label": "Monthly Matrix Sum", "unit": "unit.month", "default": 0.0, "min": 0.0, "required": True},
            {"name": "effective_rate", "label": "Effective Rate Factor", "unit": "0-2", "default": 1.0, "min": 0.0, "max": 2.0, "required": True},
        ],
        "output_unit": "man.month",
        "rounding_mode": "round_2",
    },
    # --- Extended T&E Parity Scalar Templates ---
    {
        "code": "PRELIM_CONCRETE_OUTLINE_INDEX",
        "name": "Concrete Volume Index (from 01_OUTLINE Profile)",
        "description": "Derives concrete volume (m3) using 01_OUTLINE GFA and concrete_index_m3_per_m2 rounded up to nearest 100.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": 'roundup(param("gfa_sqm") * param("concrete_index_m3_per_m2"), -2)',
        "variables_schema": [],
        "output_unit": "m3",
        "rounding_mode": "roundup_neg2",
    },
    {
        "code": "PRELIM_REBAR_OUTLINE_INDEX",
        "name": "Rebar Tonnage Index (from 01_OUTLINE Profile)",
        "description": "Derives reinforcement tonnage (ton) from concrete volume and 01_OUTLINE rebar_kg_per_m3 rounded up to nearest 10.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": 'roundup((concrete_m3 * param("rebar_kg_per_m3")) / 1000, -1)',
        "variables_schema": [
            {"name": "concrete_m3", "label": "Concrete Volume", "unit": "m3", "default": 1000.0, "min": 0.0, "required": True},
        ],
        "output_unit": "ton",
        "rounding_mode": "roundup_neg1",
    },
    {
        "code": "PRELIM_MATERIAL_TESTS_EXACT",
        "name": "Material Testing Samples (Lot-Multiplier Exact)",
        "description": "Computes test pieces using ROUNDUP((volume / lot_interval) * tests_per_lot, 0) * samples_per_test.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "if_else(included_in_direct == 1, 0, roundup((volume_qty / lot_interval) * tests_per_lot, 0) * samples_per_test)",
        "variables_schema": [
            {
                "name": "included_in_direct",
                "label": "Scope Allocation",
                "unit": "",
                "default": 0.0,
                "required": True,
                "options": [
                    {"label": "Prelim Scope", "value": 0.0},
                    {"label": "Included in Direct Cost", "value": 1.0},
                ],
            },
            {"name": "volume_qty", "label": "Material Volume / Weight", "unit": "qty", "default": 500.0, "min": 0.0, "required": True},
            {"name": "lot_interval", "label": "Lot Interval", "unit": "qty/lot", "default": 50.0, "min": 0.1, "required": True},
            {"name": "tests_per_lot", "label": "Tests per Lot", "unit": "test/lot", "default": 4.0, "min": 0.1, "required": True},
            {"name": "samples_per_test", "label": "Samples per Test", "unit": "pcs", "default": 1.0, "min": 1.0, "required": True},
        ],
        "output_unit": "pcs",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_WORKERS_FACILITY_TFA_SQM",
        "name": "Worker's Facility Total Floor Area (TFA)",
        "description": "Calculates bedeng floor area (m2 TFA) from 01_OUTLINE facility capacity and TFA m2/worker.",
        "category": "Prelim: Worker's Facility",
        "calc_type": "quantity",
        "expression": 'roundup(param("facility_capacity_workers") * param("facility_tfa_sqm_per_worker"), 0)',
        "variables_schema": [],
        "output_unit": "m2",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_WORKERS_FACILITY_LAND_SQM",
        "name": "Worker's Facility Land Area (LT)",
        "description": "Calculates bedeng land footprint (m2 LT) as half of 2-story TFA plus common/ablution offset.",
        "category": "Prelim: Worker's Facility",
        "calc_type": "quantity",
        "expression": 'roundup((param("facility_capacity_workers") * param("facility_tfa_sqm_per_worker")) / 2 + param("facility_lt_offset_sqm"), 0)',
        "variables_schema": [],
        "output_unit": "m2",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_PPE_SCALED",
        "name": "PPE / Safety Consumables (Headcount Scaled)",
        "description": "Scales PPE quantity from staff or worker headcount using ratio and fixed guest/spare buffer.",
        "category": "Prelim: Temp. Works",
        "calc_type": "quantity",
        "expression": "roundup(base_headcount * ratio + buffer_qty, 0)",
        "variables_schema": [
            {"name": "base_headcount", "label": "Staff / Worker Headcount", "unit": "persons", "default": 30.0, "min": 0.0, "required": True},
            {"name": "ratio", "label": "Provision Ratio", "unit": "factor", "default": 1.0, "min": 0.0, "required": True},
            {"name": "buffer_qty", "label": "Guest / Spare Buffer", "unit": "pcs", "default": 0.0, "min": 0.0, "required": False},
        ],
        "output_unit": "pcs",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_MAINT_DISMANTLE_PCT",
        "name": "Maintenance / Dismantle Allowance (% of Subtotal)",
        "description": "Calculates percentage maintenance or dismantle cost from a referenced temporary building subtotal.",
        "category": "Prelim: Temp. Works",
        "calc_type": "cost",
        "expression": "iferror(subtotal_cost * (allowance_pct / 100), 0)",
        "variables_schema": [
            {"name": "subtotal_cost", "label": "Base Building Cost", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
            {"name": "allowance_pct", "label": "Allowance %", "unit": "%", "default": 3.0, "min": 0.0, "max": 50.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
    {
        "code": "PRELIM_PANEL_SIZING_GFA",
        "name": "GFA-Tiered Electrical Panel / Lighting Allowance",
        "description": "Selects unit cost tier based on 01_OUTLINE GFA brackets (<=5k, <=10k, <=20k, >20k m2) times unit count.",
        "category": "Prelim: Temp. Works",
        "calc_type": "cost",
        "expression": 'unit_count * if_else(param("gfa_sqm") <= 0, 0, if_else(param("gfa_sqm") <= 5000, tier_s_cost, if_else(param("gfa_sqm") <= 10000, tier_m_cost, if_else(param("gfa_sqm") <= 20000, tier_l_cost, tier_xl_cost))))',
        "variables_schema": [
            {"name": "unit_count", "label": "Unit Count", "unit": "unit", "default": 1.0, "min": 0.0, "required": True},
            {"name": "tier_s_cost", "label": "Cost <= 5,000 m2", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
            {"name": "tier_m_cost", "label": "Cost <= 10,000 m2", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
            {"name": "tier_l_cost", "label": "Cost <= 20,000 m2", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
            {"name": "tier_xl_cost", "label": "Cost > 20,000 m2", "unit": "native", "default": 0.0, "min": 0.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
    {
        "code": "PRELIM_STAFF_HOUSING",
        "name": "Local Staff Housing (Houses x Duration Years)",
        "description": "Computes house-year units from staff headcount, persons per house, and project duration in years.",
        "category": "Prelim: Site Expenses",
        "calc_type": "quantity",
        "expression": 'if_else(persons_per_house <= 0, 0, roundup(staff_headcount / persons_per_house, 0) * (param("duration_months") / 12))',
        "variables_schema": [
            {"name": "staff_headcount", "label": "Local Staff Headcount", "unit": "persons", "default": 20.0, "min": 0.0, "required": True},
            {"name": "persons_per_house", "label": "Persons per House", "unit": "persons/house", "default": 10.0, "min": 1.0, "required": True},
        ],
        "output_unit": "houses/yr",
        "rounding_mode": "round_2",
    },
    {
        "code": "PRELIM_ACC_BUILD_FEE",
        "name": "Contract-Value Threshold Software Subscription",
        "description": "Applies monthly software subscription across duration when 01_OUTLINE project value exceeds threshold.",
        "category": "Prelim: Site Expenses",
        "calc_type": "quantity",
        "expression": 'if_else(param("project_value_idr") > threshold_idr, roundup(param("duration_months"), 0), 0)',
        "variables_schema": [
            {"name": "threshold_idr", "label": "Project Value Threshold (IDR)", "unit": "IDR", "default": 100000000000.0, "min": 0.0, "required": True},
        ],
        "output_unit": "month",
        "rounding_mode": "roundup_0",
    },
    {
        "code": "PRELIM_REPAIR_ALLOWANCE",
        "name": "Existing / Public Facility Repair Allowance (Cost)",
        "description": "Computes repair reserve from assumed damage index, percentage share, GFA, and Contract Value.",
        "category": "Prelim: Site Expenses",
        "calc_type": "cost",
        "expression": 'assumed_damage_rate * (damage_pct / 100) * param("gfa_sqm") * param("project_value_idr")',
        "variables_schema": [
            {"name": "assumed_damage_rate", "label": "Assumed Damage Factor", "unit": "1/m2", "default": 0.00003, "min": 0.0, "required": True},
            {"name": "damage_pct", "label": "Facility Share (%)", "unit": "%", "default": 1.0, "min": 0.0, "max": 100.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
    {
        "code": "PRELIM_BOND_COMMISSION",
        "name": "Bank Bond / Insurance Commission Fee (Cost)",
        "description": "Computes bond commission cost from 01_OUTLINE Contract Value, bond coverage %, and bank commission %.",
        "category": "Prelim: Site Expenses",
        "calc_type": "cost",
        "expression": 'if_else(included_in_direct == 1, 0, param("project_value_idr") * (bond_cover_pct / 100) * (commission_pct / 100))',
        "variables_schema": [
            {
                "name": "included_in_direct",
                "label": "Scope Allocation",
                "unit": "",
                "default": 0.0,
                "required": True,
                "options": [
                    {"label": "Prelim Scope", "value": 0.0},
                    {"label": "Included in Direct Cost", "value": 1.0},
                ],
            },
            {"name": "bond_cover_pct", "label": "Bond Coverage (%)", "unit": "%", "default": 10.0, "min": 0.0, "max": 100.0, "required": True},
            {"name": "commission_pct", "label": "Commission / Fee (%)", "unit": "%", "default": 0.25, "min": 0.0, "max": 10.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
    {
        "code": "PRELIM_LEGAL_NOTARY_TIERED",
        "name": "Tiered Contract Legal / Notary Fee (Cost)",
        "description": "Computes progressive 5-bracket notary fee based on 01_OUTLINE Contract Value.",
        "category": "Prelim: Site Expenses",
        "calc_type": "cost",
        "expression": 'if_else(param("project_value_idr") > 0, tier1_cap * tier1_rate, 0) + if_else(param("project_value_idr") >= 100000000, tier2_span * tier2_rate, 0) + if_else(param("project_value_idr") >= 500000000, tier3_span * tier3_rate, 0) + if_else(param("project_value_idr") >= 1000000000, tier4_span * tier4_rate, 0) + if_else(param("project_value_idr") >= 5000000000, tier5_span * tier5_rate, 0)',
        "variables_schema": [
            {"name": "tier1_cap", "label": "Tier 1 Base (<=100M)", "unit": "IDR", "default": 100000000.0, "min": 0.0, "required": True},
            {"name": "tier1_rate", "label": "Tier 1 Rate", "unit": "dec", "default": 0.0024, "min": 0.0, "required": True},
            {"name": "tier2_span", "label": "Tier 2 Span (100M-500M)", "unit": "IDR", "default": 400000000.0, "min": 0.0, "required": True},
            {"name": "tier2_rate", "label": "Tier 2 Rate", "unit": "dec", "default": 0.0019, "min": 0.0, "required": True},
            {"name": "tier3_span", "label": "Tier 3 Span (500M-1B)", "unit": "IDR", "default": 500000000.0, "min": 0.0, "required": True},
            {"name": "tier3_rate", "label": "Tier 3 Rate", "unit": "dec", "default": 0.0015, "min": 0.0, "required": True},
            {"name": "tier4_span", "label": "Tier 4 Span (1B-5B)", "unit": "IDR", "default": 4000000000.0, "min": 0.0, "required": True},
            {"name": "tier4_rate", "label": "Tier 4 Rate", "unit": "dec", "default": 0.0012, "min": 0.0, "required": True},
            {"name": "tier5_span", "label": "Tier 5 Span (>5B)", "unit": "IDR", "default": 40000000000.0, "min": 0.0, "required": True},
            {"name": "tier5_rate", "label": "Tier 5 Rate", "unit": "dec", "default": 0.001, "min": 0.0, "required": True},
        ],
        "output_unit": "LS",
        "rounding_mode": "round_0",
    },
]

_COST_FORMULA_CODES = {
    t["code"] for t in DEFAULT_FORMULA_TEMPLATES if t.get("calc_type") == "cost"
}


def _normalize_monthly_allocations(raw: dict[str, Any] | None) -> tuple[dict[str, float], float, float]:
    """Normalize month->units mapping (keys '1'..'120') and return (cleaned, peak, total)."""
    if not raw or not isinstance(raw, dict):
        return {}, 0.0, 0.0
    cleaned: dict[str, float] = {}
    for k, v in raw.items():
        try:
            m_int = int(str(k).strip().lstrip("mM"))
            val = float(v)
        except (TypeError, ValueError):
            continue
        if m_int < 1 or m_int > 120 or not math.isfinite(val) or val < 0:
            continue
        if val > 0:
            cleaned[str(m_int)] = round(val, 4)
    if not cleaned:
        return {}, 0.0, 0.0
    vals = list(cleaned.values())
    ordered = {str(m): cleaned[str(m)] for m in sorted(int(k) for k in cleaned.keys())}
    return ordered, round(max(vals), 4), round(sum(vals), 4)


def _parametric_work_package_costs(proj: ProjectRun) -> tuple[float | None, dict[str, float]]:
    try:
        est = json.loads(proj.estimation_json or "{}")
    except ValueError:
        return None, {}
    cost_mod = est.get("cost_module") or {}
    raw_total = cost_mod.get("total_preliminary_cost_usd")
    if raw_total is None:
        return None, {}
    total_param = float(raw_total)

    wp_shares: dict[str, float] = {wp: 0.0 for wp in CANONICAL_WORK_PACKAGES}
    templates = est.get("work_packages_template") or []
    for t in templates:
        phase = str(t.get("phase") or "")
        if phase not in wp_shares:
            phase = "MEP" if "mep" in str(t.get("name", "")).lower() else "Finishing"
        wp_shares[phase] += float(t.get("cost_weight_pct") or t.get("weight_pct") or 0.0)

    share_sum = sum(wp_shares.values())
    if share_sum <= 0.0:
        default_split = {
            "Substructure": 0.16,
            "Superstructure": 0.34,
            "Façade": 0.14,
            "Finishing": 0.16,
            "MEP": 0.20,
        }
        return total_param, {wp: round(total_param * pct, 2) for wp, pct in default_split.items()}

    return total_param, {
        wp: round(total_param * (wp_shares[wp] / share_sum), 2)
        for wp in CANONICAL_WORK_PACKAGES
    }


def _default_outline_params_for_project(proj: ProjectRun) -> dict[str, Any]:
    duration = max(1.0, float(proj.target_duration_months or 18.0))
    gfa = max(0.0, float(proj.gfa_sqm or 25000.0))
    param_total_usd, _ = _parametric_work_package_costs(proj)
    fx_usd_idr = 16000.0
    project_value_idr = round((param_total_usd or 0.0) * fx_usd_idr, 0)

    def _m(frac: float, min_v: float = 1.0) -> float:
        return round(max(min_v, duration * frac), 1)

    return BOQOutlineParams(
        reporting_currency="USD",
        gfa_sqm=gfa,
        site_area_sqm=round(gfa * 0.32, 0) if gfa > 0 else 8000.0,
        footprint_sqm=round(gfa * 0.20, 0) if gfa > 0 else 5000.0,
        floors=12,
        duration_months=duration,
        precon_months=3.0,
        excavation_start_month=1.0,
        excavation_end_month=_m(0.18),
        substructure_start_month=_m(0.15),
        substructure_end_month=_m(0.32),
        superstructure_start_month=_m(0.28),
        superstructure_end_month=_m(0.68),
        mep_start_month=_m(0.45),
        mep_end_month=_m(0.95),
        finishing_start_month=_m(0.50),
        finishing_end_month=duration,
        workers_avg=150.0,
        workers_peak=350.0,
        facility_capacity_workers=250.0,
        concrete_index_m3_per_m2=0.25,
        rebar_kg_per_m3=160.0,
        facility_tfa_sqm_per_worker=2.0,
        facility_lt_offset_sqm=100.0,
        target_prelim_pct=12.0,
        project_value_idr=project_value_idr,
        budget_factor=1.0,
        fx_usd_idr=fx_usd_idr,
        fx_jpy_idr=105.0,
        fx_sgd_idr=11900.0,
        fx_eur_idr=17500.0,
    ).model_dump()


def resolve_project_outline_params(
    proj: ProjectRun,
    override: BOQOutlineParams | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve 01_OUTLINE project assumptions by merging defaults, persisted JSON, and optional override."""
    merged = _default_outline_params_for_project(proj)
    raw_saved = getattr(proj, "boq_params_json", None)
    if raw_saved:
        try:
            saved_dict = json.loads(raw_saved)
            if isinstance(saved_dict, dict):
                merged.update({k: v for k, v in saved_dict.items() if v is not None})
        except ValueError:
            pass

    if override is not None:
        ov_dict = override.model_dump() if isinstance(override, BOQOutlineParams) else dict(override)
        merged.update({k: v for k, v in ov_dict.items() if v is not None})

    validated = BOQOutlineParams(**merged).model_dump()
    if validated["project_value_idr"] <= 0:
        param_total_usd, _ = _parametric_work_package_costs(proj)
        if param_total_usd:
            validated["project_value_idr"] = round(param_total_usd * validated["fx_usd_idr"], 0)
    return validated


def _phase_span_months(start: float, end: float) -> float:
    return round(max(0.0, float(end) - float(start) + 1.0), 2) if float(end) >= float(start) else 0.0


def outline_params_to_eval_map(outline: dict[str, Any]) -> dict[str, float]:
    """Flatten BOQOutlineParams dict into the numeric param(...) lookup map for formula evaluation."""
    return {
        "gfa_sqm": float(outline.get("gfa_sqm") or 0.0),
        "site_area_sqm": float(outline.get("site_area_sqm") or 0.0),
        "footprint_sqm": float(outline.get("footprint_sqm") or 0.0),
        "floors": float(outline.get("floors") or 1.0),
        "duration_months": float(outline.get("duration_months") or 1.0),
        "precon_months": float(outline.get("precon_months") or 0.0),
        "excavation_months": _phase_span_months(
            outline.get("excavation_start_month", 1.0), outline.get("excavation_end_month", 1.0)
        ),
        "substructure_months": _phase_span_months(
            outline.get("substructure_start_month", 1.0), outline.get("substructure_end_month", 1.0)
        ),
        "superstructure_months": _phase_span_months(
            outline.get("superstructure_start_month", 1.0), outline.get("superstructure_end_month", 1.0)
        ),
        "mep_months": _phase_span_months(
            outline.get("mep_start_month", 1.0), outline.get("mep_end_month", 1.0)
        ),
        "finishing_months": _phase_span_months(
            outline.get("finishing_start_month", 1.0), outline.get("finishing_end_month", 1.0)
        ),
        "workers_avg": float(outline.get("workers_avg") or 0.0),
        "workers_peak": float(outline.get("workers_peak") or 0.0),
        "facility_capacity_workers": float(outline.get("facility_capacity_workers") or 0.0),
        "concrete_index_m3_per_m2": float(outline.get("concrete_index_m3_per_m2") or 0.25),
        "rebar_kg_per_m3": float(outline.get("rebar_kg_per_m3") or 160.0),
        "facility_tfa_sqm_per_worker": float(outline.get("facility_tfa_sqm_per_worker") or 2.0),
        "facility_lt_offset_sqm": float(outline.get("facility_lt_offset_sqm") or 100.0),
        "target_prelim_pct": float(outline.get("target_prelim_pct") or 0.0),
        "project_value_idr": float(outline.get("project_value_idr") or 0.0),
        "budget_factor": float(outline.get("budget_factor") or 1.0),
        "fx_usd_idr": float(outline.get("fx_usd_idr") or 16000.0),
        "fx_jpy_idr": float(outline.get("fx_jpy_idr") or 105.0),
        "fx_sgd_idr": float(outline.get("fx_sgd_idr") or 11900.0),
        "fx_eur_idr": float(outline.get("fx_eur_idr") or 17500.0),
    }


def _fx_to_idr(currency: str, outline: dict[str, Any]) -> float:
    cur = (currency or "USD").upper()
    if cur == "IDR":
        return 1.0
    if cur == "JPY":
        return float(outline.get("fx_jpy_idr") or 105.0)
    if cur == "SGD":
        return float(outline.get("fx_sgd_idr") or 11900.0)
    if cur == "EUR":
        return float(outline.get("fx_eur_idr") or 17500.0)
    return float(outline.get("fx_usd_idr") or 16000.0)


def seed_default_formulas(db: Session) -> int:
    """Idempotently populate default FormulaTemplate rows when missing."""
    existing_codes = {row[0] for row in db.query(FormulaTemplate.code).all()}
    created = 0
    for tpl in DEFAULT_FORMULA_TEMPLATES:
        if tpl["code"] in existing_codes:
            continue
        validate_formula_definition(
            tpl["expression"],
            tpl["variables_schema"],
            rounding_mode=tpl["rounding_mode"],
        )
        db.add(
            FormulaTemplate(
                code=tpl["code"],
                name=tpl["name"],
                description=tpl["description"],
                category=tpl["category"],
                calc_type=tpl["calc_type"],
                expression=tpl["expression"],
                variables_schema_json=json.dumps(tpl["variables_schema"]),
                output_unit=tpl["output_unit"],
                rounding_mode=tpl["rounding_mode"],
                version=1,
                is_active=True,
            )
        )
        created += 1
    if created:
        db.commit()
    return created


def formula_template_to_dict(tpl: FormulaTemplate) -> dict[str, Any]:
    try:
        vars_schema = json.loads(tpl.variables_schema_json or "[]")
    except ValueError:
        vars_schema = []
    try:
        _, refs, params_used = inspect_formula_details(tpl.expression)
        ref_items = [f"{r.item_code}.{r.field}" for r in refs]
    except FormulaSyntaxError:
        ref_items = []
        params_used = []
    return {
        "id": tpl.id,
        "code": tpl.code,
        "name": tpl.name,
        "description": tpl.description,
        "category": tpl.category,
        "calc_type": tpl.calc_type,
        "expression": tpl.expression,
        "variables_schema": vars_schema,
        "referenced_items": ref_items,
        "parameters_used": params_used,
        "output_unit": tpl.output_unit,
        "rounding_mode": tpl.rounding_mode,
        "version": tpl.version,
        "is_active": bool(tpl.is_active),
        "created_at": tpl.created_at,
        "updated_at": tpl.updated_at,
    }


def _resolve_inputs_with_schema(
    raw_inputs: dict[str, float],
    variables_schema: list[dict[str, Any]],
) -> dict[str, float]:
    resolved: dict[str, float] = {}
    for k, v in (raw_inputs or {}).items():
        resolved[str(k)] = float(v)

    for var_def in variables_schema:
        name = str(var_def["name"])
        if name not in resolved:
            if var_def.get("default") is not None:
                resolved[name] = float(var_def["default"])
            elif var_def.get("required", True):
                raise FormulaEvaluationError(f"Missing required variable '{name}'.")
        if name in resolved:
            val = resolved[name]
            min_v = var_def.get("min")
            max_v = var_def.get("max")
            if min_v is not None and val < float(min_v):
                raise FormulaEvaluationError(
                    f"Variable '{name}' ({val}) is below minimum {min_v}."
                )
            if max_v is not None and val > float(max_v):
                raise FormulaEvaluationError(
                    f"Variable '{name}' ({val}) exceeds maximum {max_v}."
                )
    return resolved


def evaluate_boq_batch(
    db: Session,
    items: list[BOQItemInput],
    outline_params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Resolve templates, sort by cross-item dependencies (DAG), and evaluate all BOQ/Prelim rows."""
    if not items:
        return []

    outline = dict(outline_params or BOQOutlineParams().model_dump())
    params_map = outline_params_to_eval_map(outline)
    fx_usd_idr = max(1e-6, float(outline.get("fx_usd_idr") or 16000.0))

    seen_codes: set[str] = set()
    requested_formula_codes: set[str] = set()
    for item in items:
        code = item.item_code.strip()
        if code in seen_codes:
            raise FormulaEvaluationError(f"Duplicate item_code '{code}' in BOQ batch.")
        seen_codes.add(code)
        if item.formula_code:
            requested_formula_codes.add(item.formula_code.strip())

    templates_by_code: dict[str, FormulaTemplate] = {}
    if requested_formula_codes:
        rows = (
            db.query(FormulaTemplate)
            .filter(FormulaTemplate.code.in_(requested_formula_codes))
            .all()
        )
        for row in rows:
            templates_by_code[row.code] = row

    prepared: dict[str, dict[str, Any]] = {}
    deps_graph: dict[str, list[str]] = {}

    for idx, item in enumerate(items, start=1):
        code = item.item_code.strip()
        tpl: FormulaTemplate | None = None
        vars_schema: list[dict[str, Any]] = []
        expression: str | None = (item.expression_override or "").strip() or None
        rounding_mode = item.rounding_mode
        unit = (item.unit or "").strip() or None

        if item.formula_code:
            fcode = item.formula_code.strip()
            tpl = templates_by_code.get(fcode)
            if tpl is None or not tpl.is_active:
                raise FormulaEvaluationError(
                    f"BOQ item '{code}' references unknown or inactive formula_code '{fcode}'."
                )
            try:
                vars_schema = json.loads(tpl.variables_schema_json or "[]")
            except ValueError:
                vars_schema = []
            if expression is None:
                expression = tpl.expression
            if rounding_mode is None:
                rounding_mode = tpl.rounding_mode  # type: ignore[assignment]
            if unit is None:
                unit = tpl.output_unit

        rounding_final = rounding_mode or "round_2"
        unit_final = unit or "unit"

        dep_codes: list[str] = []
        params_used: list[str] = []
        if expression:
            try:
                _, refs, params_used = inspect_formula_details(expression)
                dep_codes = [r.item_code for r in refs]
            except FormulaSyntaxError as exc:
                raise FormulaEvaluationError(
                    f"Invalid formula on BOQ item '{code}': {exc}"
                ) from exc

        deps_graph[code] = dep_codes
        prepared[code] = {
            "sort_order": idx,
            "item": item,
            "template": tpl,
            "vars_schema": vars_schema,
            "expression": expression,
            "rounding_mode": rounding_final,
            "unit": unit_final,
            "dep_codes": list(dict.fromkeys(dep_codes)),
            "params_used": params_used,
        }

    eval_order = resolve_evaluation_order(deps_graph)

    computed_by_code: dict[str, dict[str, float]] = {}
    results_by_code: dict[str, dict[str, Any]] = {}

    def _resolve_ref(parsed_ref: ParsedRef) -> float:
        target = computed_by_code.get(parsed_ref.item_code)
        if target is None:
            raise FormulaEvaluationError(
                f"Referenced BOQ item '{parsed_ref.item_code}' has not been evaluated."
            )
        return float(target[parsed_ref.field])

    for code in eval_order:
        meta = prepared[code]
        item: BOQItemInput = meta["item"]
        tpl: FormulaTemplate | None = meta["template"]
        expression: str | None = meta["expression"]
        vars_schema: list[dict[str, Any]] = meta["vars_schema"]
        rounding_final: str = meta["rounding_mode"]
        unit_final: str = meta["unit"]

        currency = (item.currency or "USD").upper()
        fx_rate = _fx_to_idr(currency, outline)
        raw_native = (
            float(item.unit_rate_native)
            if item.unit_rate_native is not None
            else float(item.unit_rate_usd or 0.0)
        )
        rate_native = round(raw_native, 4)
        if currency == "USD":
            unit_rate_usd = rate_native
            rate_idr = rate_native * fx_usd_idr
        else:
            rate_idr = rate_native * fx_rate
            unit_rate_usd = round(rate_idr / fx_usd_idr, 4)

        eval_status = "MANUAL"
        eval_error: str | None = None
        eval_trace: dict[str, Any] = {}
        clean_inputs = {str(k): float(v) for k, v in (item.inputs or {}).items()}
        monthly_alloc, monthly_peak, monthly_total = _normalize_monthly_allocations(
            getattr(item, "monthly_allocations", None)
        )
        start_month = item.schedule_start_month
        end_month = item.schedule_end_month
        if monthly_alloc:
            m_keys = [int(k) for k in monthly_alloc.keys()]
            if start_month is None:
                start_month = float(min(m_keys))
            if end_month is None:
                end_month = float(max(m_keys))
            if monthly_total > 0 and (
                "matrix_sum" in clean_inputs
                or (tpl is not None and tpl.code == "PRELIM_MONTHLY_MATRIX_SUM")
                or (expression and "matrix_sum" in expression)
            ):
                clean_inputs["matrix_sum"] = monthly_total
            if monthly_peak > 0 and expression and "matrix_peak" in expression:
                clean_inputs["matrix_peak"] = monthly_peak

        if expression:
            try:
                resolved_inputs = _resolve_inputs_with_schema(clean_inputs, vars_schema)
                eval_res = evaluate_expression(
                    expression,
                    resolved_inputs,
                    rounding_mode=rounding_final,
                    ref_resolver=_resolve_ref,
                    params=params_map,
                )
                qty = float(eval_res["value"])
                clean_inputs = resolved_inputs
                eval_status = "OK"
                eval_trace = {
                    "substituted_expression": eval_res["substituted_expression"],
                    "raw_value": eval_res["raw_value"],
                    "rounding_mode": rounding_final,
                }
            except (FormulaEvaluationError, FormulaSyntaxError) as exc:
                qty = 0.0
                eval_status = "ERROR"
                eval_error = str(exc)
                eval_trace = {"error": str(exc)}
        else:
            qty = apply_rounding(float(item.manual_quantity or 0.0), rounding_mode=rounding_final)
            eval_status = "MANUAL"
            eval_trace = {"mode": "manual_quantity", "raw_value": qty}

        is_cost_formula = tpl is not None and tpl.calc_type == "cost" and expression and eval_status == "OK"
        if is_cost_formula:
            total_native = qty
        else:
            total_native = qty * rate_native

        if currency == "USD":
            total_cost_usd = round(total_native, 2)
            total_cost_idr = round(total_native * fx_usd_idr, 0)
        elif currency == "IDR":
            total_cost_idr = round(total_native, 0)
            total_cost_usd = round(total_native / fx_usd_idr, 2)
        else:
            total_cost_idr = round(total_native * fx_rate, 0)
            total_cost_usd = round((total_native * fx_rate) / fx_usd_idr, 2)

        opt_qty_val = float(item.opt_quantity) if item.opt_quantity is not None else None
        effective_opt_qty = opt_qty_val if opt_qty_val is not None else qty
        if is_cost_formula and opt_qty_val is None:
            opt_native = total_native
        elif is_cost_formula:
            opt_native = effective_opt_qty
        else:
            opt_native = effective_opt_qty * rate_native

        if currency == "USD":
            total_cost_opt_usd = round(opt_native, 2)
            total_cost_opt_idr = round(opt_native * fx_usd_idr, 0)
        elif currency == "IDR":
            total_cost_opt_idr = round(opt_native, 0)
            total_cost_opt_usd = round(opt_native / fx_usd_idr, 2)
        else:
            total_cost_opt_idr = round(opt_native * fx_rate, 0)
            total_cost_opt_usd = round((opt_native * fx_rate) / fx_usd_idr, 2)

        # ref("CODE.cost") returns total cost in the item's native currency when USD, or USD equivalent
        # Keep backward-compatible semantics: .qty -> qty, .rate -> unit_rate_usd, .cost -> total_cost_usd
        computed_by_code[code] = {
            "qty": qty,
            "rate": unit_rate_usd,
            "cost": total_cost_usd,
        }

        results_by_code[code] = {
            "sort_order": meta["sort_order"],
            "item_code": code,
            "wbs_code": item.wbs_code.strip(),
            "work_package": item.work_package,
            "section_code": (item.section_code or "").strip(),
            "description": item.description.strip(),
            "formula_template_id": tpl.id if tpl else None,
            "formula_code": tpl.code if tpl else None,
            "formula_version": tpl.version if tpl else None,
            "formula_expression": expression,
            "inputs": clean_inputs,
            "computed_quantity": qty,
            "unit": unit_final,
            "currency": currency,
            "unit_rate_native": rate_native,
            "unit_rate_usd": unit_rate_usd,
            "total_cost_usd": total_cost_usd,
            "total_cost_idr": total_cost_idr,
            "opt_quantity": opt_qty_val,
            "total_cost_opt_usd": total_cost_opt_usd,
            "total_cost_opt_idr": total_cost_opt_idr,
            "schedule_start_month": start_month,
            "schedule_end_month": end_month,
            "monthly_allocations": monthly_alloc,
            "monthly_peak": monthly_peak,
            "monthly_total": monthly_total,
            "depends_on_codes": meta["dep_codes"],
            "parameters_used": meta["params_used"],
            "eval_status": eval_status,
            "eval_error": eval_error,
            "eval_trace": eval_trace,
            "notes": item.notes.strip(),
            "calc_type": tpl.calc_type if tpl else "quantity",
        }

    return sorted(results_by_code.values(), key=lambda r: r["sort_order"])


def boq_row_to_dict(row: BOQItem) -> dict[str, Any]:
    try:
        inputs = json.loads(row.inputs_json or "{}")
    except ValueError:
        inputs = {}
    try:
        deps = json.loads(row.depends_on_codes_json or "[]")
    except ValueError:
        deps = []
    try:
        trace = json.loads(row.eval_trace_json or "{}")
    except ValueError:
        trace = {}

    expr = row.formula_expression_snapshot
    params_used: list[str] = []
    if expr:
        try:
            _, _, params_used = inspect_formula_details(expr)
        except FormulaSyntaxError:
            params_used = []

    currency = (getattr(row, "currency", None) or "USD").upper()
    rate_native = getattr(row, "unit_rate_native", None)
    if rate_native is None or (rate_native == 0.0 and float(row.unit_rate_usd or 0.0) > 0.0 and currency == "USD"):
        rate_native = float(row.unit_rate_usd or 0.0)

    total_usd = float(row.total_cost_usd or 0.0)
    total_idr = float(getattr(row, "total_cost_idr", 0.0) or 0.0)
    opt_qty = getattr(row, "opt_quantity", None)
    total_opt_usd = float(getattr(row, "total_cost_opt_usd", 0.0) or 0.0)
    total_opt_idr = float(getattr(row, "total_cost_opt_idr", 0.0) or 0.0)
    if total_opt_usd == 0.0 and total_usd > 0.0 and opt_qty is None:
        total_opt_usd = total_usd
        total_opt_idr = total_idr

    try:
        raw_alloc = json.loads(getattr(row, "monthly_allocations_json", "{}") or "{}")
    except ValueError:
        raw_alloc = {}
    m_alloc, m_peak, m_total = _normalize_monthly_allocations(raw_alloc)

    return {
        "id": row.id,
        "sort_order": row.sort_order,
        "item_code": row.item_code,
        "wbs_code": row.wbs_code,
        "work_package": row.work_package,
        "section_code": getattr(row, "section_code", "") or "",
        "description": row.description,
        "formula_template_id": row.formula_template_id,
        "formula_code": row.formula_code,
        "formula_version": row.formula_version,
        "formula_expression": expr,
        "inputs": inputs,
        "computed_quantity": float(row.computed_quantity),
        "unit": row.unit,
        "currency": currency,
        "unit_rate_native": float(rate_native),
        "unit_rate_usd": float(row.unit_rate_usd),
        "total_cost_usd": total_usd,
        "total_cost_idr": total_idr,
        "opt_quantity": float(opt_qty) if opt_qty is not None else None,
        "total_cost_opt_usd": total_opt_usd,
        "total_cost_opt_idr": total_opt_idr,
        "schedule_start_month": getattr(row, "schedule_start_month", None),
        "schedule_end_month": getattr(row, "schedule_end_month", None),
        "monthly_allocations": m_alloc,
        "monthly_peak": m_peak,
        "monthly_total": m_total,
        "depends_on_codes": deps,
        "parameters_used": params_used,
        "eval_status": row.eval_status,
        "eval_error": row.eval_error,
        "eval_trace": trace,
        "notes": row.notes or "",
    }


def build_boq_summary(
    proj: ProjectRun,
    items: list[dict[str, Any]],
    *,
    cost_restricted: bool = False,
    outline_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble BOQ & Preliminaries response with work-package rollup, currency totals, and Target Prelim KPIs."""
    outline = outline_params if outline_params is not None else resolve_project_outline_params(proj)
    fx_usd_idr = max(1e-6, float(outline.get("fx_usd_idr") or 16000.0))

    total_boq_usd = round(sum(float(i.get("total_cost_usd") or 0.0) for i in items), 2)
    total_boq_idr = round(sum(float(i.get("total_cost_idr") or 0.0) for i in items), 0)
    total_opt_usd = round(
        sum(float(i.get("total_cost_opt_usd") if i.get("total_cost_opt_usd") is not None else i.get("total_cost_usd") or 0.0) for i in items),
        2,
    )
    total_opt_idr = round(
        sum(float(i.get("total_cost_opt_idr") if i.get("total_cost_opt_idr") is not None else i.get("total_cost_idr") or 0.0) for i in items),
        0,
    )

    prelim_items = [i for i in items if i.get("work_package") in PRELIM_WORK_PACKAGES]
    prelim_cost_usd = round(sum(float(i.get("total_cost_usd") or 0.0) for i in prelim_items), 2)
    prelim_cost_idr = round(sum(float(i.get("total_cost_idr") or 0.0) for i in prelim_items), 0)

    proj_val_idr = float(outline.get("project_value_idr") or 0.0)
    target_pct = float(outline.get("target_prelim_pct") or 0.0)
    target_prelim_idr = round(proj_val_idr * (target_pct / 100.0), 0) if proj_val_idr > 0 else None
    target_prelim_usd = round(target_prelim_idr / fx_usd_idr, 2) if target_prelim_idr is not None else None
    cost_down_idr = round(target_prelim_idr - prelim_cost_idr, 0) if (target_prelim_idr is not None and prelim_items) else None
    cost_down_usd = round(target_prelim_usd - prelim_cost_usd, 2) if (target_prelim_usd is not None and prelim_items) else None

    error_count = sum(1 for i in items if i.get("eval_status") == "ERROR")
    param_total, param_by_wp = _parametric_work_package_costs(proj)

    breakdown: list[dict[str, Any]] = []
    for wp in ALL_BOQ_WORK_PACKAGES:
        wp_items = [i for i in items if i.get("work_package") == wp]
        wp_cost_usd = round(sum(float(i.get("total_cost_usd") or 0.0) for i in wp_items), 2)
        wp_cost_idr = round(sum(float(i.get("total_cost_idr") or 0.0) for i in wp_items), 0)
        wp_opt_usd = round(
            sum(float(i.get("total_cost_opt_usd") if i.get("total_cost_opt_usd") is not None else i.get("total_cost_usd") or 0.0) for i in wp_items),
            2,
        )
        wp_opt_idr = round(
            sum(float(i.get("total_cost_opt_idr") if i.get("total_cost_opt_idr") is not None else i.get("total_cost_idr") or 0.0) for i in wp_items),
            0,
        )
        wp_param = param_by_wp.get(wp)
        wp_share = round((wp_cost_usd / total_boq_usd) * 100.0, 2) if total_boq_usd > 0 else 0.0
        wp_var_pct = (
            round(((wp_cost_usd - wp_param) / wp_param) * 100.0, 2)
            if (wp_param and wp_param > 0 and wp_items)
            else None
        )
        breakdown.append(
            {
                "work_package": wp,
                "item_count": len(wp_items),
                "total_cost_usd": None if cost_restricted else wp_cost_usd,
                "total_cost_idr": None if cost_restricted else wp_cost_idr,
                "optimized_cost_usd": None if cost_restricted else wp_opt_usd,
                "optimized_cost_idr": None if cost_restricted else wp_opt_idr,
                "cost_share_pct": None if cost_restricted else wp_share,
                "parametric_cost_usd": None if cost_restricted else wp_param,
                "variance_pct": None if cost_restricted else wp_var_pct,
            }
        )

    variance_usd: float | None = None
    variance_pct: float | None = None
    if not cost_restricted and param_total is not None and param_total > 0 and items:
        variance_usd = round(total_boq_usd - param_total, 2)
        variance_pct = round((variance_usd / param_total) * 100.0, 2)

    sanitized_outline = dict(outline)
    if cost_restricted:
        sanitized_outline["project_value_idr"] = 0.0

    sanitized_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        row = dict(item)
        row.setdefault("id", idx)
        row.pop("calc_type", None)
        if cost_restricted:
            row["unit_rate_native"] = None
            row["unit_rate_usd"] = None
            row["total_cost_usd"] = None
            row["total_cost_idr"] = None
            row["total_cost_opt_usd"] = None
            row["total_cost_opt_idr"] = None
        sanitized_items.append(row)

    return {
        "project_id": proj.id,
        "boq_version": int(getattr(proj, "boq_version", 0) or 0),
        "cost_restricted": cost_restricted,
        "item_count": len(sanitized_items),
        "error_count": error_count,
        "outline_params": sanitized_outline,
        "total_boq_cost_usd": None if cost_restricted else total_boq_usd,
        "total_boq_cost_idr": None if cost_restricted else total_boq_idr,
        "total_optimized_cost_usd": None if cost_restricted else total_opt_usd,
        "total_optimized_cost_idr": None if cost_restricted else total_opt_idr,
        "prelim_cost_usd": None if cost_restricted else prelim_cost_usd,
        "prelim_cost_idr": None if cost_restricted else prelim_cost_idr,
        "target_prelim_usd": None if cost_restricted else target_prelim_usd,
        "target_prelim_idr": None if cost_restricted else target_prelim_idr,
        "cost_down_target_usd": None if cost_restricted else cost_down_usd,
        "cost_down_target_idr": None if cost_restricted else cost_down_idr,
        "parametric_cost_usd": None if cost_restricted else param_total,
        "variance_usd": None if cost_restricted else variance_usd,
        "variance_pct": None if cost_restricted else variance_pct,
        "work_package_breakdown": breakdown,
        "items": sanitized_items,
    }


def export_boq_excel(
    project_title: str,
    boq_summary: dict[str, Any],
) -> bytes:
    """Export BOQ & Preliminaries (T&E) to a multi-sheet Excel workbook with live formulas."""
    wb = Workbook()
    cost_restricted = bool(boq_summary.get("cost_restricted"))
    items = list(boq_summary.get("items") or [])
    outline = dict(boq_summary.get("outline_params") or BOQOutlineParams().model_dump())

    navy = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    slate = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    accent = PatternFill(start_color="CCFBF1", end_color="CCFBF1", fill_type="solid")
    yellow_input = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    blue_output = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")
    orange_select = PatternFill(start_color="FFEDD5", end_color="FFEDD5", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    body_font = Font(name="Calibri", size=10, color="1E293B")
    link_font = Font(name="Calibri", size=10, color="1D4ED8")
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ------------------------------------------------------------------
    # Sheet 1: 01_OUTLINE (Master Assumptions, Phase Windows, FX Table)
    # ------------------------------------------------------------------
    ws_out = wb.active
    ws_out.title = "01_OUTLINE"
    ws_out["A1"] = sanitize_spreadsheet_cell(f"01_OUTLINE — MASTER ASSUMPTIONS ({project_title})")
    ws_out["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")
    ws_out["A2"] = "Color Guide: Yellow = Mandatory Input | Orange = Currency/Mode | Light Blue = Calculated Output"
    ws_out["A2"].font = Font(name="Calibri", size=9, italic=True, color="475569")

    ws_out["A4"], ws_out["B4"], ws_out["C4"], ws_out["D4"] = "Parameter", "Key", "Value", "Unit"
    for c_i in range(1, 5):
        cell = ws_out.cell(row=4, column=c_i)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    param_to_cell: dict[str, str] = {}
    master_rows = [
        ("Gross Floor Area (GFA)", "gfa_sqm", float(outline.get("gfa_sqm") or 0.0), "m2", "#,##0"),
        ("Total Site Area", "site_area_sqm", float(outline.get("site_area_sqm") or 0.0), "m2", "#,##0"),
        ("Total Footprint", "footprint_sqm", float(outline.get("footprint_sqm") or 0.0), "m2", "#,##0"),
        ("Number of Floors", "floors", int(outline.get("floors") or 1), "floors", "#,##0"),
        ("Construction Duration", "duration_months", float(outline.get("duration_months") or 1.0), "months", "0.0"),
        ("Pre-Construction Lead", "precon_months", float(outline.get("precon_months") or 0.0), "months", "0.0"),
        ("Average Workers", "workers_avg", float(outline.get("workers_avg") or 0.0), "persons", "#,##0"),
        ("Peak Workers", "workers_peak", float(outline.get("workers_peak") or 0.0), "persons", "#,##0"),
        ("Facility Capacity", "facility_capacity_workers", float(outline.get("facility_capacity_workers") or 0.0), "persons", "#,##0"),
        ("Target Prelim (% Project Value)", "target_prelim_pct", float(outline.get("target_prelim_pct") or 0.0), "%", "0.00"),
        ("Budget Factor", "budget_factor", float(outline.get("budget_factor") or 1.0), "factor", "0.00"),
    ]
    if not cost_restricted:
        master_rows.append(
            ("Assumed Project Value (IDR)", "project_value_idr", float(outline.get("project_value_idr") or 0.0), "IDR", "#,##0")
        )

    for offset, (label, key, val, unit_lbl, num_fmt) in enumerate(master_rows):
        r = 5 + offset
        ws_out.cell(row=r, column=1, value=label).border = border
        ws_out.cell(row=r, column=2, value=key).border = border
        vc = ws_out.cell(row=r, column=3, value=val)
        vc.fill = yellow_input
        vc.font = body_font
        vc.border = border
        vc.number_format = num_fmt
        ws_out.cell(row=r, column=4, value=unit_lbl).border = border
        param_to_cell[key] = f"'01_OUTLINE'!$C${r}"

    # Phase Schedule Windows (rows 18..23 — fixed rows for backward compatibility)
    phase_hdr_row = 18
    for c_i, h in enumerate(["Phase", "Key", "Start Month", "End Month", "Duration (Mths)"], start=1):
        cell = ws_out.cell(row=phase_hdr_row, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    phases = [
        ("Excavation", "excavation_months", "excavation_start_month", "excavation_end_month"),
        ("Substructure", "substructure_months", "substructure_start_month", "substructure_end_month"),
        ("Superstructure", "superstructure_months", "superstructure_start_month", "superstructure_end_month"),
        ("MEP Works", "mep_months", "mep_start_month", "mep_end_month"),
        ("Finishing Works", "finishing_months", "finishing_start_month", "finishing_end_month"),
    ]
    for offset, (plabel, pkey, skey, ekey) in enumerate(phases):
        r = phase_hdr_row + 1 + offset
        ws_out.cell(row=r, column=1, value=plabel).border = border
        ws_out.cell(row=r, column=2, value=pkey).border = border
        sc = ws_out.cell(row=r, column=3, value=float(outline.get(skey) or 0.0))
        sc.fill = yellow_input
        sc.border = border
        sc.number_format = "0.0"
        ec = ws_out.cell(row=r, column=4, value=float(outline.get(ekey) or 0.0))
        ec.fill = yellow_input
        ec.border = border
        ec.number_format = "0.0"
        dc = ws_out.cell(row=r, column=5, value=f"=MAX(0,D{r}-C{r}+1)")
        dc.fill = blue_output
        dc.font = bold_font
        dc.border = border
        dc.number_format = "0.0"
        param_to_cell[pkey] = f"'01_OUTLINE'!$E${r}"

    # FX Rate Lookup Table (rows 25..30 — fixed rows for VLOOKUP and tests)
    fx_hdr_row = 25
    for c_i, h in enumerate(["FX Lookup Table", "Currency", "IDR per 1 Unit", "Note"], start=1):
        cell = ws_out.cell(row=fx_hdr_row, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    fx_entries = [
        ("US Dollar", "USD", float(outline.get("fx_usd_idr") or 16000.0), "fx_usd_idr"),
        ("Japanese Yen", "JPY", float(outline.get("fx_jpy_idr") or 105.0), "fx_jpy_idr"),
        ("Singapore Dollar", "SGD", float(outline.get("fx_sgd_idr") or 11900.0), "fx_sgd_idr"),
        ("Euro", "EUR", float(outline.get("fx_eur_idr") or 17500.0), "fx_eur_idr"),
        ("Indonesian Rupiah", "IDR", 1.0, "base"),
    ]
    for offset, (lbl, cur, rate_v, key) in enumerate(fx_entries):
        r = fx_hdr_row + 1 + offset
        ws_out.cell(row=r, column=1, value=lbl).border = border
        cc = ws_out.cell(row=r, column=2, value=cur)
        cc.fill = orange_select
        cc.border = border
        rc = ws_out.cell(row=r, column=3, value=rate_v)
        rc.fill = yellow_input
        rc.border = border
        rc.number_format = "#,##0.00"
        ws_out.cell(row=r, column=4, value=key).border = border
        if key != "base":
            param_to_cell[key] = f"'01_OUTLINE'!$C${r}"

    fx_lookup_range = "'01_OUTLINE'!$B$26:$C$30"
    fx_usd_cell = "'01_OUTLINE'!$C$26"

    # Extended T&E Rules & Profile Table (rows 32..39)
    prof_hdr_row = 32
    for c_i, h in enumerate(["T&E Profile / Rule", "Key", "Value", "Unit"], start=1):
        cell = ws_out.cell(row=prof_hdr_row, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    profile_rows = [
        ("Concrete Index", "concrete_index_m3_per_m2", float(outline.get("concrete_index_m3_per_m2") or 0.25), "m3/m2", "0.00"),
        ("Rebar Ratio", "rebar_kg_per_m3", float(outline.get("rebar_kg_per_m3") or 160.0), "kg/m3", "#,##0"),
        ("Bedeng TFA / Worker", "facility_tfa_sqm_per_worker", float(outline.get("facility_tfa_sqm_per_worker") or 2.0), "m2/worker", "0.0"),
        ("Bedeng LT Offset", "facility_lt_offset_sqm", float(outline.get("facility_lt_offset_sqm") or 100.0), "m2", "#,##0"),
        ("Tender Type", "tender_type", str(outline.get("tender_type") or "build_only"), "mode", None),
        ("Budget Category", "budget_category", str(outline.get("budget_category") or "minimum"), "mode", None),
        ("Power Supply Option", "power_supply_option", str(outline.get("power_supply_option") or "pln"), "mode", None),
    ]
    for offset, (label, key, val, unit_lbl, num_fmt) in enumerate(profile_rows):
        r = prof_hdr_row + 1 + offset
        ws_out.cell(row=r, column=1, value=label).border = border
        ws_out.cell(row=r, column=2, value=key).border = border
        vc = ws_out.cell(row=r, column=3, value=val)
        vc.fill = orange_select if num_fmt is None else yellow_input
        vc.font = body_font
        vc.border = border
        if num_fmt:
            vc.number_format = num_fmt
            param_to_cell[key] = f"'01_OUTLINE'!$C${r}"
        ws_out.cell(row=r, column=4, value=unit_lbl).border = border
    gfa_cell = param_to_cell["gfa_sqm"]
    dur_cell = param_to_cell["duration_months"]
    target_pct_cell = param_to_cell["target_prelim_pct"]
    proj_val_cell = param_to_cell.get("project_value_idr")

    for col_i, w in [(1, 30), (2, 24), (3, 18), (4, 16), (5, 16)]:
        ws_out.column_dimensions[get_column_letter(col_i)].width = w

    # ------------------------------------------------------------------
    # Sheet 2: BOQ Calculation (kept backward-compatible with Row 4 headers)
    # ------------------------------------------------------------------
    param_keys: list[str] = []
    seen_params: set[str] = set()
    for item in items:
        for k in (item.get("inputs") or {}).keys():
            if k not in seen_params:
                seen_params.add(k)
                param_keys.append(str(k))

    ws_calc = wb.create_sheet("BOQ Calculation")
    ws_calc["A1"] = sanitize_spreadsheet_cell(f"PLANIE BOQ & Preliminaries Calculation — {project_title}")
    ws_calc["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")
    ws_calc["A2"] = f"BOQ Version: v{boq_summary.get('boq_version', 0)} | Items: {len(items)}"
    ws_calc["A2"].font = Font(name="Calibri", size=9, italic=True, color="475569")

    base_headers = ["Item Code", "WBS", "Work Package", "Description", "Formula Code", "Expression", "Section"]
    param_headers = [f"In: {pk}" for pk in param_keys]
    tail_headers = ["Quantity", "Unit", "Opt. Qty", "Start Mth", "End Mth"]
    if not cost_restricted:
        tail_headers.extend(
            [
                "Currency",
                "Native Unit Rate",
                "Unit Rate (USD)",
                "Total Cost (USD)",
                "Total Cost (IDR)",
                "Optimized Total (USD)",
                "Optimized Total (IDR)",
            ]
        )
    tail_headers.extend(["Status", "Trace / Notes"])

    headers = base_headers + param_headers + tail_headers
    header_row = 4
    for col_idx, h in enumerate(headers, start=1):
        cell = ws_calc.cell(row=header_row, column=col_idx, value=sanitize_spreadsheet_cell(h))
        cell.fill = navy
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    param_col_start = len(base_headers) + 1
    qty_col_idx = param_col_start + len(param_keys)
    unit_col_idx = qty_col_idx + 1
    opt_qty_col_idx = unit_col_idx + 1
    start_m_col_idx = opt_qty_col_idx + 1
    end_m_col_idx = start_m_col_idx + 1

    if not cost_restricted:
        cur_col_idx = end_m_col_idx + 1
        native_rate_col_idx = cur_col_idx + 1
        rate_usd_col_idx = native_rate_col_idx + 1
        cost_usd_col_idx = rate_usd_col_idx + 1
        cost_idr_col_idx = cost_usd_col_idx + 1
        opt_usd_col_idx = cost_idr_col_idx + 1
        opt_idr_col_idx = opt_usd_col_idx + 1
    else:
        cur_col_idx = native_rate_col_idx = rate_usd_col_idx = None
        cost_usd_col_idx = cost_idr_col_idx = opt_usd_col_idx = opt_idr_col_idx = None

    qty_l = get_column_letter(qty_col_idx)
    opt_qty_l = get_column_letter(opt_qty_col_idx)
    cur_l = get_column_letter(cur_col_idx) if cur_col_idx else None
    nrate_l = get_column_letter(native_rate_col_idx) if native_rate_col_idx else None
    rate_usd_l = get_column_letter(rate_usd_col_idx) if rate_usd_col_idx else None
    cost_usd_l = get_column_letter(cost_usd_col_idx) if cost_usd_col_idx else None
    cost_idr_l = get_column_letter(cost_idr_col_idx) if cost_idr_col_idx else None
    opt_usd_l = get_column_letter(opt_usd_col_idx) if opt_usd_col_idx else None
    opt_idr_l = get_column_letter(opt_idr_col_idx) if opt_idr_col_idx else None

    first_data_row = header_row + 1
    item_cell_map: dict[tuple[str, str], str] = {}
    for offset, item in enumerate(items):
        r = first_data_row + offset
        code = str(item.get("item_code") or "")
        item_cell_map[(code, "qty")] = f"{qty_l}{r}"
        if rate_usd_l:
            item_cell_map[(code, "rate")] = f"{rate_usd_l}{r}"
        if cost_usd_l:
            item_cell_map[(code, "cost")] = f"{cost_usd_l}{r}"

    # Pre-compute Monthly Schedule Matrix rows so BOQ Calculation can link matrix_sum live!
    scheduled_items = [
        it
        for it in items
        if (it.get("monthly_allocations") and len(it.get("monthly_allocations") or {}) > 0)
        or (it.get("schedule_start_month") is not None and it.get("schedule_end_month") is not None)
    ]
    mat_row_by_code: dict[str, int] = {
        str(it.get("item_code") or ""): 4 + off for off, it in enumerate(scheduled_items)
    }

    for offset, item in enumerate(items):
        r = first_data_row + offset
        inputs_dict = item.get("inputs") or {}
        var_to_cell: dict[str, str] = {}
        for p_idx, pk in enumerate(param_keys):
            if pk in inputs_dict:
                var_to_cell[pk] = f"{get_column_letter(param_col_start + p_idx)}{r}"

        expr = item.get("formula_expression")
        excel_qty_formula = (
            translate_expression_to_excel(expr, var_to_cell, item_cell_map, param_to_cell)
            if expr and item.get("eval_status") == "OK"
            else None
        )

        row_values: list[Any] = [
            sanitize_spreadsheet_cell(item.get("item_code")),
            sanitize_spreadsheet_cell(item.get("wbs_code")),
            sanitize_spreadsheet_cell(item.get("work_package")),
            sanitize_spreadsheet_cell(item.get("description")),
            sanitize_spreadsheet_cell(item.get("formula_code") or "MANUAL"),
            sanitize_spreadsheet_cell(expr or ""),
            sanitize_spreadsheet_cell(item.get("section_code") or ""),
        ]
        item_alloc = item.get("monthly_allocations") or {}
        mat_row = mat_row_by_code.get(str(item.get("item_code") or ""))
        for pk in param_keys:
            if pk == "matrix_sum" and item_alloc and mat_row is not None:
                row_values.append(f"='Monthly Schedule Matrix'!H{mat_row}")
            else:
                row_values.append(float(inputs_dict[pk]) if pk in inputs_dict else None)

        qty_val = excel_qty_formula if excel_qty_formula else float(item.get("computed_quantity") or 0.0)
        row_values.append(qty_val)
        row_values.append(sanitize_spreadsheet_cell(item.get("unit") or "unit"))
        opt_q = item.get("opt_quantity")
        row_values.append(float(opt_q) if opt_q is not None else f"={qty_l}{r}")
        row_values.append(item.get("schedule_start_month"))
        row_values.append(item.get("schedule_end_month"))

        if not cost_restricted and cur_l and nrate_l and rate_usd_l:
            cur_val = str(item.get("currency") or "USD").upper()
            nrate_val = float(item.get("unit_rate_native") if item.get("unit_rate_native") is not None else item.get("unit_rate_usd") or 0.0)
            is_cost_formula = (
                (item.get("calc_type") == "cost" or str(item.get("formula_code") or "") in _COST_FORMULA_CODES)
                and bool(expr)
                and item.get("eval_status") == "OK"
            )
            row_values.append(cur_val)
            row_values.append(nrate_val)
            row_values.append(
                f'=IF({cur_l}{r}="USD",{nrate_l}{r},IFERROR({nrate_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE)/{fx_usd_cell},0))'
            )
            if is_cost_formula:
                row_values.append(
                    f'=IF({cur_l}{r}="USD",{qty_l}{r},IFERROR({qty_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE)/{fx_usd_cell},0))'
                )
                row_values.append(
                    f"=IFERROR({qty_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE),0)"
                )
                row_values.append(
                    f'=IF({cur_l}{r}="USD",{opt_qty_l}{r},IFERROR({opt_qty_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE)/{fx_usd_cell},0))'
                )
                row_values.append(
                    f"=IFERROR({opt_qty_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE),0)"
                )
            else:
                row_values.append(f"={qty_l}{r}*{rate_usd_l}{r}")
                row_values.append(
                    f"=IFERROR({qty_l}{r}*{nrate_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE),0)"
                )
                row_values.append(f"={opt_qty_l}{r}*{rate_usd_l}{r}")
                row_values.append(
                    f"=IFERROR({opt_qty_l}{r}*{nrate_l}{r}*VLOOKUP({cur_l}{r},{fx_lookup_range},2,FALSE),0)"
                )

        trace_obj = item.get("eval_trace") or {}
        trace_note = trace_obj.get("substituted_expression") or item.get("eval_error") or item.get("notes") or ""
        row_values.append(sanitize_spreadsheet_cell(item.get("eval_status") or "OK"))
        row_values.append(sanitize_spreadsheet_cell(str(trace_note)))

        for col_idx, val in enumerate(row_values, start=1):
            c = ws_calc.cell(row=r, column=col_idx, value=val)
            c.font = body_font
            c.border = border
            if offset % 2 == 1:
                c.fill = slate
            if col_idx in (qty_col_idx, opt_qty_col_idx):
                c.number_format = "#,##0.00"
            elif param_col_start <= col_idx < qty_col_idx and val is not None:
                c.fill = yellow_input
            elif not cost_restricted and col_idx == cur_col_idx:
                c.fill = orange_select
            elif not cost_restricted and col_idx == native_rate_col_idx:
                c.fill = yellow_input
                c.number_format = "#,##0.00"
            elif not cost_restricted and col_idx in (rate_usd_col_idx, cost_usd_col_idx, opt_usd_col_idx):
                c.number_format = "$#,##0.00"
            elif not cost_restricted and col_idx in (cost_idr_col_idx, opt_idr_col_idx):
                c.number_format = "#,##0"

    last_data_row = first_data_row + max(0, len(items) - 1)
    if not cost_restricted and cost_usd_col_idx and cost_idr_col_idx and items:
        total_row = last_data_row + 1
        ws_calc.cell(row=total_row, column=1, value="TOTAL BOQ COST").font = bold_font
        for col_idx, col_l, fmt in [
            (cost_usd_col_idx, cost_usd_l, "$#,##0.00"),
            (cost_idr_col_idx, cost_idr_l, "#,##0"),
            (opt_usd_col_idx, opt_usd_l, "$#,##0.00"),
            (opt_idr_col_idx, opt_idr_l, "#,##0"),
        ]:
            if col_idx and col_l:
                tc = ws_calc.cell(
                    row=total_row,
                    column=col_idx,
                    value=f"=SUM({col_l}{first_data_row}:{col_l}{last_data_row})",
                )
                tc.font = bold_font
                tc.fill = accent
                tc.border = border
                tc.number_format = fmt

    for col_idx in range(1, len(headers) + 1):
        letter = get_column_letter(col_idx)
        ws_calc.column_dimensions[letter].width = 26 if col_idx in (4, 6, len(headers)) else 15

    # ------------------------------------------------------------------
    # Sheet 3: 02_SUMMARY (Executive Preliminaries Primary vs Optimized)
    # ------------------------------------------------------------------
    ws_exec = wb.create_sheet("02_SUMMARY")
    ws_exec["A1"] = sanitize_spreadsheet_cell(f"02_SUMMARY — PRELIMINARIES & BOQ CONSOLIDATION ({project_title})")
    ws_exec["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")

    exec_meta = [
        ("Duration (months)", f"={dur_cell}"),
        ("GFA (m2)", f"={gfa_cell}"),
        ("FX USD / IDR", f"={fx_usd_cell}"),
        ("FX JPY / IDR", f"={param_to_cell['fx_jpy_idr']}"),
    ]
    for idx, (lbl, fml) in enumerate(exec_meta, start=3):
        ws_exec.cell(row=idx, column=1, value=lbl).font = bold_font
        c = ws_exec.cell(row=idx, column=2, value=fml)
        c.font = link_font
        c.number_format = "#,##0.00" if "FX" in lbl or "Duration" in lbl else "#,##0"

    sum_tbl_hdr = 9
    exec_headers = ["No", "Description", "Work Package Filter", "Items"]
    if not cost_restricted:
        exec_headers.extend(["Primary (IDR)", "Primary (USD)", "Optimized (IDR)", "Optimized (USD)"])
    for c_i, h in enumerate(exec_headers, start=1):
        cell = ws_exec.cell(row=sum_tbl_hdr, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    exec_groups = [
        ("1", "TEMPORARY WORKS (A-Series)", "Prelim: Temp. Works"),
        ("2", "WORKER'S FACILITY (C-Series)", "Prelim: Worker's Facility"),
        ("3", "SITE EXPENSES (B-Series)", "Prelim: Site Expenses"),
    ]
    wp_range = f"'BOQ Calculation'!$C${first_data_row}:$C${last_data_row}"
    for off, (num, title_lbl, wp_key) in enumerate(exec_groups):
        r = sum_tbl_hdr + 1 + off
        ws_exec.cell(row=r, column=1, value=num).border = border
        ws_exec.cell(row=r, column=2, value=title_lbl).border = border
        ws_exec.cell(row=r, column=3, value=wp_key).border = border
        cnt = ws_exec.cell(row=r, column=4, value=f"=COUNTIF({wp_range},C{r})" if items else 0)
        cnt.border = border
        if not cost_restricted and cost_idr_l and cost_usd_l and opt_idr_l and opt_usd_l:
            for c_i, src_l, fmt in [
                (5, cost_idr_l, "#,##0"),
                (6, cost_usd_l, "$#,##0.00"),
                (7, opt_idr_l, "#,##0"),
                (8, opt_usd_l, "$#,##0.00"),
            ]:
                fc = ws_exec.cell(
                    row=r,
                    column=c_i,
                    value=f"=SUMIF({wp_range},C{r},'BOQ Calculation'!${src_l}${first_data_row}:${src_l}${last_data_row})" if items else 0,
                )
                fc.border = border
                fc.number_format = fmt

    prelim_tot_row = sum_tbl_hdr + 4
    ws_exec.cell(row=prelim_tot_row, column=2, value="PRELIMINARIES SUBTOTAL (1+2+3)").font = bold_font
    ws_exec.cell(row=prelim_tot_row, column=4, value=f"=SUM(D{sum_tbl_hdr+1}:D{prelim_tot_row-1})").font = bold_font
    if not cost_restricted:
        for c_i, fmt in [(5, "#,##0"), (6, "$#,##0.00"), (7, "#,##0"), (8, "$#,##0.00")]:
            col_l = get_column_letter(c_i)
            tc = ws_exec.cell(row=prelim_tot_row, column=c_i, value=f"=SUM({col_l}{sum_tbl_hdr+1}:{col_l}{prelim_tot_row-1})")
            tc.font = bold_font
            tc.fill = blue_output
            tc.border = border
            tc.number_format = fmt

        perm_row = prelim_tot_row + 1
        ws_exec.cell(row=perm_row, column=1, value="4").border = border
        ws_exec.cell(row=perm_row, column=2, value="PERMANENT WORKS BOQ").border = border
        ws_exec.cell(row=perm_row, column=3, value="Non-Prelim").border = border
        ws_exec.cell(row=perm_row, column=4, value=f"=COUNTIF({wp_range},\"<>Prelim:*\")" if items else 0).border = border
        for c_i, src_l, fmt in [
            (5, cost_idr_l, "#,##0"),
            (6, cost_usd_l, "$#,##0.00"),
            (7, opt_idr_l, "#,##0"),
            (8, opt_usd_l, "$#,##0.00"),
        ]:
            pc = ws_exec.cell(
                row=perm_row,
                column=c_i,
                value=f"=SUMIF({wp_range},\"<>Prelim:*\",'BOQ Calculation'!${src_l}${first_data_row}:${src_l}${last_data_row})" if (items and src_l) else 0,
            )
            pc.border = border
            pc.number_format = fmt

        grand_row = perm_row + 1
        ws_exec.cell(row=grand_row, column=2, value="GRAND TOTAL (PRELIM + BOQ)").font = bold_font
        ws_exec.cell(row=grand_row, column=4, value=f"=D{prelim_tot_row}+D{perm_row}").font = bold_font
        for c_i, fmt in [(5, "#,##0"), (6, "$#,##0.00"), (7, "#,##0"), (8, "$#,##0.00")]:
            col_l = get_column_letter(c_i)
            gc = ws_exec.cell(row=grand_row, column=c_i, value=f"={col_l}{prelim_tot_row}+{col_l}{perm_row}")
            gc.font = bold_font
            gc.fill = accent
            gc.border = border
            gc.number_format = fmt

        # Target Prelim & Cost Down block
        if proj_val_cell:
            t_r = grand_row + 2
            ws_exec.cell(row=t_r, column=2, value="Target Prelim (% x Project Value)").font = bold_font
            tp_idr = ws_exec.cell(row=t_r, column=5, value=f"=({target_pct_cell}/100)*{proj_val_cell}")
            tp_idr.number_format = "#,##0"
            tp_idr.fill = blue_output
            tp_idr.border = border
            tp_usd = ws_exec.cell(row=t_r, column=6, value=f"=IFERROR(E{t_r}/{fx_usd_cell},0)")
            tp_usd.number_format = "$#,##0.00"
            tp_usd.fill = blue_output
            tp_usd.border = border

            cd_r = t_r + 1
            ws_exec.cell(row=cd_r, column=2, value="Cost Down Target (Target - Primary Prelim)").font = bold_font
            cd_idr = ws_exec.cell(row=cd_r, column=5, value=f"=E{t_r}-E{prelim_tot_row}")
            cd_idr.number_format = "#,##0"
            cd_idr.fill = accent
            cd_idr.border = border
            cd_usd = ws_exec.cell(row=cd_r, column=6, value=f"=F{t_r}-F{prelim_tot_row}")
            cd_usd.number_format = "$#,##0.00"
            cd_usd.fill = accent
            cd_usd.border = border

    # Active 01_OUTLINE Rules & T&E Section Breakdown (A-1..A-17, C-1..C-7, B-1..B-10)
    rule_row = grand_row + 5 if (not cost_restricted and proj_val_cell) else prelim_tot_row + 3
    ws_exec.cell(row=rule_row, column=1, value="ACTIVE RULES & SECTION BREAKDOWN").font = bold_font
    rule_rows = [
        ("Tender Type", str(outline.get("tender_type") or "build_only")),
        ("Budget Category", str(outline.get("budget_category") or "minimum")),
        ("Power Supply Option", f"{str(outline.get('power_supply_option') or 'pln').upper()} (Opt 1=PLN / Opt 2=Genset)"),
    ]
    for off, (rlbl, rval) in enumerate(rule_rows, start=1):
        rr = rule_row + off
        ws_exec.cell(row=rr, column=2, value=rlbl).border = border
        rc = ws_exec.cell(row=rr, column=3, value=rval)
        rc.fill = orange_select
        rc.border = border

    sec_hdr_row = rule_row + len(rule_rows) + 2
    sec_headers = ["Section", "T&E Section Name", "Work Package", "Items"]
    if not cost_restricted:
        sec_headers.extend(["Primary (IDR)", "Primary (USD)", "Optimized (IDR)", "Optimized (USD)"])
    for c_i, h in enumerate(sec_headers, start=1):
        cell = ws_exec.cell(row=sec_hdr_row, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border

    te_sections = [
        ("A-1", "Survey & Marking", "Prelim: Temp. Works"),
        ("A-2", "Examination & Study (Material Tests)", "Prelim: Temp. Works"),
        ("A-3", "Temporary Fence & Gates", "Prelim: Temp. Works"),
        ("A-4", "Temporary Building & Containers", "Prelim: Temp. Works"),
        ("A-5", "Temporary Access & Yard", "Prelim: Temp. Works"),
        ("A-6", "Scaffolding (Fix & Mobile)", "Prelim: Temp. Works"),
        ("A-7", "Machinery & Cranes", "Prelim: Temp. Works"),
        ("A-8", "Consumable Tools & PPE", "Prelim: Temp. Works"),
        ("A-9", "Power Supply & Fuel", "Prelim: Temp. Works"),
        ("A-10", "Water Supply & Plumbing", "Prelim: Temp. Works"),
        ("A-11", "Curing", "Prelim: Temp. Works"),
        ("A-12", "Cleaning", "Prelim: Temp. Works"),
        ("A-13", "Temporary Transportation", "Prelim: Temp. Works"),
        ("A-14", "Sewage & Drainage", "Prelim: Temp. Works"),
        ("A-15", "Drawing & As-Built Documents", "Prelim: Temp. Works"),
        ("A-16", "Miscellaneous Temporary Works", "Prelim: Temp. Works"),
        ("A-17", "Temp. Support for Construction Method", "Prelim: Temp. Works"),
        ("C-1", "Bedeng Land Rent", "Prelim: Worker's Facility"),
        ("C-2", "Bedeng Fence", "Prelim: Worker's Facility"),
        ("C-3", "Worker Temporary Building", "Prelim: Worker's Facility"),
        ("C-4", "Worker Transportation", "Prelim: Worker's Facility"),
        ("C-5", "Worker Consumable Tools / PPE", "Prelim: Worker's Facility"),
        ("C-6", "Worker Facility Cleaning", "Prelim: Worker's Facility"),
        ("C-7", "Worker Facility Sewage & Drainage", "Prelim: Worker's Facility"),
        ("B-1", "Salaries, Allowances, Daily Worker & Expat", "Prelim: Site Expenses"),
        ("B-2", "Land House & Rent", "Prelim: Site Expenses"),
        ("B-3", "IT Expenses", "Prelim: Site Expenses"),
        ("B-4", "Stationery Expenses", "Prelim: Site Expenses"),
        ("B-5", "Safety & Labour Control", "Prelim: Site Expenses"),
        ("B-6", "Repair Expenses", "Prelim: Site Expenses"),
        ("B-7", "Insurance & Bond Expenses", "Prelim: Site Expenses"),
        ("B-8", "Legal & Welfare Expenses", "Prelim: Site Expenses"),
        ("B-9", "Security", "Prelim: Site Expenses"),
        ("B-10", "Meeting Expenses & Miscellaneous", "Prelim: Site Expenses"),
    ]
    sec_range = f"'BOQ Calculation'!$G${first_data_row}:$G${last_data_row}"
    for off, (sc_code, sc_lbl, sc_wp) in enumerate(te_sections):
        r = sec_hdr_row + 1 + off
        ws_exec.cell(row=r, column=1, value=sc_code).border = border
        ws_exec.cell(row=r, column=2, value=sc_lbl).border = border
        ws_exec.cell(row=r, column=3, value=sc_wp).border = border
        ws_exec.cell(row=r, column=4, value=f"=COUNTIF({sec_range},A{r})" if items else 0).border = border
        if not cost_restricted and cost_idr_l and cost_usd_l and opt_idr_l and opt_usd_l:
            for c_i, src_l, fmt in [
                (5, cost_idr_l, "#,##0"),
                (6, cost_usd_l, "$#,##0.00"),
                (7, opt_idr_l, "#,##0"),
                (8, opt_usd_l, "$#,##0.00"),
            ]:
                fc = ws_exec.cell(
                    row=r,
                    column=c_i,
                    value=f"=SUMIF({sec_range},A{r},'BOQ Calculation'!${src_l}${first_data_row}:${src_l}${last_data_row})" if items else 0,
                )
                fc.border = border
                fc.number_format = fmt

    for col_i, w in [(1, 8), (2, 34), (3, 24), (4, 10), (5, 20), (6, 18), (7, 20), (8, 18)]:
        ws_exec.column_dimensions[get_column_letter(col_i)].width = w

    # ------------------------------------------------------------------
    # Sheet 4: Work Package Summary
    # ------------------------------------------------------------------
    ws_sum = wb.create_sheet("Work Package Summary")
    ws_sum["A1"] = sanitize_spreadsheet_cell(f"BOQ Summary by Work Package — {project_title}")
    ws_sum["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")

    sum_headers = ["Work Package", "Line Items"]
    if not cost_restricted:
        sum_headers.extend(["BOQ Total (USD)", "Share (%)", "Parametric Benchmark (USD)", "Variance (%)", "BOQ Total (IDR)", "Optimized (USD)"])
    for col_idx, h in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=3, column=col_idx, value=h)
        c.fill = navy
        c.font = header_font
        c.border = border

    wp_rows = list(boq_summary.get("work_package_breakdown") or [])
    tot_r = 4 + len(wp_rows)
    for idx, wp in enumerate(wp_rows, start=4):
        wp_name = str(wp.get("work_package") or "")
        ws_sum.cell(row=idx, column=1, value=sanitize_spreadsheet_cell(wp_name)).border = border
        cnt_formula = f"=COUNTIF({wp_range},A{idx})" if items else 0
        c_cnt = ws_sum.cell(row=idx, column=2, value=cnt_formula)
        c_cnt.border = border

        if not cost_restricted:
            cost_formula = (
                f"=SUMIF({wp_range},A{idx},'BOQ Calculation'!${cost_usd_l}${first_data_row}:${cost_usd_l}${last_data_row})"
                if (items and cost_usd_l)
                else 0.0
            )
            c_cost = ws_sum.cell(row=idx, column=3, value=cost_formula)
            c_cost.number_format = "$#,##0.00"
            c_cost.border = border

            c_share = ws_sum.cell(row=idx, column=4, value=f"=IF($C${tot_r}>0,C{idx}/$C${tot_r}*100,0)")
            c_share.number_format = "0.00"
            c_share.border = border

            param_val = wp.get("parametric_cost_usd")
            c_param = ws_sum.cell(row=idx, column=5, value=float(param_val) if param_val is not None else None)
            c_param.number_format = "$#,##0.00"
            c_param.border = border

            c_var = ws_sum.cell(row=idx, column=6, value=f'=IF(AND(E{idx}>0,B{idx}>0),(C{idx}-E{idx})/E{idx}*100,"")')
            c_var.number_format = "0.00"
            c_var.border = border

            idr_fml = (
                f"=SUMIF({wp_range},A{idx},'BOQ Calculation'!${cost_idr_l}${first_data_row}:${cost_idr_l}${last_data_row})"
                if (items and cost_idr_l)
                else 0.0
            )
            c_idr = ws_sum.cell(row=idx, column=7, value=idr_fml)
            c_idr.number_format = "#,##0"
            c_idr.border = border

            opt_fml = (
                f"=SUMIF({wp_range},A{idx},'BOQ Calculation'!${opt_usd_l}${first_data_row}:${opt_usd_l}${last_data_row})"
                if (items and opt_usd_l)
                else 0.0
            )
            c_opt = ws_sum.cell(row=idx, column=8, value=opt_fml)
            c_opt.number_format = "$#,##0.00"
            c_opt.border = border

    ws_sum.cell(row=tot_r, column=1, value="TOTAL").font = bold_font
    ws_sum.cell(row=tot_r, column=2, value=f"=SUM(B4:B{tot_r-1})" if wp_rows else 0).font = bold_font
    if not cost_restricted and wp_rows:
        for c_i, fmt in [(3, "$#,##0.00"), (5, "$#,##0.00"), (7, "#,##0"), (8, "$#,##0.00")]:
            col_l = get_column_letter(c_i)
            tc = ws_sum.cell(row=tot_r, column=c_i, value=f"=SUM({col_l}4:{col_l}{tot_r-1})")
            tc.font = bold_font
            tc.fill = accent if c_i in (3, 7) else blue_output
            tc.number_format = fmt

    for col_idx in range(1, len(sum_headers) + 1):
        ws_sum.column_dimensions[get_column_letter(col_idx)].width = 24 if col_idx == 1 else 19

    # ------------------------------------------------------------------
    # Sheet 5: Monthly Schedule Matrix (Time-Phased IF(AND(...)) Pattern)
    # ------------------------------------------------------------------
    ws_mat = wb.create_sheet("Monthly Schedule Matrix")
    ws_mat["A1"] = sanitize_spreadsheet_cell(f"Time-Phased Monthly Distribution — {project_title}")
    ws_mat["A1"].font = Font(name="Calibri", size=13, bold=True, color="0F2942")
    n_months = max(1, min(60, int(math.ceil(float(outline.get("duration_months") or 18.0)))))

    mat_hdrs = ["Item Code", "Section", "Description", "Start Mth", "End Mth", "Active Units", "Peak", "Total"] + [f"M{m}" for m in range(1, n_months + 1)]
    for c_i, h in enumerate(mat_hdrs, start=1):
        cell = ws_mat.cell(row=3, column=c_i, value=h)
        cell.fill = navy
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center")

    first_m_col = 9
    last_m_col = first_m_col + n_months - 1
    first_m_l = get_column_letter(first_m_col)
    last_m_l = get_column_letter(last_m_col)

    for idx, it in enumerate(scheduled_items, start=4):
        it_alloc = it.get("monthly_allocations") or {}
        has_alloc = len(it_alloc) > 0
        ws_mat.cell(row=idx, column=1, value=sanitize_spreadsheet_cell(it.get("item_code"))).border = border
        ws_mat.cell(row=idx, column=2, value=sanitize_spreadsheet_cell(it.get("section_code") or "")).border = border
        ws_mat.cell(row=idx, column=3, value=sanitize_spreadsheet_cell(it.get("description"))).border = border
        s_val = it.get("schedule_start_month")
        e_val = it.get("schedule_end_month")
        if s_val is None and has_alloc:
            s_val = min(int(k) for k in it_alloc.keys())
        if e_val is None and has_alloc:
            e_val = max(int(k) for k in it_alloc.keys())
        sc = ws_mat.cell(row=idx, column=4, value=float(s_val or 1.0))
        sc.fill = yellow_input
        sc.border = border
        ec = ws_mat.cell(row=idx, column=5, value=float(e_val or 1.0))
        ec.fill = yellow_input
        ec.border = border
        inputs_d = it.get("inputs") or {}
        active_unit_val = float(inputs_d.get("unit_count") or inputs_d.get("headcount") or 1.0)
        uc = ws_mat.cell(row=idx, column=6, value=active_unit_val)
        uc.fill = yellow_input
        uc.border = border
        pk = ws_mat.cell(row=idx, column=7, value=f"=MAX({first_m_l}{idx}:{last_m_l}{idx})")
        pk.fill = blue_output
        pk.border = border
        tt = ws_mat.cell(row=idx, column=8, value=f"=SUM({first_m_l}{idx}:{last_m_l}{idx})")
        tt.fill = blue_output
        tt.border = border
        for m in range(1, n_months + 1):
            if has_alloc:
                val = float(it_alloc.get(str(m), 0.0))
                mc = ws_mat.cell(row=idx, column=first_m_col + m - 1, value=val)
                if val > 0:
                    mc.fill = yellow_input
            else:
                mc = ws_mat.cell(row=idx, column=first_m_col + m - 1, value=f"=IF(AND({m}>=$D{idx},{m}<=$E{idx}),$F{idx},0)")
            mc.border = border
            mc.number_format = "0.##"

    if not scheduled_items:
        ws_mat.cell(row=4, column=1, value="No items have schedule_start_month / schedule_end_month configured yet.")

    ws_mat.column_dimensions["A"].width = 14
    ws_mat.column_dimensions["B"].width = 10
    ws_mat.column_dimensions["C"].width = 30
    for c_i in range(4, 9):
        ws_mat.column_dimensions[get_column_letter(c_i)].width = 12
    for c_i in range(first_m_col, last_m_col + 1):
        ws_mat.column_dimensions[get_column_letter(c_i)].width = 6

    # Monthly total / cumulative % rows + S-curve chart (live formulas over the matrix grid)
    if scheduled_items:
        from openpyxl.chart import LineChart, Reference

        last_item_row = 4 + len(scheduled_items) - 1
        tot_row = last_item_row + 2
        cum_row = tot_row + 1
        pct_row = tot_row + 2
        ws_mat.cell(row=tot_row, column=1, value="Monthly Total (all items)").font = bold_font
        ws_mat.cell(row=cum_row, column=1, value="Cumulative").font = bold_font
        ws_mat.cell(row=pct_row, column=1, value="Cumulative %  (S-Curve)").font = bold_font
        for m in range(1, n_months + 1):
            col = first_m_col + m - 1
            cl = get_column_letter(col)
            ws_mat.cell(row=3, column=col).value = f"M{m}"
            t = ws_mat.cell(row=tot_row, column=col, value=f"=SUM({cl}4:{cl}{last_item_row})")
            t.fill = blue_output
            t.border = border
            t.number_format = "0.##"
            prev = f"+{get_column_letter(col - 1)}{cum_row}" if m > 1 else ""
            cc = ws_mat.cell(row=cum_row, column=col, value=f"={cl}{tot_row}{prev}")
            cc.fill = blue_output
            cc.border = border
            cc.number_format = "0.##"
            pc = ws_mat.cell(
                row=pct_row,
                column=col,
                value=f"=IFERROR({cl}{cum_row}/${last_m_l}${cum_row},0)",
            )
            pc.fill = blue_output
            pc.border = border
            pc.number_format = "0%"
        chart = LineChart()
        chart.title = "S-Curve — Cumulative Resource Loading"
        chart.y_axis.title = "Cumulative %"
        chart.x_axis.title = "Month"
        chart.y_axis.number_format = "0%"
        chart.height = 8
        chart.width = 22
        chart.add_data(
            Reference(ws_mat, min_col=first_m_col - 1, max_col=last_m_col, min_row=pct_row, max_row=pct_row),
            from_rows=True,
            titles_from_data=False,
        )
        chart.set_categories(Reference(ws_mat, min_col=first_m_col, max_col=last_m_col, min_row=3, max_row=3))
        ws_mat.add_chart(chart, f"A{pct_row + 3}")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_WEEKS_PER_MONTH = 4.3333
_EXCAVATION_RE = re.compile(
    r"excavat|earthwork|dewater|shor|piling|bored\s*pile|site\s*prep|mobiliz",
    re.IGNORECASE,
)


def _round_half_month(val: float) -> float:
    return round(val * 2.0) / 2.0


def _task_month_window(task: dict[str, Any]) -> tuple[float, float]:
    sw = max(1.0, float(task.get("start_week") or 1.0))
    dur_w = max(0.0, float(task.get("duration_weeks") or 0.0))
    ew = sw + max(0.0, dur_w - 1.0)
    start_m = max(1.0, _round_half_month(1.0 + (sw - 1.0) / _WEEKS_PER_MONTH))
    end_m = max(start_m, _round_half_month(1.0 + ew / _WEEKS_PER_MONTH))
    return start_m, end_m


def derive_outline_phases_from_tasks(
    tasks: list[dict[str, Any]],
    current_outline: dict[str, Any],
) -> dict[str, Any]:
    """Derive 01_OUTLINE phase start/end month windows and duration from Gantt ProjectTask rows.

    Preserves all non-schedule assumptions (GFA, FX rates, workers, target prelim %, project value).
    """
    updated = dict(current_outline or BOQOutlineParams().model_dump())
    if not tasks:
        return BOQOutlineParams(**updated).model_dump()

    active_tasks = [t for t in tasks if float(t.get("duration_weeks") or 0.0) > 0]
    pool = active_tasks if active_tasks else tasks

    max_end_week = max(
        max(1.0, float(t.get("start_week") or 1.0))
        + max(0.0, float(t.get("duration_weeks") or 0.0) - 1.0)
        for t in pool
    )
    updated["duration_months"] = max(1.0, float(math.ceil(max_end_week / _WEEKS_PER_MONTH)))

    def _window_for(group: list[dict[str, Any]]) -> tuple[float, float] | None:
        if not group:
            return None
        windows = [_task_month_window(t) for t in group]
        return min(w[0] for w in windows), max(w[1] for w in windows)

    sub_tasks = [t for t in pool if str(t.get("work_package") or "") == "Substructure"]
    exc_tasks = [t for t in sub_tasks if _EXCAVATION_RE.search(str(t.get("task_name") or ""))]
    sup_tasks = [t for t in pool if str(t.get("work_package") or "") == "Superstructure"]
    mep_tasks = [t for t in pool if str(t.get("work_package") or "") == "MEP"]
    fin_tasks = [
        t for t in pool if str(t.get("work_package") or "") in ("Finishing", "Façade")
    ]

    sub_win = _window_for(sub_tasks)
    if sub_win:
        updated["substructure_start_month"] = sub_win[0]
        updated["substructure_end_month"] = sub_win[1]

    exc_win = _window_for(exc_tasks)
    if exc_win:
        updated["excavation_start_month"] = exc_win[0]
        updated["excavation_end_month"] = exc_win[1]
    elif sub_win:
        mid = _round_half_month((sub_win[0] + sub_win[1]) / 2.0)
        updated["excavation_start_month"] = sub_win[0]
        updated["excavation_end_month"] = max(sub_win[0], mid)

    sup_win = _window_for(sup_tasks)
    if sup_win:
        updated["superstructure_start_month"] = sup_win[0]
        updated["superstructure_end_month"] = sup_win[1]

    mep_win = _window_for(mep_tasks)
    if mep_win:
        updated["mep_start_month"] = mep_win[0]
        updated["mep_end_month"] = mep_win[1]

    fin_win = _window_for(fin_tasks)
    if fin_win:
        updated["finishing_start_month"] = fin_win[0]
        updated["finishing_end_month"] = fin_win[1]

    return BOQOutlineParams(**updated).model_dump()


def sync_project_boq_from_tasks(
    db: Session,
    proj: ProjectRun,
    tasks: list[dict[str, Any]],
    *,
    updated_by_id: int | None = None,
) -> tuple[dict[str, Any], int]:
    """Update project 01_OUTLINE phase windows from Gantt tasks and recalculate existing BOQ rows."""
    current_outline = resolve_project_outline_params(proj)
    new_outline = derive_outline_phases_from_tasks(tasks, current_outline)
    proj.boq_params_json = json.dumps(new_outline)

    existing_rows = (
        db.query(BOQItem)
        .filter(BOQItem.project_id == proj.id)
        .order_by(BOQItem.sort_order.asc(), BOQItem.id.asc())
        .all()
    )
    if not existing_rows:
        return new_outline, 0

    item_inputs: list[BOQItemInput] = []
    for row in existing_rows:
        try:
            inputs_dict = json.loads(row.inputs_json or "{}")
        except ValueError:
            inputs_dict = {}
        try:
            trace_dict = json.loads(row.eval_trace_json or "{}")
        except ValueError:
            trace_dict = {}
        try:
            alloc_dict = json.loads(getattr(row, "monthly_allocations_json", "{}") or "{}")
        except ValueError:
            alloc_dict = {}
        rounding_val = trace_dict.get("rounding_mode")
        item_inputs.append(
            BOQItemInput(
                item_code=row.item_code,
                wbs_code=row.wbs_code,
                work_package=row.work_package,  # type: ignore[arg-type]
                section_code=row.section_code or "",
                description=row.description,
                formula_code=row.formula_code,
                expression_override=None if row.formula_code else row.formula_expression_snapshot,
                inputs=inputs_dict,
                manual_quantity=(
                    float(row.computed_quantity)
                    if not row.formula_code and not row.formula_expression_snapshot
                    else None
                ),
                unit=row.unit,
                rounding_mode=rounding_val if rounding_val else None,  # type: ignore[arg-type]
                currency=(row.currency or "USD").upper(),  # type: ignore[arg-type]
                unit_rate_native=float(row.unit_rate_native or 0.0),
                unit_rate_usd=float(row.unit_rate_usd or 0.0),
                opt_quantity=row.opt_quantity,
                schedule_start_month=row.schedule_start_month,
                schedule_end_month=row.schedule_end_month,
                monthly_allocations=alloc_dict if isinstance(alloc_dict, dict) else {},
                notes=row.notes or "",
            )
        )

    evaluated = evaluate_boq_batch(db, item_inputs, outline_params=new_outline)
    eval_by_code = {e["item_code"]: e for e in evaluated}
    next_ver = int(proj.boq_version or 0) + 1
    proj.boq_version = next_ver

    for row in existing_rows:
        ev = eval_by_code.get(row.item_code)
        if not ev:
            continue
        row.version = next_ver
        row.computed_quantity = ev["computed_quantity"]
        row.unit_rate_usd = ev["unit_rate_usd"]
        row.total_cost_usd = ev["total_cost_usd"]
        row.total_cost_idr = ev["total_cost_idr"]
        row.total_cost_opt_usd = ev["total_cost_opt_usd"]
        row.total_cost_opt_idr = ev["total_cost_opt_idr"]
        row.eval_status = ev["eval_status"]
        row.eval_error = ev["eval_error"]
        row.eval_trace_json = json.dumps(ev["eval_trace"])
        if updated_by_id is not None:
            row.updated_by_id = updated_by_id

    return new_outline, len(evaluated)
