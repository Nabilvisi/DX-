import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  Calculator,
  CalendarRange,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  Download,
  Layers,
  Lock,
  Play,
  Plus,
  RefreshCw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { FormulaLibraryDrawer } from "../components/FormulaLibraryDrawer";
import { MonthlyMatrixModal } from "../components/MonthlyMatrixModal";
import { PrivateRateLibraryDrawer } from "../components/PrivateRateLibraryDrawer";
import { Navbar } from "../components/Navbar";
import { useAuth } from "../context/AuthContext";
import type {
  BOQCurrencyType,
  BOQItemInput,
  BOQItemRow,
  BOQOutlineParams,
  BOQSummaryResponse,
  BOQWorkPackageType,
  FormulaTemplate,
  PrivateRateItem,
  ProjectDashboardResponse,
  ViewModeType,
} from "../types/planie";

const WORK_PACKAGES: BOQWorkPackageType[] = [
  "Substructure",
  "Superstructure",
  "Façade",
  "Finishing",
  "MEP",
  "Prelim: Temp. Works",
  "Prelim: Worker's Facility",
  "Prelim: Site Expenses",
];

const CURRENCIES: BOQCurrencyType[] = ["USD", "IDR", "JPY", "SGD", "EUR"];

const DEFAULT_OUTLINE_PARAMS: BOQOutlineParams = {
  reporting_currency: "USD",
  tender_type: "build_only",
  budget_category: "minimum",
  power_supply_option: "pln",
  gfa_sqm: 25000,
  site_area_sqm: 8000,
  footprint_sqm: 5000,
  floors: 12,
  duration_months: 18,
  precon_months: 3,
  excavation_start_month: 1,
  excavation_end_month: 3,
  substructure_start_month: 2.5,
  substructure_end_month: 5.5,
  superstructure_start_month: 5,
  superstructure_end_month: 12,
  mep_start_month: 8,
  mep_end_month: 17,
  finishing_start_month: 9,
  finishing_end_month: 18,
  workers_avg: 150,
  workers_peak: 350,
  facility_capacity_workers: 250,
  concrete_index_m3_per_m2: 0.25,
  rebar_kg_per_m3: 160,
  facility_tfa_sqm_per_worker: 2,
  facility_lt_offset_sqm: 100,
  target_prelim_pct: 12,
  project_value_idr: 0,
  budget_factor: 1,
  fx_usd_idr: 16000,
  fx_jpy_idr: 105,
  fx_sgd_idr: 11900,
  fx_eur_idr: 17500,
};

function phaseMonths(start: number, end: number): number {
  return end >= start ? Number((end - start + 1).toFixed(1)) : 0;
}

