import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Archive,
  ArchiveRestore,
  ArrowRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FileText,
  HardHat,
  Image as ImageIcon,
  Lock,
  Search,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api } from "../api/client";
import { Navbar } from "../components/Navbar";
import { useAuth } from "../context/AuthContext";
import type { ProjectSummaryItem, ViewModeType } from "../types/planie";

type SamplePresetKey = "commercial_tower" | "industrial_plant" | "mixed_use_complex";

const SAMPLE_PRESETS: Record<
  SamplePresetKey,
  {
    label: string;
    title: string;
    clientName: string;
    projectType: string;
    gfaSqm: number;
    durationMonths: number;
    summary: string;
  }
> = {
  commercial_tower: {
    label: "Commercial Tower (62,000 m² • 24m)",
    title: "Commercial Tower Development",
    clientName: "Client Executive Board",
    projectType: "high_rise_commercial",
    gfaSqm: 62000,
    durationMonths: 24,
    summary: "28-task CBD tower schedule + technical spec PDF",
  },
  industrial_plant: {
    label: "Industrial Plant (48,000 m² • 16m)",
    title: "Cikarang Precision Manufacturing & EV Plant",
    clientName: "PT Nusantara Mobility Manufacturing",
    projectType: "industrial_factory",
    gfaSqm: 48000,
    durationMonths: 16,
    summary: "17-task PEB steel & cleanroom MEP schedule + spec PDF",
  },
  mixed_use_complex: {
    label: "Mixed-Use Complex (82,000 m² • 28m)",
    title: "Thamrin Mixed-Use Podium & Executive Complex",
    clientName: "PT Sentra Urban Properti",
    projectType: "mixed_use",
    gfaSqm: 82000,
    durationMonths: 28,
    summary: "20-task top-down 4-basement podium & tower schedule + spec PDF",
  },
};

const MODE_CARDS: {
  mode: ViewModeType;
  title: string;
  badge: string;
  desc: string;
  icon: React.ReactNode;
}[] = [
  {
    mode: "pm",
    title: "Project Management Mode",
    badge: "PM & Tender Management",
    desc: "Complete estimation dataset: Schedule S-Curve, Equipment Gantt, Manpower, Preliminary Cost, Cash Flow & Final PPTX Deck Export.",
    icon: <ShieldCheck className="w-5 h-5 text-teal-600" />,
  },
  {
    mode: "construction",
    title: "Construction Mode",
    badge: "Construction Manager (CM)",
    desc: "Operational execution view: Schedule S-Curve, Work Packages, Equipment fleet, Site Office sizing & Manpower (hides commercial margins).",
    icon: <HardHat className="w-5 h-5 text-blue-600" />,
  },
  {
    mode: "procurement",
    title: "Procurement Mode",
    badge: "Procurement Lead",
    desc: "Supply chain & commercial claims view: S-Curve, Progress Claims schedule, Long-Lead Equipment/Material PO dates & Cash Flow.",
    icon: <ShoppingBag className="w-5 h-5 text-purple-600" />,
  },
];

