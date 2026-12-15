import React, { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Users } from "lucide-react";
import type { ProjectDashboardResponse } from "../types/planie";

interface Props {
  data: ProjectDashboardResponse;
}

export const ManpowerChartCard: React.FC<Props> = ({ data }) => {
  const [breakdownView, setBreakdownView] = useState<"team" | "trade">("trade");
  const { manpower_module } = data;

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 flex flex-col justify-between">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-base font-bold text-slate-900">Estimated Manpower Schedule</h2>
            <span className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200 tabular-nums">
              <Users className="w-3.5 h-3.5" />
              {manpower_module.peak_workers} workers peak
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Monthly workforce histogram ({manpower_module.csa_share_pct}% CSA Team •{" "}
            {manpower_module.mep_share_pct}% MEP Team)
          </p>
        </div>

        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 border border-slate-200 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setBreakdownView("trade")}
            className={`px-2.5 py-1 rounded-md transition ${
              breakdownView === "trade"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            By Trade
          </button>
          <button
            type="button"
            onClick={() => setBreakdownView("team")}
            className={`px-2.5 py-1 rounded-md transition ${
              breakdownView === "team"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            CSA vs. MEP
          </button>
        </div>
      </div>

      <div className="h-60">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={manpower_module.monthly}
            margin={{ top: 8, right: 10, left: -16, bottom: 0 }}
          >
            <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
            <XAxis
              dataKey="month"
              tick={{ fontSize: 11, fill: "#64748B" }}
              interval="preserveStartEnd"
            />
            <YAxis tick={{ fontSize: 11, fill: "#64748B" }} />
            <Tooltip
              contentStyle={{
                borderRadius: "8px",
                borderColor: "#E2E8F0",
                fontSize: "12px",
              }}
            />
            <Legend wrapperStyle={{ fontSize: "11px" }} />
            {breakdownView === "team" ? (
              <>
                <Bar
                  dataKey="csa_team"
                  name="CSA Team (Civil/Struct/Arch)"
                  stackId="workers"
                  fill="#0D9488"
                  radius={[0, 0, 0, 0]}
                />
                <Bar
                  dataKey="mep_team"
                  name="MEP Team (Mech/Elec/Plumb)"
                  stackId="workers"
                  fill="#2563EB"
                  radius={[3, 3, 0, 0]}
                />
              </>
            ) : (
              <>
                <Bar dataKey="formwork" name="Formwork" stackId="trades" fill="#2563EB" />
                <Bar dataKey="rebar" name="Rebar" stackId="trades" fill="#0D9488" />
                <Bar dataKey="concrete" name="Concrete" stackId="trades" fill="#D97706" />
                <Bar dataKey="mep" name="MEP" stackId="trades" fill="#7C3AED" />
                <Bar
                  dataKey="steel"
                  name="Steel / Façade"
                  stackId="trades"
                  fill="#64748B"
                  radius={[3, 3, 0, 0]}
                />
              </>
            )}
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mt-4 pt-3 border-t border-slate-100 grid grid-cols-2 sm:grid-cols-5 gap-2">
        {manpower_module.trade_summary.map((tr) => (
          <div
            key={tr.key}
            className="px-2.5 py-1.5 rounded-lg bg-slate-50 border border-slate-200/70"
          >
            <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600">
              <span
                className="w-2 h-2 rounded-full shrink-0"
                style={{ backgroundColor: tr.color }}
              />
              <span className="truncate">{tr.trade}</span>
            </div>
            <div className="text-xs font-extrabold text-slate-900 tabular-nums mt-0.5">
              {tr.man_months.toLocaleString()}{" "}
              <span className="text-[10px] font-normal text-slate-500">m-mos</span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
};
