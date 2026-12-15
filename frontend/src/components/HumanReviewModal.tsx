import React, { useEffect, useState } from "react";
import { CheckSquare, ClipboardCheck, ShieldAlert, X } from "lucide-react";
import type { ProjectDashboardResponse, ReviewChecklistModel } from "../types/planie";

interface Props {
  open: boolean;
  onClose: () => void;
  data: ProjectDashboardResponse;
  defaultReviewerName: string;
  onSubmitReview: (payload: {
    reviewer_name: string;
    checklist: ReviewChecklistModel;
    notes: string;
    approved: boolean;
  }) => Promise<void>;
  submitting: boolean;
}

export const HumanReviewModal: React.FC<Props> = ({
  open,
  onClose,
  data,
  defaultReviewerName,
  onSubmitReview,
  submitting,
}) => {
  const [reviewerName, setReviewerName] = useState(defaultReviewerName);
  const [notes, setNotes] = useState(
    data.latest_review?.notes ||
      "Benchmarked against Shimizu Jakarta Grade-A historical data; tower crane coverage and contingency verified."
  );
  const [checklist, setChecklist] = useState<ReviewChecklistModel>({
    substructure_duration_verified:
      data.latest_review?.checklist.substructure_duration_verified ?? false,
    equipment_quantities_confirmed:
      data.latest_review?.checklist.equipment_quantities_confirmed ?? false,
    manpower_histogram_checked:
      data.latest_review?.checklist.manpower_histogram_checked ?? false,
    cost_contingency_reviewed:
      data.latest_review?.checklist.cost_contingency_reviewed ?? false,
  });
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setReviewerName(data.latest_review?.reviewer_name || defaultReviewerName);
      if (data.latest_review) {
        setChecklist(data.latest_review.checklist);
        setNotes(data.latest_review.notes);
      }
      setErrorMsg(null);
    }
  }, [open, data.latest_review, defaultReviewerName]);

  if (!open) return null;

  const allChecked =
    checklist.substructure_duration_verified &&
    checklist.equipment_quantities_confirmed &&
    checklist.manpower_histogram_checked &&
    checklist.cost_contingency_reviewed;

  const toggleItem = (key: keyof ReviewChecklistModel) => {
    setChecklist((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleCheckAll = () => {
    setChecklist({
      substructure_duration_verified: true,
      equipment_quantities_confirmed: true,
      manpower_histogram_checked: true,
      cost_contingency_reviewed: true,
    });
  };

  const handleApprove = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!allChecked) {
      setErrorMsg("Please verify all 4 mandatory engineering review items before approving.");
      return;
    }
    setErrorMsg(null);
    try {
      await onSubmitReview({
        reviewer_name: reviewerName,
        checklist,
        notes,
        approved: true,
      });
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit review.");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/55 backdrop-blur-[2px]">
      <div className="w-full max-w-xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <ClipboardCheck className="w-5 h-5 text-teal-400" />
            <div>
              <h3 className="text-base font-bold">Mandatory Human-in-the-Loop Review Gate</h3>
              <p className="text-xs text-slate-300">
                Each project is unique — PM verification is mandatory prior to client publication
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

        <form onSubmit={handleApprove} className="p-6 space-y-4 max-h-[82vh] overflow-y-auto">
          {/* 10% AI / 90% Human Review Governance Bar from Slide 6 */}
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
            <div className="flex items-center justify-between text-[11px] font-bold mb-1.5">
              <span className="text-teal-700">10% AI Generation Time</span>
              <span className="text-navy-900">90% Engineering Human Review Focus</span>
            </div>
            <div className="w-full h-2 rounded-full overflow-hidden flex">
              <div className="w-[12%] bg-teal-500" />
              <div className="w-[88%] bg-[#132B5E]" />
            </div>
          </div>

          {errorMsg && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Engineering Verification Checklist
            </span>
            <button
              type="button"
              onClick={handleCheckAll}
              className="inline-flex items-center gap-1 text-xs font-semibold text-teal-700 hover:text-teal-800"
            >
              <CheckSquare className="w-3.5 h-3.5" />
              Verify All 4 Items
            </button>
          </div>

          <div className="space-y-2.5">
            {[
              {
                key: "substructure_duration_verified" as const,
                title: "Verified Substructure & Superstructure Schedule Durations",
                desc: `${data.effective_duration_months}-month timeline (${data.assumptions.duration_buffer_pct >= 0 ? "+" : ""}${data.assumptions.duration_buffer_pct}% buffer) checked against geotechnical & floor cycle constraints.`,
              },
              {
                key: "equipment_quantities_confirmed" as const,
                title: "Confirmed Heavy Plant Fleet & Site Office Logistics",
                desc: `${data.equipment_module.items[0]?.quantity}x Tower Cranes (${data.equipment_module.items[0]?.utilization_pct}% util) & ${data.equipment_module.site_logistics.recommended_site_office_sqm} m² Site Office confirmed.`,
              },
              {
                key: "manpower_histogram_checked" as const,
                title: "Reviewed CSA / MEP Manpower Histogram & Peak Headcount",
                desc: `${data.manpower_module.peak_workers} peak workers (${data.manpower_module.csa_share_pct}% CSA / ${data.manpower_module.mep_share_pct}% MEP) welfare & hoist capacity verified.`,
              },
              {
                key: "cost_contingency_reviewed" as const,
                title: "Validated Preliminary Cost Benchmark & Contingency Band",
                desc: data.cost_module
                  ? `$${data.cost_module.total_cost_millions.toFixed(1)}M (±${data.cost_module.confidence_band_pct}%) with ${data.assumptions.cost_contingency_pct}% contingency benchmarked vs. ${data.matched_benchmarks[0]?.project_code}.`
                  : "Reviewed preliminary cost envelope.",
              },
            ].map((item) => (
              <label
                key={item.key}
                className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition ${
                  checklist[item.key]
                    ? "bg-teal-50/50 border-teal-300"
                    : "bg-white border-slate-200 hover:border-slate-300"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checklist[item.key]}
                  onChange={() => toggleItem(item.key)}
                  className="mt-0.5 h-4 w-4 rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                />
                <div>
                  <div className="text-xs font-bold text-slate-900">{item.title}</div>
                  <div className="text-[11px] text-slate-500 mt-0.5">{item.desc}</div>
                </div>
              </label>
            ))}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Approving PM / Reviewer Name
              </label>
              <input
                type="text"
                required
                value={reviewerName}
                onChange={(e) => setReviewerName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Current Gate Status
              </label>
              <div
                className={`px-3 py-2 rounded-lg text-xs font-bold border ${
                  data.review_status === "approved"
                    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                    : "bg-amber-50 text-amber-700 border-amber-200"
                }`}
              >
                {data.review_status === "approved"
                  ? "Approved for Client Publication"
                  : "Draft — Pending PM Sign-Off"}
              </div>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Engineering Sign-Off Notes (Embedded in Executive PPTX Slide 2)
            </label>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Record site-specific assumptions, exclusions, or risk notes..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
            />
          </div>

          <div className="pt-2 flex items-center justify-end gap-2.5 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!allChecked || submitting}
              className="px-5 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-xs font-bold text-white shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {submitting ? "Recording Sign-Off..." : "Approve & Unlock Final Client Deck"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
