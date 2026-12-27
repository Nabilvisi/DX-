import React, { useEffect, useState } from "react";
import { Award, CheckCircle2, X } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import type { PilotRoleType, ProjectDashboardResponse } from "../types/planie";

interface Props {
  open: boolean;
  onClose: () => void;
  data: ProjectDashboardResponse;
  defaultName: string;
  onSubmitted: () => void;
}

export const PilotFeedbackModal: React.FC<Props> = ({
  open,
  onClose,
  data,
  defaultName,
  onSubmitted,
}) => {
  const { user } = useAuth();
  const userRole = user?.role || "pm";
  const isCm = userRole === "cm" || data.cost_restricted;
  const isProcurement = userRole === "procurement";
  const isDraft = data.review_status !== "approved";

  const defaultPilotRole: PilotRoleType = isCm
    ? "cm"
    : isProcurement
    ? "procurement"
    : "pm";

  const [reviewerName, setReviewerName] = useState(defaultName);
  const [reviewerRole, setReviewerRole] = useState<PilotRoleType>(defaultPilotRole);
  const [accuracy, setAccuracy] = useState<number>(5);
  const [usability, setUsability] = useState<number>(5);
  const [costVariance, setCostVariance] = useState<string>("4.5");
  const [baselineManualHours, setBaselineManualHours] = useState<string>("");
  const [comments, setComments] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setReviewerRole(defaultPilotRole);
      setReviewerName(defaultName);
      setError(null);
    }
  }, [open, defaultPilotRole, defaultName]);

  if (!open) return null;

  const aiSeconds = data.ai_generation_seconds ?? 1.5;
  const reviewMins =
    data.human_review_seconds !== null && data.human_review_seconds !== undefined
      ? Math.max(1, Math.round(data.human_review_seconds / 60))
      : 15;
  const reviewReadyMins = Math.round((aiSeconds / 60 + reviewMins) * 10) / 10;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsedBaseline = Number(baselineManualHours);
    if (!Number.isFinite(parsedBaseline) || parsedBaseline < 1 || parsedBaseline > 1000) {
      setError("Please enter the actual measured manual baseline hours (1–1000h).");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await api.submitPilotFeedback(data.id, {
        reviewer_name: reviewerName,
        reviewer_role: reviewerRole,
        accuracy_score_1_to_5: accuracy,
        usability_score_1_to_5: usability,
        baseline_manual_hours: parsedBaseline,
        estimated_cost_variance_pct: isCm
          ? null
          : costVariance.trim()
          ? Number(costVariance)
          : null,
        comments,
        is_uat_draft: isDraft,
      });
      onSubmitted();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit pilot feedback.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-[2px]">
      <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden text-slate-900">
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Award className="w-5 h-5 text-cyan-400" />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-bold">
                  {isDraft ? "UAT Draft Feedback" : "Pilot & IED Evaluation Feedback"}
                </h3>
                {isDraft && (
                  <span className="text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-amber-400/20 text-amber-200 border border-amber-300/40">
                    Draft Run
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-300">
                Shimizu Engineering Pilot Telemetry (First-Output vs. Review-Ready Draft)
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

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
            <div>
              <div className="text-slate-500">Time to First Output (AI)</div>
              <div className="text-sm font-extrabold text-teal-700 tabular-nums">
                {aiSeconds.toFixed(2)}s
              </div>
            </div>
            <div>
              <div className="text-slate-500">Time to Review-Ready Draft</div>
              <div className="text-sm font-extrabold text-navy-900 tabular-nums">
                {reviewReadyMins} min ({reviewMins}m review)
              </div>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Measured Manual Baseline (hours)
            </label>
            <input
              type="number"
              required
              min={1}
              max={1000}
              step="0.5"
              value={baselineManualHours}
              onChange={(e) => setBaselineManualHours(e.target.value)}
              placeholder="Enter actual manual tender effort hours (e.g. 40)"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
            />
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Reviewer Name</label>
              <input
                type="text"
                required
                value={reviewerName}
                onChange={(e) => setReviewerName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Pilot Role</label>
              <select
                value={reviewerRole}
                disabled={isCm || isProcurement}
                onChange={(e) => setReviewerRole(e.target.value as PilotRoleType)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold disabled:bg-slate-100 disabled:text-slate-600"
              >
                {isCm ? (
                  <option value="cm">Construction Manager (CM)</option>
                ) : isProcurement ? (
                  <option value="procurement">Procurement Lead</option>
                ) : (
                  <>
                    <option value="pm">Project Manager (PM)</option>
                    <option value="tender_pm">Tender Project Manager</option>
                    <option value="dept_head">Engineering Dept. Head</option>
                    <option value="management">Shimizu Management</option>
                    <option value="ied">International Eng. Division (IED)</option>
                  </>
                )}
              </select>
            </div>
          </div>

          <div className={`grid ${isCm ? "grid-cols-2" : "grid-cols-3"} gap-3`}>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Accuracy (1–5)</label>
              <select
                value={accuracy}
                onChange={(e) => setAccuracy(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-bold"
              >
                {[5, 4, 3, 2, 1].map((v) => (
                  <option key={v} value={v}>{v} / 5</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Usability (1–5)</label>
              <select
                value={usability}
                onChange={(e) => setUsability(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-bold"
              >
                {[5, 4, 3, 2, 1].map((v) => (
                  <option key={v} value={v}>{v} / 5</option>
                ))}
              </select>
            </div>
            {!isCm && (
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Cost Var. (%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={costVariance}
                  onChange={(e) => setCostVariance(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                />
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Evaluation Comments (Indonesia / Overseas IED Notes)
            </label>
            <textarea
              rows={3}
              value={comments}
              onChange={(e) => setComments(e.target.value)}
              placeholder="Feedback on schedule logic, equipment sizing, and client deck readiness..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>

          <div className="pt-2 flex justify-end gap-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-bold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>
                {submitting
                  ? "Submitting..."
                  : isDraft
                  ? "Submit UAT Feedback"
                  : "Submit Pilot Feedback"}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