function extractExpressionVars(expr: string | null | undefined): string[] {
  if (!expr) return [];
  const reserved = new Set([
    "round",
    "roundup",
    "rounddown",
    "ceil",
    "floor",
    "min",
    "max",
    "clamp",
    "abs",
    "sqrt",
    "sum",
    "if_else",
    "iferror",
    "ref",
    "param",
    "pi",
    "and",
    "or",
    "not",
    "if",
    "else",
  ]);
  const withoutStrings = expr.replace(/(['"])(?:(?=(\\?))\2.)*?\1/g, " ");
  const matches = withoutStrings.match(/\b[a-zA-Z_][a-zA-Z0-9_]*\b/g) || [];
  return Array.from(new Set(matches.filter((m) => !reserved.has(m))));
}

function rowToInput(row: BOQItemRow): BOQItemInput {
  return {
    item_code: row.item_code,
    wbs_code: row.wbs_code,
    work_package: (WORK_PACKAGES.includes(row.work_package as BOQWorkPackageType)
      ? row.work_package
      : "Superstructure") as BOQWorkPackageType,
    section_code: row.section_code || "",
    description: row.description,
    formula_code: row.formula_code,
    expression_override: row.formula_code ? null : row.formula_expression,
    inputs: { ...(row.inputs || {}) },
    manual_quantity:
      !row.formula_code && !row.formula_expression ? row.computed_quantity : null,
    unit: row.unit,
    rounding_mode: null,
    currency: row.currency || "USD",
    unit_rate_native: row.unit_rate_native ?? row.unit_rate_usd ?? 0,
    unit_rate_usd: row.unit_rate_usd ?? 0,
    opt_quantity: row.opt_quantity ?? null,
    schedule_start_month: row.schedule_start_month ?? null,
    schedule_end_month: row.schedule_end_month ?? null,
    monthly_allocations: { ...(row.monthly_allocations || {}) },
    notes: row.notes || "",
  };
}

function formatMoney(val: number | null | undefined, currency: "USD" | "IDR"): string {
  if (val == null) return "—";
  if (currency === "IDR") {
    return `Rp ${Math.round(val).toLocaleString()}`;
  }
  return `$${val.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

function formatNativeRate(val: number, currency: BOQCurrencyType): string {
  if (currency === "IDR") return `Rp ${Math.round(val).toLocaleString()}`;
  if (currency === "JPY") return `¥${val.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
  if (currency === "EUR") return `€${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (currency === "SGD") return `S$${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return `$${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function buildStarterBoqInputs(): BOQItemInput[] {
  return [
    {
      item_code: "SUB-01",
      wbs_code: "1.1",
      work_package: "Substructure",
      section_code: "S-1",
      description: "Bored Pile Concrete Ø800mm K-350",
      formula_code: "QTY_CYLINDER_PILE",
      expression_override: null,
      inputs: { diameter_m: 0.8, depth_m: 24, count: 48, waste_pct: 5 },
      manual_quantity: null,
      unit: "m3",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 135,
      unit_rate_usd: 135,
      opt_quantity: null,
      schedule_start_month: 2,
      schedule_end_month: 5,
      notes: "Foundation bored piles (Synthetic placeholder rate)",
    },
    {
      item_code: "CON-01",
      wbs_code: "2.1",
      work_package: "Superstructure",
      section_code: "S-2",
      description: "Typical Floor Slab Concrete K-350",
      formula_code: "QTY_SLAB_VOLUME",
      expression_override: null,
      inputs: { area_m2: 1850, thickness_m: 0.16, count: 12, waste_pct: 3 },
      manual_quantity: null,
      unit: "m3",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 118,
      unit_rate_usd: 118,
      opt_quantity: null,
      schedule_start_month: 5,
      schedule_end_month: 12,
      notes: "12 typical floors (Synthetic placeholder rate)",
    },
    {
      item_code: "REB-01",
      wbs_code: "2.2",
      work_package: "Superstructure",
      section_code: "S-2",
      description: "Typical Slab Reinforcement Steel BJTS-420",
      formula_code: null,
      expression_override: 'ref("CON-01.qty") * rebar_kg_per_m3 * (1 + waste_pct / 100)',
      inputs: { rebar_kg_per_m3: 135, waste_pct: 4 },
      manual_quantity: null,
      unit: "kg",
      rounding_mode: "round_2",
      currency: "USD",
      unit_rate_native: 1.15,
      unit_rate_usd: 1.15,
      opt_quantity: null,
      schedule_start_month: 5,
      schedule_end_month: 12,
      notes: "Linked dynamically to CON-01 (Synthetic placeholder rate)",
    },
    {
      item_code: "FRM-01",
      wbs_code: "2.3",
      work_package: "Superstructure",
      section_code: "S-2",
      description: "Main Beam Formwork Contact Area",
      formula_code: "QTY_FORMWORK_BEAM_COL",
      expression_override: null,
      inputs: { length: 8.5, width: 0.4, height: 0.7, soffit_sides: 1, count: 120 },
      manual_quantity: null,
      unit: "m2",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 24,
      unit_rate_usd: 24,
      opt_quantity: null,
      schedule_start_month: 5,
      schedule_end_month: 12,
      notes: "System formwork 4x reuse (Synthetic placeholder rate)",
    },
    {
      item_code: "FAC-01",
      wbs_code: "3.1",
      work_package: "Façade",
      section_code: "F-1",
      description: "Double-Glazed Curtain Wall System",
      formula_code: "QTY_WALL_NET_AREA",
      expression_override: null,
      inputs: { length: 140, height: 3.6, count: 12, opening_deduction_m2: 180, waste_pct: 3 },
      manual_quantity: null,
      unit: "m2",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 285,
      unit_rate_usd: 285,
      opt_quantity: null,
      schedule_start_month: 9,
      schedule_end_month: 16,
      notes: "Perimeter curtain wall (Synthetic placeholder rate)",
    },
    {
      item_code: "MEP-01",
      wbs_code: "5.1",
      work_package: "MEP",
      section_code: "M-1",
      description: "Chilled Water Riser & Main Distribution",
      formula_code: "QTY_LINEAR_RUN",
      expression_override: null,
      inputs: { run_length: 85, riser_drop: 42, count: 4, allowance_pct: 5 },
      manual_quantity: null,
      unit: "m",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 190,
      unit_rate_usd: 190,
      opt_quantity: null,
      schedule_start_month: 8,
      schedule_end_month: 17,
      notes: "Insulated steel piping (Synthetic placeholder rate)",
    },
  ];
}

function buildPrelimStarterPack(): BOQItemInput[] {
  return [
    {
      item_code: "A1-SURV",
      wbs_code: "A.1",
      work_package: "Prelim: Temp. Works",
      section_code: "A-1",
      description: "Survey & Setting Out Control",
      formula_code: null,
      expression_override: null,
      inputs: {},
      manual_quantity: 1,
      unit: "LS",
      rounding_mode: "round_0",
      currency: "IDR",
      unit_rate_native: 100000000,
      unit_rate_usd: 6250,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 4,
      notes: "Synthetic placeholder rate — replace with project quotation",
    },
    {
      item_code: "A2-CONC",
      wbs_code: "A.2.1",
      work_package: "Prelim: Temp. Works",
      section_code: "A-2",
      description: "Concrete Volume Index (from 01_OUTLINE GFA)",
      formula_code: "PRELIM_CONCRETE_INDEX",
      expression_override: null,
      inputs: { equiv_thickness_m: 0.3 },
      manual_quantity: null,
      unit: "m3",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 0,
      unit_rate_usd: 0,
      opt_quantity: null,
      schedule_start_month: null,
      schedule_end_month: null,
      notes: "Index driver only — feeds material testing lots",
    },
    {
      item_code: "A2-TEST",
      wbs_code: "A.2.2",
      work_package: "Prelim: Temp. Works",
      section_code: "A-2",
      description: "Concrete Cylinder Testing Sets",
      formula_code: null,
      expression_override: 'if_else(included_in_direct == 1, 0, roundup(ref("A2-CONC.qty") / lot_interval, 0) * samples_per_lot)',
      inputs: { included_in_direct: 0, lot_interval: 50, samples_per_lot: 3 },
      manual_quantity: null,
      unit: "set",
      rounding_mode: "roundup_0",
      currency: "IDR",
      unit_rate_native: 100000,
      unit_rate_usd: 6.25,
      opt_quantity: null,
      schedule_start_month: 2,
      schedule_end_month: 12,
      notes: "Derived from A2-CONC | Synthetic placeholder rate",
    },
    {
      item_code: "A3-FENCE",
      wbs_code: "A.3",
      work_package: "Prelim: Temp. Works",
      section_code: "A-3",
      description: "Temporary Site Perimeter Fence",
      formula_code: "PRELIM_SITE_FENCE",
      expression_override: null,
      inputs: { site_length_m: 100, site_width_m: 80, gate_openings_m: 12 },
      manual_quantity: null,
      unit: "m",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 500000,
      unit_rate_usd: 31.25,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 1,
      notes: "Synthetic placeholder rate",
    },
    {
      item_code: "A4-CONT",
      wbs_code: "A.4",
      work_package: "Prelim: Temp. Works",
      section_code: "A-4",
      description: "Site Office Container (Buy / Rent Dropdown)",
      formula_code: "PRELIM_CONTAINER_BUY_RENT",
      expression_override: null,
      inputs: { proc_mode: 1, unit_count: 4, active_months: 16, buyback_ratio: 0.5 },
      manual_quantity: null,
      unit: "unit.month",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 1000000,
      unit_rate_usd: 62.5,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 16,
      notes: "Synthetic placeholder rate — toggle proc_mode dropdown",
    },
    {
      item_code: "A6-SCAF",
      wbs_code: "A.6",
      work_package: "Prelim: Temp. Works",
      section_code: "A-6",
      description: "Exterior Fixed Scaffolding (Area x Superstructure Mths)",
      formula_code: "PRELIM_SCAFFOLD_AREA_MTH",
      expression_override: null,
      inputs: { perimeter_m: 120, height_m: 40, elevation_coverage: 1.0 },
      manual_quantity: null,
      unit: "m2.month",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 10000,
      unit_rate_usd: 0.625,
      opt_quantity: null,
      schedule_start_month: 5,
      schedule_end_month: 12,
      notes: "Linked to 01_OUTLINE superstructure_months | Synthetic placeholder rate",
    },
    {
      item_code: "A7-EQP",
      wbs_code: "A.7",
      work_package: "Prelim: Temp. Works",
      section_code: "A-7",
      description: "Tower Crane / Hoist Utilization",
      formula_code: "PRELIM_EQUIP_UNIT_MONTH",
      expression_override: null,
      inputs: { unit_count: 2, active_months: 12 },
      manual_quantity: null,
      unit: "unit.month",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 10000,
      unit_rate_usd: 10000,
      opt_quantity: null,
      schedule_start_month: 4,
      schedule_end_month: 15,
      notes: "Synthetic placeholder rate",
    },
    {
      item_code: "A9-FUEL",
      wbs_code: "A.9.1",
      work_package: "Prelim: Temp. Works",
      section_code: "A-9",
      description: "Equipment Fuel Consumption (from A7-EQP)",
      formula_code: null,
      expression_override: 'roundup(ref("A7-EQP.qty") * liters_per_hr * hrs_per_day * workdays_per_month, 0)',
      inputs: { liters_per_hr: 10, hrs_per_day: 8, workdays_per_month: 26 },
      manual_quantity: null,
      unit: "liter",
      rounding_mode: "roundup_0",
      currency: "IDR",
      unit_rate_native: 10000,
      unit_rate_usd: 0.625,
      opt_quantity: null,
      schedule_start_month: 4,
      schedule_end_month: 15,
      notes: "Derived from A7-EQP | Synthetic placeholder rate",
    },
    {
      item_code: "A9-PWR",
      wbs_code: "A.9.2",
      work_package: "Prelim: Temp. Works",
      section_code: "A-9",
      description: "Temporary Power Consumption (Site + Office)",
      formula_code: "PRELIM_POWER_KWH",
      expression_override: null,
      inputs: {
        connected_kw: 120,
        load_factor: 0.6,
        hrs_per_day: 10,
        days_per_month: 26,
        office_kwh_per_worker: 20,
      },
      manual_quantity: null,
      unit: "kWh",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 2000,
      unit_rate_usd: 0.125,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 18,
      notes: "Linked to workers_avg & duration_months | Synthetic placeholder rate",
    },
    {
      item_code: "A10-PLMB",
      wbs_code: "A.10",
      work_package: "Prelim: Temp. Works",
      section_code: "A-10",
      description: "Water Plumbing Accessories Allowance (20% of Pipe)",
      formula_code: "PRELIM_PLUMBING_ACCESSORIES",
      expression_override: null,
      inputs: { pipe_subtotal: 50000000, allowance_pct: 20 },
      manual_quantity: null,
      unit: "LS",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 0,
      unit_rate_usd: 0,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 18,
      notes: "Cost formula with IFERROR | Synthetic placeholder input",
    },
    {
      item_code: "C3-CAMP",
      wbs_code: "C.3",
      work_package: "Prelim: Worker's Facility",
      section_code: "C-3",
      description: "Worker Accommodation (Bedeng) Floor Area",
      formula_code: "PRELIM_WORKERS_FACILITY_SQM",
      expression_override: null,
      inputs: { sqm_per_worker: 2, common_facility_sqm: 100 },
      manual_quantity: null,
      unit: "m2",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 1000000,
      unit_rate_usd: 62.5,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 18,
      notes: "Linked to 01_OUTLINE facility_capacity_workers | Synthetic placeholder rate",
    },
    {
      item_code: "B1-STF",
      wbs_code: "B.1",
      work_package: "Prelim: Site Expenses",
      section_code: "B-1",
      description: "Site Management Staff (Primary vs Optimized)",
      formula_code: "PRELIM_STAFF_MANMONTH",
      expression_override: null,
      inputs: { headcount: 10, active_months: 18, precon_lead_months: 2, effective_rate: 1.0 },
      manual_quantity: null,
      unit: "man.month",
      rounding_mode: null,
      currency: "IDR",
      unit_rate_native: 10000000,
      unit_rate_usd: 625,
      opt_quantity: 160,
      schedule_start_month: 1,
      schedule_end_month: 18,
      notes: "Optimized qty compares reduced staffing | Synthetic placeholder rate",
    },
    {
      item_code: "B3-IT",
      wbs_code: "B.3",
      work_package: "Prelim: Site Expenses",
      section_code: "B-3",
      description: "Site IT Workstations & Licenses",
      formula_code: "PRELIM_IT_WORKSTATIONS",
      expression_override: null,
      inputs: { staff_headcount: 10, devices_per_staff: 1 },
      manual_quantity: null,
      unit: "unit.month",
      rounding_mode: null,
      currency: "JPY",
      unit_rate_native: 10000,
      unit_rate_usd: 65.625,
      opt_quantity: null,
      schedule_start_month: 1,
      schedule_end_month: 18,
      notes: "Multi-currency JPY demo | Synthetic placeholder rate",
    },
  ];
}

export const BoqCalculationPage: React.FC = () => {
  const { projectId } = useParams<{ projectId: string }>();
  const [searchParams] = useSearchParams();
  const { user } = useAuth();

  const requestedMode = (searchParams.get("mode") as ViewModeType | null) || undefined;
  const effectiveMode =
    requestedMode && user?.allowed_modes.includes(requestedMode) ? requestedMode : undefined;

  const [dashboard, setDashboard] = useState<ProjectDashboardResponse | null>(null);
  const [formulas, setFormulas] = useState<FormulaTemplate[]>([]);
  const [summary, setSummary] = useState<BOQSummaryResponse | null>(null);
  const [outlineParams, setOutlineParams] = useState<BOQOutlineParams>(DEFAULT_OUTLINE_PARAMS);
  const [draftInputs, setDraftInputs] = useState<BOQItemInput[]>([]);
  const [selectedIndex, setSelectedIndex] = useState<number>(0);
  const [outlineOpen, setOutlineOpen] = useState<boolean>(false);

  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [wpFilter, setWpFilter] = useState<string>("All");
  const [searchQuery, setSearchQuery] = useState("");
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [ratesOpen, setRatesOpen] = useState(false);
  const [matrixOpen, setMatrixOpen] = useState(false);
  const [matrixFocusIdx, setMatrixFocusIdx] = useState<number | null>(null);
  const [syncingSchedule, setSyncingSchedule] = useState(false);

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(null), 4500);
  };

  const loadWorkspace = useCallback(async () => {
    if (!projectId) return;
    setLoading(true);
    try {
      const [dashRes, formulaRes, boqRes] = await Promise.all([
        api.getDashboard(projectId, effectiveMode),
        api.listFormulas(),
        api.getProjectBoq(projectId, effectiveMode),
      ]);
      setDashboard(dashRes);
      setFormulas(formulaRes);
      setSummary(boqRes);
      setOutlineParams(boqRes.outline_params || DEFAULT_OUTLINE_PARAMS);
      setDraftInputs(boqRes.items.map(rowToInput));
      setSelectedIndex(0);
      setDirty(false);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load BOQ Calculation workspace.");
    } finally {
      setLoading(false);
    }
  }, [projectId, effectiveMode]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace, user?.id, user?.role]);

  const formulaMap = useMemo(() => {
    const map: Record<string, FormulaTemplate> = {};
    for (const f of formulas) map[f.code] = f;
    return map;
  }, [formulas]);

  const costRestricted = Boolean(summary?.cost_restricted || dashboard?.cost_restricted);
  const canEdit = user?.role === "pm";
  const displayCur: "USD" | "IDR" = outlineParams.reporting_currency || "USD";

  const updateOutline = <K extends keyof BOQOutlineParams>(key: K, val: BOQOutlineParams[K]) => {
    setOutlineParams((prev) => ({ ...prev, [key]: val }));
    setDirty(true);
  };

  const runPreviewEvaluate = async (
    itemsToEval: BOQItemInput[],
    paramsToEval: BOQOutlineParams = outlineParams
  ) => {
    if (!projectId) return;
    setEvaluating(true);
    setError(null);
    try {
      const res = await api.evaluateProjectBoq(projectId, itemsToEval, effectiveMode, paramsToEval);
      setSummary(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed.");
    } finally {
      setEvaluating(false);
    }
  };

  const handleSaveBoq = async () => {
    if (!projectId || !summary) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await api.saveProjectBoq(
        projectId,
        draftInputs,
        summary.boq_version,
        effectiveMode,
        outlineParams
      );
      setSummary(saved);
      setOutlineParams(saved.outline_params || outlineParams);
      setDraftInputs(saved.items.map(rowToInput));
      setDirty(false);
      showToast(`Saved BOQ v${saved.boq_version} (${saved.item_count} line items recalculated).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save BOQ.");
    } finally {
      setSaving(false);
    }
  };

  const handleExportExcel = async () => {
    if (!projectId) return;
    setExporting(true);
    try {
      const { blob, filename } = await api.exportBoqExcel(projectId, effectiveMode);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Downloaded ${filename} (multi-sheet with live Excel formulas).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "BOQ Excel export failed.");
    } finally {
      setExporting(false);
    }
  };

  const handleLoadStarterSample = async () => {
    const sample = buildStarterBoqInputs();
    setDraftInputs(sample);
    setSelectedIndex(0);
    setDirty(true);
    await runPreviewEvaluate(sample, outlineParams);
    showToast("Loaded sample BOQ rows — click Save BOQ to persist.");
  };

  const handleLoadPrelimPack = async () => {
    const prelimPack = buildPrelimStarterPack();
    const nextParams: BOQOutlineParams = { ...outlineParams, reporting_currency: "IDR" };
    setOutlineParams(nextParams);
    setDraftInputs(prelimPack);
    setSelectedIndex(0);
    setOutlineOpen(true);
    setDirty(true);
    await runPreviewEvaluate(prelimPack, nextParams);
    showToast("Loaded Prelim (T&E) Pack with synthetic placeholder rates — click Save BOQ to persist.");
  };

  const handleSyncFromGantt = async () => {
    if (!projectId) return;
    setSyncingSchedule(true);
    setError(null);
    try {
      const synced = await api.syncBoqFromSchedule(projectId, effectiveMode);
      setSummary(synced);
      setOutlineParams(synced.outline_params || outlineParams);
      setDraftInputs(synced.items.map(rowToInput));
      setOutlineOpen(true);
      setDirty(false);
      showToast(
        `Synced 01_OUTLINE phases from Gantt (${synced.outline_params.duration_months} mo) and recalculated ${synced.item_count} item(s).`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to sync schedule from Gantt.");
    } finally {
      setSyncingSchedule(false);
    }
  };

  const applyPrivateRateToSelected = (rate: PrivateRateItem) => {
    if (!draftInputs[selectedIndex]) return;
    const curr = draftInputs[selectedIndex];
    updateRowAt(selectedIndex, {
      currency: rate.currency,
      unit_rate_native: rate.unit_rate_native,
      unit_rate_usd: rate.currency === "USD" ? rate.unit_rate_native : curr.unit_rate_usd,
      unit: rate.unit || curr.unit,
      section_code: rate.section_code || curr.section_code,
    });
    showToast(`Applied private rate ${rate.rate_code} to ${curr.item_code}.`);
  };

  const handleCloneOptimizedScenario = async () => {
    if (draftInputs.length === 0) return;
    const next = draftInputs.map((row) => {
      const ev = evaluatedByCode[row.item_code];
      const baseQty = ev ? ev.computed_quantity : row.manual_quantity ?? 0;
      if (row.opt_quantity != null || !row.work_package.startsWith("Prelim:") || baseQty <= 0) {
        return row;
      }
      return {
        ...row,
        opt_quantity: Number((baseQty * 0.9).toFixed(2)),
      };
    });
    setDraftInputs(next);
    setDirty(true);
    await runPreviewEvaluate(next, outlineParams);
    showToast("Applied -10% Optimized quantities to unset Preliminaries rows — click Save BOQ to persist.");
  };

  const updateRowAt = (idx: number, patch: Partial<BOQItemInput>) => {
    setDraftInputs((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
    setDirty(true);
  };

  const handleAddRow = () => {
    const nextNum = draftInputs.length + 1;
    const defaultTpl = formulas[0] || null;
    const initInputs: Record<string, number> = {};
    if (defaultTpl) {
      for (const v of defaultTpl.variables_schema) {
        initInputs[v.name] = v.default ?? 1;
      }
    }
    const newItem: BOQItemInput = {
      item_code: `BOQ-${String(nextNum).padStart(2, "0")}`,
      wbs_code: `1.${nextNum}`,
      work_package: "Superstructure",
      section_code: "",
      description: `New Work Item ${nextNum}`,
      formula_code: defaultTpl ? defaultTpl.code : null,
      expression_override: null,
      inputs: initInputs,
      manual_quantity: defaultTpl ? null : 1,
      unit: defaultTpl ? defaultTpl.output_unit : "m3",
      rounding_mode: null,
      currency: "USD",
      unit_rate_native: 0,
      unit_rate_usd: 0,
      opt_quantity: null,
      schedule_start_month: null,
      schedule_end_month: null,
      notes: "",
    };
    const next = [...draftInputs, newItem];
    setDraftInputs(next);
    setSelectedIndex(next.length - 1);
    setDirty(true);
  };

  const handleDuplicateRow = (idx: number) => {
    const src = draftInputs[idx];
    if (!src) return;
    const copy: BOQItemInput = {
      ...src,
      item_code: `${src.item_code}_COPY`,
      inputs: { ...src.inputs },
    };
    const next = [...draftInputs.slice(0, idx + 1), copy, ...draftInputs.slice(idx + 1)];
    setDraftInputs(next);
    setSelectedIndex(idx + 1);
    setDirty(true);
  };

  const handleDeleteRow = (idx: number) => {
    const next = draftInputs.filter((_, i) => i !== idx);
    setDraftInputs(next);
    setSelectedIndex((prev) => Math.max(0, Math.min(prev, next.length - 1)));
    setDirty(true);
  };

  const applyFormulaToSelected = (tpl: FormulaTemplate) => {
    if (!draftInputs[selectedIndex]) return;
    const curr = draftInputs[selectedIndex];
    const nextInputs: Record<string, number> = { ...curr.inputs };
    for (const v of tpl.variables_schema) {
      if (nextInputs[v.name] === undefined) {
        nextInputs[v.name] = v.default ?? 1;
      }
    }
    updateRowAt(selectedIndex, {
      formula_code: tpl.code,
      expression_override: null,
      manual_quantity: null,
      unit: tpl.output_unit,
      inputs: nextInputs,
    });
  };

  const evaluatedByCode = useMemo(() => {
    const map: Record<string, BOQItemRow> = {};
    for (const item of summary?.items || []) {
      map[item.item_code] = item;
    }
    return map;
  }, [summary]);

  const filteredIndexedRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return draftInputs
      .map((row, idx) => ({ row, idx }))
      .filter(({ row }) => {
        if (wpFilter !== "All" && row.work_package !== wpFilter) return false;
        if (!q) return true;
        return (
          row.item_code.toLowerCase().includes(q) ||
          row.wbs_code.toLowerCase().includes(q) ||
          (row.section_code || "").toLowerCase().includes(q) ||
          row.description.toLowerCase().includes(q) ||
          (row.formula_code || "").toLowerCase().includes(q)
        );
      });
  }, [draftInputs, wpFilter, searchQuery]);

  const selectedInput = draftInputs[selectedIndex] || null;
  const selectedEvaluated = selectedInput ? evaluatedByCode[selectedInput.item_code] : undefined;
  const selectedTemplate =
    selectedInput?.formula_code ? formulaMap[selectedInput.formula_code] : undefined;

  const totalBoqDisplay =
    displayCur === "IDR" ? summary?.total_boq_cost_idr : summary?.total_boq_cost_usd;
  const totalOptDisplay =
    displayCur === "IDR" ? summary?.total_optimized_cost_idr : summary?.total_optimized_cost_usd;
  const prelimDisplay =
    displayCur === "IDR" ? summary?.prelim_cost_idr : summary?.prelim_cost_usd;
  const targetPrelimDisplay =
    displayCur === "IDR" ? summary?.target_prelim_idr : summary?.target_prelim_usd;
  const costDownDisplay =
    displayCur === "IDR" ? summary?.cost_down_target_idr : summary?.cost_down_target_usd;

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F4F7FA]">
        <Navbar />
        <div className="max-w-7xl mx-auto p-10 text-center text-sm font-semibold text-slate-500">
          Loading BOQ &amp; Preliminaries Workspace...
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F4F7FA] flex flex-col">
      <Navbar />

      {/* Sub-Header Command Bar */}
      <div className="bg-blueprint-navy text-white border-b border-slate-800 px-4 sm:px-6 py-4">
        <div className="max-w-[1440px] mx-auto flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <Link
                to={`/projects/${projectId}/dashboard${effectiveMode ? `?mode=${effectiveMode}` : ""}`}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-white/10 hover:bg-white/20 text-xs font-semibold text-cyan-200 transition"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                Dashboard
              </Link>
              <div className="flex items-center gap-2">
                <Calculator className="w-5 h-5 text-cyan-300" />
                <h1 className="text-lg sm:text-xl font-extrabold tracking-tight">
                  {dashboard?.title || "Project"} — BOQ &amp; Preliminaries (T&amp;E)
                </h1>
              </div>
              <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-white/10 border border-white/15 text-cyan-200">
                BOQ v{summary?.boq_version ?? 0}
              </span>
              {dirty && (
                <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-200 border border-amber-400/40">
                  Unsaved Changes
                </span>
              )}
              {costRestricted && (
                <span className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-0.5 rounded-full bg-blue-500/20 text-blue-200 border border-blue-400/40">
                  <Lock className="w-3 h-3" />
                  Quantity-Only (CM Mode)
                </span>
              )}
            </div>
            <p className="text-xs text-slate-300">
              Multi-currency Quantity Takeoff &amp; Preliminaries (T&amp;E) backed by 01_OUTLINE assumptions, AST Formula Library &amp; multi-sheet live Excel export
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Display Currency Toggle */}
            <div className="inline-flex rounded-lg overflow-hidden border border-white/20 bg-white/5 text-[11px] font-bold">
              {(["USD", "IDR"] as const).map((cur) => (
                <button
                  key={cur}
                  type="button"
                  onClick={() => updateOutline("reporting_currency", cur)}
                  className={`px-2.5 py-1.5 transition ${
                    displayCur === cur
                      ? "bg-amber-400 text-slate-950"
                      : "text-slate-200 hover:bg-white/10"
                  }`}
                >
                  {cur}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setLibraryOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/10 hover:bg-white/20 border border-white/15 text-xs font-bold text-white transition"
            >
              <BookOpen className="w-3.5 h-3.5 text-cyan-300" />
              <span>Formula Library ({formulas.length})</span>
            </button>

            {canEdit && !costRestricted && (
              <button
                type="button"
                onClick={() => setRatesOpen(true)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-xs font-bold text-amber-200 transition"
                title="PM-only private unit rate library (stored in server DB only)"
              >
                <Database className="w-3.5 h-3.5" />
                <span>Private Rates</span>
              </button>
            )}

            <button
              type="button"
              disabled={draftInputs.length === 0}
              onClick={() => {
                setMatrixFocusIdx(null);
                setMatrixOpen(true);
              }}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-sky-500/20 hover:bg-sky-500/30 border border-sky-400/40 text-xs font-bold text-sky-200 transition disabled:opacity-50"
              title="Open Monthly Schedule Matrix (M1..MN) editor"
            >
              <CalendarRange className="w-3.5 h-3.5" />
              <span>Monthly Matrix</span>
            </button>

            {canEdit && (
              <>
                <button
                  type="button"
                  onClick={handleLoadStarterSample}
                  disabled={evaluating}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 text-xs font-bold text-cyan-200 transition disabled:opacity-50"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Load Sample BOQ</span>
                </button>

                <button
                  type="button"
                  onClick={handleLoadPrelimPack}
                  disabled={evaluating}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-xs font-bold text-amber-200 transition disabled:opacity-50"
                >
                  <Layers className="w-3.5 h-3.5" />
                  <span>Load Prelim (T&amp;E) Pack</span>
                </button>

                <button
                  type="button"
                  onClick={() => runPreviewEvaluate(draftInputs, outlineParams)}
                  disabled={evaluating || draftInputs.length === 0}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-700 hover:bg-slate-600 border border-white/15 text-xs font-bold text-white transition disabled:opacity-50"
                >
                  <Play className="w-3.5 h-3.5 text-emerald-300" />
                  <span>{evaluating ? "Calculating..." : "Recalculate"}</span>
                </button>

                <button
                  type="button"
                  onClick={handleSaveBoq}
                  disabled={saving}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs font-extrabold transition shadow-sm disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  <span>{saving ? "Saving..." : "Save BOQ"}</span>
                </button>
              </>
            )}

            <button
              type="button"
              onClick={handleExportExcel}
              disabled={exporting}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition shadow-sm disabled:opacity-50"
              title="Export multi-sheet workbook (01_OUTLINE, 02_SUMMARY, BOQ Calculation, Work Package Summary, Monthly Schedule Matrix)"
            >
              <Download className="w-3.5 h-3.5" />
              <span>{exporting ? "Exporting..." : "Export Excel (.xlsx)"}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Main Content */}
      <main className="max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-5 space-y-4 flex-1">
        {error && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs font-semibold text-red-700 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Collapsible 01_OUTLINE Master Assumptions Panel */}
        <div className="bg-white rounded-xl border border-amber-200 shadow-sm overflow-hidden">
          <div
            role="button"
            tabIndex={0}
            aria-expanded={outlineOpen}
            onClick={() => setOutlineOpen((o) => !o)}
            onKeyDown={(e) => {
              if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                setOutlineOpen((o) => !o);
              }
            }}
            className="w-full px-4 py-2.5 bg-amber-50/70 hover:bg-amber-50 flex items-center justify-between text-left transition cursor-pointer"
          >
            <div className="flex flex-wrap items-center gap-2.5 text-xs">
              <SlidersHorizontal className="w-4 h-4 text-amber-700" />
              <span className="font-extrabold text-slate-900">01_OUTLINE Master Assumptions &amp; FX Rates</span>
              <span className="text-[11px] px-2 py-0.5 rounded bg-amber-200/70 text-amber-900 font-semibold">
                GFA {outlineParams.gfa_sqm.toLocaleString()} m²
              </span>
              <span className="text-[11px] px-2 py-0.5 rounded bg-sky-100 text-sky-900 font-semibold">
                {outlineParams.duration_months} mo
              </span>
              <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                1 USD = Rp {outlineParams.fx_usd_idr.toLocaleString()}
              </span>
              <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                1 JPY = Rp {outlineParams.fx_jpy_idr.toLocaleString()}
              </span>
              <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                Target Prelim {outlineParams.target_prelim_pct}%
              </span>
            </div>
            <div className="flex items-center gap-2">
              {canEdit && (
                <button
                  type="button"
                  disabled={syncingSchedule}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleSyncFromGantt();
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-sky-600 hover:bg-sky-700 text-white text-[11px] font-bold transition disabled:opacity-50"
                  title="Pull phase start/end months and total duration from Gantt ProjectTask schedule"
                >
                  <RefreshCw className={`w-3 h-3 ${syncingSchedule ? "animate-spin" : ""}`} />
                  <span>{syncingSchedule ? "Syncing..." : "Sync from Gantt"}</span>
                </button>
              )}
              {outlineOpen ? (
                <ChevronUp className="w-4 h-4 text-slate-500" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-500" />
              )}
            </div>
          </div>

          {outlineOpen && (
            <div className="p-4 border-t border-amber-200 space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
                {[
                  { label: "GFA (m2)", key: "gfa_sqm" as const },
                  { label: "Site Area (m2)", key: "site_area_sqm" as const },
                  { label: "Floors", key: "floors" as const },
                  { label: "Duration (mths)", key: "duration_months" as const },
                  { label: "Workers Avg", key: "workers_avg" as const },
                  { label: "Facility Cap", key: "facility_capacity_workers" as const },
                  { label: "Concrete Index (m3/m2)", key: "concrete_index_m3_per_m2" as const },
                  { label: "Rebar Ratio (kg/m3)", key: "rebar_kg_per_m3" as const },
                  { label: "Bedeng TFA / Worker", key: "facility_tfa_sqm_per_worker" as const },
                  { label: "Bedeng LT Offset", key: "facility_lt_offset_sqm" as const },
                  { label: "FX USD / IDR", key: "fx_usd_idr" as const },
                  { label: "FX JPY / IDR", key: "fx_jpy_idr" as const },
                  { label: "FX SGD / IDR", key: "fx_sgd_idr" as const },
                  { label: "FX EUR / IDR", key: "fx_eur_idr" as const },
                  { label: "Target Prelim (%)", key: "target_prelim_pct" as const },
                  { label: "Workers Peak", key: "workers_peak" as const },
                  ...(!costRestricted
                    ? [{ label: "Project Value (IDR)", key: "project_value_idr" as const }]
                    : []),
                ].map((f) => (
                  <div key={f.key}>
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
                      {f.label}
                    </label>
                    <input
                      type="number"
                      step="any"
                      disabled={!canEdit}
                      value={outlineParams[f.key] ?? 0}
                      onChange={(e) => updateOutline(f.key, Number(e.target.value))}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-amber-50/70 text-xs font-semibold tabular-nums disabled:bg-slate-50"
                    />
                  </div>
                ))}
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
                    Tender Type
                  </label>
                  <select
                    disabled={!canEdit}
                    value={outlineParams.tender_type ?? "build_only"}
                    onChange={(e) =>
                      updateOutline(
                        "tender_type",
                        e.target.value as BOQOutlineParams["tender_type"]
                      )
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-orange-300 bg-orange-50/70 text-xs font-semibold disabled:bg-slate-50"
                  >
                    <option value="build_only">Build Only</option>
                    <option value="design_and_build">Design &amp; Build</option>
                    <option value="other">Other</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
                    Budget Category
                  </label>
                  <select
                    disabled={!canEdit}
                    value={outlineParams.budget_category ?? "minimum"}
                    onChange={(e) =>
                      updateOutline(
                        "budget_category",
                        e.target.value as BOQOutlineParams["budget_category"]
                      )
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-orange-300 bg-orange-50/70 text-xs font-semibold disabled:bg-slate-50"
                  >
                    <option value="minimum">Minimum Budget</option>
                    <option value="average">Average (Cost Study)</option>
                    <option value="maximum">Maximum Budget</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
                    Power Option
                  </label>
                  <select
                    disabled={!canEdit}
                    value={outlineParams.power_supply_option ?? "pln"}
                    onChange={(e) =>
                      updateOutline(
                        "power_supply_option",
                        e.target.value as BOQOutlineParams["power_supply_option"]
                      )
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-orange-300 bg-orange-50/70 text-xs font-semibold disabled:bg-slate-50"
                  >
                    <option value="pln">Opt 1: PLN + Fuel</option>
                    <option value="genset">Opt 2: Genset + Fuel</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-5 gap-2.5 pt-2 border-t border-slate-100 text-xs">
                {(
                  [
                    ["Excavation", "excavation_start_month", "excavation_end_month"],
                    ["Substructure", "substructure_start_month", "substructure_end_month"],
                    ["Superstructure", "superstructure_start_month", "superstructure_end_month"],
                    ["MEP Works", "mep_start_month", "mep_end_month"],
                    ["Finishing", "finishing_start_month", "finishing_end_month"],
                  ] as const
                ).map(([lbl, sk, ek]) => (
                  <div key={lbl} className="p-2 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-slate-800">{lbl}</span>
                      <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-sky-100 text-sky-800">
                        {phaseMonths(outlineParams[sk], outlineParams[ek])} mo
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <input
                        type="number"
                        step="0.5"
                        disabled={!canEdit}
                        value={outlineParams[sk]}
                        onChange={(e) => updateOutline(sk, Number(e.target.value))}
                        className="w-full px-1.5 py-1 rounded border border-amber-300 bg-amber-50 text-[11px] tabular-nums"
                        title="Start Month"
                      />
                      <span className="text-slate-400">–</span>
                      <input
                        type="number"
                        step="0.5"
                        disabled={!canEdit}
                        value={outlineParams[ek]}
                        onChange={(e) => updateOutline(ek, Number(e.target.value))}
                        className="w-full px-1.5 py-1 rounded border border-amber-300 bg-amber-50 text-[11px] tabular-nums"
                        title="End Month"
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* KPI & Benchmark Comparison Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Line Items &amp; Status
            </div>
            <div className="mt-1 flex items-baseline gap-2 tabular-nums">
              <span className="text-2xl font-extrabold text-slate-900">
                {draftInputs.length}
              </span>
              {summary && summary.error_count > 0 ? (
                <span className="text-xs font-bold text-red-600">
                  {summary.error_count} formula error(s)
                </span>
              ) : (
                <span className="text-xs font-semibold text-emerald-600 inline-flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Validated
                </span>
              )}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Primary Total ({displayCur})
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900 tabular-nums">
              {costRestricted ? "Restricted" : formatMoney(totalBoqDisplay, displayCur)}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {costRestricted
                ? "Commercial costs hidden for CM role"
                : totalOptDisplay != null && totalBoqDisplay != null && totalOptDisplay !== totalBoqDisplay
                ? `Optimized: ${formatMoney(totalOptDisplay, displayCur)}`
                : "Multi-currency converted total"}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Preliminaries Subtotal ({displayCur})
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900 tabular-nums">
              {costRestricted ? "Restricted" : formatMoney(prelimDisplay, displayCur)}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {costRestricted
                ? "T&E + Facility + Site Expenses"
                : targetPrelimDisplay != null
                ? `Target (${outlineParams.target_prelim_pct}%): ${formatMoney(targetPrelimDisplay, displayCur)}`
                : "Set Project Value in 01_OUTLINE"}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              {prelimDisplay && prelimDisplay > 0 ? "Cost Down Headroom" : "Variance vs Benchmark"}
            </div>
            <div className="mt-1 flex items-baseline gap-2 tabular-nums">
              {costRestricted ? (
                <span className="text-2xl font-extrabold text-slate-400">—</span>
              ) : prelimDisplay && prelimDisplay > 0 && costDownDisplay != null ? (
                <span
                  className={`text-2xl font-extrabold ${
                    costDownDisplay >= 0 ? "text-emerald-600" : "text-red-600"
                  }`}
                >
                  {costDownDisplay >= 0 ? "+" : ""}
                  {formatMoney(costDownDisplay, displayCur)}
                </span>
              ) : (
                <span
                  className={`text-2xl font-extrabold ${
                    summary?.variance_pct == null
                      ? "text-slate-400"
                      : Math.abs(summary.variance_pct) <= 10
                      ? "text-emerald-600"
                      : "text-amber-600"
                  }`}
                >
                  {summary?.variance_pct == null
                    ? "—"
                    : `${summary.variance_pct > 0 ? "+" : ""}${summary.variance_pct}%`}
                </span>
              )}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {costRestricted
                ? "Engineering quantity view"
                : prelimDisplay && prelimDisplay > 0
                ? "Target Prelim minus Primary Prelim"
                : summary?.parametric_cost_usd != null
                ? `Parametric: $${summary.parametric_cost_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                : "Add priced rows to compare"}
            </div>
          </div>
        </div>

        {/* Work Package Rollup Pills */}
        <div className="bg-white rounded-xl border border-slate-200 p-3 shadow-sm flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setWpFilter("All")}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
              wpFilter === "All"
                ? "bg-[#0B1B3A] text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            All Packages ({draftInputs.length})
          </button>
          {(summary?.work_package_breakdown || []).map((wp) => {
            const active = wpFilter === wp.work_package;
            const wpCost = displayCur === "IDR" ? wp.total_cost_idr : wp.total_cost_usd;
            return (
              <button
                key={wp.work_package}
                type="button"
                onClick={() => setWpFilter(active ? "All" : wp.work_package)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition border ${
                  active
                    ? "bg-teal-600 text-white border-teal-600"
                    : wp.work_package.startsWith("Prelim:")
                    ? "bg-amber-50/70 text-amber-900 border-amber-200 hover:bg-amber-100"
                    : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
                }`}
              >
                <span>{wp.work_package}</span>
                <span className="ml-1.5 opacity-80 tabular-nums">({wp.item_count})</span>
                {!costRestricted && wpCost !== null && wpCost > 0 && (
                  <span className="ml-1.5 font-bold tabular-nums">
                    · {formatMoney(wpCost, displayCur)}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* Split Workspace: BOQ Grid + Selected Formula Inspector */}
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: BOQ Sheet Table */}
          <div className="xl:col-span-8 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50">
              <div className="relative flex-1 min-w-[200px]">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Filter item code, section, WBS, description, or formula..."
                  className="w-full pl-9 pr-3 py-1.5 rounded-lg border border-slate-300 bg-white text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
              {canEdit && (
                <button
                  type="button"
                  onClick={handleAddRow}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0B1B3A] hover:bg-slate-800 text-white text-xs font-bold transition"
                >
                  <Plus className="w-3.5 h-3.5 text-cyan-300" />
                  <span>Add Item</span>
                </button>
              )}
            </div>

            {draftInputs.length === 0 ? (
              <div className="p-10 text-center space-y-3">
                <Calculator className="w-10 h-10 text-slate-300 mx-auto" />
                <div className="text-sm font-bold text-slate-700">
                  No BOQ or Preliminaries rows yet
                </div>
                <p className="text-xs text-slate-500 max-w-md mx-auto">
                  Load the Prelim (T&amp;E) Pack to explore multi-currency A/B/C-series templates tied to 01_OUTLINE, or load the permanent BOQ sample.
                </p>
                {canEdit && (
                  <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
                    <button
                      type="button"
                      onClick={handleLoadPrelimPack}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-extrabold"
                    >
                      <Layers className="w-3.5 h-3.5" />
                      Load Prelim (T&amp;E) Pack
                    </button>
                    <button
                      type="button"
                      onClick={handleLoadStarterSample}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      Load Sample BOQ
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-100 border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                      <th className="py-2.5 px-3">Code</th>
                      <th className="py-2.5 px-2">Package</th>
                      <th className="py-2.5 px-3">Description &amp; Formula</th>
                      <th className="py-2.5 px-3 text-right">Quantity</th>
                      {!costRestricted && (
                        <>
                          <th className="py-2.5 px-3 text-right">Native Rate</th>
                          <th className="py-2.5 px-3 text-right">Total ({displayCur})</th>
                        </>
                      )}
                      <th className="py-2.5 px-2 text-center">Status</th>
                      {canEdit && <th className="py-2.5 px-2 text-right">Actions</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {filteredIndexedRows.map(({ row, idx }) => {
                      const ev = evaluatedByCode[row.item_code];
                      const isSelected = idx === selectedIndex;
                      const qtyDisplay = ev ? ev.computed_quantity : row.manual_quantity ?? 0;
                      const statusLabel = ev ? ev.eval_status : dirty ? "PENDING" : "OK";
                      const rowCur: BOQCurrencyType = row.currency || "USD";
                      const nativeRateVal = row.unit_rate_native ?? row.unit_rate_usd ?? 0;
                      const rowTotalDisplay =
                        displayCur === "IDR" ? ev?.total_cost_idr : ev?.total_cost_usd;

                      return (
                        <tr
                          key={`${row.item_code}-${idx}`}
                          onClick={() => setSelectedIndex(idx)}
                          className={`cursor-pointer transition ${
                            isSelected
                              ? "bg-teal-50/80 ring-1 ring-inset ring-teal-300"
                              : "hover:bg-slate-50"
                          }`}
                        >
                          <td className="py-2.5 px-3 align-top">
                            <div className="font-mono font-bold text-slate-900">
                              {row.item_code}
                            </div>
                            <div className="text-[10px] text-slate-400">
                              {row.section_code ? `${row.section_code} · ` : ""}WBS {row.wbs_code}
                            </div>
                          </td>
                          <td className="py-2.5 px-2 align-top">
                            <span
                              className={`inline-block px-2 py-0.5 rounded text-[10px] font-semibold ${
                                row.work_package.startsWith("Prelim:")
                                  ? "bg-amber-100 text-amber-900"
                                  : "bg-slate-100 text-slate-700"
                              }`}
                            >
                              {row.work_package}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 align-top max-w-[260px]">
                            <div className="font-semibold text-slate-900 truncate">
                              {row.description}
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1">
                              {row.formula_code ? (
                                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-cyan-50 text-cyan-800 border border-cyan-200">
                                  {row.formula_code}
                                </span>
                              ) : row.expression_override ? (
                                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-purple-50 text-purple-800 border border-purple-200">
                                  Custom Formula
                                </span>
                              ) : (
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                                  Manual Input
                                </span>
                              )}
                              {ev?.depends_on_codes && ev.depends_on_codes.length > 0 && (
                                <span className="text-[10px] text-slate-500">
                                  ← {ev.depends_on_codes.join(", ")}
                                </span>
                              )}
                              {row.opt_quantity != null && (
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold">
                                  Opt: {row.opt_quantity}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 px-3 align-top text-right tabular-nums">
                            <div className="font-extrabold text-slate-900">
                              {qtyDisplay.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                            </div>
                            <div className="text-[10px] text-slate-500">{row.unit || "unit"}</div>
                          </td>
                          {!costRestricted && (
                            <>
                              <td className="py-2.5 px-3 align-top text-right tabular-nums text-slate-700">
                                <div>{formatNativeRate(nativeRateVal, rowCur)}</div>
                                <div className="text-[10px] text-slate-400">{rowCur}</div>
                              </td>
                              <td className="py-2.5 px-3 align-top text-right tabular-nums font-bold text-slate-900">
                                {formatMoney(rowTotalDisplay ?? null, displayCur)}
                              </td>
                            </>
                          )}
                          <td className="py-2.5 px-2 align-top text-center">
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                statusLabel === "ERROR"
                                  ? "bg-red-100 text-red-700"
                                  : statusLabel === "MANUAL"
                                  ? "bg-slate-100 text-slate-600"
                                  : statusLabel === "PENDING"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-emerald-100 text-emerald-700"
                              }`}
                            >
                              {statusLabel}
                            </span>
                          </td>
                          {canEdit && (
                            <td
                              className="py-2.5 px-2 align-top text-right whitespace-nowrap"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <button
                                type="button"
                                onClick={() => handleDuplicateRow(idx)}
                                className="p-1 text-slate-400 hover:text-slate-700"
                                title="Duplicate row"
                              >
                                <Copy className="w-3.5 h-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteRow(idx)}
                                className="p-1 text-slate-400 hover:text-red-600"
                                title="Delete row"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Right: Selected Item Formula & Input Workbench */}
          <div className="xl:col-span-4 bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-4 sticky top-20">
            {!selectedInput ? (
              <div className="py-8 text-center text-xs text-slate-500">
                Select a row on the left to inspect or edit its formula parameters.
              </div>
            ) : (
              <>
                <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                      Item Calculation Inspector
                    </div>
                    <h3 className="text-sm font-extrabold text-slate-900">
                      {selectedInput.item_code} — {selectedInput.description}
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={() => setLibraryOpen(true)}
                    className="text-xs font-bold text-teal-700 hover:text-teal-800 underline"
                  >
                    Browse Formulas
                  </button>
                </div>

                {/* Metadata Fields */}
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Item Code
                    </label>
                    <input
                      type="text"
                      disabled={!canEdit}
                      value={selectedInput.item_code}
                      onChange={(e) => updateRowAt(selectedIndex, { item_code: e.target.value })}
                      className="w-full px-2 py-1.5 rounded-lg border border-slate-300 font-mono text-xs disabled:bg-slate-50"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Section
                    </label>
                    <input
                      type="text"
                      disabled={!canEdit}
                      placeholder="A-4 / B-1"
                      value={selectedInput.section_code || ""}
                      onChange={(e) => updateRowAt(selectedIndex, { section_code: e.target.value })}
                      className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs disabled:bg-slate-50"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      WBS Code
                    </label>
                    <input
                      type="text"
                      disabled={!canEdit}
                      value={selectedInput.wbs_code}
                      onChange={(e) => updateRowAt(selectedIndex, { wbs_code: e.target.value })}
                      className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs disabled:bg-slate-50"
                    />
                  </div>
                  <div className="col-span-3">
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Work Package
                    </label>
                    <select
                      disabled={!canEdit}
                      value={selectedInput.work_package}
                      onChange={(e) =>
                        updateRowAt(selectedIndex, {
                          work_package: e.target.value as BOQWorkPackageType,
                        })
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white disabled:bg-slate-50"
                    >
                      {WORK_PACKAGES.map((wp) => (
                        <option key={wp} value={wp}>
                          {wp}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="col-span-3">
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Description
                    </label>
                    <input
                      type="text"
                      disabled={!canEdit}
                      value={selectedInput.description}
                      onChange={(e) => updateRowAt(selectedIndex, { description: e.target.value })}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs disabled:bg-slate-50"
                    />
                  </div>
                </div>

                {/* Calculation Mode Selector */}
                <div className="space-y-2 pt-1 border-t border-slate-100">
                  <label className="block text-[10px] font-bold uppercase text-slate-500">
                    Calculation Method / Formula Template
                  </label>
                  <select
                    disabled={!canEdit}
                    value={
                      selectedInput.formula_code
                        ? `TPL:${selectedInput.formula_code}`
                        : selectedInput.expression_override !== null
                        ? "CUSTOM"
                        : "MANUAL"
                    }
                    onChange={(e) => {
                      const val = e.target.value;
                      if (val === "MANUAL") {
                        updateRowAt(selectedIndex, {
                          formula_code: null,
                          expression_override: null,
                          manual_quantity: selectedEvaluated?.computed_quantity ?? 1,
                        });
                      } else if (val === "CUSTOM") {
                        updateRowAt(selectedIndex, {
                          formula_code: null,
                          expression_override:
                            selectedTemplate?.expression || "length * width * height",
                          manual_quantity: null,
                        });
                      } else if (val.startsWith("TPL:")) {
                        const tpl = formulaMap[val.slice(4)];
                        if (tpl) applyFormulaToSelected(tpl);
                      }
                    }}
                    className="w-full px-2.5 py-2 rounded-lg border border-slate-300 text-xs font-semibold bg-white disabled:bg-slate-50"
                  >
                    <optgroup label="Formula Library Templates">
                      {formulas.map((f) => (
                        <option key={f.code} value={`TPL:${f.code}`}>
                          {f.code} — {f.name} ({f.output_unit})
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label="Other Methods">
                      <option value="CUSTOM">Custom Expression (Inline Formula)</option>
                      <option value="MANUAL">Manual Quantity / Lump Sum</option>
                    </optgroup>
                  </select>

                  {selectedInput.formula_code && selectedTemplate && (
                    <div className="px-3 py-2 rounded-lg bg-slate-900 text-cyan-200 font-mono text-[11px] overflow-x-auto">
                      = {selectedTemplate.expression}
                    </div>
                  )}

                  {!selectedInput.formula_code && selectedInput.expression_override !== null && (
                    <div className="space-y-1.5">
                      <textarea
                        rows={2}
                        disabled={!canEdit}
                        value={selectedInput.expression_override}
                        onChange={(e) =>
                          updateRowAt(selectedIndex, { expression_override: e.target.value })
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-purple-300 bg-purple-50/40 font-mono text-xs"
                        placeholder='e.g. roundup(param("gfa_sqm") * 0.25, -2)'
                      />
                      {canEdit && draftInputs.length > 1 && (
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="text-[10px] text-slate-500">Insert ref:</span>
                          {draftInputs
                            .filter((_, i) => i !== selectedIndex)
                            .slice(0, 5)
                            .map((other) => (
                              <button
                                key={other.item_code}
                                type="button"
                                onClick={() =>
                                  updateRowAt(selectedIndex, {
                                    expression_override: `${
                                      selectedInput.expression_override || ""
                                    } ref("${other.item_code}.qty")`.trim(),
                                  })
                                }
                                className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700"
                              >
                                {other.item_code}
                              </button>
                            ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Dynamic Variable Inputs or Manual Quantity */}
                <div className="space-y-2 pt-1 border-t border-slate-100">
                  {selectedInput.formula_code && selectedTemplate ? (
                    <>
                      <div className="text-[10px] font-bold uppercase text-slate-500">
                        Input Parameters
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        {selectedTemplate.variables_schema.map((v) => (
                          <div key={v.name} className={v.options ? "col-span-2" : ""}>
                            <label className="block text-[11px] font-semibold text-slate-700 mb-0.5">
                              {v.label}{" "}
                              {v.unit && <span className="text-slate-400">({v.unit})</span>}
                            </label>
                            {v.options && v.options.length > 0 ? (
                              <select
                                disabled={!canEdit}
                                value={selectedInput.inputs[v.name] ?? v.default ?? 0}
                                onChange={(e) =>
                                  updateRowAt(selectedIndex, {
                                    inputs: {
                                      ...selectedInput.inputs,
                                      [v.name]: Number(e.target.value),
                                    },
                                  })
                                }
                                className="w-full px-2.5 py-1.5 rounded-lg border border-orange-300 bg-orange-50/80 text-xs font-bold text-slate-900 disabled:bg-slate-50"
                              >
                                {v.options.map((opt) => (
                                  <option key={opt.label} value={opt.value}>
                                    {opt.label}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <input
                                type="number"
                                step="any"
                                disabled={!canEdit}
                                value={selectedInput.inputs[v.name] ?? v.default ?? 0}
                                onChange={(e) =>
                                  updateRowAt(selectedIndex, {
                                    inputs: {
                                      ...selectedInput.inputs,
                                      [v.name]: Number(e.target.value),
                                    },
                                  })
                                }
                                className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-amber-50/60 text-xs font-semibold tabular-nums disabled:bg-slate-50"
                              />
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  ) : selectedInput.expression_override !== null ? (
                    <>
                      <div className="text-[10px] font-bold uppercase text-slate-500">
                        Detected Variables
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        {extractExpressionVars(selectedInput.expression_override).map((varName) => (
                          <div key={varName}>
                            <label className="block text-[11px] font-mono font-semibold text-slate-700 mb-0.5">
                              {varName}
                            </label>
                            <input
                              type="number"
                              step="any"
                              disabled={!canEdit}
                              value={selectedInput.inputs[varName] ?? 0}
                              onChange={(e) =>
                                updateRowAt(selectedIndex, {
                                  inputs: {
                                    ...selectedInput.inputs,
                                    [varName]: Number(e.target.value),
                                  },
                                })
                              }
                              className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-amber-50/60 text-xs font-semibold tabular-nums disabled:bg-slate-50"
                            />
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Manual Quantity
                      </label>
                      <input
                        type="number"
                        step="any"
                        disabled={!canEdit}
                        value={selectedInput.manual_quantity ?? 0}
                        onChange={(e) =>
                          updateRowAt(selectedIndex, { manual_quantity: Number(e.target.value) })
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-amber-50/60 text-xs font-bold tabular-nums"
                      />
                    </div>
                  )}

                  {/* Unit, Currency & Native Rate */}
                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Output Unit
                      </label>
                      <input
                        type="text"
                        disabled={!canEdit}
                        value={selectedInput.unit || ""}
                        onChange={(e) => updateRowAt(selectedIndex, { unit: e.target.value })}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Optimized Qty (Opt.)
                      </label>
                      <input
                        type="number"
                        step="any"
                        disabled={!canEdit}
                        placeholder="Same as primary"
                        value={selectedInput.opt_quantity ?? ""}
                        onChange={(e) =>
                          updateRowAt(selectedIndex, {
                            opt_quantity: e.target.value === "" ? null : Number(e.target.value),
                          })
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                      />
                    </div>

                    {!costRestricted && (
                      <>
                        <div>
                          <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                            Currency
                          </label>
                          <select
                            disabled={!canEdit}
                            value={selectedInput.currency || "USD"}
                            onChange={(e) =>
                              updateRowAt(selectedIndex, {
                                currency: e.target.value as BOQCurrencyType,
                              })
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg border border-orange-300 bg-orange-50/70 text-xs font-bold"
                          >
                            {CURRENCIES.map((cur) => (
                              <option key={cur} value={cur}>
                                {cur}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                            Native Rate ({selectedInput.currency || "USD"})
                          </label>
                          <input
                            type="number"
                            step="any"
                            min={0}
                            disabled={!canEdit}
                            value={selectedInput.unit_rate_native ?? selectedInput.unit_rate_usd ?? 0}
                            onChange={(e) => {
                              const n = Number(e.target.value);
                              updateRowAt(selectedIndex, {
                                unit_rate_native: n,
                                unit_rate_usd: (selectedInput.currency || "USD") === "USD" ? n : selectedInput.unit_rate_usd,
                              });
                            }}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 bg-amber-50/60 text-xs font-semibold tabular-nums"
                          />
                        </div>
                      </>
                    )}

                    {/* Time-Phased Monthly Window */}
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Start Month (Opt.)
                      </label>
                      <input
                        type="number"
                        step="0.5"
                        disabled={!canEdit}
                        placeholder="e.g. 1"
                        value={selectedInput.schedule_start_month ?? ""}
                        onChange={(e) =>
                          updateRowAt(selectedIndex, {
                            schedule_start_month: e.target.value === "" ? null : Number(e.target.value),
                          })
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        End Month (Opt.)
                      </label>
                      <input
                        type="number"
                        step="0.5"
                        disabled={!canEdit}
                        placeholder="e.g. 12"
                        value={selectedInput.schedule_end_month ?? ""}
                        onChange={(e) =>
                          updateRowAt(selectedIndex, {
                            schedule_end_month: e.target.value === "" ? null : Number(e.target.value),
                          })
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                      />
                    </div>
                    <div className="col-span-2 flex items-center gap-2 pt-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          setMatrixFocusIdx(selectedIndex);
                          setMatrixOpen(true);
                        }}
                        className="flex-1 inline-flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg bg-sky-50 hover:bg-sky-100 border border-sky-200 text-sky-900 text-[11px] font-bold"
                      >
                        <CalendarRange className="w-3.5 h-3.5" />
                        Edit Monthly Grid
                      </button>
                      {canEdit && !costRestricted && (
                        <button
                          type="button"
                          onClick={handleCloneOptimizedScenario}
                          className="flex-1 inline-flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-900 text-[11px] font-bold"
                          title="Populate Optimized Qty (-10%) on unset Preliminaries rows"
                        >
                          Clone Opt. (-10%)
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                {/* Live Trace & Result Box */}
                <div
                  className={`p-3 rounded-xl border text-xs ${
                    selectedEvaluated?.eval_status === "ERROR"
                      ? "bg-red-50 border-red-200 text-red-800"
                      : "bg-slate-50 border-slate-200 text-slate-800"
                  }`}
                >
                  <div className="flex items-center justify-between font-bold">
                    <span>Computed Result</span>
                    <span className="text-sm tabular-nums text-teal-700">
                      {(selectedEvaluated?.computed_quantity ?? selectedInput.manual_quantity ?? 0).toLocaleString(
                        undefined,
                        { maximumFractionDigits: 2 }
                      )}{" "}
                      {selectedInput.unit}
                    </span>
                  </div>
                  {selectedEvaluated?.eval_error ? (
                    <div className="mt-1 text-[11px] font-semibold text-red-700">
                      {selectedEvaluated.eval_error}
                    </div>
                  ) : selectedEvaluated?.eval_trace &&
                    typeof selectedEvaluated.eval_trace.substituted_expression === "string" ? (
                    <div className="mt-1 font-mono text-[11px] text-slate-600 break-all">
                      = {selectedEvaluated.eval_trace.substituted_expression}
                    </div>
                  ) : null}
                </div>

                {canEdit && (
                  <button
                    type="button"
                    onClick={() => runPreviewEvaluate(draftInputs, outlineParams)}
                    disabled={evaluating}
                    className="w-full py-2 rounded-lg bg-[#0B1B3A] hover:bg-slate-800 text-white text-xs font-bold transition disabled:opacity-50"
                  >
                    {evaluating ? "Evaluating..." : "Apply & Recalculate Preview"}
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </main>

      <FormulaLibraryDrawer
        open={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        formulas={formulas}
        canManageFormulas={canEdit}
        selectedRowCode={selectedInput?.item_code || null}
        onApplyFormulaToRow={canEdit && selectedInput ? applyFormulaToSelected : undefined}
        onFormulaCreated={(created) => {
          setFormulas((prev) => [...prev, created]);
          showToast(`Formula ${created.code} v${created.version} added to Formula Library.`);
        }}
      />

      {canEdit && !costRestricted && (
        <PrivateRateLibraryDrawer
          open={ratesOpen}
          onClose={() => setRatesOpen(false)}
          selectedRowCode={selectedInput?.item_code || null}
          onApplyRateToRow={selectedInput ? applyPrivateRateToSelected : undefined}
          onNotice={showToast}
        />
      )}

      <MonthlyMatrixModal
        key={`matrix-${matrixOpen}-${matrixFocusIdx ?? "all"}-${draftInputs.length}`}
        open={matrixOpen}
        onClose={() => setMatrixOpen(false)}
        durationMonths={outlineParams.duration_months}
        items={draftInputs}
        focusIndex={matrixFocusIdx}
        canEdit={canEdit}
        onApply={async (updated) => {
          setDraftInputs(updated);
          setDirty(true);
          await runPreviewEvaluate(updated, outlineParams);
          showToast("Updated monthly allocations — click Save BOQ to persist.");
        }}
      />

      {toastMsg && (
        <div className="fixed bottom-5 right-5 z-50 px-4 py-3 rounded-xl bg-[#0B1B3A] text-white text-xs font-semibold shadow-2xl border border-cyan-400/30 max-w-md">
          {toastMsg}
        </div>
      )}
    </div>
  );
};
