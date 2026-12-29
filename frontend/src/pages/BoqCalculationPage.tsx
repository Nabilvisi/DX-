import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  Calculator,
  CheckCircle2,
  Copy,
  Download,
  Lock,
  Play,
  Plus,
  Save,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { FormulaLibraryDrawer } from "../components/FormulaLibraryDrawer";
import { Navbar } from "../components/Navbar";
import { useAuth } from "../context/AuthContext";
import type {
  BOQItemInput,
  BOQItemRow,
  BOQSummaryResponse,
  FormulaTemplate,
  ProjectDashboardResponse,
  ViewModeType,
  WorkPackageTaskType,
} from "../types/planie";

const WORK_PACKAGES: WorkPackageTaskType[] = [
  "Substructure",
  "Superstructure",
  "Façade",
  "Finishing",
  "MEP",
];

function extractExpressionVars(expr: string | null | undefined): string[] {
  if (!expr) return [];
  const reserved = new Set([
    "round",
    "ceil",
    "floor",
    "min",
    "max",
    "abs",
    "sqrt",
    "sum",
    "if_else",
    "ref",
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
    work_package: (WORK_PACKAGES.includes(row.work_package as WorkPackageTaskType)
      ? row.work_package
      : "Superstructure") as WorkPackageTaskType,
    description: row.description,
    formula_code: row.formula_code,
    expression_override: row.formula_code ? null : row.formula_expression,
    inputs: { ...(row.inputs || {}) },
    manual_quantity:
      !row.formula_code && !row.formula_expression ? row.computed_quantity : null,
    unit: row.unit,
    rounding_mode: null,
    unit_rate_usd: row.unit_rate_usd ?? 0,
    notes: row.notes || "",
  };
}

function buildStarterBoqInputs(): BOQItemInput[] {
  return [
    {
      item_code: "SUB-01",
      wbs_code: "1.1",
      work_package: "Substructure",
      description: "Bored Pile Concrete Ø800mm K-350",
      formula_code: "QTY_CYLINDER_PILE",
      expression_override: null,
      inputs: { diameter_m: 0.8, depth_m: 24, count: 48, waste_pct: 5 },
      manual_quantity: null,
      unit: "m3",
      rounding_mode: null,
      unit_rate_usd: 135,
      notes: "Foundation bored piles",
    },
    {
      item_code: "CON-01",
      wbs_code: "2.1",
      work_package: "Superstructure",
      description: "Typical Floor Slab Concrete K-350",
      formula_code: "QTY_SLAB_VOLUME",
      expression_override: null,
      inputs: { area_m2: 1850, thickness_m: 0.16, count: 12, waste_pct: 3 },
      manual_quantity: null,
      unit: "m3",
      rounding_mode: null,
      unit_rate_usd: 118,
      notes: "12 typical podium/tower floors",
    },
    {
      item_code: "REB-01",
      wbs_code: "2.2",
      work_package: "Superstructure",
      description: "Typical Slab Reinforcement Steel BJTS-420",
      formula_code: null,
      expression_override: 'ref("CON-01.qty") * rebar_kg_per_m3 * (1 + waste_pct / 100)',
      inputs: { rebar_kg_per_m3: 135, waste_pct: 4 },
      manual_quantity: null,
      unit: "kg",
      rounding_mode: "round_2",
      unit_rate_usd: 1.15,
      notes: "Linked dynamically to CON-01 concrete volume",
    },
    {
      item_code: "FRM-01",
      wbs_code: "2.3",
      work_package: "Superstructure",
      description: "Main Beam Formwork Contact Area",
      formula_code: "QTY_FORMWORK_BEAM_COL",
      expression_override: null,
      inputs: { length: 8.5, width: 0.4, height: 0.7, soffit_sides: 1, count: 120 },
      manual_quantity: null,
      unit: "m2",
      rounding_mode: null,
      unit_rate_usd: 24,
      notes: "System formwork 4x reuse",
    },
    {
      item_code: "FAC-01",
      wbs_code: "3.1",
      work_package: "Façade",
      description: "Double-Glazed Curtain Wall System",
      formula_code: "QTY_WALL_NET_AREA",
      expression_override: null,
      inputs: { length: 140, height: 3.6, count: 12, opening_deduction_m2: 180, waste_pct: 3 },
      manual_quantity: null,
      unit: "m2",
      rounding_mode: null,
      unit_rate_usd: 285,
      notes: "Perimeter curtain wall less louver zones",
    },
    {
      item_code: "MEP-01",
      wbs_code: "5.1",
      work_package: "MEP",
      description: "Chilled Water Riser & Main Distribution",
      formula_code: "QTY_LINEAR_RUN",
      expression_override: null,
      inputs: { run_length: 85, riser_drop: 42, count: 4, allowance_pct: 5 },
      manual_quantity: null,
      unit: "m",
      rounding_mode: null,
      unit_rate_usd: 190,
      notes: "Insulated steel piping",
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
  const [draftInputs, setDraftInputs] = useState<BOQItemInput[]>([]);
  const [selectedIndex, setSelectedIndex] = useState<number>(0);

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

  const runPreviewEvaluate = async (itemsToEval: BOQItemInput[]) => {
    if (!projectId) return;
    setEvaluating(true);
    setError(null);
    try {
      const res = await api.evaluateProjectBoq(projectId, itemsToEval, effectiveMode);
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
        effectiveMode
      );
      setSummary(saved);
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
      showToast(`Downloaded ${filename} with live Excel formulas.`);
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
    await runPreviewEvaluate(sample);
    showToast("Loaded sample BOQ rows — click Save BOQ to persist.");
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
      description: `New Work Item ${nextNum}`,
      formula_code: defaultTpl ? defaultTpl.code : null,
      expression_override: null,
      inputs: initInputs,
      manual_quantity: defaultTpl ? null : 1,
      unit: defaultTpl ? defaultTpl.output_unit : "m3",
      rounding_mode: null,
      unit_rate_usd: 0,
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
          row.description.toLowerCase().includes(q) ||
          (row.formula_code || "").toLowerCase().includes(q)
        );
      });
  }, [draftInputs, wpFilter, searchQuery]);

  const selectedInput = draftInputs[selectedIndex] || null;
  const selectedEvaluated = selectedInput ? evaluatedByCode[selectedInput.item_code] : undefined;
  const selectedTemplate =
    selectedInput?.formula_code ? formulaMap[selectedInput.formula_code] : undefined;

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F4F7FA]">
        <Navbar />
        <div className="max-w-7xl mx-auto p-10 text-center text-sm font-semibold text-slate-500">
          Loading BOQ Calculation Workspace...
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
                  {dashboard?.title || "Project"} — BOQ Calculation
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
              Bottom-up Quantity Takeoff &amp; Costing backed by AST-safe Formula Library and live Excel formula export
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setLibraryOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/10 hover:bg-white/20 border border-white/15 text-xs font-bold text-white transition"
            >
              <BookOpen className="w-3.5 h-3.5 text-cyan-300" />
              <span>Formula Library ({formulas.length})</span>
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
                  onClick={() => runPreviewEvaluate(draftInputs)}
                  disabled={evaluating || draftInputs.length === 0}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-700 hover:bg-slate-600 border border-white/15 text-xs font-bold text-white transition disabled:opacity-50"
                >
                  <Play className="w-3.5 h-3.5 text-emerald-300" />
                  <span>{evaluating ? "Calculating..." : "Recalculate Preview"}</span>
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
              title="Export BOQ Calculation to Excel (.xlsx) with active Excel formulas"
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

        {/* KPI & Benchmark Comparison Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              BOQ Line Items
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
              Bottom-Up BOQ Total
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900 tabular-nums">
              {costRestricted
                ? "Restricted"
                : summary?.total_boq_cost_usd != null
                ? `$${summary.total_boq_cost_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                : "$0"}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {costRestricted ? "Commercial costs hidden for CM role" : "Sum of Quantity × Unit Rate"}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Parametric Benchmark
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900 tabular-nums">
              {costRestricted
                ? "Restricted"
                : summary?.parametric_cost_usd != null
                ? `$${summary.parametric_cost_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                : "—"}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              Top-down baseline from Estimation Engine
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Variance vs Benchmark
            </div>
            <div className="mt-1 flex items-baseline gap-2 tabular-nums">
              <span
                className={`text-2xl font-extrabold ${
                  costRestricted || summary?.variance_pct == null
                    ? "text-slate-400"
                    : Math.abs(summary.variance_pct) <= 10
                    ? "text-emerald-600"
                    : "text-amber-600"
                }`}
              >
                {costRestricted || summary?.variance_pct == null
                  ? "—"
                  : `${summary.variance_pct > 0 ? "+" : ""}${summary.variance_pct}%`}
              </span>
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {costRestricted
                ? "Engineering quantity view"
                : summary?.variance_usd != null
                ? `${summary.variance_usd > 0 ? "+" : ""}$${summary.variance_usd.toLocaleString()} delta`
                : "Add priced BOQ rows to compare"}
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
          {(summary?.work_package_breakdown || WORK_PACKAGES.map((wp) => ({ work_package: wp, item_count: 0, total_cost_usd: null, cost_share_pct: null, parametric_cost_usd: null, variance_pct: null }))).map((wp) => {
            const active = wpFilter === wp.work_package;
            return (
              <button
                key={wp.work_package}
                type="button"
                onClick={() => setWpFilter(active ? "All" : wp.work_package)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition border ${
                  active
                    ? "bg-teal-600 text-white border-teal-600"
                    : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
                }`}
              >
                <span>{wp.work_package}</span>
                <span className="ml-1.5 opacity-80 tabular-nums">({wp.item_count})</span>
                {!costRestricted && wp.total_cost_usd !== null && wp.total_cost_usd > 0 && (
                  <span className="ml-1.5 font-bold tabular-nums">
                    · ${wp.total_cost_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}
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
                  placeholder="Filter item code, WBS, description, or formula..."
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
                  <span>Add BOQ Item</span>
                </button>
              )}
            </div>

            {draftInputs.length === 0 ? (
              <div className="p-10 text-center space-y-3">
                <Calculator className="w-10 h-10 text-slate-300 mx-auto" />
                <div className="text-sm font-bold text-slate-700">
                  No BOQ calculation rows yet
                </div>
                <p className="text-xs text-slate-500 max-w-md mx-auto">
                  Start adding line items backed by the Formula Library, or load the sample BOQ pack to see multi-item cross references (like rebar auto-derived from concrete volume).
                </p>
                {canEdit && (
                  <div className="flex items-center justify-center gap-2 pt-2">
                    <button
                      type="button"
                      onClick={handleLoadStarterSample}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      Load Sample BOQ
                    </button>
                    <button
                      type="button"
                      onClick={handleAddRow}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-50 text-xs font-bold text-slate-700"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      Add Blank Row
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
                          <th className="py-2.5 px-3 text-right">Rate (USD)</th>
                          <th className="py-2.5 px-3 text-right">Total (USD)</th>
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
                            <div className="text-[10px] text-slate-400">WBS {row.wbs_code}</div>
                          </td>
                          <td className="py-2.5 px-2 align-top">
                            <span className="inline-block px-2 py-0.5 rounded bg-slate-100 text-[11px] font-semibold text-slate-700">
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
                                ${(row.unit_rate_usd || 0).toLocaleString(undefined, {
                                  minimumFractionDigits: 2,
                                  maximumFractionDigits: 2,
                                })}
                              </td>
                              <td className="py-2.5 px-3 align-top text-right tabular-nums font-bold text-slate-900">
                                $
                                {(
                                  ev?.total_cost_usd ??
                                  qtyDisplay * (row.unit_rate_usd || 0)
                                ).toLocaleString(undefined, {
                                  minimumFractionDigits: 2,
                                  maximumFractionDigits: 2,
                                })}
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
                Select a BOQ row on the left to inspect or edit its formula parameters.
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
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Item Code (for ref)
                    </label>
                    <input
                      type="text"
                      disabled={!canEdit}
                      value={selectedInput.item_code}
                      onChange={(e) => updateRowAt(selectedIndex, { item_code: e.target.value })}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 font-mono text-xs disabled:bg-slate-50"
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
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs disabled:bg-slate-50"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                      Work Package
                    </label>
                    <select
                      disabled={!canEdit}
                      value={selectedInput.work_package}
                      onChange={(e) =>
                        updateRowAt(selectedIndex, {
                          work_package: e.target.value as WorkPackageTaskType,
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
                  <div className="col-span-2">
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

                  {/* Formula Expression Display or Editor */}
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
                        placeholder='e.g. ref("CON-01.qty") * 135 * 1.04'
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
                          <div key={v.name}>
                            <label className="block text-[11px] font-semibold text-slate-700 mb-0.5">
                              {v.label}{" "}
                              {v.unit && <span className="text-slate-400">({v.unit})</span>}
                            </label>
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
                              className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold tabular-nums disabled:bg-slate-50"
                            />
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
                              className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold tabular-nums disabled:bg-slate-50"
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
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-bold tabular-nums"
                      />
                    </div>
                  )}

                  {/* Unit & Commercial Rate */}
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
                    {!costRestricted && (
                      <div>
                        <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                          Unit Rate (USD)
                        </label>
                        <input
                          type="number"
                          step="any"
                          min={0}
                          disabled={!canEdit}
                          value={selectedInput.unit_rate_usd}
                          onChange={(e) =>
                            updateRowAt(selectedIndex, { unit_rate_usd: Number(e.target.value) })
                          }
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold tabular-nums"
                        />
                      </div>
                    )}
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
                    onClick={() => runPreviewEvaluate(draftInputs)}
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

      {toastMsg && (
        <div className="fixed bottom-5 right-5 z-50 px-4 py-3 rounded-xl bg-[#0B1B3A] text-white text-xs font-semibold shadow-2xl border border-cyan-400/30 max-w-md">
          {toastMsg}
        </div>
      )}
    </div>
  );
};
