import React, { useEffect, useState } from "react";
import { Calculator, ExternalLink, Layers, Lock, TrendingDown } from "lucide-react";
import { api } from "../api/client";
import type { BOQSummaryResponse, ViewModeType } from "../types/planie";

interface PrelimBoqDashboardCardProps {
  projectId: string;
  activeMode: ViewModeType;
  costRestricted: boolean;
}

export const PrelimBoqDashboardCard: React.FC<PrelimBoqDashboardCardProps> = ({
  projectId,
  activeMode,
  costRestricted,
}) => {
  const [summary, setSummary] = useState<BOQSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .getProjectBoq(projectId, activeMode)
      .then((res) => {
        if (active) setSummary(res);
      })
      .catch(() => {
        if (active) setSummary(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projectId, activeMode]);

  const boqUrl = `/projects/${projectId}/boq?mode=${activeMode}`;
  const isRestricted = costRestricted || Boolean(summary?.cost_restricted);
  const hasItems = Boolean(summary && summary.item_count > 0);
  const scheduledCount =
    summary?.items.filter(
      (i) =>
        (i.schedule_start_month != null && i.schedule_end_month != null) ||
        (i.monthly_peak ?? 0) > 0
    ).length ?? 0;

  const savingsUsd =
    !isRestricted &&
    summary?.total_boq_cost_usd != null &&
    summary?.total_optimized_cost_usd != null
      ? summary.total_boq_cost_usd - summary.total_optimized_cost_usd
      : 0;

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-teal-50 border border-teal-200 flex items-center justify-center">
            {isRestricted ? (
              <Layers className="w-4 h-4 text-teal-700" />
            ) : (
              <Calculator className="w-4 h-4 text-teal-700" />
            )}
          </div>
          <h3 className="text-sm font-extrabold text-slate-900">
            {isRestricted
              ? "BOQ & Preliminaries Quantity Takeoff"
              : "BOQ & Preliminaries (T&E) Snapshot"}
          </h3>
          <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-600">
            v{summary?.boq_version ?? 0}
          </span>
          {isRestricted && (
            <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200">
              <Lock className="w-2.5 h-2.5" />
              Quantity-Only (CM)
            </span>
          )}
        </div>
        <p className="text-xs text-slate-500">
          {loading
            ? "Loading BOQ & Preliminaries snapshot..."
            : !hasItems
            ? "No line items saved yet — open the BOQ Calculator to load the Prelim (T&E) Pack or permanent BOQ formulas."
            : `${summary?.item_count} line item(s) · ${scheduledCount} scheduled in Monthly Matrix · Linked to 01_OUTLINE`}
        </p>
      </div>

      {!loading && hasItems && summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs tabular-nums">
          {isRestricted ? (
            <>
              <div className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] font-bold uppercase text-slate-400">Line Items</div>
                <div className="text-base font-extrabold text-slate-900">{summary.item_count}</div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] font-bold uppercase text-slate-400">Scheduled</div>
                <div className="text-base font-extrabold text-teal-700">{scheduledCount}</div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] font-bold uppercase text-slate-400">Duration</div>
                <div className="text-base font-extrabold text-slate-900">
                  {summary.outline_params.duration_months} mo
                </div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] font-bold uppercase text-slate-400">Errors</div>
                <div
                  className={`text-base font-extrabold ${
                    summary.error_count > 0 ? "text-red-600" : "text-emerald-600"
                  }`}
                >
                  {summary.error_count}
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="px-3 py-2 rounded-lg bg-amber-50/70 border border-amber-200">
                <div className="text-[10px] font-bold uppercase text-amber-700">Prelim Total</div>
                <div className="text-sm font-extrabold text-slate-900">
                  Rp {Math.round(summary.prelim_cost_idr ?? 0).toLocaleString()}
                </div>
                <div className="text-[10px] text-slate-500">
                  ${(summary.prelim_cost_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-sky-50/70 border border-sky-200">
                <div className="text-[10px] font-bold uppercase text-sky-700">
                  Target ({summary.outline_params.target_prelim_pct}%)
                </div>
                <div className="text-sm font-extrabold text-slate-900">
                  {summary.target_prelim_idr != null
                    ? `Rp ${Math.round(summary.target_prelim_idr).toLocaleString()}`
                    : "—"}
                </div>
                <div className="text-[10px] text-slate-500">
                  {summary.target_prelim_usd != null
                    ? `$${summary.target_prelim_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                    : "Set Project Value"}
                </div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] font-bold uppercase text-slate-500">Headroom</div>
                <div
                  className={`text-sm font-extrabold ${
                    summary.cost_down_target_usd == null
                      ? "text-slate-400"
                      : summary.cost_down_target_usd >= 0
                      ? "text-emerald-700"
                      : "text-red-600"
                  }`}
                >
                  {summary.cost_down_target_usd != null
                    ? `${summary.cost_down_target_usd >= 0 ? "+" : ""}$${Math.round(summary.cost_down_target_usd).toLocaleString()}`
                    : "—"}
                </div>
                <div className="text-[10px] text-slate-500">Target - Prelim</div>
              </div>
              <div className="px-3 py-2 rounded-lg bg-emerald-50/70 border border-emerald-200">
                <div className="text-[10px] font-bold uppercase text-emerald-700 inline-flex items-center gap-1">
                  <TrendingDown className="w-3 h-3" /> Optimized
                </div>
                <div className="text-sm font-extrabold text-slate-900">
                  ${(summary.total_optimized_cost_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </div>
                <div className="text-[10px] text-emerald-700 font-semibold">
                  {savingsUsd > 0
                    ? `Saves $${Math.round(savingsUsd).toLocaleString()}`
                    : "Primary baseline"}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      <a
        href={boqUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#0B1B3A] hover:bg-slate-800 text-white text-xs font-bold shrink-0 transition"
      >
        <Calculator className="w-3.5 h-3.5 text-cyan-300" />
        <span>Open BOQ &amp; T&amp;E</span>
        <ExternalLink className="w-3 h-3 opacity-80" />
      </a>
    </section>
  );
};
