import React, { useCallback, useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  Award,
  BarChart3,
  Calculator,
  Calendar,
  CheckCircle2,
  ClipboardCheck,
  Database,
  Download,
  ExternalLink,
  FileCheck2,
  FileText,
  Lock,
  MessageSquareText,
  Sliders,
  Sparkles,
} from "lucide-react";
import { api } from "../api/client";
import { AiChatDrawer } from "../components/AiChatDrawer";
import { AssumptionsDrawer } from "../components/AssumptionsDrawer";
import { CostCashFlowCard } from "../components/CostCashFlowCard";
import { EquipmentGanttCard } from "../components/EquipmentGanttCard";
import { HumanReviewModal } from "../components/HumanReviewModal";
import { KpiStrip } from "../components/KpiStrip";
import { ManpowerChartCard } from "../components/ManpowerChartCard";
import { Navbar } from "../components/Navbar";
import { PilotFeedbackModal } from "../components/PilotFeedbackModal";
import { PilotKpiSummaryModal } from "../components/PilotKpiSummaryModal";
import { PrelimBoqDashboardCard } from "../components/PrelimBoqDashboardCard";
import { SCurveScheduleCard } from "../components/SCurveScheduleCard";
import { SystemStatusModal } from "../components/SystemStatusModal";
import { TaskEditorDrawer } from "../components/TaskEditorDrawer";
import { useAuth } from "../context/AuthContext";
import type {
  AssumptionsModel,
  ProjectDashboardResponse,
  ReviewChecklistModel,
  ViewModeType,
} from "../types/planie";

const MODE_LABELS: Record<ViewModeType, string> = {
  pm: "Project Management",
  construction: "Construction",
  procurement: "Procurement",
};

