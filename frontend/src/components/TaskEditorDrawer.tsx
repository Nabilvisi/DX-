import React, { useEffect, useState } from "react";
import { CalendarRange, Download, Lock, Plus, Save, Trash2, X } from "lucide-react";
import { api } from "../api/client";
import type { ProjectDashboardResponse, ProjectTaskRow, WorkPackageTaskType } from "../types/planie";

interface Props {
  projectId: string;
  open: boolean;
  onClose: () => void;
  canEdit: boolean;
  activeMode: "pm" | "construction" | "procurement";
  asOfMonth?: number;
  wasApproved?: boolean;
  onSaved: (updated: ProjectDashboardResponse, resetToDraft: boolean) => void;
}

const WORK_PACKAGES: WorkPackageTaskType[] = [
  "Substructure",
  "Superstructure",
  "Façade",
  "Finishing",
  "MEP",
];

function addDaysIso(baseIso: string, days: number): string {
  const dt = new Date(`${baseIso}T00:00:00Z`);
  if (Number.isNaN(dt.getTime())) return baseIso;
  dt.setUTCDate(dt.getUTCDate() + Math.round(days));
  return dt.toISOString().slice(0, 10);
}

function diffDaysIso(baseIso: string, targetIso: string): number {
  const d0 = new Date(`${baseIso}T00:00:00Z`).getTime();
  const d1 = new Date(`${targetIso}T00:00:00Z`).getTime();
  if (Number.isNaN(d0) || Number.isNaN(d1)) return 0;
  return Math.round((d1 - d0) / 86400000);
}

