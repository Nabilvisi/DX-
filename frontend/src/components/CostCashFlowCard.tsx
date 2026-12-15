import React, { useState } from "react";
import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, HardHat, Lock, PackageCheck } from "lucide-react";
import type { ProjectDashboardResponse } from "../types/planie";

interface Props {
  data: ProjectDashboardResponse;
}

export const CostCashFlowCard: React.FC<Props> = ({ data }) => {
  const isProcurementMode = data.active_mode === "procurement";
  const [tab, setTab] = useState<"breakdown" | "cashflow" | "procurement">(
    isProcurementMode ? "procurement" : "breakdown"
  );

  // Construction Mode: Commercial figures redacted at API level
  if (data.cost_restricted || !data.cost_module) {
    const ops = data.construction_ops_module;
    return (
      <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex flex-col justify-between">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">
                Field Execution &amp; Operational Productivity
              </h2>
            </div>
            <p className="text-xs text-slate-500">
              Construction Mode operational targets (commercial cost &amp; cash-flow margins hidden)
            </p>
          </div>
          <span className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
            <Lock className="w-3.5 h-3.5 text-slate-500" />
            Commercial Redacted
          </span>
        </div>

        <div className="grid grid-cols-2 gap-3 my-2">
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
            <div className="text-xs text-slate-500 font-medium">Typical Floor Slab Cycle</div>
            <div className="text-xl font-extrabold text-slate-900 tabular-nums mt-1">
              {ops?.typical_slab_cycle_days ?? 5.0} days / level
            </div>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
            <div className="text-xs text-slate-500 font-medium">Monthly Concrete Target</div>
            <div className="text-xl font-extrabold text-teal-700 tabular-nums mt-1">
              {ops?.monthly_concrete_target_m3?.toLocaleString() ?? 1650} m³
            </div>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
            <div className="text-xs text-slate-500 font-medium">Tower Crane Hook Capacity</div>
            <div className="text-xl font-extrabold text-blue-700 tabular-nums mt-1">
              {ops?.crane_hook_hours_per_month?.toLocaleString() ?? 480} hrs / mo
            </div>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
            <div className="text-xs text-slate-500 font-medium">Safe Man-Hours Target</div>
            <div className="text-xl font-extrabold text-slate-900 tabular-nums mt-1">
              {ops?.safe_manhours_target?.toLocaleString() ?? 715000} hrs
            </div>
          </div>
        </div>

        <div className="mt-3 pt-3 border-t border-slate-100 space-y-2">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-700">
            <HardHat className="w-4 h-4 text-teal-600" />
            <span>Key Site Execution Controls</span>
          </div>
          {(ops?.field_priorities || []).map((line, i) => (
            <div key={i} className="flex items-start gap-2 text-xs text-slate-600">
              <CheckCircle2 className="w-3.5 h-3.5 text-teal-600 shrink-0 mt-0.5" />
              <span>{line}</span>
            </div>
          ))}
        </div>
      </section>
    );
  }

  const { cost_module, procurement_module } = data;
  const activeTab =
    isProcurementMode && tab === "breakdown" ? "procurement" : tab;

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex flex-col justify-between">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            {isProcurementMode
              ? "Procurement Lead Times, Claims & Cash Flow"
              : "Total Estimated Preliminary Cost & Cash Flow"}
          </h2>
          <p className="text-xs text-slate-500">
            {isProcurementMode
              ? "Long-lead package PO deadlines & monthly progress claim S-Curve"
              : `Benchmarked against Shimizu SharePoint Data Bank (±${cost_module.confidence_band_pct}% band)`}
          </p>
        </div>

        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 border border-slate-200 text-xs font-semibold">
          {!isProcurementMode && (
            <button
              type="button"
              onClick={() => setTab("breakdown")}
              className={`px-2.5 py-1 rounded-md transition ${
                activeTab === "breakdown"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Cost Donut
            </button>
          )}
          <button
            type="button"
            onClick={() => setTab("cashflow")}
            className={`px-2.5 py-1 rounded-md transition ${
              activeTab === "cashflow"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            {isProcurementMode ? "Progress Claims" : "Cash Flow"}
          </button>
          <button
            type="button"
            onClick={() => setTab("procurement")}
            className={`px-2.5 py-1 rounded-md transition ${
              activeTab === "procurement"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Lead Times
          </button>
        </div>
      </div>

      {activeTab === "breakdown" && (
        <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-center my-auto">
          <div className="md:col-span-5">
            <div className="text-3xl font-extrabold text-slate-900 tabular-nums">
              ${cost_module.total_cost_millions.toFixed(1)}M
            </div>
            <p className="text-xs font-medium text-slate-500 mt-0.5 tabular-nums">
              Preliminary estimate, ±{cost_module.confidence_band_pct}% ($
              {cost_module.low_estimate_millions}M – ${cost_module.high_estimate_millions}M)
            </p>

            <div className="h-44 mt-2">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={cost_module.categories}
                    dataKey="amount_millions"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={44}
                    outerRadius={70}
                    paddingAngle={2}
                  >
                    {cost_module.categories.map((entry) => (
                      <Cell key={entry.key} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip
                    formatter={(val: number) => [`$${val.toFixed(2)}M`, "Estimate"]}
                    contentStyle={{ borderRadius: "8px", fontSize: "12px" }}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="md:col-span-7 space-y-2.5">
            {cost_module.categories.map((cat) => (
              <div key={cat.key} className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2">
                    <span
                      className="w-2.5 h-2.5 rounded-full shrink-0"
                      style={{ backgroundColor: cat.color }}
                    />
                    <span className="font-semibold text-slate-700">{cat.name}</span>
                  </div>
                  <div className="tabular-nums">
                    <span className="font-bold text-slate-900">
                      ${cat.amount_millions.toFixed(2)}M
                    </span>
                    <span className="text-slate-400 ml-1.5">({cat.share_pct}%)</span>
                  </div>
                </div>
                <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${cat.share_pct}%`, backgroundColor: cat.color }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {activeTab === "cashflow" && (
        <div className="h-60 my-auto">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={cost_module.cash_flow_monthly}
              margin={{ top: 8, right: 8, left: -12, bottom: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis
                dataKey="month"
                tick={{ fontSize: 11, fill: "#64748B" }}
                interval="preserveStartEnd"
              />
              <YAxis
                yAxisId="left"
                tickFormatter={(v) => `$${v}M`}
                tick={{ fontSize: 11, fill: "#2563EB" }}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                tickFormatter={(v) => `$${v}M`}
                tick={{ fontSize: 11, fill: "#0D9488" }}
              />
              <Tooltip
                formatter={(val: number, name: string) => [`$${val.toFixed(2)}M`, name]}
                contentStyle={{ borderRadius: "8px", fontSize: "12px" }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              <Bar
                yAxisId="left"
                dataKey={
                  isProcurementMode ? "progress_claim_millions" : "monthly_outflow_millions"
                }
                name={isProcurementMode ? "Monthly Progress Claim" : "Monthly Outflow"}
                fill="#2563EB"
                radius={[3, 3, 0, 0]}
              />
              <Line
                yAxisId="right"
                type="monotone"
                dataKey={
                  isProcurementMode ? "cumulative_claim_millions" : "cumulative_cash_millions"
                }
                name={isProcurementMode ? "Cumulative Certified Claim" : "Cumulative Cash Curve"}
                stroke="#0D9488"
                strokeWidth={2.5}
                dot={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}

      {activeTab === "procurement" && (
        <div className="overflow-x-auto my-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-400">
                <th className="py-2 pr-2">Long-Lead Package</th>
                <th className="py-2 px-2">Lead</th>
                <th className="py-2 px-2">Order By</th>
                <th className="py-2 pl-2 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(procurement_module?.lead_time_schedule || []).map((item) => (
                <tr key={item.item} className="hover:bg-slate-50/80">
                  <td className="py-2 pr-2">
                    <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                      <PackageCheck className="w-3.5 h-3.5 text-teal-600 shrink-0" />
                      <span>{item.item}</span>
                    </div>
                    <div className="text-[11px] text-slate-400 pl-5">{item.category}</div>
                  </td>
                  <td className="py-2 px-2 font-bold text-slate-700 tabular-nums whitespace-nowrap">
                    {item.lead_weeks} wks
                  </td>
                  <td className="py-2 px-2 text-slate-600 tabular-nums whitespace-nowrap">
                    {item.order_by_label}
                  </td>
                  <td className="py-2 pl-2 text-right whitespace-nowrap">
                    <span
                      className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        item.status.includes("Delivered")
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                          : item.status.includes("Action")
                          ? "bg-amber-50 text-amber-700 border border-amber-200"
                          : "bg-blue-50 text-blue-700 border border-blue-200"
                      }`}
                    >
                      {item.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Footer Strip */}
      <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
        <span>
          Top Benchmark:{" "}
          <strong className="text-slate-700">
            {data.matched_benchmarks[0]?.project_code} ({data.matched_benchmarks[0]?.similarity_pct}
            % match)
          </strong>
        </span>
        <span className="tabular-nums">
          Unit Benchmark:{" "}
          <strong className="text-slate-800">
            ${cost_module.unit_cost_usd_per_sqm.toLocaleString()}/m²
          </strong>
        </span>
      </div>
    </section>
  );
};
