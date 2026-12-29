import React, { useMemo, useState } from "react";
import { CalendarRange, CheckCircle2, Link2, Trash2, X } from "lucide-react";
import type { BOQItemInput } from "../types/planie";

interface MonthlyMatrixModalProps {
  open: boolean;
  onClose: () => void;
  durationMonths: number;
  items: BOQItemInput[];
  focusIndex?: number | null;
  canEdit: boolean;
  onApply: (updatedItems: BOQItemInput[]) => void;
}

function rowStats(alloc: Record<string, number> | undefined, nMonths: number) {
  let peak = 0;
  let total = 0;
  for (let m = 1; m <= nMonths; m++) {
    const v = Number(alloc?.[String(m)] ?? 0);
    if (v > peak) peak = v;
    if (v > 0) total += v;
  }
  return { peak: Number(peak.toFixed(2)), total: Number(total.toFixed(2)) };
}

export const MonthlyMatrixModal: React.FC<MonthlyMatrixModalProps> = ({
  open,
  onClose,
  durationMonths,
  items,
  focusIndex = null,
  canEdit,
  onApply,
}) => {
  const nMonths = Math.max(1, Math.min(48, Math.ceil(durationMonths || 18)));
  const months = useMemo(() => Array.from({ length: nMonths }, (_, i) => i + 1), [nMonths]);

  const [draft, setDraft] = useState<BOQItemInput[]>(() =>
    items.map((it) => ({
      ...it,
      inputs: { ...(it.inputs || {}) },
      monthly_allocations: { ...(it.monthly_allocations || {}) },
    }))
  );
  const [fillUnits, setFillUnits] = useState<Record<number, string>>({});
  const [showAll, setShowAll] = useState(focusIndex === null);

  if (!open) return null;

  const visibleIndices = showAll
    ? draft.map((_, i) => i)
    : focusIndex !== null && draft[focusIndex]
    ? [focusIndex]
    : draft.map((_, i) => i);

  const setCell = (rowIdx: number, month: number, rawVal: string) => {
    const val = rawVal.trim() === "" ? 0 : Math.max(0, Number(rawVal));
    setDraft((prev) =>
      prev.map((row, i) => {
        if (i !== rowIdx) return row;
        const nextAlloc = { ...(row.monthly_allocations || {}) };
        if (!Number.isFinite(val) || val <= 0) {
          delete nextAlloc[String(month)];
        } else {
          nextAlloc[String(month)] = Number(val.toFixed(2));
        }
        return { ...row, monthly_allocations: nextAlloc };
      })
    );
  };

  const applyUniformFill = (rowIdx: number) => {
    const row = draft[rowIdx];
    const unitVal = Math.max(
      0.5,
      Number(fillUnits[rowIdx] ?? row.inputs?.unit_count ?? row.inputs?.headcount ?? 1)
    );
    const s = Math.max(1, Math.floor(row.schedule_start_month ?? 1));
    const e = Math.min(nMonths, Math.ceil(row.schedule_end_month ?? nMonths));
    const nextAlloc: Record<string, number> = {};
    for (let m = s; m <= e; m++) {
      nextAlloc[String(m)] = unitVal;
    }
    setDraft((prev) =>
      prev.map((r, i) =>
        i === rowIdx
          ? { ...r, monthly_allocations: nextAlloc, schedule_start_month: s, schedule_end_month: e }
          : r
      )
    );
  };

  const applyTaperedRamp = (rowIdx: number) => {
    const row = draft[rowIdx];
    const peak = Math.max(
      1,
      Number(fillUnits[rowIdx] ?? row.inputs?.unit_count ?? row.inputs?.headcount ?? 2)
    );
    const s = Math.max(1, Math.floor(row.schedule_start_month ?? 1));
    const e = Math.min(nMonths, Math.ceil(row.schedule_end_month ?? nMonths));
    const span = Math.max(1, e - s + 1);
    const nextAlloc: Record<string, number> = {};
    for (let m = s; m <= e; m++) {
      const pos = (m - s) / Math.max(1, span - 1);
      const factor = pos < 0.2 || pos > 0.8 ? 0.5 : 1.0;
      nextAlloc[String(m)] = Number((peak * factor).toFixed(2));
    }
    setDraft((prev) =>
      prev.map((r, i) =>
        i === rowIdx
          ? { ...r, monthly_allocations: nextAlloc, schedule_start_month: s, schedule_end_month: e }
          : r
      )
    );
  };

  const clearRow = (rowIdx: number) => {
    setDraft((prev) =>
      prev.map((r, i) => (i === rowIdx ? { ...r, monthly_allocations: {} } : r))
    );
  };

  const bindRowToMatrixFormula = (rowIdx: number) => {
    setDraft((prev) =>
      prev.map((r, i) => {
        if (i !== rowIdx) return r;
        const { total } = rowStats(r.monthly_allocations, nMonths);
        return {
          ...r,
          formula_code: "PRELIM_MONTHLY_MATRIX_SUM",
          expression_override: null,
          manual_quantity: null,
          inputs: {
            matrix_sum: total,
            effective_rate: r.inputs?.effective_rate ?? 1.0,
          },
        };
      })
    );
  };

  const colTotals = months.map((m) =>
    visibleIndices.reduce((acc, idx) => acc + Number(draft[idx]?.monthly_allocations?.[String(m)] ?? 0), 0)
  );
  const maxColTotal = Math.max(1, ...colTotals);

  const handleSave = () => {
    const updated = draft.map((row) => {
      const alloc = row.monthly_allocations || {};
      const keys = Object.keys(alloc)
        .map((k) => Number(k))
        .filter((k) => Number.isFinite(k) && alloc[String(k)] > 0);
      const { total } = rowStats(alloc, nMonths);
      const nextInputs = { ...(row.inputs || {}) };
      if (row.formula_code === "PRELIM_MONTHLY_MATRIX_SUM" || "matrix_sum" in nextInputs) {
        nextInputs.matrix_sum = total;
      }
      return {
        ...row,
        inputs: nextInputs,
        schedule_start_month: keys.length > 0 ? Math.min(...keys) : row.schedule_start_month,
        schedule_end_month: keys.length > 0 ? Math.max(...keys) : row.schedule_end_month,
      };
    });
    onApply(updated);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-[1px] p-3 sm:p-6">
      <div className="w-full max-w-[1400px] max-h-[90vh] bg-white rounded-2xl shadow-2xl border border-slate-200 flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-[#0B1B3A] text-white flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <CalendarRange className="w-5 h-5 text-cyan-300" />
            <div>
              <h2 className="text-sm sm:text-base font-extrabold tracking-tight">
                Monthly Schedule Matrix (M1 – M{nMonths})
              </h2>
              <p className="text-[11px] text-slate-300">
                B1 Staff / A7 Equipment style mobilization grid · Auto-computes Peak (MAX) and Total (SUM) &amp; links live to Excel
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {focusIndex !== null && (
              <button
                type="button"
                onClick={() => setShowAll((s) => !s)}
                className="px-2.5 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-[11px] font-bold text-cyan-200"
              >
                {showAll ? "Focus Selected Row" : `Show All Rows (${draft.length})`}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white"
              aria-label="Close Monthly Matrix"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Grid Body */}
        <div className="flex-1 overflow-auto p-4 space-y-4">
          <div className="overflow-x-auto border border-slate-200 rounded-xl">
            <table className="w-full text-left border-collapse text-[11px]">
              <thead>
                <tr className="bg-slate-100 border-b border-slate-200 text-[10px] font-bold uppercase text-slate-600">
                  <th className="py-2 px-2.5 sticky left-0 bg-slate-100 z-10 min-w-[190px]">Item / Section</th>
                  {canEdit && <th className="py-2 px-2 min-w-[205px] text-center">Quick Fill</th>}
                  <th className="py-2 px-2 text-right bg-sky-50 text-sky-900">Peak</th>
                  <th className="py-2 px-2 text-right bg-teal-50 text-teal-900">Total</th>
                  {months.map((m) => (
                    <th key={m} className="py-2 px-1 text-center min-w-[46px]">
                      M{m}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleIndices.map((idx) => {
                  const row = draft[idx];
                  if (!row) return null;
                  const { peak, total } = rowStats(row.monthly_allocations, nMonths);
                  const isLinked = row.formula_code === "PRELIM_MONTHLY_MATRIX_SUM";
                  return (
                    <tr key={`${row.item_code}-${idx}`} className="hover:bg-slate-50/70">
                      <td className="py-2 px-2.5 sticky left-0 bg-white z-10 border-r border-slate-100">
                        <div className="font-mono font-bold text-slate-900 flex items-center gap-1.5">
                          <span>{row.item_code}</span>
                          {row.section_code && (
                            <span className="text-[9px] px-1 rounded bg-amber-100 text-amber-900">
                              {row.section_code}
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-500 truncate max-w-[180px]" title={row.description}>
                          {row.description}
                        </div>
                      </td>
                      {canEdit && (
                        <td className="py-1.5 px-2 border-r border-slate-100">
                          <div className="flex items-center gap-1 flex-wrap">
                            <input
                              type="number"
                              step="any"
                              min="0"
                              placeholder="Units"
                              value={fillUnits[idx] ?? String(row.inputs?.unit_count ?? row.inputs?.headcount ?? 1)}
                              onChange={(e) => setFillUnits((p) => ({ ...p, [idx]: e.target.value }))}
                              className="w-12 px-1 py-0.5 rounded border border-slate-300 text-[10px] tabular-nums"
                            />
                            <button
                              type="button"
                              onClick={() => applyUniformFill(idx)}
                              className="px-1.5 py-0.5 rounded bg-slate-800 text-white text-[10px] font-bold hover:bg-slate-700"
                              title="Fill Start–End months evenly"
                            >
                              Fill
                            </button>
                            <button
                              type="button"
                              onClick={() => applyTaperedRamp(idx)}
                              className="px-1.5 py-0.5 rounded bg-cyan-600 text-white text-[10px] font-bold hover:bg-cyan-700"
                              title="Ramp 50% -> 100% -> 50%"
                            >
                              Ramp
                            </button>
                            <button
                              type="button"
                              onClick={() => clearRow(idx)}
                              className="p-0.5 rounded text-slate-400 hover:text-red-600"
                              title="Clear monthly grid"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => bindRowToMatrixFormula(idx)}
                              className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[9px] font-bold border ${
                                isLinked
                                  ? "bg-emerald-50 text-emerald-700 border-emerald-300"
                                  : "bg-amber-50 text-amber-800 border-amber-300 hover:bg-amber-100"
                              }`}
                              title="Bind row quantity to matrix_sum * effective_rate"
                            >
                              <Link2 className="w-2.5 h-2.5" />
                              {isLinked ? "Linked" : "Link"}
                            </button>
                          </div>
                        </td>
                      )}
                      <td className="py-2 px-2 text-right font-bold text-sky-900 bg-sky-50/60 tabular-nums">
                        {peak}
                      </td>
                      <td className="py-2 px-2 text-right font-extrabold text-teal-900 bg-teal-50/60 tabular-nums">
                        {total}
                      </td>
                      {months.map((m) => {
                        const val = row.monthly_allocations?.[String(m)];
                        return (
                          <td key={m} className="p-0.5 border-l border-slate-100">
                            <input
                              type="number"
                              step="any"
                              min="0"
                              disabled={!canEdit}
                              value={val ?? ""}
                              onChange={(e) => setCell(idx, m, e.target.value)}
                              className={`w-11 px-1 py-1 text-center rounded text-[11px] tabular-nums focus:outline-none focus:ring-1 focus:ring-teal-500 ${
                                val && val > 0
                                  ? "bg-amber-100 font-bold text-slate-900 border border-amber-300"
                                  : "bg-white text-slate-400 border border-transparent hover:border-slate-200"
                              }`}
                            />
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="bg-slate-900 text-white font-bold text-[10px]">
                  <td className="py-2 px-2.5 sticky left-0 bg-slate-900 z-10">Monthly Total</td>
                  {canEdit && <td />}
                  <td className="py-2 px-2 text-right tabular-nums text-sky-300">
                    {Math.max(0, ...colTotals).toFixed(1)}
                  </td>
                  <td className="py-2 px-2 text-right tabular-nums text-teal-300">
                    {colTotals.reduce((a, b) => a + b, 0).toFixed(1)}
                  </td>
                  {colTotals.map((tot, idx) => (
                    <td key={idx} className="py-1 px-1 text-center tabular-nums">
                      <div className="flex flex-col items-center justify-end h-7 gap-0.5">
                        <div
                          className="w-4 rounded-t bg-cyan-400"
                          style={{ height: `${Math.round((tot / maxColTotal) * 14)}px` }}
                        />
                        <span className="text-[9px] text-slate-200">{tot > 0 ? tot : ""}</span>
                      </div>
                    </td>
                  ))}
                </tr>
              </tfoot>
            </table>
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 py-3 bg-slate-50 border-t border-slate-200 flex items-center justify-between gap-3">
          <span className="text-xs text-slate-500">
            Tip: Click <strong>Link</strong> on a row to drive its quantity from <code className="font-mono">matrix_sum * effective_rate</code> and export live Excel links.
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 rounded-lg border border-slate-300 bg-white text-xs font-bold text-slate-700 hover:bg-slate-100"
            >
              Cancel
            </button>
            {canEdit && (
              <button
                type="button"
                onClick={handleSave}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-extrabold"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                Apply Monthly Allocations
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