export const TaskEditorDrawer: React.FC<Props> = ({
  projectId,
  open,
  onClose,
  canEdit,
  activeMode,
  asOfMonth,
  wasApproved,
  onSaved,
}) => {
  const [tasks, setTasks] = useState<ProjectTaskRow[]>([]);
  const [version, setVersion] = useState<number>(1);
  const [scheduleSource, setScheduleSource] = useState<string>("benchmark_template");
  const [projectStart, setProjectStart] = useState<string>("2026-06-01");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !projectId) return;
    setLoading(true);
    setError(null);
    api
      .getTasks(projectId)
      .then((res) => {
        setTasks(res.tasks);
        setVersion(res.version);
        setScheduleSource(res.schedule_source);
        setProjectStart(res.project_start_date || "2026-06-01");
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to load WBS tasks.");
      })
      .finally(() => setLoading(false));
  }, [open, projectId]);

  if (!open) return null;

  const totalWeight = tasks.reduce((sum, t) => sum + Number(t.weight_pct || 0), 0);

  const updateRow = (idx: number, patch: Partial<ProjectTaskRow>) => {
    setTasks((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  };

  const handleStartDateChange = (idx: number, newStartIso: string) => {
    const daysOffset = Math.max(0, diffDaysIso(projectStart, newStartIso));
    const startWeek = Math.max(1, Math.floor(daysOffset / 7) + 1);
    updateRow(idx, { start_week: startWeek });
  };

  const handleFinishDateChange = (idx: number, newFinishIso: string) => {
    const row = tasks[idx];
    const startIso = addDaysIso(projectStart, (row.start_week - 1) * 7);
    const spanDays = Math.max(4, diffDaysIso(startIso, newFinishIso));
    const durWeeks = Math.max(0.5, Number((spanDays / 7).toFixed(1)));
    updateRow(idx, { duration_weeks: durWeeks });
  };

  const handleAddRow = () => {
    const nextIdx = tasks.length + 1;
    const lastEnd = tasks.reduce(
      (maxW, t) => Math.max(maxW, t.start_week + Math.round(t.duration_weeks)),
      1
    );
    setTasks((prev) => [
      ...prev,
      {
        wbs_code: `${nextIdx}.1`,
        task_name: "New Construction Activity",
        work_package: "Finishing",
        start_week: Math.max(1, lastEnd - 2),
        duration_weeks: 4.0,
        weight_pct: 5.0,
        percent_complete: 0,
      },
    ]);
  };

  const handleDeleteRow = (idx: number) => {
    if (tasks.length <= 1) return;
    setTasks((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSave = async () => {
    if (!canEdit) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateTasks(projectId, tasks, activeMode, asOfMonth, version);
      onSaved(updated, Boolean(wasApproved));
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save WBS tasks.");
    } finally {
      setSaving(false);
    }
  };

  const handleDownloadSchedule = async (fmt: "xml" | "excel") => {
    setError(null);
    try {
      const res =
        fmt === "xml"
          ? await api.exportMspdiXml(projectId, activeMode)
          : await api.exportExcel(projectId, activeMode, asOfMonth);
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Schedule export failed.");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-[1px]">
      <div className="w-full max-w-5xl bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
        <div className="px-6 py-4 bg-[#0B1B3A] text-white flex items-center justify-between">
          <div className="flex items-center gap-3">
            <CalendarRange className="w-5 h-5 text-cyan-400" />
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-base font-bold">Edit Schedule Tasks (WBS)</h3>
                <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-white/10 text-cyan-200 tabular-nums">
                  v{version} • {scheduleSource}
                </span>
              </div>
              <p className="text-xs text-slate-300">
                Inline task duration, dates, weight % &amp; work package editor — recalculates S-Curve, Equipment, Manpower &amp; Cash Flow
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

        <div className="flex-1 overflow-auto p-5 space-y-4">
          {!canEdit && (
            <div className="p-3 rounded-xl bg-slate-100 border border-slate-200 text-xs text-slate-700 flex items-center gap-2">
              <Lock className="w-4 h-4 text-slate-500" />
              <span>Read-only WBS view. Only Project Managers can edit and recalculate schedule tasks.</span>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
              {error}
            </div>
          )}

          {loading ? (
            <div className="py-12 text-center text-sm text-slate-500">Loading WBS schedule tasks...</div>
          ) : (
            <div className="overflow-x-auto border border-slate-200 rounded-xl">
              <table className="w-full text-left border-collapse text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="py-2.5 px-2.5 w-16">WBS</th>
                    <th className="py-2.5 px-2.5 min-w-[210px]">Task Name</th>
                    <th className="py-2.5 px-2.5 w-36">Work Package</th>
                    <th className="py-2.5 px-2.5 w-32">Start</th>
                    <th className="py-2.5 px-2.5 w-32">Finish</th>
                    <th className="py-2.5 px-2.5 w-20">Dur (wks)</th>
                    <th className="py-2.5 px-2.5 w-20">Weight %</th>
                    <th className="py-2.5 px-2.5 w-20">% Done</th>
                    {canEdit && <th className="py-2.5 px-2 w-10" />}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {tasks.map((row, idx) => {
                    const startIso = addDaysIso(projectStart, (row.start_week - 1) * 7);
                    const finishIso = addDaysIso(startIso, Math.max(1, row.duration_weeks * 7));
                    const handleDownloadSchedule = async (fmt: "xml" | "excel") => {
    setError(null);
    try {
      const res =
        fmt === "xml"
          ? await api.exportMspdiXml(projectId, activeMode)
          : await api.exportExcel(projectId, activeMode, asOfMonth);
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Schedule export failed.");
    }
  };

  return (
                      <tr key={idx} className="hover:bg-slate-50/70">
                        <td className="p-2">
                          <input
                            type="text"
                            disabled={!canEdit}
                            value={row.wbs_code}
                            onChange={(e) => updateRow(idx, { wbs_code: e.target.value })}
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-xs tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            disabled={!canEdit}
                            value={row.task_name}
                            onChange={(e) => updateRow(idx, { task_name: e.target.value })}
                            className="w-full rounded border border-slate-300 px-2 py-1 text-xs font-medium disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <select
                            disabled={!canEdit}
                            value={row.work_package}
                            onChange={(e) =>
                              updateRow(idx, {
                                work_package: e.target.value as WorkPackageTaskType,
                              })
                            }
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-xs disabled:bg-slate-50"
                          >
                            {WORK_PACKAGES.map((wp) => (
                              <option key={wp} value={wp}>
                                {wp}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="p-2">
                          <input
                            type="date"
                            disabled={!canEdit}
                            value={startIso}
                            onChange={(e) => handleStartDateChange(idx, e.target.value)}
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-[11px] tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="date"
                            disabled={!canEdit}
                            value={finishIso}
                            onChange={(e) => handleFinishDateChange(idx, e.target.value)}
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-[11px] tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="number"
                            min={0.5}
                            max={300}
                            step={0.5}
                            disabled={!canEdit}
                            value={row.duration_weeks}
                            onChange={(e) =>
                              updateRow(idx, { duration_weeks: Math.max(0.5, Number(e.target.value)) })
                            }
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-xs font-bold tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="number"
                            min={0}
                            max={100}
                            step={0.5}
                            disabled={!canEdit}
                            value={row.weight_pct}
                            onChange={(e) =>
                              updateRow(idx, { weight_pct: Math.max(0, Number(e.target.value)) })
                            }
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-xs tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="number"
                            min={0}
                            max={100}
                            step={5}
                            disabled={!canEdit}
                            value={row.percent_complete}
                            onChange={(e) =>
                              updateRow(idx, {
                                percent_complete: Math.min(100, Math.max(0, Number(e.target.value))),
                              })
                            }
                            className="w-full rounded border border-slate-300 px-1.5 py-1 text-xs tabular-nums disabled:bg-slate-50"
                          />
                        </td>
                        {canEdit && (
                          <td className="p-2 text-center">
                            <button
                              type="button"
                              onClick={() => handleDeleteRow(idx)}
                              disabled={tasks.length <= 1}
                              className="text-slate-400 hover:text-red-600 disabled:opacity-30"
                              title="Delete Task"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="px-6 py-3.5 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-4 text-xs">
            <span className="font-semibold text-slate-600 tabular-nums">
              Tasks: <strong className="text-slate-900">{tasks.length}</strong>
            </span>
            <span className="font-semibold text-slate-600 tabular-nums">
              Total Weight:{" "}
              <strong className={Math.abs(totalWeight - 100) < 1 ? "text-teal-700" : "text-amber-700"}>
                {totalWeight.toFixed(1)}%
              </strong>{" "}
              <span className="text-[11px] text-slate-400">(auto-normalized to 100% on save)</span>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => handleDownloadSchedule("xml")}
              className="inline-flex items-center gap-1 px-2.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-bold text-slate-700"
              title="Download MS Project MSPDI (.xml)"
            >
              <Download className="w-3.5 h-3.5 text-blue-600" />
              <span>MS Project (.xml)</span>
            </button>
            <button
              type="button"
              onClick={() => handleDownloadSchedule("excel")}
              className="inline-flex items-center gap-1 px-2.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-bold text-slate-700"
              title="Download Styled Excel Workbook (.xlsx)"
            >
              <Download className="w-3.5 h-3.5 text-emerald-600" />
              <span>Excel (.xlsx)</span>
            </button>
            {canEdit && (
              <button
                type="button"
                onClick={handleAddRow}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-bold text-slate-700"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add Task</span>
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-100"
            >
              Close
            </button>
            {canEdit && (
              <button
                type="button"
                disabled={saving || tasks.length === 0}
                onClick={handleSave}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold shadow-sm disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{saving ? "Recalculating..." : "Save Tasks & Recalculate"}</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
