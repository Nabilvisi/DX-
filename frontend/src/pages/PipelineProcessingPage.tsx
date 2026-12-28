import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CalendarRange,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  Download,
  FileSearch,
  Rocket,
  Sparkles,
} from "lucide-react";
import { api } from "../api/client";
import { TaskEditorDrawer } from "../components/TaskEditorDrawer";
import { useAuth } from "../context/AuthContext";
import type { PipelineStatusResponse, ViewModeType } from "../types/planie";

const STAGES = [
  {
    code: "PLAN",
    num: "1. PLAN",
    desc: "Parsing uploaded PDF specifications, drawings & MS Project schedules",
    icon: FileSearch,
  },
  {
    code: "GENERATE",
    num: "2. GENERATE",
    desc: "Matching project scope against historical SharePoint project benchmarks",
    icon: Database,
  },
  {
    code: "REVIEW",
    num: "3. REVIEW",
    desc: "Calculating Schedule S-Curve, Equipment, Manpower & Cash Flow models",
    icon: Cpu,
  },
  {
    code: "LAUNCH",
    num: "4. LAUNCH",
    desc: "Seeding WBS Tasks, Dashboard & Context-Aware AI Review Assistant",
    icon: Rocket,
  },
];

const AUTO_CONTINUE_KEY = "planie_auto_continue";
const PIPELINE_STALL_GRACE_MS = 5 * 60 * 1000;