export const UploadConfigurePage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [selectedPreset, setSelectedPreset] = useState<SamplePresetKey>("commercial_tower");
  const [title, setTitle] = useState("Commercial Tower Development");
  const [clientName, setClientName] = useState("Client Executive Board");
  const [projectType, setProjectType] = useState("high_rise_commercial");
  const [gfaSqm, setGfaSqm] = useState<number>(62000);
  const [durationMonths, setDurationMonths] = useState<number>(24);
  const [selectedMode, setSelectedMode] = useState<ViewModeType>(user?.default_mode || "pm");

  const [files, setFiles] = useState<File[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [uploadPct, setUploadPct] = useState<number>(0);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recentProjects, setRecentProjects] = useState<ProjectSummaryItem[]>([]);
  const [totalProjects, setTotalProjects] = useState<number>(0);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [filterType, setFilterType] = useState<string>("");
  const [filterStatus, setFilterStatus] = useState<"" | "draft" | "approved">("");
  const [showArchived, setShowArchived] = useState<boolean>(false);
  const [pageOffset, setPageOffset] = useState<number>(0);
  const [listBusyId, setListBusyId] = useState<string | null>(null);
  const pageSize = 5;

  const isPmUser = user?.role === "pm";

  const refreshProjectList = (offsetOverride?: number) => {
    const targetOffset = offsetOverride !== undefined ? offsetOverride : pageOffset;
    api
      .listProjectsPaged({
        q: searchQuery,
        project_type: filterType,
        review_status: filterStatus,
        include_archived: showArchived,
        offset: targetOffset,
        limit: pageSize,
      })
      .then(({ items, totalCount }) => {
        setRecentProjects(items);
        setTotalProjects(totalCount);
      })
      .catch(() => {});
  };

  useEffect(() => {
    if (user) {
      setSelectedMode(user.default_mode);
    }
  }, [user]);

  useEffect(() => {
    refreshProjectList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchQuery, filterType, filterStatus, showArchived, pageOffset]);

  const handleToggleArchive = async (proj: ProjectSummaryItem) => {
    setListBusyId(proj.id);
    setError(null);
    try {
      if (proj.is_archived) {
        await api.unarchiveProject(proj.id);
      } else {
        await api.archiveProject(proj.id);
      }
      refreshProjectList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update project archive state.");
    } finally {
      setListBusyId(null);
    }
  };

  const handleDeleteProject = async (proj: ProjectSummaryItem) => {
    const confirmed = window.confirm(
      `Permanently delete project "${proj.title}" and all its WBS tasks, reviews, and chat history?`
    );
    if (!confirmed) return;
    setListBusyId(proj.id);
    setError(null);
    try {
      await api.deleteProject(proj.id);
      const nextOffset =
        recentProjects.length === 1 && pageOffset >= pageSize ? pageOffset - pageSize : pageOffset;
      setPageOffset(nextOffset);
      refreshProjectList(nextOffset);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete project.");
    } finally {
      setListBusyId(null);
    }
  };

  const validateAndAddFiles = (incoming: FileList | File[]) => {
    const validExt = [".pdf", ".xlsx", ".csv", ".xml", ".dxf", ".png", ".jpg", ".jpeg"];
    const accepted: File[] = [];
    for (const f of Array.from(incoming)) {
      const lower = f.name.toLowerCase();
      if (!validExt.some((ext) => lower.endsWith(ext))) {
        setError(
          `Unsupported file "${f.name}". Allowed: .pdf, .xlsx, .csv, .xml, .dxf, .png, .jpg.`
        );
        return;
      }
      accepted.push(f);
    }
    setError(null);
    setFiles((prev) => [...prev, ...accepted]);
    setUploadPct(100);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      validateAndAddFiles(e.dataTransfer.files);
    }
  };

  const handlePresetChange = (presetKey: SamplePresetKey) => {
    setSelectedPreset(presetKey);
    const preset = SAMPLE_PRESETS[presetKey];
    setTitle(preset.title);
    setClientName(preset.clientName);
    setProjectType(preset.projectType);
    setGfaSqm(preset.gfaSqm);
    setDurationMonths(preset.durationMonths);
  };

  const launchEstimation = async (useSample: boolean) => {
    setSubmitting(true);
    setError(null);
    setUploadPct(15);
    try {
      const fd = new FormData();
      if (useSample) {
        const preset = SAMPLE_PRESETS[selectedPreset];
        fd.append("title", preset.title);
        fd.append("client_name", preset.clientName);
        fd.append("project_type", preset.projectType);
        fd.append("gfa_sqm", String(preset.gfaSqm));
        fd.append("target_duration_months", String(preset.durationMonths));
        fd.append("selected_mode", selectedMode);
        fd.append("use_sample", "true");
        fd.append("sample_preset", selectedPreset);
      } else {
        fd.append("title", title);
        fd.append("client_name", clientName);
        fd.append("project_type", projectType);
        fd.append("gfa_sqm", String(gfaSqm));
        fd.append("target_duration_months", String(durationMonths));
        fd.append("selected_mode", selectedMode);
        fd.append("use_sample", files.length === 0 ? "true" : "false");
        if (files.length === 0) {
          fd.append("sample_preset", selectedPreset);
        }
        for (const f of files) {
          fd.append("files", f);
        }
      }

      const created = await api.createProjectWithProgress(fd, (pct) => setUploadPct(pct));
      navigate(`/projects/${created.id}/processing?mode=${selectedMode}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start estimation pipeline.");
      setSubmitting(false);
    }
  };

  const renderFileIcon = (name: string) => {
    const lower = name.toLowerCase();
    if (lower.endsWith(".pdf")) return <FileText className="w-3.5 h-3.5 text-red-600" />;
    if (lower.endsWith(".png") || lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".dxf")) {
      return <ImageIcon className="w-3.5 h-3.5 text-blue-600" />;
    }
    return <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600" />;
  };

  return (
    <div className="min-h-screen bg-[#F4F7FA] flex flex-col">
      <Navbar />

      {/* Deep Engineering Navy Hero Banner */}
      <div className="bg-blueprint-navy text-white pt-8 pb-24 px-4 sm:px-6">
        <div className="max-w-5xl mx-auto flex flex-col md:flex-row md:items-center md:justify-between gap-6">
          <div className="space-y-2.5 max-w-2xl">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 border border-cyan-400/30 text-cyan-300 text-xs font-semibold">
              <Sparkles className="w-3.5 h-3.5" />
              <span>Drawings, Specs &amp; MS Project Schedule to Client-Ready Deck Automation</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
              Configure Technical Estimation Workspace
            </h1>
            <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
              Upload consultant PDFs (native or scanned), CAD drawings (<code>.dxf</code>,{" "}
              <code>.png</code>, <code>.jpg</code>), or MS Project schedules (<code>.xlsx</code>,{" "}
              <code>.csv</code>, <code>.xml</code>) to benchmark against Shimizu&apos;s Historical
              SharePoint Data Bank.
            </p>
          </div>

          {/* One-Click Multi-Typology Sample Project Loader */}
          <div className="shrink-0 space-y-2 md:min-w-[310px]">
            <div className="flex flex-col gap-1.5">
              <label
                htmlFor="sample-preset-select"
                className="text-[11px] font-bold uppercase tracking-wider text-cyan-200"
              >
                Sample Typology Preset
              </label>
              <select
                id="sample-preset-select"
                value={selectedPreset}
                disabled={submitting}
                onChange={(e) => handlePresetChange(e.target.value as SamplePresetKey)}
                className="w-full rounded-xl bg-white/10 border border-white/20 px-3 py-2 text-xs font-semibold text-white focus:outline-none focus:ring-2 focus:ring-cyan-400"
              >
                {(Object.keys(SAMPLE_PRESETS) as SamplePresetKey[]).map((key) => (
                  <option key={key} value={key} className="text-slate-900">
                    {SAMPLE_PRESETS[key].label}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              disabled={submitting}
              onClick={() => launchEstimation(true)}
              className="w-full px-5 py-3 rounded-xl bg-gradient-to-r from-teal-500 to-cyan-500 hover:from-teal-400 hover:to-cyan-400 text-slate-950 font-extrabold text-xs sm:text-sm shadow-lg flex items-center justify-center gap-2 transition disabled:opacity-50"
            >
              <Sparkles className="w-4 h-4" />
              <span>Load Sample ({SAMPLE_PRESETS[selectedPreset].title.split(" ")[0]} Preset)</span>
            </button>
            <p className="text-[11px] text-cyan-200/80 text-center md:text-right">
              {SAMPLE_PRESETS[selectedPreset].summary}
            </p>
          </div>
        </div>
      </div>

      {/* Main Configuration Card Overlapping Hero */}
      <main className="max-w-5xl w-full mx-auto px-4 sm:px-6 -mt-16 pb-14 space-y-8">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            launchEstimation(false);
          }}
          className="bg-white rounded-2xl border border-slate-200 shadow-lg p-6 sm:p-8 space-y-7"
        >
          {error && (
            <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
              {error}
            </div>
          )}

          {/* Section 1: Project Metadata Form */}
          <div>
            <h2 className="text-sm font-extrabold uppercase tracking-wider text-slate-400 mb-3.5">
              1. Project Scope &amp; Metadata
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
              <div className="lg:col-span-3">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Project Title
                </label>
                <input
                  type="text"
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g., Commercial Tower Development"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div className="lg:col-span-3">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Client / Stakeholder
                </label>
                <input
                  type="text"
                  required
                  value={clientName}
                  onChange={(e) => setClientName(e.target.value)}
                  placeholder="e.g., Client Executive Board"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div className="lg:col-span-2">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Project Building Type
                </label>
                <select
                  value={projectType}
                  onChange={(e) => setProjectType(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-teal-500"
                >
                  <option value="high_rise_commercial">High-Rise Commercial</option>
                  <option value="industrial_factory">Industrial / Factory</option>
                  <option value="residential">Residential High-Rise</option>
                  <option value="infrastructure">Infrastructure / Data Center</option>
                  <option value="mixed_use">Mixed-Use Development</option>
                </select>
              </div>

              <div className="lg:col-span-2">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Gross Floor Area (GFA in m²)
                </label>
                <input
                  type="number"
                  min={1000}
                  max={1000000}
                  step={500}
                  required
                  value={gfaSqm}
                  onChange={(e) => setGfaSqm(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div className="lg:col-span-2">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Target Duration (Months)
                </label>
                <input
                  type="number"
                  min={6}
                  max={72}
                  required
                  value={durationMonths}
                  onChange={(e) => setDurationMonths(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
            </div>
          </div>

          {/* Section 2: Role-Aware Mode Selector */}
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3.5">
              <h2 className="text-sm font-extrabold uppercase tracking-wider text-slate-400">
                2. Select Role-Based Output Mode
              </h2>
              <span className="text-xs text-slate-500">
                Signed in as <strong className="text-slate-800">{user?.title_badge}</strong>
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
              {MODE_CARDS.map((card) => {
                const allowed = user?.allowed_modes.includes(card.mode) ?? false;
                const active = selectedMode === card.mode;
                return (
                  <button
                    key={card.mode}
                    type="button"
                    disabled={!allowed}
                    onClick={() => allowed && setSelectedMode(card.mode)}
                    className={`text-left p-4 rounded-xl border transition relative ${
                      active
                        ? "bg-teal-50/60 border-teal-500 ring-2 ring-teal-500/20"
                        : allowed
                        ? "bg-white border-slate-200 hover:border-slate-300"
                        : "bg-slate-50 border-slate-200 opacity-60 cursor-not-allowed"
                    }`}
                  >
                    <div className="flex items-center justify-between mb-2">
                      <div className="p-2 rounded-lg bg-slate-100">{card.icon}</div>
                      {!allowed ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-200 text-slate-600">
                          <Lock className="w-3 h-3" /> Restricted
                        </span>
                      ) : active ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-teal-600 text-white">
                          <CheckCircle2 className="w-3 h-3" /> Selected
                        </span>
                      ) : null}
                    </div>
                    <div className="text-sm font-bold text-slate-900">{card.title}</div>
                    <div className="text-[11px] font-semibold text-slate-400 mt-0.5">
                      {card.badge}
                    </div>
                    <p className="text-xs text-slate-600 mt-2 leading-relaxed">{card.desc}</p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Section 3: Drag-and-Drop File Ingestion */}
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3.5">
              <h2 className="text-sm font-extrabold uppercase tracking-wider text-slate-400">
                3. Drawings, Technical Specs &amp; MS Project Schedule Upload
              </h2>
              <div className="flex items-center gap-3 text-xs">
                <a
                  href="/api/sample-files/commercial_tower_schedule.csv"
                  download
                  className="inline-flex items-center gap-1 font-semibold text-teal-700 hover:text-teal-800"
                >
                  <Download className="w-3.5 h-3.5" />
                  Sample Schedule (.csv)
                </a>
                <a
                  href="/api/sample-files/commercial_tower_specs.pdf"
                  download
                  className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:text-blue-800"
                >
                  <Download className="w-3.5 h-3.5" />
                  Sample Spec (.pdf)
                </a>
              </div>
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
              className={`rounded-2xl border-2 border-dashed p-7 text-center cursor-pointer transition ${
                dragActive
                  ? "border-teal-500 bg-teal-50/50"
                  : "border-slate-300 hover:border-teal-400 bg-slate-50/60"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.xlsx,.csv,.xml,.dxf,.png,.jpg,.jpeg"
                className="hidden"
                onChange={(e) => e.target.files && validateAndAddFiles(e.target.files)}
              />
              <div className="w-11 h-11 rounded-full bg-white border border-slate-200 shadow-sm mx-auto flex items-center justify-center text-teal-600">
                <UploadCloud className="w-5 h-5" />
              </div>
              <p className="mt-3 text-sm font-bold text-slate-800">
                Drag and drop or click to upload Consultant Specs, CAD Drawings &amp; MS Project files
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Supports Technical Specs / Scanned PDFs (<code>.pdf</code>), Drawings (
                <code>.dxf</code>, <code>.png</code>, <code>.jpg</code>), and Schedules (
                <code>.xlsx</code>, <code>.csv</code>, <code>.xml</code> MSPDI)
              </p>

              {(files.length > 0 || submitting) && (
                <div className="max-w-md mx-auto mt-4">
                  <div className="w-full h-2 bg-slate-200 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-teal-600 transition-all duration-300"
                      style={{ width: `${uploadPct}%` }}
                    />
                  </div>
                  <p className="text-[11px] font-bold text-teal-700 mt-1 tabular-nums">
                    {uploadPct}% ready
                  </p>
                </div>
              )}
            </div>

            {files.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2">
                {files.map((f, idx) => (
                  <div
                    key={`${f.name}-${idx}`}
                    className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-800"
                  >
                    {renderFileIcon(f.name)}
                    <span>{f.name}</span>
                    <span className="text-slate-400 tabular-nums">
                      ({Math.max(1, Math.round(f.size / 1024))} KB)
                    </span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setFiles((prev) => prev.filter((_, i) => i !== idx));
                      }}
                      className="text-slate-400 hover:text-red-600"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Submit Action */}
          <div className="pt-2 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <p className="text-xs text-slate-500">
              {files.length === 0
                ? "No custom files attached — PLANIE will combine your metadata with baseline Commercial Tower templates & SharePoint benchmarks."
                : `${files.length} file(s) staged for AI parsing & SharePoint benchmarking.`}
            </p>
            <button
              type="submit"
              disabled={submitting}
              className="px-6 py-3 rounded-xl bg-[#0B1B3A] hover:bg-[#132B5E] text-white font-bold text-sm shadow-md flex items-center justify-center gap-2 transition disabled:opacity-50"
            >
              <span>{submitting ? "Initializing Pipeline..." : "Generate Estimation"}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </form>

        {/* Recent Project Runs (APP02 Search, Filter, Pagination, Archive & Delete) */}
        <section className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-extrabold text-slate-900">
                Project Estimation Runs
              </h3>
              <p className="text-xs text-slate-500 tabular-nums">
                {totalProjects} project{totalProjects === 1 ? "" : "s"} matching current filters
              </p>
            </div>
            <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={showArchived}
                onChange={(e) => {
                  setShowArchived(e.target.checked);
                  setPageOffset(0);
                }}
                className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
              />
              <span>Show archived</span>
            </label>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
            <div className="sm:col-span-6 relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value);
                  setPageOffset(0);
                }}
                placeholder="Search by project title or client..."
                className="w-full pl-8 pr-3 py-2 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>
            <div className="sm:col-span-3">
              <select
                value={filterType}
                onChange={(e) => {
                  setFilterType(e.target.value);
                  setPageOffset(0);
                }}
                className="w-full px-2.5 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700"
              >
                <option value="">All typologies</option>
                <option value="high_rise_commercial">High-Rise Commercial</option>
                <option value="industrial_factory">Industrial / Factory</option>
                <option value="mixed_use">Mixed-Use</option>
                <option value="residential">Residential</option>
                <option value="infrastructure">Infrastructure / Data Center</option>
              </select>
            </div>
            <div className="sm:col-span-3">
              <select
                value={filterStatus}
                onChange={(e) => {
                  setFilterStatus(e.target.value as "" | "draft" | "approved");
                  setPageOffset(0);
                }}
                className="w-full px-2.5 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700"
              >
                <option value="">All review statuses</option>
                <option value="draft">Draft</option>
                <option value="approved">Approved</option>
              </select>
            </div>
          </div>

          {recentProjects.length === 0 ? (
            <div className="py-6 text-center text-xs text-slate-500 border border-dashed border-slate-200 rounded-xl">
              No project estimation runs match your current search or filters.
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {recentProjects.map((p) => {
                const busy = listBusyId === p.id;
                return (
                  <div
                    key={p.id}
                    className={`py-3 flex flex-wrap items-center justify-between gap-3 ${
                      p.is_archived ? "opacity-75" : ""
                    }`}
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-bold text-slate-900">{p.title}</span>
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            p.review_status === "approved"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-amber-50 text-amber-700 border border-amber-200"
                          }`}
                        >
                          {p.review_status === "approved"
                            ? "Approved for Publication"
                            : "Draft — Pending Review"}
                        </span>
                        {p.is_archived && (
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-300">
                            Archived
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-500 tabular-nums mt-0.5">
                        {p.client_name} • {p.gfa_sqm.toLocaleString()} m² •{" "}
                        {p.target_duration_months} months
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {isPmUser && (
                        <>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleToggleArchive(p)}
                            title={p.is_archived ? "Restore project" : "Archive project"}
                            className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-xs font-semibold text-slate-600 transition flex items-center gap-1 disabled:opacity-50"
                          >
                            {p.is_archived ? (
                              <>
                                <ArchiveRestore className="w-3.5 h-3.5" />
                                <span>Restore</span>
                              </>
                            ) : (
                              <>
                                <Archive className="w-3.5 h-3.5" />
                                <span>Archive</span>
                              </>
                            )}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDeleteProject(p)}
                            title="Delete project permanently"
                            className="px-2.5 py-1.5 rounded-lg border border-red-200 hover:bg-red-50 text-xs font-semibold text-red-600 transition flex items-center gap-1 disabled:opacity-50"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                            <span>Delete</span>
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          navigate(`/projects/${p.id}/dashboard?mode=${selectedMode}`)
                        }
                        className="px-3.5 py-1.5 rounded-lg bg-slate-100 hover:bg-teal-50 hover:text-teal-800 text-xs font-bold text-slate-700 transition flex items-center gap-1.5"
                      >
                        <span>Open in {selectedMode.toUpperCase()} Mode</span>
                        <ArrowRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {totalProjects > pageSize && (
            <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-600 tabular-nums">
              <span>
                Showing {pageOffset + 1}–{Math.min(pageOffset + recentProjects.length, totalProjects)} of{" "}
                {totalProjects}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={pageOffset === 0}
                  onClick={() => setPageOffset(Math.max(0, pageOffset - pageSize))}
                  className="px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-50 font-semibold flex items-center gap-1 disabled:opacity-40"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  <span>Prev</span>
                </button>
                <button
                  type="button"
                  disabled={pageOffset + pageSize >= totalProjects}
                  onClick={() => setPageOffset(pageOffset + pageSize)}
                  className="px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-50 font-semibold flex items-center gap-1 disabled:opacity-40"
                >
                  <span>Next</span>
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
};
