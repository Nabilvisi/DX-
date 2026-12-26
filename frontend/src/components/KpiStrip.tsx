import React from "react";
import { Activity, CalendarClock, DollarSign, Gauge, HardHat, Lock } from "lucide-react";
import type { ProjectDashboardResponse } from "../types/planie";

interface KpiStripProps {
  data: ProjectDashboardResponse;
}

export const KpiStrip: React.FC<KpiStripProps> = ({ data }) => {
  const { kpis, schedule_module, manpower_module, cost_restricted, construction_ops_module } = data;
  const variance = kpis.schedule_variance_days;
  const variancePositive = variance >= 0;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
      {/* KPI 1: Overall Progress */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Overall Progress
          </p>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="text-2xl font-extrabold text-slate-900 tabular-nums">
              {kpis.overall_progress_pct}%
            </span>
            <span className="text-xs font-medium text-teal-700 bg-teal-50 px-2 py-0.5 rounded-full tabular-nums">
              Plan {kpis.planned_progress_pct}%
            </span>
          </div>
          <p className="mt-1.5 text-xs text-slate-500">
            As of <span className="font-semibold text-slate-700">{schedule_module.today_full_label}</span>
          </p>
        </div>
        <div className="p-2.5 rounded-lg bg-teal-50 text-teal-600">
          <Activity className="w-5 h-5" />
        </div>
      </div>

      {/* KPI 2: Schedule Variance */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Schedule Variance
          </p>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span
              className={`text-2xl font-extrabold tabular-nums ${
                variancePositive ? "text-emerald-600" : "text-amber-600"
              }`}
            >
              {variance > 0 ? `+${variance}` : variance} days
            </span>
            <span className="text-xs font-medium text-slate-600 bg-slate-100 px-2 py-0.5 rounded-full tabular-nums">
              {data.effective_duration_months} mos
            </span>
          </div>
          <p className="mt-1.5 text-xs text-slate-500">
            {data.assumptions.duration_buffer_pct !== 0
              ? `Includes ${data.assumptions.duration_buffer_pct > 0 ? "+" : ""}${data.assumptions.duration_buffer_pct}% buffer`
              : "Baseline critical path trajectory"}
          </p>
        </div>
        <div className="p-2.5 rounded-lg bg-amber-50 text-amber-600">
          <CalendarClock className="w-5 h-5" />
        </div>
      </div>

      {/* KPI 3: Equipment Utilization */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Equipment Utilization
          </p>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="text-2xl font-extrabold text-slate-900 tabular-nums">
              {kpis.equipment_utilization_pct}%
            </span>
            <span className="text-xs font-medium text-blue-700 bg-blue-50 px-2 py-0.5 rounded-full tabular-nums">
              {manpower_module.peak_workers} peak workers
            </span>
          </div>
          <p className="mt-1.5 text-xs text-slate-500">
            Site Office:{" "}
            <span className="font-semibold text-slate-700 tabular-nums">
              {data.equipment_module.site_logistics.recommended_site_office_sqm} m²
            </span>
          </p>
        </div>
        <div className="p-2.5 rounded-lg bg-blue-50 text-blue-600">
          <Gauge className="w-5 h-5" />
        </div>
      </div>

      {/* KPI 4: Total Estimated Preliminary Cost (or Operational Cycle in CM Mode) */}
      {cost_restricted ? (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start justify-between">
          <div>
            <div className="flex items-center gap-1.5">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Typical Slab Cycle
              </p>
              <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                <Lock className="w-2.5 h-2.5" /> Cost Hidden
              </span>
            </div>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="text-2xl font-extrabold text-slate-900 tabular-nums">
                {construction_ops_module?.typical_slab_cycle_days ?? 5.0} days
              </span>
              <span className="text-xs font-medium text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-full tabular-nums">
                / floor
              </span>
            </div>
            <p className="mt-1.5 text-xs text-slate-500 tabular-nums">
              Target pour: {construction_ops_module?.monthly_concrete_target_m3?.toLocaleString() ?? 1650} m³/mo
            </p>
          </div>
          <div className="p-2.5 rounded-lg bg-indigo-50 text-indigo-600">
            <HardHat className="w-5 h-5" />
          </div>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Total Preliminary Cost
            </p>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="text-2xl font-extrabold text-slate-900 tabular-nums">
                ${kpis.preliminary_cost_millions?.toFixed(1)}M
              </span>
              <span className="text-xs font-semibold text-purple-700 bg-purple-50 px-2 py-0.5 rounded-full tabular-nums">
                ±{kpis.confidence_band_pct}%
              </span>
            </div>
            <p className="mt-1.5 text-xs text-slate-500 tabular-nums">
              Unit rate:{" "}
              <span className="font-semibold text-slate-700">
                ${kpis.unit_cost_usd_per_sqm?.toLocaleString()}/m²
              </span>{" "}
              ({data.assumptions.cost_contingency_pct ?? 10}% contingency)
            </p>
          </div>
          <div className="p-2.5 rounded-lg bg-purple-50 text-purple-600">
            <DollarSign className="w-5 h-5" />
          </div>
        </div>
      )}
    </div>
  );
};