export const PipelineProcessingPage: React.FC = () => {
  const { projectId } = useParams<{ projectId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const modeParam = (searchParams.get("mode") as ViewModeType | null) || undefined;
  const activeMode: ViewModeType = modeParam || user?.default_mode || "pm";

  const [autoContinue, setAutoContinue] = useState<boolean>(() => {
    return localStorage.getItem(AUTO_CONTINUE_KEY) === "true";
  });
  const [taskEditorOpen, setTaskEditorOpen] = useState(false);
  const [exportingDraft, setExportingDraft] = useState(false);
  const [draftNotice, setDraftNotice] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [isStuck, setIsStuck] = useState(false);
  const [pollEpoch, setPollEpoch] = useState(0);

  const [status, setStatus] = useState<PipelineStatusResponse>({
    id: projectId || "",
    title: "Technical Estimation Run",
    stage: "PLAN",
    stage_index: 1,
    progress_pct: 5,
    status_message: "Initializing estimation pipeline...",
    steps_completed: [],
    is_ready: false,
    milestones: [],
    ai_generation_seconds: null,
    sla_seconds: 300,
    sla_met: null,
    parsing_telemetry: [],
  });

  useEffect(() => {
    localStorage.setItem(AUTO_CONTINUE_KEY, String(autoContinue));
  }, [autoContinue]);

  useEffect(() => {
    if (!projectId) return;
    let active = true;
    let stopped = false;
    let redirected = false;
    let timer: ReturnType<typeof setInterval> | null = null;
    let lastProgress = -1;
    let lastStage = "";
    let lastChangeAt = Date.now();

    const stopPolling = () => {
      stopped = true;
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };

    const poll = async () => {
      if (stopped || !active) return;
      try {
        const res = await api.getPipelineStatus(projectId);
        if (!active || stopped) return;
        setStatus(res);
        if (res.progress_pct !== lastProgress || res.stage !== lastStage) {
          lastProgress = res.progress_pct;
          lastStage = res.stage;
          lastChangeAt = Date.now();
          setIsStuck(false);
        } else if (
          res.stage !== "LAUNCH" &&
          res.stage !== "FAILED" &&
          Date.now() - lastChangeAt >
            Math.max(PIPELINE_STALL_GRACE_MS, res.sla_seconds * 1000)
        ) {
          setIsStuck(true);
        }
        if (res.is_ready || res.stage === "LAUNCH" || res.stage === "FAILED") {
          stopPolling();
          setIsStuck(false);
        }
        if ((res.is_ready || res.stage === "LAUNCH") && autoContinue && !redirected) {
          redirected = true;
          setTimeout(() => {
            if (active) {
              navigate(`/projects/${projectId}/dashboard?mode=${activeMode}`, { replace: true });
            }
          }, 700);
        }
      } catch {
        // retry on next interval until stopped
      }
    };

    timer = setInterval(poll, 400);
    poll();
    return () => {
      active = false;
      stopPolling();
    };
  }, [projectId, navigate, activeMode, autoContinue, pollEpoch]);

  const handleRetryPipeline = async () => {
    if (!projectId || retrying) return;
    setRetrying(true);
    setDraftNotice(null);
    setIsStuck(false);
    try {
      const res = await api.retryPipeline(projectId);
      setStatus((prev) => ({
        ...prev,
        stage: (res.pipeline_stage as PipelineStatusResponse["stage"]) || "PLAN",
        stage_index: 1,
        progress_pct: res.pipeline_progress ?? 5,
        status_message: res.pipeline_message || "Retrying estimation pipeline...",
        is_ready: false,
        milestones: [],
      }));
      setPollEpoch((n) => n + 1);
    } catch (err) {
      setDraftNotice(err instanceof Error ? err.message : "Failed to retry pipeline.");
    } finally {
      setRetrying(false);
    }
  };

  const handleQuickDraftExport = async () => {
    if (!projectId) return;
    setExportingDraft(true);
    setDraftNotice(null);
    try {
      const { blob, filename } = await api.exportPptx(projectId, true, activeMode);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setDraftNotice(`Downloaded watermarked draft: ${filename} (${Math.round(blob.size / 1024)} KB)`);
    } catch (err) {
      setDraftNotice(err instanceof Error ? err.message : "Draft export failed.");
    } finally {
      setExportingDraft(false);
    }
  };

  const milestoneByStage = Object.fromEntries(
    (status.milestones || []).map((m) => [m.stage, m])
  );

  return (
    <div className="min-h-screen bg-blueprint-navy text-white flex flex-col justify-between p-6 sm:p-10">
      {/* Top Title */}
      <div className="max-w-5xl mx-auto w-full text-center space-y-3 pt-2">
        <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-white/10 border border-cyan-400/30 text-cyan-300 text-xs font-semibold">
          <Sparkles className="w-3.5 h-3.5 animate-pulse" />
          <span>PLANIE Automated Estimation Pipeline (Target SLA &lt; 5 Minutes)</span>
        </div>
        <h1 className="text-2xl sm:text-4xl font-extrabold tracking-tight">
          {status.stage === "FAILED"
            ? "Pipeline Encountered an Error"
            : status.is_ready
            ? "Technical Estimation Ready for Engineering Review"
            : "Generating Technical Estimation Architecture with AI"}
        </h1>
        <p className="text-sm text-slate-300">
          Project: <strong>{status.title}</strong> • Mode:{" "}
          <strong className="uppercase">{activeMode}</strong>
        </p>
      </div>

      {/* Central Blueprint Node Pipeline Visualization */}
      <div className="max-w-5xl mx-auto w-full my-6 bg-slate-900/70 border border-cyan-400/20 rounded-2xl p-6 sm:p-8 backdrop-blur-sm shadow-2xl space-y-6">
        <div>
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-cyan-300 mb-2">
            <span>{status.status_message}</span>
            <div className="flex items-center gap-3">
              {status.ai_generation_seconds !== null && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-200 border border-emerald-400/30 tabular-nums">
                  <Clock className="w-3 h-3" />
                  AI Duration: {status.ai_generation_seconds.toFixed(2)}s vs {status.sla_seconds}s SLA{" "}
                  {status.sla_met ? "(Met ✓)" : ""}
                </span>
              )}
              <span className="tabular-nums font-extrabold text-sm">{status.progress_pct}%</span>
            </div>
          </div>
          <div className="w-full h-2.5 bg-slate-800 rounded-full overflow-hidden">
            <div
              className={`h-full transition-all duration-500 ${
                status.stage === "FAILED"
                  ? "bg-red-500"
                  : "bg-gradient-to-r from-teal-400 via-cyan-400 to-blue-500"
              }`}
              style={{ width: `${status.progress_pct}%` }}
            />
          </div>
        </div>

        {(status.stage === "FAILED" || isStuck) && (
          <div className="p-4 rounded-xl bg-red-500/15 border border-red-400/40 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-2.5 text-xs text-red-200">
              <AlertTriangle className="w-5 h-5 text-red-400 shrink-0" />
              <span>
                {status.stage === "FAILED"
                  ? status.status_message
                  : "Processing is taking longer than expected. The server still reports this run as active, and status checks will continue. Retry is available only after the server reports a failure."}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {status.stage === "FAILED" && (
                <button
                  type="button"
                  disabled={retrying}
                  onClick={handleRetryPipeline}
                  className="px-4 py-2 rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs font-bold disabled:opacity-50"
                >
                  {retrying ? "Retrying..." : "Retry Failed Pipeline"}
                </button>
              )}
              <Link
                to="/configure"
                className="px-4 py-2 rounded-lg bg-white text-slate-900 text-xs font-bold"
              >
                Return to Configure
              </Link>
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {STAGES.map((st, idx) => {
            const stepNum = idx + 1;
            const milestone = milestoneByStage[st.code];
            const isDone = Boolean(milestone) || status.stage_index > stepNum || status.is_ready;
            const isCurrent = status.stage_index === stepNum && !status.is_ready && status.stage !== "FAILED";
            const IconComp = st.icon;

            return (
              <div
                key={st.code}
                className={`p-4 rounded-xl border transition flex items-start gap-3.5 ${
                  isDone
                    ? "bg-teal-500/15 border-teal-400/40"
                    : isCurrent
                    ? "bg-cyan-500/15 border-cyan-400 shadow-lg"
                    : "bg-white/5 border-white/10 opacity-55"
                }`}
              >
                <div
                  className={`p-2.5 rounded-lg shrink-0 ${
                    isDone
                      ? "bg-teal-500 text-slate-950"
                      : isCurrent
                      ? "bg-cyan-400 text-slate-950 animate-pulse"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {isDone ? (
                    <CheckCircle2 className="w-5 h-5" />
                  ) : (
                    <IconComp className="w-5 h-5" />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-extrabold tracking-wider text-cyan-300">
                      {st.num}
                    </span>
                    {milestone && (
                      <span className="text-[11px] font-bold text-teal-200 tabular-nums">
                        +{milestone.elapsed_seconds.toFixed(2)}s
                      </span>
                    )}
                  </div>
                  <p className="text-xs sm:text-sm font-semibold text-white mt-0.5 leading-snug">
                    {milestone ? milestone.title : st.desc}
                  </p>
                  {milestone && (
                    <p className="text-[11px] text-slate-300 mt-1 leading-relaxed">
                      {milestone.detail}
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Completion Action Bar */}
        {status.is_ready && projectId && (
          <div className="pt-4 border-t border-white/15 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={autoContinue}
                onChange={(e) => setAutoContinue(e.target.checked)}
                className="rounded border-slate-500 text-teal-500"
              />
              <span>Auto-continue to Dashboard on future runs</span>
            </label>

            <div className="flex flex-wrap items-center gap-2.5">
              {user?.role === "pm" && (
                <button
                  type="button"
                  onClick={() => setTaskEditorOpen(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-white/10 hover:bg-white/20 border border-white/15 text-xs font-bold text-white transition"
                >
                  <CalendarRange className="w-4 h-4 text-cyan-300" />
                  <span>Edit Schedule Tasks (WBS)</span>
                </button>
              )}

              <button
                type="button"
                disabled={exportingDraft}
                onClick={handleQuickDraftExport}
                className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-xs font-bold text-amber-200 transition disabled:opacity-50"
              >
                <Download className="w-4 h-4" />
                <span>{exportingDraft ? "Exporting..." : "Quick Export Draft Deck (.pptx)"}</span>
              </button>

              <button
                type="button"
                onClick={() =>
                  navigate(`/projects/${projectId}/dashboard?mode=${activeMode}`, { replace: true })
                }
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs sm:text-sm font-extrabold shadow-lg transition"
              >
                <span>Continue to Dashboard</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {draftNotice && (
          <div className="p-3 rounded-xl bg-teal-500/15 border border-teal-400/30 text-xs text-teal-100">
            {draftNotice}
          </div>
        )}
      </div>

      {/* Bottom 4-Stage Horizontal Bar */}
      <div className="max-w-5xl mx-auto w-full border-t border-white/15 pt-4">
        <div className="grid grid-cols-4 gap-2 text-center">
          {STAGES.map((st, idx) => {
            const activeOrDone = status.stage_index >= idx + 1;
            return (
              <div
                key={st.code}
                className={`py-2 px-3 rounded-lg text-xs sm:text-sm font-extrabold tracking-wide transition ${
                  activeOrDone
                    ? "bg-cyan-400/20 text-cyan-300 border border-cyan-400/40"
                    : "text-slate-500"
                }`}
              >
                {st.num}
              </div>
            );
          })}
        </div>
      </div>

      {projectId && (
        <TaskEditorDrawer
          projectId={projectId}
          open={taskEditorOpen}
          onClose={() => setTaskEditorOpen(false)}
          canEdit={user?.role === "pm"}
          activeMode={activeMode}
          onSaved={() => {
            navigate(`/projects/${projectId}/dashboard?mode=${activeMode}`);
          }}
        />
      )}
    </div>
  );
};
