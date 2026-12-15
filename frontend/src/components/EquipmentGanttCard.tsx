import React from "react";
import { Building2, Layers, Users } from "lucide-react";
import type { ProjectDashboardResponse } from "../types/planie";

interface Props {
  data: ProjectDashboardResponse;
}

export const EquipmentGanttCard: React.FC<Props> = ({ data }) => {
  const { equipment_module } = data;
  const totalWeeks = Math.max(12, equipment_module.total_weeks);
  const tickCount = 8;
  const weekTicks = Array.from({ length: tickCount }, (_, idx) =>
    Math.round(((idx + 1) / tickCount) * totalWeeks)
  );

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex flex-col justify-between">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            Estimated Equipment Schedule &amp; Site Logistics
          </h2>
          <p className="text-xs text-slate-500">
            Recommended heavy machinery deployment windows (Weeks W1–W{totalWeeks}) &amp; utilization
          </p>
        </div>
        <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-teal-50 text-teal-700 border border-teal-200 tabular-nums">
          Avg Fleet Util: {equipment_module.average_utilization_pct}%
        </span>
      </div>

      {/* Horizontal Gantt Header */}
      <div className="space-y-3">
        <div className="grid grid-cols-12 items-center text-[11px] font-semibold uppercase tracking-wider text-slate-400 pb-1 border-b border-slate-100">
          <div className="col-span-4">Machinery &amp; Qty</div>
          <div className="col-span-6 flex justify-between px-1 tabular-nums">
            <span>W1</span>
            {weekTicks.slice(0, -1).map((wk) => (
              <span key={wk}>W{wk}</span>
            ))}
            <span>W{totalWeeks}</span>
          </div>
          <div className="col-span-2 text-right">Util.</div>
        </div>

        {/* Gantt Rows */}
        {equipment_module.items.map((item) => {
          const leftPct = Math.max(0, ((item.start_week - 1) / totalWeeks) * 100);
          const widthPct = Math.min(
            100 - leftPct,
            Math.max(6, ((item.end_week - item.start_week + 1) / totalWeeks) * 100)
          );
          const barLabel = `${item.code} (W${item.start_week}–W${item.end_week})`;
          const fitsInside = widthPct >= Math.max(48, barLabel.length * 2.8);
          const spaceRight = 100 - (leftPct + widthPct);
          const placeOnLeft = leftPct > spaceRight;
          const isOverridden = item.quantity !== item.recommended_quantity;

          return (
            <div key={item.name} className="grid grid-cols-12 items-center gap-2 py-1">
              <div className="col-span-4 pr-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-bold text-slate-800">{item.name}</span>
                  <span className="text-[11px] font-extrabold px-1.5 py-0.2 rounded bg-slate-100 text-slate-700 tabular-nums">
                    {item.quantity}x
                  </span>
                  {isOverridden && (
                    <span className="text-[10px] font-semibold px-1 rounded bg-amber-100 text-amber-800">
                      Edited
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-400 truncate">{item.spec}</p>
              </div>

              <div className="col-span-6 relative h-7">
                <div className="absolute inset-0 bg-slate-100 rounded-md overflow-hidden border border-slate-200/60">
                  <div
                    className="absolute top-1 bottom-1 rounded flex items-center justify-center text-[10px] font-bold text-white shadow-sm px-2 whitespace-nowrap tabular-nums"
                    style={{
                      left: `${leftPct}%`,
                      width: `${widthPct}%`,
                      backgroundColor: item.color,
                    }}
                    title={`${item.name} (${item.code}): Week ${item.start_week} to Week ${item.end_week}`}
                  >
                    {fitsInside ? barLabel : null}
                  </div>
                </div>
                {!fitsInside && (
                  <span
                    className="absolute top-1/2 -translate-y-1/2 text-[10px] font-bold text-slate-700 whitespace-nowrap tabular-nums pointer-events-none px-1 rounded bg-slate-100/90"
                    style={
                      placeOnLeft
                        ? { right: `calc(${100 - leftPct}% + 6px)` }
                        : { left: `calc(${leftPct + widthPct}% + 6px)` }
                    }
                    title={`${item.name} (${item.code}): Week ${item.start_week} to Week ${item.end_week}`}
                  >
                    {barLabel}
                  </span>
                )}
              </div>

              <div className="col-span-2 text-right">
                <span
                  className={`inline-block text-xs font-bold px-2 py-0.5 rounded-full tabular-nums ${
                    item.utilization_pct >= 85
                      ? "bg-teal-50 text-teal-700 border border-teal-200"
                      : item.utilization_pct >= 70
                      ? "bg-blue-50 text-blue-700 border border-blue-200"
                      : "bg-slate-100 text-slate-700 border border-slate-200"
                  }`}
                >
                  {item.utilization_pct}%
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Site Office & Temporary Facilities Sizing */}
      <div className="mt-4 pt-3 border-t border-slate-100 grid grid-cols-1 sm:grid-cols-3 gap-2.5">
        <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 flex items-center gap-2.5">
          <div className="p-1.5 rounded-md bg-navy-900 text-cyan-300">
            <Building2 className="w-4 h-4" />
          </div>
          <div>
            <div className="text-[11px] text-slate-500 font-medium">Recomm. Site Office</div>
            <div className="text-sm font-extrabold text-slate-900 tabular-nums">
              {equipment_module.site_logistics.recommended_site_office_sqm} m²{" "}
              <span className="text-[11px] font-normal text-slate-500">
                ({equipment_module.site_logistics.supervision_staff_capacity} staff)
              </span>
            </div>
          </div>
        </div>

        <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 flex items-center gap-2.5">
          <div className="p-1.5 rounded-md bg-blue-100 text-blue-700">
            <Users className="w-4 h-4" />
          </div>
          <div>
            <div className="text-[11px] text-slate-500 font-medium">Welfare &amp; Canteen</div>
            <div className="text-sm font-extrabold text-slate-900 tabular-nums">
              {equipment_module.site_logistics.worker_welfare_canteen_sqm} m²
            </div>
          </div>
        </div>

        <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 flex items-center gap-2.5">
          <div className="p-1.5 rounded-md bg-teal-100 text-teal-700">
            <Layers className="w-4 h-4" />
          </div>
          <div>
            <div className="text-[11px] text-slate-500 font-medium">Rebar / Formwork Yard</div>
            <div className="text-sm font-extrabold text-slate-900 tabular-nums">
              {equipment_module.site_logistics.rebar_laydown_yard_sqm} m²
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
