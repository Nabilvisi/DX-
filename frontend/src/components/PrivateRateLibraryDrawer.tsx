import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Database,
  Download,
  Lock,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api } from "../api/client";
import type {
  BOQCurrencyType,
  PrivateRateImportResponse,
  PrivateRateItem,
  PrivateRateTierRule,
} from "../types/planie";

interface PrivateRateLibraryDrawerProps {
  open: boolean;
  onClose: () => void;
  selectedRowCode?: string | null;
  onApplyRateToRow?: (rate: PrivateRateItem) => void;
  onNotice?: (msg: string) => void;
}

const RATE_CATEGORIES = [
  "All",
  "Prelim: Temp. Works",
  "Prelim: Worker's Facility",
  "Prelim: Site Expenses",
  "Substructure",
  "Superstructure",
  "Façade",
  "Finishing",
  "MEP",
];

const CURRENCIES: BOQCurrencyType[] = ["IDR", "USD", "JPY", "SGD", "EUR"];

function formatRate(val: number, cur: BOQCurrencyType): string {
  if (cur === "IDR") return `Rp ${Math.round(val).toLocaleString()}`;
  if (cur === "JPY") return `¥${Math.round(val).toLocaleString()}`;
  if (cur === "EUR") return `€${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (cur === "SGD") return `S$${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return `$${val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const PrivateRateLibraryDrawer: React.FC<PrivateRateLibraryDrawerProps> = ({
  open,
  onClose,
  selectedRowCode,
  onApplyRateToRow,
  onNotice,
}) => {
  const [tab, setTab] = useState<"catalog" | "add" | "import">("catalog");
  const [rates, setRates] = useState<PrivateRateItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("All");

  // Add form state
  const [rateCode, setRateCode] = useState("");
  const [sectionCode, setSectionCode] = useState("A-4");
  const [category, setCategory] = useState("Prelim: Temp. Works");
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("unit.month");
  const [currency, setCurrency] = useState<BOQCurrencyType>("IDR");
  const [unitRateNative, setUnitRateNative] = useState("0");
  const [tierRulesJson, setTierRulesJson] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);

  // Import state
  const [importFile, setImportFile] = useState<File | null>(null);
  const [sourceTag, setSourceTag] = useState("internal_qs_upload");
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<PrivateRateImportResponse | null>(null);

  const loadRates = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listPrivateRates({
        category: categoryFilter === "All" ? undefined : categoryFilter,
        search: search.trim() || undefined,
      });
      setRates(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load private rate library.");
    } finally {
      setLoading(false);
    }
  }, [categoryFilter, search]);

  useEffect(() => {
    if (open) {
      loadRates();
    }
  }, [open, loadRates]);

  if (!open) return null;

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    let parsedTiers: PrivateRateTierRule[] = [];
    if (tierRulesJson.trim()) {
      try {
        const raw = JSON.parse(tierRulesJson);
        if (!Array.isArray(raw)) throw new Error("Tier rules must be a JSON array.");
        parsedTiers = raw;
      } catch (err) {
        setError(err instanceof Error ? `Invalid tier JSON: ${err.message}` : "Invalid tier JSON.");
        return;
      }
    }
    setSaving(true);
    try {
      const created = await api.createPrivateRate({
        rate_code: rateCode.trim().toUpperCase(),
        section_code: sectionCode.trim(),
        category,
        name: name.trim(),
        unit: unit.trim() || "unit",
        currency,
        unit_rate_native: Number(unitRateNative || 0),
        tier_rules: parsedTiers,
        notes: notes.trim(),
      });
      onNotice?.(`Saved private rate ${created.rate_code} (DB only).`);
      setRateCode("");
      setName("");
      setUnitRateNative("0");
      setTierRulesJson("");
      setNotes("");
      setTab("catalog");
      await loadRates();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save private rate.");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (code: string) => {
    setError(null);
    try {
      await api.deletePrivateRate(code);
      onNotice?.(`Deactivated private rate ${code}.`);
      await loadRates();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate rate.");
    }
  };

  const handleDownloadTemplate = async (format: "xlsx" | "csv") => {
    setError(null);
    try {
      const { blob, filename } = await api.downloadPrivateRateTemplate(format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to download template.");
    }
  };

  const handleImport = async () => {
    if (!importFile) return;
    setImporting(true);
    setError(null);
    setImportResult(null);
    try {
      const res = await api.importPrivateRates(importFile, sourceTag.trim() || "ui_upload");
      setImportResult(res);
      onNotice?.(`Imported ${res.total} private rates (${res.created} new, ${res.updated} updated).`);
      await loadRates();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rate import failed.");
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-[1px]">
      <div className="w-full max-w-3xl bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
        {/* Header */}
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-amber-500/20 border border-amber-400/40 flex items-center justify-center">
              <Lock className="w-5 h-5 text-amber-300" />
            </div>
            <div>
              <h2 className="text-base font-extrabold tracking-tight">
                Private Rate Library (PM Only)
              </h2>
              <p className="text-xs text-slate-300">
                Internal unit rates &amp; tiered lookups stored strictly in server DB — never synced to Git
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition"
            aria-label="Close Private Rate Library"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Tabs */}
        <div className="px-6 pt-3 pb-0 border-b border-slate-200 bg-slate-50 flex items-center gap-2">
          {[
            { id: "catalog" as const, label: `Rate Catalog (${rates.length})`, icon: Database },
            { id: "add" as const, label: "Add Rate", icon: Plus },
            { id: "import" as const, label: "Import CSV / Excel", icon: Upload },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setTab(t.id);
                  setError(null);
                }}
                className={`inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
                  tab === t.id
                    ? "border-amber-500 text-amber-800 bg-white rounded-t-lg"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{t.label}</span>
              </button>
            );
          })}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2">
            <Lock className="w-4 h-4 shrink-0 mt-0.5 text-amber-700" />
            <span>
              <strong>Confidentiality Guard:</strong> Stored in private server database only — never synced to Git. Access is restricted to PM role (CM &amp; Procurement receive HTTP 403).
            </span>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs font-semibold text-red-700 whitespace-pre-wrap">
              {error}
            </div>
          )}

          {tab === "catalog" && (
            <>
              <div className="flex flex-col sm:flex-row gap-3">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search rate code, section, or description..."
                    className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-xs"
                  />
                </div>
                <select
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold bg-white"
                >
                  {RATE_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c === "All" ? "All Categories" : c}
                    </option>
                  ))}
                </select>
              </div>

              {loading ? (
                <div className="py-10 text-center text-xs text-slate-500">Loading private rates...</div>
              ) : rates.length === 0 ? (
                <div className="py-10 text-center space-y-2 text-xs text-slate-500">
                  <Database className="w-8 h-8 mx-auto text-slate-300" />
                  <div className="font-bold text-slate-700">No private rates stored yet</div>
                  <p>
                    This library starts empty for confidentiality. Add rates manually or import your internal CSV/Excel rate sheet.
                  </p>
                </div>
              ) : (
                <div className="space-y-2.5">
                  {rates.map((r) => (
                    <div
                      key={r.rate_code}
                      className="p-3.5 rounded-xl border border-slate-200 bg-white hover:border-amber-300 transition shadow-sm flex flex-wrap items-start justify-between gap-3"
                    >
                      <div className="space-y-1 min-w-[200px] flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-slate-900 text-amber-300">
                            {r.rate_code}
                          </span>
                          {r.section_code && (
                            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-100 text-amber-900">
                              {r.section_code}
                            </span>
                          )}
                          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                            {r.category}
                          </span>
                          {r.tier_rules.length > 0 && (
                            <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-cyan-50 text-cyan-800 border border-cyan-200">
                              {r.tier_rules.length} tier(s)
                            </span>
                          )}
                        </div>
                        <div className="text-sm font-bold text-slate-900">{r.name}</div>
                        <div className="text-xs text-slate-600 tabular-nums">
                          <strong>{formatRate(r.unit_rate_native, r.currency)}</strong> / {r.unit} ({r.currency})
                          <span className="ml-2 text-slate-400">· src: {r.source_tag}</span>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {onApplyRateToRow && (
                          <button
                            type="button"
                            onClick={() => {
                              onApplyRateToRow(r);
                              onClose();
                            }}
                            className="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-bold"
                          >
                            {selectedRowCode ? `Apply to ${selectedRowCode}` : "Apply"}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleDelete(r.rate_code)}
                          className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50"
                          title="Deactivate rate"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}

          {tab === "add" && (
            <form onSubmit={handleCreate} className="space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Rate Code
                  </label>
                  <input
                    required
                    value={rateCode}
                    onChange={(e) => setRateCode(e.target.value)}
                    placeholder="e.g. A4-CONT-20FT"
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Section Code
                  </label>
                  <input
                    value={sectionCode}
                    onChange={(e) => setSectionCode(e.target.value)}
                    placeholder="e.g. A-4, B-1"
                    className="w-full px-3 py-2 rounded-lg border border-slate-300"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Description / Name
                  </label>
                  <input
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Item description"
                    className="w-full px-3 py-2 rounded-lg border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Category
                  </label>
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 bg-white"
                  >
                    {RATE_CATEGORIES.filter((c) => c !== "All").map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Unit
                  </label>
                  <input
                    required
                    value={unit}
                    onChange={(e) => setUnit(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Currency
                  </label>
                  <select
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value as BOQCurrencyType)}
                    className="w-full px-3 py-2 rounded-lg border border-orange-300 bg-orange-50/70 font-bold"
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
                    Native Unit Rate ({currency})
                  </label>
                  <input
                    type="number"
                    step="any"
                    min="0"
                    required
                    value={unitRateNative}
                    onChange={(e) => setUnitRateNative(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-amber-300 bg-amber-50/60 font-semibold tabular-nums"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Optional Tier Rules JSON
                  </label>
                  <textarea
                    rows={2}
                    value={tierRulesJson}
                    onChange={(e) => setTierRulesJson(e.target.value)}
                    placeholder='[{"max_value": 40, "rate": 1000, "label": "<=40m"}]'
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 font-mono text-[11px]"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Notes
                  </label>
                  <input
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Source / validity period"
                    className="w-full px-3 py-2 rounded-lg border border-slate-300"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 font-extrabold disabled:opacity-50"
              >
                {saving ? "Saving..." : "Save Private Rate"}
              </button>
            </form>
          )}

          {tab === "import" && (
            <div className="space-y-4 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleDownloadTemplate("xlsx")}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 font-bold text-slate-700"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download Excel Template (.xlsx)
                </button>
                <button
                  type="button"
                  onClick={() => handleDownloadTemplate("csv")}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 font-bold text-slate-700"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download CSV Template (.csv)
                </button>
              </div>

              <div className="p-4 rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 space-y-3">
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Source Tag (e.g. FY2027_QS_Rates)
                  </label>
                  <input
                    value={sourceTag}
                    onChange={(e) => setSourceTag(e.target.value)}
                    className="w-full max-w-xs px-3 py-1.5 rounded-lg border border-slate-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                    Select Filled .xlsx or .csv File
                  </label>
                  <input
                    type="file"
                    accept=".xlsx,.csv"
                    onChange={(e) => setImportFile(e.target.files?.[0] || null)}
                    className="block w-full text-xs text-slate-700 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-[#0B1B3A] file:text-white hover:file:bg-slate-800"
                  />
                </div>
                <button
                  type="button"
                  disabled={!importFile || importing}
                  onClick={handleImport}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white font-bold disabled:opacity-50"
                >
                  <Upload className="w-3.5 h-3.5" />
                  <span>{importing ? "Importing..." : "Validate & Import Rates"}</span>
                </button>
              </div>

              {importResult && (
                <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600" />
                  <div>
                    <div className="font-bold">
                      Import complete: {importResult.total} row(s) processed ({importResult.created} created, {importResult.updated} updated).
                    </div>
                    <div className="text-[11px] text-emerald-700 mt-0.5">
                      File: {importResult.filename} · Source tag: {importResult.source_tag}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
