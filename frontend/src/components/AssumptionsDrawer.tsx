import React, { useEffect, useState } from "react";
import { AlertTriangle, RotateCcw, Sliders, X } from "lucide-react";
import type { AssumptionsModel, ProjectDashboardResponse } from "../types/planie";

interface Props {
  open: boolean;
  onClose: () => void;
  data: ProjectDashboardResponse;
  onSave: (next: AssumptionsModel) => Promise<void>;
  saving: boolean;
}

export const AssumptionsDrawer: React.FC<Props> = ({
  open,
  onClose,
  data,
  onSave,
  saving,
}) => {
  const recommendedTc =
    data.equipment_module.items[0]?.recommended_quantity ?? 2;

  const [tcOverride, setTcOverride] = useState<string>(
    data.assumptions.tower_cranes_override !== null
      ? String(data.assumptions.tower_cranes_override)
      : "auto"
  );
  const [durationBuffer, setDurationBuffer] = useState<number>(
    data.assumptions.duration_buffer_pct
  );
  const [contingency, setContingency] = useState<number>(
    data.assumptions.cost_contingency_pct ?? 10
  );
  const [productivity, setProductivity] = useState<number>(
    data.assumptions.manpower_productivity_factor
  );

  useEffect(() => {
    setTcOverride(
      data.assumptions.tower_cranes_override !== null
        ? String(data.assumptions.tower_cranes_override)
        : "auto"
    );
    setDurationBuffer(data.assumptions.duration_buffer_pct);
    setContingency(data.assumptions.cost_contingency_pct ?? 10);
    setProductivity(data.assumptions.manpower_productivity_factor);
  }, [data.assumptions, open]);

  if (!open) return null;

  const handleApply = async (e: React.FormEvent) => {
    e.preventDefault();
    await onSave({
      tower_cranes_override: tcOverride === "auto" ? null : Number(tcOverride),
      duration_buffer_pct: durationBuffer,
      cost_contingency_pct: contingency,
      manpower_productivity_factor: productivity,
    });
    onClose();
  };

  const handleReset = () => {
    setTcOverride("auto");
    setDurationBuffer(0);
    setContingency(10);
    setProductivity(1.0);
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/45 backdrop-blur-[1px]">
      <div className="w-full max-w-md bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
        <div className="px-5 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Sliders className="w-5 h-5 text-cyan-400" />
            <div>
              <h3 className="text-sm font-bold">Edit &amp; Review Assumptions</h3>
              <p className="text-[11px] text-slate-300">
                Real-time parametric sensitivity &amp; PM override controls
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleApply} className="flex-1 overflow-y-auto p-5 space-y-5">
          {data.review_status === "approved" && (
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 flex items-start gap-2.5 text-xs text-amber-900">
              <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <span>
                This estimate is currently <strong>Approved</strong>. Updating parameters will
                recalculate all models and return the status to{" "}
                <strong>Draft — Pending PM Review</strong> for fresh sign-off.
              </span>
            </div>
          )}

          {/* Parameter 1: Tower Cranes */}
          <div className="space-y-1.5">
            <label className="block text-xs font-bold text-slate-800">
              Tower Crane Fleet Allocation
            </label>
            <select
              value={tcOverride}
              onChange={(e) => setTcOverride(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-teal-500"
            >
              <option value="auto">
                Benchmark Recommended ({recommendedTc} Tower Cranes)
              </option>
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <option key={n} value={String(n)}>
                  Manual Override: {n} Tower Crane{n > 1 ? "s" : ""}
                </option>
              ))}
            </select>
            <p className="text-[11px] text-slate-500">
              Adjusts hook utilization %, crane plant budget, and monthly hook-hour capacity.
            </p>
          </div>

          {/* Parameter 2: Schedule Duration Buffer */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label className="font-bold text-slate-800">Schedule Duration Buffer (%)</label>
              <span className="font-extrabold text-teal-700 tabular-nums">
                {durationBuffer > 0 ? `+${durationBuffer}%` : `${durationBuffer}%`} (
                {Math.max(6, Math.round(data.target_duration_months * (1 + durationBuffer / 100)))}{" "}
                mos)
              </span>
            </div>
            <input
              type="range"
              min={-20}
              max={30}
              step={2}
              value={durationBuffer}
              onChange={(e) => setDurationBuffer(Number(e.target.value))}
              className="w-full accent-teal-600"
            />
            <div className="flex justify-between text-[10px] text-slate-400 tabular-nums">
              <span>-20% (Compressed)</span>
              <span>0% (Baseline)</span>
              <span>+30% (Buffered)</span>
            </div>
          </div>

          {/* Parameter 3: Cost Contingency */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label className="font-bold text-slate-800">Preliminary Cost Contingency (%)</label>
              <span className="font-extrabold text-blue-700 tabular-nums">{contingency}%</span>
            </div>
            <input
              type="range"
              min={0}
              max={25}
              step={1}
              value={contingency}
              onChange={(e) => setContingency(Number(e.target.value))}
              className="w-full accent-blue-600"
            />
            <div className="flex justify-between text-[10px] text-slate-400 tabular-nums">
              <span>0%</span>
              <span>10% (Standard)</span>
              <span>25%</span>
            </div>
          </div>

          {/* Parameter 4: Manpower Productivity Factor */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label className="font-bold text-slate-800">Manpower Productivity Factor</label>
              <span className="font-extrabold text-purple-700 tabular-nums">
                {productivity.toFixed(2)}x
              </span>
            </div>
            <input
              type="range"
              min={0.8}
              max={1.25}
              step={0.05}
              value={productivity}
              onChange={(e) => setProductivity(Number(e.target.value))}
              className="w-full accent-purple-600"
            />
            <div className="flex justify-between text-[10px] text-slate-400 tabular-nums">
              <span>0.80x (Congested CBD)</span>
              <span>1.00x (Nominal)</span>
              <span>1.25x (Prefab/Modular)</span>
            </div>
          </div>

          <div className="pt-3 border-t border-slate-100 flex items-center justify-between">
            <button
              type="button"
              onClick={handleReset}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-slate-900"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset Defaults
            </button>
          </div>

          <div className="pt-2 flex items-center gap-2.5">
            <button
              type="button"
              onClick={onClose}
              className="flex-1 px-4 py-2.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex-1 px-4 py-2.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-xs font-bold text-white shadow-sm disabled:opacity-50"
            >
              {saving ? "Recalculating..." : "Apply & Recalculate"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
