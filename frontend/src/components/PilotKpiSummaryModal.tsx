import React, { useEffect, useState } from "react";
import { BarChart3, CheckCircle2, Download, X } from "lucide-react";
import { api } from "../api/client";
import type { PilotSummaryResponse } from "../types/planie";

interface Props {
  open: boolean;
  onClose: () => void;
}

export const PilotKpiSummaryModal: React.FC<Props> = ({ open, onClose }) => {
  const [summary, setSummary] = useState<PilotSummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    api
      .getPilotSummary()
      .then((res) => setSummary(res))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [open]);

  if (!open) return null;

  const handleDownloadCsv = async () => {
    setDownloading(true);
    try {
      const { blob, filename } = await api.exportPilotCsv();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-[2px]">
      <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden text-slate-900">
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <BarChart3 className="w-5 h-5 text-cyan-400" />
            <div>
              <h3 className="text-base font-bold">Pilot KPI Summary &amp; Readiness Scorecard</h3>
              <p className="text-xs text-slate-300">
                Shimizu Engineering Pilot Targets (Min. 3 PM + 3 Tender PM, &lt;5 min First Output SLA)
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-6 space-y-5">
          {loading || !summary ? (
            <div className="py-8 text-center text-sm text-slate-500">Loading Pilot KPI telemetry...</div>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-500">Pilot Projects</div>
                  <div className="text-xl font-extrabold text-slate-900 tabular-nums mt-1">
                    {summary.total_pilot_projects}
                  </div>
                  <div className="text-[11px] text-slate-400 tabular-nums">
                    {summary.feedback_count} evaluations
                  </div>
                </div>
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-500">First Output (AI)</div>
                  <div className="text-xl font-extrabold text-teal-700 tabular-nums mt-1">
                    {(summary.avg_time_to_first_output_seconds ?? summary.avg_ai_run_seconds).toFixed(1)}s
                  </div>
                  <div className={`text-[11px] font-semibold ${summary.ai_sla_met ? "text-emerald-700" : "text-amber-700"}`}>
                    {summary.feedback_count === 0
                      ? "No evaluations yet"
                      : summary.ai_sla_met
                        ? "SLA < 5 min Met"
                        : "Exceeds SLA"}
                  </div>
                </div>
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-500">Review-Ready Draft</div>
                  <div className="text-xl font-extrabold text-blue-700 tabular-nums mt-1">
                    {(summary.avg_time_to_review_ready_minutes ?? 0).toFixed(1)}m
                  </div>
                  <div className="text-[11px] text-slate-400 tabular-nums">
                    Avg saved: {summary.avg_time_saved_pct}% (vs measured)
                  </div>
                </div>
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-500">IED Usability</div>
                  <div className="text-base font-extrabold text-slate-900 mt-1">
                    {summary.ied_usability_status}
                  </div>
                  <div className="text-[11px] text-slate-400 tabular-nums">
                    Avg {summary.avg_usability}/5 • Acc {summary.avg_accuracy}/5
                  </div>
                </div>
              </div>

              <div className="space-y-2.5 p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                <div className="font-bold text-slate-800">Pilot Participation &amp; Governance Checklist</div>
                <div className="flex items-center justify-between">
                  <span>Project Managers (Target ≥ 3 distinct PMs)</span>
                  <span className={`font-bold tabular-nums ${summary.pm_target_met ? "text-emerald-700" : "text-amber-700"}`}>
                    {summary.distinct_pm_reviewers} / 3 {summary.pm_target_met ? "✓" : ""}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Tender Project Managers (Target ≥ 3 distinct Tender PMs)</span>
                  <span className={`font-bold tabular-nums ${summary.tender_pm_target_met ? "text-emerald-700" : "text-amber-700"}`}>
                    {summary.distinct_tender_pm_reviewers} / 3 {summary.tender_pm_target_met ? "✓" : ""}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span>AI Generation vs Human Review Split (Target ~10% AI / 90% Review)</span>
                  <span className="font-bold text-slate-900 tabular-nums">
                    {summary.avg_ai_share_pct}% AI / {(100 - summary.avg_ai_share_pct).toFixed(1)}% Review
                  </span>
                </div>
              </div>
            </>
          )}

          <div className="pt-2 flex items-center justify-between border-t border-slate-100">
            <button
              type="button"
              disabled={downloading}
              onClick={handleDownloadCsv}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#0B1B3A] hover:bg-[#132B5E] text-white text-xs font-bold disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5" />
              <span>{downloading ? "Exporting..." : "Download CSV"}</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1 px-4 py-2 rounded-lg border border-slate-300 text-xs font-bold text-slate-700"
            >
              <CheckCircle2 className="w-3.5 h-3.5 text-teal-600" />
              <span>Close</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