export const DashboardPage: React.FC = () => {
  const { projectId } = useParams<{ projectId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { user } = useAuth();

  const requestedMode = (searchParams.get("mode") as ViewModeType | null) || undefined;

  const [data, setData] = useState<ProjectDashboardResponse | null>(null);
  const [asOfMonth, setAsOfMonth] = useState<number | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [assumptionsOpen, setAssumptionsOpen] = useState(false);
  const [savingAssumptions, setSavingAssumptions] = useState(false);

  const [taskEditorOpen, setTaskEditorOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [submittingReview, setSubmittingReview] = useState(false);

  const [pilotFeedbackOpen, setPilotFeedbackOpen] = useState(false);
  const [pilotSummaryOpen, setPilotSummaryOpen] = useState(false);

  const [chatOpen, setChatOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const fetchDashboard = useCallback(
    async (modeOverride?: ViewModeType, monthOverride?: number) => {
      if (!projectId) return;
      try {
        const res = await api.getDashboard(projectId, modeOverride, monthOverride);
        setData(res);
        setAsOfMonth(res.as_of_month);
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load dashboard.");
      } finally {
        setLoading(false);
      }
    },
    [projectId]
  );

  const effectiveMode =
    requestedMode && user?.allowed_modes.includes(requestedMode) ? requestedMode : undefined;

  useEffect(() => {
    fetchDashboard(effectiveMode, undefined);
  }, [fetchDashboard, effectiveMode, user?.id, user?.role]);

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(null), 4500);
  };

  const handleModeSwitch = (nextMode: ViewModeType) => {
    setSearchParams({ mode: nextMode });
    fetchDashboard(nextMode, asOfMonth);
  };

  const handleMonthChange = (nextMonth: number) => {
    setAsOfMonth(nextMonth);
    fetchDashboard(data?.active_mode, nextMonth);
  };

  const handleSaveAssumptions = async (next: AssumptionsModel) => {
    if (!projectId || !data) return;
    setSavingAssumptions(true);
    try {
      const updated = await api.updateAssumptions(projectId, next, data.active_mode, asOfMonth);
      setData(updated);
      showToast("Assumptions updated — all Schedule, Equipment, Manpower & Cost charts recalculated.");
    } finally {
      setSavingAssumptions(false);
    }
  };

  const handleReviewSubmit = async (payload: {
    reviewer_name: string;
    checklist: ReviewChecklistModel;
    notes: string;
    approved: boolean;
  }) => {
    if (!projectId) return;
    setSubmittingReview(true);
    try {
      const updated = await api.submitReviewSignOff(projectId, payload);
      setData(updated);
      showToast("Human Review Sign-Off complete! Final Client PowerPoint (.pptx) unlocked.");
    } finally {
      setSubmittingReview(false);
    }
  };

  const handleExportPptx = async (draftPreview: boolean) => {
    if (!projectId || !data) return;
    if (!draftPreview && data.review_status !== "approved") {
      setReviewOpen(true);
      return;
    }
    setExporting(true);
    try {
      const { blob, filename } = await api.exportPptx(
        projectId,
        draftPreview,
        data.active_mode,
        asOfMonth
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Exported ${filename} (${Math.round(blob.size / 1024)} KB)`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "PowerPoint export failed.");
    } finally {
      setExporting(false);
    }
  };

  const handleExportScheduleFile = async (fmt: "xml" | "excel") => {
    if (!projectId || !data) return;
    setExporting(true);
    try {
      const { blob, filename } =
        fmt === "xml"
          ? await api.exportMspdiXml(projectId, data.active_mode)
          : await api.exportExcel(projectId, data.active_mode, asOfMonth);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Exported ${filename} (${Math.max(1, Math.round(blob.size / 1024))} KB)`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Schedule export failed.");
    } finally {
      setExporting(false);
    }
  };

  const handleExportOnePagerPdf = async (draftPreview: boolean) => {
    if (!projectId || !data) return;
    if (!draftPreview && data.review_status !== "approved") {
      setReviewOpen(true);
      return;
    }
    setExporting(true);
    try {
      const { blob, filename } = await api.exportOnePagerPdf(
        projectId,
        draftPreview,
        data.active_mode,
        asOfMonth
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Exported ${filename} (${Math.max(1, Math.round(blob.size / 1024))} KB)`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "One-Pager PDF export failed.");
    } finally {
      setExporting(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F4F7FA]">
        <Navbar />
        <div className="max-w-7xl mx-auto p-10 text-center text-sm font-semibold text-slate-500">
          Loading PLANIE Estimation Dashboard...
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="min-h-screen bg-[#F4F7FA]">
        <Navbar />
        <div className="max-w-2xl mx-auto mt-12 p-6 bg-white rounded-xl border border-red-200 text-red-700 text-sm font-semibold">
          {error || "Project not found."}
        </div>
      </div>
    );
  }

  const isApproved = data.review_status === "approved";
  const telemetry = data.parsed_highlights.parsing_telemetry || [];

  return (
    <div className="min-h-screen bg-[#F4F7FA] flex flex-col">
      <Navbar />

      {/* Sub-Header Project Command Bar */}
      <div className="bg-blueprint-navy text-white border-b border-slate-800 px-4 sm:px-6 py-4">
        <div className="max-w-[1440px] mx-auto flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4">
          {/* Left: Project Title, Client & Review Badge */}
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">{data.title}</h1>
              <span className="text-slate-400">•</span>
              <span className="text-sm font-semibold text-cyan-300">{data.client_name}</span>

              <span
                className={`inline-flex items-center gap-1.5 text-xs font-bold px-2.5 py-0.5 rounded-full border ${
                  isApproved
                    ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/40"
                    : "bg-amber-500/20 text-amber-200 border-amber-400/40"
                }`}
              >
                {isApproved ? (
                  <>
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                    Approved for Publication
                  </>
                ) : (
                  <>
                    <AlertCircle className="w-3.5 h-3.5 text-amber-400" />
                    Draft — Pending Review
                  </>
                )}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-300 tabular-nums">
              <span>{data.project_type_label}</span>
              <span>•</span>
              <span>GFA: {data.gfa_sqm.toLocaleString()} m²</span>
              <span>•</span>
              <span>Duration: {data.effective_duration_months} Months</span>
              <span>•</span>
              <span>
                Active Mode:{" "}
                <strong className="text-white">{MODE_LABELS[data.active_mode]} Mode</strong>
              </span>
              {data.ai_generation_seconds !== null && data.ai_generation_seconds !== undefined && (
                <>
                  <span>•</span>
                  <span className="text-teal-300 font-semibold">
                    AI Gen: {data.ai_generation_seconds.toFixed(2)}s
                  </span>
                </>
              )}
            </div>
          </div>

          {/* Right: Date Filter, Mode Pills, Review & PPTX Export Controls */}
          <div className="flex flex-wrap items-center gap-2">
            {/* Date Filter */}
            <div className="inline-flex items-center gap-1.5 bg-white/10 border border-white/15 rounded-lg px-2.5 py-1.5 text-xs">
              <Calendar className="w-3.5 h-3.5 text-cyan-300" />
              <span className="text-slate-300">Date:</span>
              <select
                aria-label="As-Of Date Filter"
                value={data.as_of_month}
                onChange={(e) => handleMonthChange(Number(e.target.value))}
                className="bg-transparent text-white font-bold focus:outline-none cursor-pointer"
              >
                {data.available_months.map((m) => (
                  <option key={m.month_index} value={m.month_index} className="text-slate-900">
                    M{m.month_index} — {m.full_label}
                  </option>
                ))}
              </select>
            </div>

            {/* System Integration Status Pill (PM Only) */}
            {data.can_edit_assumptions && (
              <SystemStatusModal
                onBenchmarksSynced={() => fetchDashboard(data.active_mode, asOfMonth)}
              />
            )}

            {/* Edit Assumptions (PM Only) */}
            {data.can_edit_assumptions && (
              <button
                type="button"
                onClick={() => setAssumptionsOpen(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 border border-white/15 text-xs font-bold text-white transition"
              >
                <Sliders className="w-3.5 h-3.5 text-cyan-300" />
                <span>Edit Assumptions</span>
              </button>
            )}

            {/* Mandatory Human Review Sign-Off (PM Only) */}
            {data.can_approve_review && (
              <button
                type="button"
                onClick={() => setReviewOpen(true)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold border transition ${
                  isApproved
                    ? "bg-emerald-600/30 hover:bg-emerald-600/40 border-emerald-400/40 text-emerald-100"
                    : "bg-amber-500 hover:bg-amber-400 border-amber-400 text-slate-950 shadow-sm"
                }`}
              >
                <ClipboardCheck className="w-3.5 h-3.5" />
                <span>{isApproved ? "Review Signed Off" : "Human Review Sign-Off"}</span>
              </button>
            )}

            {/* Pilot & UAT Telemetry Group */}
            <div className="inline-flex items-center rounded-lg bg-white/10 border border-white/15 overflow-hidden">
              {data.can_edit_assumptions && (
                <button
                  type="button"
                  onClick={() => setPilotSummaryOpen(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-cyan-200 hover:bg-white/10 transition border-r border-white/15"
                  title="View Pilot KPI Scorecard & Export CSV"
                >
                  <BarChart3 className="w-3.5 h-3.5" />
                  <span>Pilot KPI</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setPilotFeedbackOpen(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-teal-200 hover:bg-white/10 transition"
                title={
                  isApproved
                    ? "Submit Pilot & IED Usability Evaluation"
                    : "Submit UAT Draft Feedback"
                }
              >
                <Award className="w-3.5 h-3.5" />
                <span>{isApproved ? "Pilot Feedback" : "UAT Feedback"}</span>
              </button>
            </div>

            {/* Open BOQ Calculation Workspace in New Tab */}
            <a
              href={`/projects/${projectId}/boq?mode=${data.active_mode}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-500/20 hover:bg-teal-500/30 border border-teal-400/40 text-xs font-bold text-teal-200 transition"
              title="Open BOQ Calculation & Formula Library in a new browser tab"
            >
              <Calculator className="w-3.5 h-3.5 text-teal-300" />
              <span>BOQ Calculator</span>
              <ExternalLink className="w-3 h-3 opacity-80" />
            </a>

            {/* AI Review Chatbot Toggle */}
            <button
              type="button"
              onClick={() => setChatOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 text-xs font-bold text-cyan-200 transition"
            >
              <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
              <span>AI Genie Chat</span>
            </button>

            {/* Schedule Exports (.xml & .xlsx) */}
            <div className="inline-flex items-center rounded-lg bg-white/10 border border-white/15 overflow-hidden">
              <button
                type="button"
                disabled={exporting}
                onClick={() => handleExportScheduleFile("xml")}
                title="Download MS Project MSPDI (.xml)"
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-slate-200 hover:bg-white/10 transition disabled:opacity-50"
              >
                <Download className="w-3 h-3 text-cyan-300" />
                <span>.xml</span>
              </button>
              <button
                type="button"
                disabled={exporting}
                onClick={() => handleExportScheduleFile("excel")}
                title="Download Excel WBS & KPIs (.xlsx)"
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-slate-200 hover:bg-white/10 border-l border-white/15 transition disabled:opacity-50"
              >
                <Download className="w-3 h-3 text-emerald-300" />
                <span>.xlsx</span>
              </button>
              <button
                type="button"
                disabled={exporting}
                onClick={() => handleExportOnePagerPdf(!(isApproved && data.can_publish_final_deck))}
                title="Export 1-page A4 Executive Summary PDF"
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-cyan-100 hover:bg-white/10 border-l border-white/15 transition disabled:opacity-50"
              >
                <FileText className="w-3 h-3 text-cyan-300" />
                <span>Export One-Pager PDF</span>
              </button>
            </div>

            {/* PowerPoint (.pptx) Export Actions */}
            {isApproved && data.can_publish_final_deck ? (
              <button
                type="button"
                disabled={exporting}
                onClick={() => handleExportPptx(false)}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-extrabold shadow-md transition disabled:opacity-50"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{exporting ? "Generating..." : "Export Final Deck (.pptx)"}</span>
              </button>
            ) : (
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={exporting}
                  onClick={() => handleExportPptx(true)}
                  title="Exports 6-slide PPTX with DRAFT — PENDING PM REVIEW watermark"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/15 hover:bg-white/25 border border-white/20 text-xs font-bold text-white transition disabled:opacity-50"
                >
                  <Download className="w-3.5 h-3.5 text-amber-300" />
                  <span>{exporting ? "Exporting..." : "Draft Preview (.pptx)"}</span>
                </button>
                {data.can_approve_review && (
                  <button
                    type="button"
                    onClick={() => setReviewOpen(true)}
                    title="Complete Mandatory Human Review Sign-Off to unlock Final Client Deck"
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-800/80 border border-slate-600 text-xs font-bold text-slate-300 hover:text-white transition"
                  >
                    <Lock className="w-3 h-3 text-amber-400" />
                    <span>Publish Final (.pptx)</span>
                  </button>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Role-Aware Mode Switcher Strip */}
        <div className="max-w-[1440px] mx-auto mt-3 pt-3 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-slate-400 mr-1 font-medium">View Mode:</span>
            {(["pm", "construction", "procurement"] as ViewModeType[]).map((m) => {
              const allowed = data.allowed_modes.includes(m);
              const active = data.active_mode === m;
              return (
                <button
                  key={m}
                  type="button"
                  disabled={!allowed}
                  onClick={() => allowed && handleModeSwitch(m)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md font-bold transition ${
                    active
                      ? "bg-teal-500 text-slate-950"
                      : allowed
                      ? "bg-white/10 text-slate-200 hover:bg-white/20"
                      : "bg-white/5 text-slate-500 cursor-not-allowed"
                  }`}
                >
                  {!allowed && <Lock className="w-3 h-3" />}
                  <span>{MODE_LABELS[m]}</span>
                </button>
              );
            })}
          </div>

          <div className="text-slate-300 flex flex-wrap items-center gap-2">
            <Database className="w-3.5 h-3.5 text-cyan-400" />
            <span>
              SharePoint Benchmark Match:{" "}
              <strong className="text-white">
                {data.matched_benchmarks[0]?.project_code} — {data.matched_benchmarks[0]?.name} (
                {data.matched_benchmarks[0]?.similarity_pct}%)
              </strong>
            </span>
            {data.matched_benchmarks[0]?.is_weak_match && (
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-200 border border-amber-400/40">
                Weak Match (&lt;70%)
              </span>
            )}
            {data.matched_benchmarks[0]?.has_defaulted_fields && (
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-200 border border-sky-400/40">
                Contains Defaults ({data.matched_benchmarks[0]?.defaulted_fields?.length ?? 0})
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Toast Notification */}
      {toastMsg && (
        <div className="max-w-[1440px] w-full mx-auto px-4 sm:px-6 pt-3">
          <div className="p-3 rounded-xl bg-navy-900 text-white text-xs font-semibold flex items-center justify-between shadow-md border border-cyan-400/30">
            <div className="flex items-center gap-2">
              <FileCheck2 className="w-4 h-4 text-teal-400 shrink-0" />
              <span>{toastMsg}</span>
            </div>
            <button onClick={() => setToastMsg(null)} className="text-slate-400 hover:text-white">
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Main Dashboard Workspace */}
      <main className="max-w-[1440px] w-full mx-auto px-4 sm:px-6 pt-5 pb-24 sm:pb-20 space-y-5 flex-1">
        {/* Top 4 KPI Summary Strip */}
        <KpiStrip data={data} />

        {/* BOQ & Preliminaries (T&E) Snapshot Card */}
        {projectId && (
          <PrelimBoqDashboardCard
            projectId={projectId}
            activeMode={data.active_mode}
            costRestricted={Boolean(data.cost_restricted)}
          />
        )}

        {/* 2x2 Main Estimation Modules Grid */}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
          <SCurveScheduleCard
            data={data}
            canEditTasks={data.can_edit_assumptions}
            onEditTasks={() => setTaskEditorOpen(true)}
          />
          <EquipmentGanttCard data={data} />
          <ManpowerChartCard data={data} />
          <CostCashFlowCard data={data} />
        </div>

        {/* Bottom Historical SharePoint Benchmarks & Ingested Documents Telemetry */}
        <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 space-y-2.5">
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-400">
              Matched Historical SharePoint Project Benchmarks
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {data.matched_benchmarks.map((b) => (
                <div
                  key={b.project_code}
                  className={`p-3 rounded-xl border space-y-1.5 ${
                    b.is_weak_match
                      ? "bg-amber-50/70 border-amber-200"
                      : "bg-slate-50 border-slate-200/80"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[11px] font-bold text-teal-700 truncate">{b.project_code}</span>
                    <span
                      className={`text-[11px] font-extrabold px-1.5 py-0.5 rounded tabular-nums shrink-0 ${
                        b.is_weak_match
                          ? "bg-amber-200 text-amber-900"
                          : b.match_quality === "moderate"
                            ? "bg-sky-100 text-sky-800"
                            : "bg-teal-100 text-teal-800"
                      }`}
                    >
                      {b.similarity_pct}% match
                    </span>
                  </div>
                  <div className="text-xs font-bold text-slate-900 leading-snug">{b.name}</div>
                  <div className="text-[11px] text-slate-500 tabular-nums">
                    {b.gfa_sqm.toLocaleString()} m² • {b.actual_duration_months} mos
                    {b.unit_cost_usd_per_sqm
                      ? ` • $${b.unit_cost_usd_per_sqm.toLocaleString()}/m²`
                      : ""}
                  </div>
                  {(b.is_weak_match || b.has_defaulted_fields) && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {b.is_weak_match && (
                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-300">
                          Weak Match
                        </span>
                      )}
                      {b.has_defaulted_fields && (
                        <span
                          title={`Defaulted fields: ${(b.defaulted_fields || []).join(", ")}`}
                          className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-sky-50 text-sky-800 border border-sky-200"
                        >
                          {b.defaulted_fields?.length || 0} defaulted field(s)
                        </span>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-5 space-y-2.5 border-t lg:border-t-0 lg:border-l border-slate-100 pt-3 lg:pt-0 lg:pl-5">
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-400">
              Ingested Files &amp; Parsing Telemetry
            </h3>
            <div className="text-xs text-slate-600 space-y-2">
              <div className="tabular-nums">
                <strong>Schedule Activities:</strong> {data.parsed_highlights.total_tasks_parsed}{" "}
                tasks • <strong>Spec / Drawing Pages:</strong>{" "}
                {data.parsed_highlights.total_pdf_pages_parsed} pages •{" "}
                <strong>Schedule Source:</strong> <code>{data.schedule_source || "benchmark_template"}</code>
              </div>

              {telemetry.length > 0 && (
                <div className="space-y-1.5">
                  {telemetry.map((t, i) => (
                    <div
                      key={`${t.filename}-${i}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-slate-50 border border-slate-200/80 text-[11px]"
                    >
                      <span className="font-bold text-slate-800 truncate">{t.filename}</span>
                      <div className="flex items-center gap-1.5">
                        <span className="px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 font-semibold">
                          {t.extraction_method}
                        </span>
                        <span className="text-slate-500 tabular-nums">
                          {t.pages_processed}p
                          {t.ocr_confidence !== null && t.ocr_confidence !== undefined
                            ? ` • ${t.ocr_confidence}% conf`
                            : ""}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {data.parsed_highlights.detected_systems.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {data.parsed_highlights.detected_systems.slice(0, 7).map((sys) => (
                    <span
                      key={sys}
                      className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200"
                    >
                      {sys}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>
      </main>

      {/* Floating AI Genie Trigger Button */}
      {!chatOpen && (
        <button
          type="button"
          onClick={() => setChatOpen(true)}
          className="fixed bottom-4 right-4 sm:bottom-5 sm:right-5 z-30 px-3.5 py-2.5 sm:px-4 sm:py-3 rounded-full bg-[#0B1B3A] hover:bg-[#132B5E] text-white shadow-xl border border-cyan-400/40 flex items-center gap-2 text-xs font-extrabold transition"
        >
          <MessageSquareText className="w-4 h-4 text-cyan-400 shrink-0" />
          <span className="sm:hidden">Ask Genie</span>
          <span className="hidden sm:inline">Ask PLANIE Genie</span>
        </button>
      )}

      {/* Drawers & Modals */}
      <AssumptionsDrawer
        open={assumptionsOpen}
        onClose={() => setAssumptionsOpen(false)}
        data={data}
        onSave={handleSaveAssumptions}
        saving={savingAssumptions}
      />

      <TaskEditorDrawer
        projectId={data.id}
        open={taskEditorOpen}
        onClose={() => setTaskEditorOpen(false)}
        canEdit={data.can_edit_assumptions}
        activeMode={data.active_mode}
        asOfMonth={asOfMonth}
        wasApproved={isApproved}
        onSaved={(updated, resetToDraft) => {
          setData(updated);
          showToast(
            resetToDraft
              ? "Schedule recalculated — review reset to Draft for fresh PM sign-off."
              : "Schedule recalculated — S-Curve, Equipment, Manpower & Cash Flow updated."
          );
        }}
      />

      <HumanReviewModal
        open={reviewOpen}
        onClose={() => setReviewOpen(false)}
        data={data}
        defaultReviewerName={user?.full_name || "Project Manager"}
        onSubmitReview={handleReviewSubmit}
        submitting={submittingReview}
      />

      <PilotFeedbackModal
        open={pilotFeedbackOpen}
        onClose={() => setPilotFeedbackOpen(false)}
        data={data}
        defaultName={user?.full_name || "Project Manager"}
        onSubmitted={() => showToast("Pilot & IED evaluation feedback recorded!")}
      />

      <PilotKpiSummaryModal
        open={pilotSummaryOpen}
        onClose={() => setPilotSummaryOpen(false)}
      />

      <AiChatDrawer
        projectId={data.id}
        activeMode={data.active_mode}
        open={chatOpen}
        onClose={() => setChatOpen(false)}
      />
    </div>
  );
};
