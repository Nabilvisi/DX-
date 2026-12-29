import React, { useMemo, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  FlaskConical,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api/client";
import type {
  FormulaCalcType,
  FormulaPreviewResponse,
  FormulaRoundingMode,
  FormulaTemplate,
  FormulaVariableSchema,
} from "../types/planie";

interface FormulaLibraryDrawerProps {
  open: boolean;
  onClose: () => void;
  formulas: FormulaTemplate[];
  canManageFormulas: boolean;
  onFormulaCreated: (tpl: FormulaTemplate) => void;
  onApplyFormulaToRow?: (tpl: FormulaTemplate) => void;
  selectedRowCode?: string | null;
}

const CATEGORIES = [
  "All",
  "Substructure",
  "Superstructure",
  "Façade",
  "Finishing",
  "MEP",
  "Prelim: Temp. Works",
  "Prelim: Worker's Facility",
  "Prelim: Site Expenses",
  "General",
];

export const FormulaLibraryDrawer: React.FC<FormulaLibraryDrawerProps> = ({
  open,
  onClose,
  formulas,
  canManageFormulas,
  onFormulaCreated,
  onApplyFormulaToRow,
  selectedRowCode,
}) => {
  const [tab, setTab] = useState<"catalog" | "builder">("catalog");
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("All");

  // Builder / Sandbox state
  const [code, setCode] = useState("QTY_CUSTOM_ITEM");
  const [name, setName] = useState("Custom Takeoff Formula");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("Superstructure");
  const [calcType, setCalcType] = useState<FormulaCalcType>("quantity");
  const [outputUnit, setOutputUnit] = useState("m3");
  const [roundingMode, setRoundingMode] = useState<FormulaRoundingMode>("round_2");
  const [expression, setExpression] = useState("length * width * height * (1 + waste_pct / 100)");
  const [variablesSchema, setVariablesSchema] = useState<FormulaVariableSchema[]>([
    { name: "length", label: "Length", unit: "m", default: 10, min: 0, required: true },
    { name: "width", label: "Width", unit: "m", default: 0.4, min: 0, required: true },
    { name: "height", label: "Height", unit: "m", default: 0.6, min: 0, required: true },
    { name: "waste_pct", label: "Waste Factor", unit: "%", default: 3, min: 0, max: 50, required: false },
  ]);
  const [sampleInputs, setSampleInputs] = useState<Record<string, string>>({
    length: "10",
    width: "0.4",
    height: "0.6",
    waste_pct: "3",
  });
  const [previewResult, setPreviewResult] = useState<FormulaPreviewResponse | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [builderError, setBuilderError] = useState<string | null>(null);

  const filteredFormulas = useMemo(() => {
    const q = search.trim().toLowerCase();
    return formulas.filter((f) => {
      if (categoryFilter !== "All" && f.category !== categoryFilter) return false;
      if (!q) return true;
      return (
        f.code.toLowerCase().includes(q) ||
        f.name.toLowerCase().includes(q) ||
        f.expression.toLowerCase().includes(q) ||
        f.description.toLowerCase().includes(q)
      );
    });
  }, [formulas, search, categoryFilter]);

  if (!open) return null;

  const loadIntoSandbox = (tpl: FormulaTemplate) => {
    setCode(`${tpl.code}_V2`);
    setName(`${tpl.name} (Copy)`);
    setDescription(tpl.description);
    setCategory(tpl.category);
    setCalcType(tpl.calc_type);
    setOutputUnit(tpl.output_unit);
    setRoundingMode(tpl.rounding_mode);
    setExpression(tpl.expression);
    setVariablesSchema(tpl.variables_schema);
    const nextSamples: Record<string, string> = {};
    for (const v of tpl.variables_schema) {
      nextSamples[v.name] = String(v.default ?? 1);
    }
    setSampleInputs(nextSamples);
    setPreviewResult(null);
    setBuilderError(null);
    setTab("builder");
  };

  const handleRunPreview = async () => {
    setPreviewing(true);
    setBuilderError(null);
    try {
      const numericInputs: Record<string, number> = {};
      for (const [k, val] of Object.entries(sampleInputs)) {
        if (val.trim() !== "" && !Number.isNaN(Number(val))) {
          numericInputs[k] = Number(val);
        }
      }
      const res = await api.previewFormula({
        expression,
        inputs: numericInputs,
        rounding_mode: roundingMode,
      });
      setPreviewResult(res);
    } catch (err) {
      setBuilderError(err instanceof Error ? err.message : "Failed to preview formula.");
    } finally {
      setPreviewing(false);
    }
  };

  const handleSaveFormula = async () => {
    setSaving(true);
    setBuilderError(null);
    try {
      const created = await api.createFormula({
        code: code.trim().toUpperCase(),
        name: name.trim(),
        description: description.trim(),
        category,
        calc_type: calcType,
        expression: expression.trim(),
        variables_schema: variablesSchema,
        output_unit: outputUnit.trim() || "unit",
        rounding_mode: roundingMode,
      });
      onFormulaCreated(created);
      setTab("catalog");
    } catch (err) {
      setBuilderError(err instanceof Error ? err.message : "Failed to save formula template.");
    } finally {
      setSaving(false);
    }
  };

  const handleAddVariable = () => {
    const idx = variablesSchema.length + 1;
    const varName = `param_${idx}`;
    setVariablesSchema((prev) => [
      ...prev,
      { name: varName, label: `Parameter ${idx}`, unit: "", default: 1, min: 0, required: true },
    ]);
    setSampleInputs((prev) => ({ ...prev, [varName]: "1" }));
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-[1px]">
      <div className="w-full max-w-3xl bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
        {/* Header */}
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-cyan-500/20 border border-cyan-400/30 flex items-center justify-center">
              <BookOpen className="w-5 h-5 text-cyan-300" />
            </div>
            <div>
              <h2 className="text-base font-extrabold tracking-tight">
                PLANIE Formula Library
              </h2>
              <p className="text-xs text-slate-300">
                Standardized AST-validated engineering takeoff &amp; costing formulas
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition"
            aria-label="Close Formula Library"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Mode Tabs */}
        <div className="px-6 pt-3 pb-0 border-b border-slate-200 bg-slate-50 flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("catalog")}
            className={`px-4 py-2 text-xs font-bold border-b-2 transition ${
              tab === "catalog"
                ? "border-teal-600 text-teal-700 bg-white rounded-t-lg"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Formula Catalog ({formulas.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("builder")}
            className={`inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
              tab === "builder"
                ? "border-teal-600 text-teal-700 bg-white rounded-t-lg"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <FlaskConical className="w-3.5 h-3.5" />
            <span>Formula Sandbox &amp; Builder</span>
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {tab === "catalog" ? (
            <>
              <div className="flex flex-col sm:flex-row gap-3">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search formula code, name, or expression..."
                    className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                  />
                </div>
                <select
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 bg-white"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c === "All" ? "All Work Packages" : c}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-3">
                {filteredFormulas.map((tpl) => (
                  <div
                    key={tpl.code}
                    className="rounded-xl border border-slate-200 bg-white p-4 hover:border-teal-300 transition shadow-sm"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-slate-900 text-cyan-300">
                            {tpl.code}
                          </span>
                          <span className="text-[11px] font-bold px-2 py-0.5 rounded-full bg-teal-50 text-teal-700 border border-teal-200">
                            {tpl.category}
                          </span>
                          <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                            Unit: {tpl.output_unit} · {tpl.rounding_mode} · v{tpl.version}
                          </span>
                        </div>
                        <h3 className="text-sm font-bold text-slate-900 mt-1.5">{tpl.name}</h3>
                        {tpl.description && (
                          <p className="text-xs text-slate-500 mt-0.5">{tpl.description}</p>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => loadIntoSandbox(tpl)}
                          className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700"
                        >
                          Test / Clone
                        </button>
                        {onApplyFormulaToRow && (
                          <button
                            type="button"
                            onClick={() => {
                              onApplyFormulaToRow(tpl);
                              onClose();
                            }}
                            className="px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold"
                          >
                            {selectedRowCode ? `Apply to ${selectedRowCode}` : "Use Formula"}
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="mt-3 px-3 py-2 rounded-lg bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800 overflow-x-auto">
                      = {tpl.expression}
                    </div>

                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {tpl.parameters_used &&
                        tpl.parameters_used.map((p) => (
                          <span
                            key={`param-${p}`}
                            className="inline-flex items-center gap-1 text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300"
                            title="Reads global assumption from 01_OUTLINE"
                          >
                            01_OUTLINE: {p}
                          </span>
                        ))}
                      {tpl.variables_schema.map((v) => (
                        <span
                          key={v.name}
                          className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700"
                        >
                          <span className="font-mono font-semibold text-slate-900">{v.name}</span>
                          {v.unit && <span className="text-slate-500">({v.unit})</span>}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
                {filteredFormulas.length === 0 && (
                  <div className="text-center py-10 text-xs text-slate-500">
                    No formula templates match your filter.
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="space-y-4">
              {builderError && (
                <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs font-semibold text-red-700">
                  {builderError}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                    Formula Code
                  </label>
                  <input
                    type="text"
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 font-mono text-xs"
                    placeholder="QTY_BEAM_CONCRETE"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                    Formula Name
                  </label>
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                    Work Package Category
                  </label>
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs bg-white"
                  >
                    {CATEGORIES.filter((c) => c !== "All").map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                      Type
                    </label>
                    <select
                      value={calcType}
                      onChange={(e) => setCalcType(e.target.value as FormulaCalcType)}
                      className="w-full px-2 py-2 rounded-lg border border-slate-300 text-xs bg-white"
                    >
                      <option value="quantity">Quantity</option>
                      <option value="cost">Cost</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                      Unit
                    </label>
                    <input
                      type="text"
                      value={outputUnit}
                      onChange={(e) => setOutputUnit(e.target.value)}
                      className="w-full px-2 py-2 rounded-lg border border-slate-300 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                      Rounding
                    </label>
                    <select
                      value={roundingMode}
                      onChange={(e) => setRoundingMode(e.target.value as FormulaRoundingMode)}
                      className="w-full px-2 py-2 rounded-lg border border-slate-300 text-xs bg-white"
                    >
                      <option value="round_2">2 dec</option>
                      <option value="round_3">3 dec</option>
                      <option value="round_0">Integer</option>
                      <option value="ceil">Round Up</option>
                      <option value="floor">Round Down</option>
                      <option value="roundup_0">ROUNDUP(0)</option>
                      <option value="roundup_neg1">ROUNDUP(-1)</option>
                      <option value="roundup_neg2">ROUNDUP(-2)</option>
                      <option value="roundup_neg5">ROUNDUP(-5)</option>
                      <option value="none">Exact</option>
                    </select>
                  </div>
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-[11px] font-bold uppercase text-slate-500">
                    Expression (AST Safe Math)
                  </label>
                  <div className="flex items-center gap-1 flex-wrap">
                    {[
                      "roundup(",
                      "rounddown(",
                      "iferror(",
                      "clamp(",
                      "if_else(",
                      'param("gfa_sqm")',
                      'ref("CON-01.qty")',
                    ].map((fn) => (
                      <button
                        key={fn}
                        type="button"
                        onClick={() => setExpression((prev) => `${prev}${prev.endsWith(" ") || !prev ? "" : " "}${fn}`)}
                        className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700"
                      >
                        {fn}
                      </button>
                    ))}
                  </div>
                </div>
                <textarea
                  rows={2}
                  value={expression}
                  onChange={(e) => setExpression(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              {/* Variables Schema */}
              <div className="rounded-xl border border-slate-200 p-3.5 bg-slate-50 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-800">
                    Input Variables &amp; Sample Test Values
                  </span>
                  <button
                    type="button"
                    onClick={handleAddVariable}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-white border border-slate-300 hover:bg-slate-100 text-xs font-semibold text-slate-700"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Add Variable
                  </button>
                </div>

                <div className="space-y-2">
                  {variablesSchema.map((v, idx) => (
                    <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                      <input
                        type="text"
                        value={v.name}
                        onChange={(e) => {
                          const oldName = v.name;
                          const nextName = e.target.value;
                          setVariablesSchema((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, name: nextName } : row))
                          );
                          setSampleInputs((prev) => {
                            const copy = { ...prev };
                            copy[nextName] = copy[oldName] ?? String(v.default ?? 1);
                            if (oldName !== nextName) delete copy[oldName];
                            return copy;
                          });
                        }}
                        placeholder="var_name"
                        className="col-span-3 px-2 py-1.5 rounded border border-slate-300 font-mono text-xs bg-white"
                      />
                      <input
                        type="text"
                        value={v.label}
                        onChange={(e) =>
                          setVariablesSchema((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, label: e.target.value } : row))
                          )
                        }
                        placeholder="Label"
                        className="col-span-3 px-2 py-1.5 rounded border border-slate-300 text-xs bg-white"
                      />
                      <input
                        type="text"
                        value={v.unit}
                        onChange={(e) =>
                          setVariablesSchema((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, unit: e.target.value } : row))
                          )
                        }
                        placeholder="unit"
                        className="col-span-2 px-2 py-1.5 rounded border border-slate-300 text-xs bg-white"
                      />
                      <input
                        type="number"
                        step="any"
                        value={sampleInputs[v.name] ?? String(v.default ?? 1)}
                        onChange={(e) =>
                          setSampleInputs((prev) => ({ ...prev, [v.name]: e.target.value }))
                        }
                        placeholder="Sample"
                        title="Sample test value"
                        className="col-span-3 px-2 py-1.5 rounded border border-teal-300 bg-teal-50/40 text-xs font-semibold tabular-nums"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setVariablesSchema((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="col-span-1 p-1.5 text-slate-400 hover:text-red-600"
                        title="Remove variable"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              {/* Preview & Save Controls */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  type="button"
                  disabled={previewing}
                  onClick={handleRunPreview}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold disabled:opacity-50"
                >
                  <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
                  <span>{previewing ? "Evaluating..." : "Test Formula Preview"}</span>
                </button>

                {canManageFormulas ? (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={handleSaveFormula}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>{saving ? "Saving..." : "Save to Formula Library"}</span>
                  </button>
                ) : (
                  <span className="text-xs text-slate-500">
                    Read-only role: switch to PM to save new catalog templates.
                  </span>
                )}
              </div>

              {previewResult && (
                <div
                  className={`p-3.5 rounded-xl border text-xs ${
                    previewResult.valid
                      ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                      : "bg-red-50 border-red-200 text-red-800"
                  }`}
                >
                  {previewResult.valid ? (
                    <div className="space-y-1">
                      <div className="font-bold text-sm tabular-nums">
                        Result: {previewResult.value} {outputUnit}{" "}
                        <span className="text-xs font-normal text-emerald-700">
                          (raw: {previewResult.raw_value})
                        </span>
                      </div>
                      <div className="font-mono text-[11px] text-emerald-800">
                        Trace: {previewResult.substituted_expression}
                      </div>
                    </div>
                  ) : (
                    <div className="font-semibold">Error: {previewResult.error}</div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
