import React from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CalendarRange, CheckCircle2, Clock } from "lucide-react";
import type { ProjectDashboardResponse } from "../types/planie";

interface Props {
  data: ProjectDashboardResponse;
  canEditTasks?: boolean;
  onEditTasks?: () => void;
}

export const SCurveScheduleCard: React.FC<Props> = ({ data, canEditTasks, onEditTasks }) => {
  const { schedule_module } = data;

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex flex-col justify-between">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            S-Curve — Planned vs. Actual / Projected Progress
          </h2>
          <p className="text-xs text-slate-500">
            Master schedule trajectory across Substructure, Superstructure, Façade &amp; Finishing
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canEditTasks && onEditTasks && (
            <button
              type="button"
              onClick={onEditTasks}
              className="inline-flex items-center gap-1.5 text-xs font-bold px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-teal-50 hover:text-teal-800 text-slate-700 border border-slate-200 transition"
            >
              <CalendarRange className="w-3.5 h-3.5 text-teal-600" />
              <span>Edit Schedule Tasks (WBS)</span>
            </button>
          )}
          <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-50 text-amber-700 border border-amber-200 tabular-nums">
            Today Marker: {schedule_module.today_full_label}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
        {/* Dual-Line/Area S-Curve */}
        <div className="lg:col-span-7 h-64">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={schedule_module.scurve}
              margin={{ top: 10, right: 12, left: -16, bottom: 0 }}
            >
              <defs>
                <linearGradient id="plannedGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#2563EB" stopOpacity={0.2} />
                  <stop offset="95%" stopColor="#2563EB" stopOpacity={0.01} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis
                dataKey="month"
                tick={{ fontSize: 11, fill: "#64748B" }}
                interval="preserveStartEnd"
              />
              <YAxis
                domain={[0, 100]}
                tickFormatter={(v) => `${v}%`}
                tick={{ fontSize: 11, fill: "#64748B" }}
              />
              <Tooltip
                formatter={(value: number, name: string) => [`${value}%`, name]}
                contentStyle={{
                  borderRadius: "8px",
                  borderColor: "#E2E8F0",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              <ReferenceLine
                x={schedule_module.today_month_label}
                stroke="#D97706"
                strokeDasharray="4 4"
                strokeWidth={2}
                label={{
                  value: "Today",
                  position: "insideTopRight",
                  fill: "#D97706",
                  fontSize: 11,
                  fontWeight: 700,
                }}
              />
              <Area
                type="monotone"
                dataKey="planned_pct"
                name="Planned Cumulative"
                stroke="#2563EB"
                strokeWidth={2.3}
                fill="url(#plannedGrad)"
              />
              <Line
                type="monotone"
                dataKey="projected_pct"
                name="Projected Trajectory"
                stroke="#0D9488"
                strokeWidth={2.2}
                strokeDasharray="5 4"
                dot={false}
              />
              <Line
                type="monotone"
                dataKey="actual_pct"
                name="Actual to Date"
                stroke="#0D9488"
                strokeWidth={2.8}
                dot={{ r: 2.5, fill: "#0D9488" }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {/* Work Package Breakdown */}
        <div className="lg:col-span-5 space-y-2.5 border-t lg:border-t-0 lg:border-l border-slate-100 pt-3 lg:pt-0 lg:pl-4">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <span>Work Packages</span>
            <span>Completion</span>
          </div>
          {schedule_module.work_packages.map((wp) => (
            <div key={wp.name} className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <div className="flex items-center gap-1.5 truncate pr-2">
                  {wp.completion_pct >= 100 ? (
                    <CheckCircle2 className="w-3.5 h-3.5 text-teal-600 shrink-0" />
                  ) : (
                    <Clock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                  )}
                  <span className="font-semibold text-slate-800 truncate">{wp.name}</span>
                </div>
                <span className="font-bold text-slate-900 tabular-nums">{wp.completion_pct}%</span>
              </div>
              <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${wp.completion_pct}%`,
                    backgroundColor: wp.color,
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* 4 Phase Summary Strip */}
      <div className="mt-4 pt-3 border-t border-slate-100 grid grid-cols-2 sm:grid-cols-4 gap-2">
        {schedule_module.phases.map((ph) => (
          <div
            key={ph.key}
            className="px-2.5 py-1.5 rounded-lg bg-slate-50 border border-slate-200/70 flex items-center justify-between text-xs"
          >
            <div className="flex items-center gap-1.5 truncate">
              <span
                className="w-2 h-2 rounded-full shrink-0"
                style={{ backgroundColor: ph.color }}
              />
              <span className="font-semibold text-slate-700 truncate">{ph.name}</span>
            </div>
            <span className="text-[11px] text-slate-500 font-medium tabular-nums ml-1">
              {ph.duration_months}m
            </span>
          </div>
        ))}
      </div>
    </section>
  );
};
