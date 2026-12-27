import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Database,
  Download,
  FileSpreadsheet,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { api, BenchmarkUploadError } from "../api/client";
import { useAuth } from "../context/AuthContext";
import type {
  BenchmarkExcelUploadResponse,
  BenchmarkSyncResponse,
  LlmTestResponse,
  SystemMetricsResponse,
  SystemReadinessResponse,
} from "../types/planie";

interface Props {
  onBenchmarksSynced?: () => void;
}

const COMPONENT_LABELS: Record<string, string> = {
  sharepoint_graph: "SharePoint / Microsoft Graph",
  llm_provider: "AI Genie LLM Provider",
  ocr_vision: "Scanned PDF OCR & Vision AI",
  auth_mode: "Authentication & Entra ID SSO",
  database_engine: "Persistence Database Engine",
};

export const SystemStatusModal: React.FC<Props> = ({ onBenchmarksSynced }) => {
  const { user } = useAuth();
  const isPm = user?.role === "pm";
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [readiness, setReadiness] = useState<SystemReadinessResponse | null>(null);
  const [metrics, setMetrics] = useState<SystemMetricsResponse | null>(null);
  const [open, setOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncResult, setSyncResult] = useState<BenchmarkSyncResponse | null>(null);
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);
  const [uploadingExcel, setUploadingExcel] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [excelResult, setExcelResult] = useState<BenchmarkExcelUploadResponse | null>(null);
  const [excelErrorMsg, setExcelErrorMsg] = useState<string | null>(null);
  const [excelRowErrors, setExcelRowErrors] = useState<string[]>([]);
  const [testingLlm, setTestingLlm] = useState(false);
  const [llmResult, setLlmResult] = useState<LlmTestResponse | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadReadiness = async () => {
    try {
      const res = await api.getSystemReadiness();
      setReadiness(res);
    } catch {
      // ignore background status fetch failure
    }
    if (isPm) {
      try {
        const m = await api.getSystemMetrics(24);
        setMetrics(m);
      } catch {
        // ignore optional telemetry fetch failure
      }
    }
  };

  useEffect(() => {
    loadReadiness();
  }, [isPm]);

  const entries = readiness ? Object.entries(readiness.components) : [];
  const liveCount = entries.filter(([, c]) => c.status === "LIVE").length;
  const totalCount = entries.length || 5;
  const allLive = liveCount === totalCount && totalCount > 0;

  const handleSyncSharePoint = async () => {
    setSyncing(true);
    setErrMsg(null);
    try {
      const res = await api.syncSharePointBenchmarks();
      setSyncResult(res);
      await loadReadiness();
      onBenchmarksSynced?.();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "SharePoint sync failed.");
    } finally {
      setSyncing(false);
    }
  };

  const handleTestLlm = async () => {
    setTestingLlm(true);
    setErrMsg(null);
    try {
      const res = await api.testLlmConnection();
      setLlmResult(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "LLM probe failed.");
    } finally {
      setTestingLlm(false);
    }
  };

  const handleDownloadTemplate = async () => {
    setDownloadingTemplate(true);
    setExcelErrorMsg(null);
    setExcelRowErrors([]);
    try {
      const { blob, filename } = await api.downloadBenchmarkTemplate();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExcelErrorMsg(err instanceof Error ? err.message : "Template download failed.");
    } finally {
      setDownloadingTemplate(false);
    }
  };

  const handleExcelSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    setUploadingExcel(true);
    setUploadProgress(0);
    setExcelResult(null);
    setExcelErrorMsg(null);
    setExcelRowErrors([]);
    try {
      const res = await api.uploadBenchmarkExcel(file, (pct) => setUploadProgress(pct));
      setExcelResult(res);
      await loadReadiness();
      onBenchmarksSynced?.();
    } catch (err) {
      if (err instanceof BenchmarkUploadError) {
        setExcelErrorMsg(err.message);
        setExcelRowErrors(err.rowErrors);
      } else {
        setExcelErrorMsg(err instanceof Error ? err.message : "Excel benchmark upload failed.");
      }
    } finally {
      setUploadingExcel(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          loadReadiness();
        }}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-bold border transition ${
          allLive
            ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/40 hover:bg-emerald-500/30"
            : "bg-amber-500/20 text-amber-200 border-amber-400/40 hover:bg-amber-500/30"
        }`}
        title="Inspect System Integration Readiness"
      >
        <Activity className="w-3.5 h-3.5" />
        <span>System: {liveCount}/{totalCount} LIVE</span>
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-[2px]">
          <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden text-slate-900">
            <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <Database className="w-5 h-5 text-cyan-400" />
                <div>
                  <h3 className="text-base font-bold">System Integration Readiness</h3>
                  <p className="text-xs text-slate-300">
                    Environment: <strong className="uppercase">{readiness?.app_env || "dev"}</strong> •{" "}
                    Mode: <strong className="uppercase">{readiness?.overall_mode || "demo"}</strong>
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-6 space-y-4 max-h-[80vh] overflow-y-auto">
              {errMsg && (
                <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
                  {errMsg}
                </div>
              )}

              <div className="space-y-2.5">
                {entries.map(([key, comp]) => (
                  <div
                    key={key}
                    className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/70 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-extrabold text-slate-900">
                          {COMPONENT_LABELS[key] || key}
                        </span>
                        <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-slate-200/70 text-slate-700">
                          {comp.active_provider}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">{comp.detail}</p>
                    </div>
                    <span
                      className={`shrink-0 inline-flex items-center gap-1 text-[11px] font-extrabold px-2.5 py-1 rounded-full border ${
                        comp.status === "LIVE"
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                          : comp.status === "LOCAL_FALLBACK"
                          ? "bg-amber-50 text-amber-700 border-amber-200"
                          : "bg-slate-100 text-slate-700 border-slate-300"
                      }`}
                    >
                      {comp.status === "LIVE" ? (
                        <CheckCircle2 className="w-3.5 h-3.5" />
                      ) : (
                        <ShieldAlert className="w-3.5 h-3.5" />
                      )}
                      {comp.status}
                    </span>
                  </div>
                ))}
              </div>

              {syncResult && (
                <div className="p-3 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-900">
                  <strong>SharePoint Sync Result:</strong> {syncResult.status} via{" "}
                  <code>{syncResult.source}</code> — <strong>{syncResult.record_count}</strong>{" "}
                  historical benchmarks loaded.
                </div>
              )}

              {llmResult && (
                <div
                  className={`p-3 rounded-xl border text-xs ${
                    llmResult.success
                      ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                      : "bg-amber-50 border-amber-200 text-amber-900"
                  }`}
                >
                  <strong>LLM Probe ({llmResult.provider_used}):</strong> {llmResult.detail} (
                  {llmResult.latency_ms} ms)
                </div>
              )}

              {isPm && metrics && (
                <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-extrabold text-slate-900">
                      Live UAT Telemetry ({metrics.window_hours}h)
                    </div>
                    <span className="text-[11px] font-semibold text-slate-500 tabular-nums">
                      {metrics.active_users_total} users • {metrics.pilot_feedback_count} feedback
                    </span>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                    <div className="p-2 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-[10px] font-semibold uppercase text-slate-500">AI Chats</div>
                      <div className="text-sm font-extrabold text-slate-900 tabular-nums">
                        {metrics.chat_turns_window}
                      </div>
                      <div className="text-[10px] text-slate-500 tabular-nums">
                        {metrics.wbs_tool_invocations_window} WBS checks
                      </div>
                    </div>
                    <div className="p-2 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-[10px] font-semibold uppercase text-slate-500">Chat Latency</div>
                      <div className="text-sm font-extrabold text-teal-700 tabular-nums">
                        {metrics.avg_chat_latency_ms !== null ? `${Math.round(metrics.avg_chat_latency_ms)} ms` : "—"}
                      </div>
                      <div className="text-[10px] text-slate-500 tabular-nums">
                        P95: {metrics.p95_chat_latency_ms !== null ? `${metrics.p95_chat_latency_ms} ms` : "—"}
                      </div>
                    </div>
                    <div className="p-2 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-[10px] font-semibold uppercase text-slate-500">Fallback Rate</div>
                      <div
                        className={`text-sm font-extrabold tabular-nums ${
                          metrics.fallback_rate_pct > 25 ? "text-amber-700" : "text-emerald-700"
                        }`}
                      >
                        {metrics.fallback_rate_pct.toFixed(1)}%
                      </div>
                      <div className="text-[10px] text-slate-500 tabular-nums">
                        local_llm: {metrics.chat_by_provider.local_llm || 0}
                      </div>
                    </div>
                    <div className="p-2 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-[10px] font-semibold uppercase text-slate-500">Runs &amp; Outbox</div>
                      <div className="text-sm font-extrabold text-slate-900 tabular-nums">
                        {metrics.projects_window} runs
                      </div>
                      <div className="text-[10px] text-slate-500 tabular-nums">
                        Q:{metrics.outbox_counts.QUEUED || 0} / DEAD:{metrics.outbox_counts.DEAD || 0}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {isPm && (
                <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/80 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <FileSpreadsheet className="w-4 h-4 text-teal-600 shrink-0" />
                      <div>
                        <div className="text-xs font-extrabold text-slate-900">
                          Historical Benchmarks (Excel)
                        </div>
                        <p className="text-[11px] text-slate-500">
                          Download template or upload validated .xlsx projects to update benchmarks atomically
                        </p>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {excelResult && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-[11px] font-extrabold text-emerald-700 tabular-nums">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Synced {excelResult.total_benchmarks} projects
                        </span>
                      )}
                      <button
                        type="button"
                        disabled={downloadingTemplate || uploadingExcel}
                        onClick={handleDownloadTemplate}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white hover:bg-slate-100 border border-slate-300 text-slate-800 text-xs font-bold disabled:opacity-50"
                      >
                        <Download className="w-3.5 h-3.5 text-slate-600" />
                        <span>{downloadingTemplate ? "Downloading..." : "Download Template (.xlsx)"}</span>
                      </button>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".xlsx"
                        onChange={handleExcelSelected}
                        className="hidden"
                        aria-label="Upload Excel (.xlsx)"
                      />
                      <button
                        type="button"
                        disabled={uploadingExcel}
                        onClick={() => fileInputRef.current?.click()}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold disabled:opacity-50"
                      >
                        <Upload className="w-3.5 h-3.5" />
                        <span>
                          {uploadingExcel ? `Uploading ${uploadProgress}%...` : "Upload Excel (.xlsx)"}
                        </span>
                      </button>
                    </div>
                  </div>

                  {uploadingExcel && (
                    <div className="w-full bg-slate-200 rounded-full h-1.5 overflow-hidden">
                      <div
                        className="bg-teal-600 h-1.5 transition-all duration-150"
                        style={{ width: `${Math.max(8, uploadProgress)}%` }}
                      />
                    </div>
                  )}

                  {excelResult && (
                    <div className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
                      <strong>{excelResult.detail}</strong> ({excelResult.rows_validated} rows validated).
                    </div>
                  )}

                  {excelErrorMsg && (
                    <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-xs text-red-800 space-y-1">
                      <div className="font-bold">{excelErrorMsg}</div>
                      {excelRowErrors.length > 0 && (
                        <ul className="list-disc pl-4 space-y-0.5 max-h-32 overflow-y-auto text-[11px] text-red-700">
                          {excelRowErrors.map((errLine, idx) => (
                            <li key={idx}>{errLine}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              )}

              <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={syncing}
                    onClick={handleSyncSharePoint}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#0B1B3A] hover:bg-[#132B5E] text-white text-xs font-bold disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
                    <span>{syncing ? "Syncing..." : "Sync SharePoint Now"}</span>
                  </button>
                  <button
                    type="button"
                    disabled={testingLlm}
                    onClick={handleTestLlm}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold disabled:opacity-50"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>{testingLlm ? "Testing..." : "Test LLM Connection"}</span>
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
};
