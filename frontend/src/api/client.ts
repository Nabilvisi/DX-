import type {
  AssumptionsModel,
  AuthConfigResponse,
  BenchmarkExcelUploadResponse,
  BenchmarkSyncResponse,
  BOQItemInput,
  BOQOutlineParams,
  BOQSummaryResponse,
  PrivateRateCreatePayload,
  PrivateRateImportResponse,
  PrivateRateItem,
  PrivateRateTierResolveResponse,
  ChangePasswordResponse,
  ChatCitation,
  ChatHistoryResponse,
  ChatMessageItem,
  DemoAccountInfo,
  FormulaPreviewResponse,
  FormulaRoundingMode,
  FormulaTemplate,
  FormulaTemplateCreatePayload,
  LlmTestResponse,
  PilotFeedbackItem,
  PilotFeedbackPayload,
  PilotSummaryResponse,
  PipelineStatusResponse,
  ProjectDashboardResponse,
  ProjectSummaryItem,
  ProjectTaskRow,
  ProjectTasksResponse,
  ReviewChecklistModel,
  SystemMetricsResponse,
  SystemReadinessResponse,
  TokenResponse,
  UserInfo,
  ViewModeType,
} from "../types/planie";

const TOKEN_KEY = "planie_jwt_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

export class BenchmarkUploadError extends Error {
  rowErrors: string[];
  statusCode: number;

  constructor(message: string, statusCode: number, rowErrors: string[] = []) {
    super(message);
    this.name = "BenchmarkUploadError";
    this.statusCode = statusCode;
    this.rowErrors = rowErrors;
  }
}

async function apiFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(url, { ...options, headers });
  if (!resp.ok) {
    let errDetail = `Request failed (${resp.status})`;
    try {
      const payload = await resp.json();
      if (payload?.detail) {
        errDetail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(errDetail);
  }
  return (await resp.json()) as T;
}

export const api = {
  getAuthConfig: () => apiFetch<AuthConfigResponse>("/api/auth/config"),

  getDemoAccounts: () => apiFetch<DemoAccountInfo[]>("/api/auth/demo-accounts"),

  login: (email: string, password: string) =>
    apiFetch<TokenResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  entraSession: async (entraAccessToken: string): Promise<TokenResponse> => {
    const resp = await fetch("/api/auth/entra/session", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${entraAccessToken}`,
        "Content-Type": "application/json",
      },
    });
    if (!resp.ok) {
      let detail = `Entra SSO exchange failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = err.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return (await resp.json()) as TokenResponse;
  },

  getMe: () => apiFetch<UserInfo>("/api/auth/me"),

  changePassword: (currentPassword: string, newPassword: string) =>
    apiFetch<ChangePasswordResponse>("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    }),

  getSystemReadiness: () => apiFetch<SystemReadinessResponse>("/api/system/readiness"),

  getSystemMetrics: (windowHours = 24) =>
    apiFetch<SystemMetricsResponse>(`/api/system/metrics?window_hours=${windowHours}`),

  testLlmConnection: () =>
    apiFetch<LlmTestResponse>("/api/system/test-llm", { method: "POST" }),

  syncSharePointBenchmarks: () =>
    apiFetch<BenchmarkSyncResponse>("/api/benchmarks/sync", { method: "POST" }),

  downloadBenchmarkTemplate: async (): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch("/api/benchmarks/template", {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      let detail = `Template download failed (${resp.status})`;
      try {
        const payload = await resp.json();
        if (payload?.detail) {
          detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
        }
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    return {
      blob: await resp.blob(),
      filename: match ? match[1] : "shimizu_benchmarks_template.xlsx",
    };
  },

  uploadBenchmarkExcel: (
    file: File,
    onUploadProgress?: (pct: number) => void
  ): Promise<BenchmarkExcelUploadResponse> => {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/benchmarks/upload-excel");
      const token = getStoredToken();
      if (token) {
        xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      }
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onUploadProgress) {
          onUploadProgress(Math.round((ev.loaded / ev.total) * 100));
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(JSON.parse(xhr.responseText) as BenchmarkExcelUploadResponse);
          return;
        }
        try {
          const payload = JSON.parse(xhr.responseText);
          const detail = payload?.detail;
          if (detail && typeof detail === "object" && Array.isArray(detail.errors)) {
            reject(
              new BenchmarkUploadError(
                String(detail.message || `Excel validation failed (${xhr.status})`),
                xhr.status,
                detail.errors.map((item: unknown) => String(item))
              )
            );
            return;
          }
          const msg =
            typeof detail === "string"
              ? detail
              : detail
              ? JSON.stringify(detail)
              : `Excel upload failed (${xhr.status})`;
          reject(new BenchmarkUploadError(msg, xhr.status));
        } catch {
          reject(new BenchmarkUploadError(`Excel upload failed (${xhr.status})`, xhr.status));
        }
      };
      xhr.onerror = () =>
        reject(new BenchmarkUploadError("Network error while uploading benchmark workbook.", 0));
      const formData = new FormData();
      formData.append("file", file);
      xhr.send(formData);
    });
  },

  listProjects: (params?: {
    q?: string;
    project_type?: string;
    review_status?: "draft" | "approved" | "";
    include_archived?: boolean;
    offset?: number;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    if (params?.project_type) qs.set("project_type", params.project_type);
    if (params?.review_status) qs.set("review_status", params.review_status);
    if (params?.include_archived) qs.set("include_archived", "true");
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<ProjectSummaryItem[]>(`/api/projects${suffix}`);
  },

  listProjectsPaged: async (params?: {
    q?: string;
    project_type?: string;
    review_status?: "draft" | "approved" | "";
    include_archived?: boolean;
    offset?: number;
    limit?: number;
  }): Promise<{ items: ProjectSummaryItem[]; totalCount: number }> => {
    const qs = new URLSearchParams();
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    if (params?.project_type) qs.set("project_type", params.project_type);
    if (params?.review_status) qs.set("review_status", params.review_status);
    if (params?.include_archived) qs.set("include_archived", "true");
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    const token = getStoredToken();
    const res = await fetch(`/api/projects${suffix}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch {
        // ignore JSON parse error
      }
      throw new Error(detail);
    }
    const items = (await res.json()) as ProjectSummaryItem[];
    const totalRaw = Number(res.headers.get("X-Total-Count") ?? items.length);
    return { items, totalCount: Number.isFinite(totalRaw) ? totalRaw : items.length };
  },

  archiveProject: (projectId: string) =>
    apiFetch<ProjectSummaryItem>(`/api/projects/${projectId}/archive`, { method: "POST" }),

  unarchiveProject: (projectId: string) =>
    apiFetch<ProjectSummaryItem>(`/api/projects/${projectId}/unarchive`, { method: "POST" }),

  deleteProject: async (projectId: string): Promise<void> => {
    const token = getStoredToken();
    const res = await fetch(`/api/projects/${projectId}`, {
      method: "DELETE",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      let detail = `Delete failed (${res.status})`;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch {
        // ignore JSON parse error
      }
      throw new Error(detail);
    }
  },

  createProjectWithProgress: (
    formData: FormData,
    onUploadProgress?: (pct: number) => void
  ): Promise<{ id: string; title: string; pipeline_stage: string; pipeline_progress: number }> => {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/projects");
      const token = getStoredToken();
      if (token) {
        xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      }
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onUploadProgress) {
          onUploadProgress(Math.round((ev.loaded / ev.total) * 100));
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(JSON.parse(xhr.responseText));
        } else {
          try {
            const err = JSON.parse(xhr.responseText);
            reject(new Error(err.detail || `Upload failed (${xhr.status})`));
          } catch {
            reject(new Error(`Upload failed (${xhr.status})`));
          }
        }
      };
      xhr.onerror = () => reject(new Error("Network error while uploading project files."));
      xhr.send(formData);
    });
  },

  getPipelineStatus: (projectId: string) =>
    apiFetch<PipelineStatusResponse>(`/api/projects/${projectId}/status`),

  retryPipeline: (projectId: string) =>
    apiFetch<{
      id: string;
      pipeline_stage: string;
      pipeline_progress: number;
      pipeline_message: string;
      job_id?: number;
      job_status?: string;
    }>(`/api/projects/${projectId}/retry`, { method: "POST" }),

  getDashboard: (projectId: string, mode?: ViewModeType, asOfMonth?: number) => {
    const params = new URLSearchParams();
    if (mode) params.set("mode", mode);
    if (asOfMonth !== undefined) params.set("as_of_month", String(asOfMonth));
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<ProjectDashboardResponse>(`/api/projects/${projectId}${qs}`);
  },

  getTasks: (projectId: string) =>
    apiFetch<ProjectTasksResponse>(`/api/projects/${projectId}/tasks`),

  updateTasks: (
    projectId: string,
    tasks: ProjectTaskRow[],
    mode?: ViewModeType,
    asOfMonth?: number,
    expectedVersion?: number
  ) => {
    const params = new URLSearchParams();
    if (mode) params.set("mode", mode);
    if (asOfMonth !== undefined) params.set("as_of_month", String(asOfMonth));
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<ProjectDashboardResponse>(`/api/projects/${projectId}/tasks${qs}`, {
      method: "PATCH",
      body: JSON.stringify({
        tasks,
        ...(expectedVersion !== undefined ? { expected_task_version: expectedVersion } : {}),
      }),
    });
  },

  updateAssumptions: (
    projectId: string,
    payload: AssumptionsModel,
    mode?: ViewModeType,
    asOfMonth?: number
  ) => {
    const params = new URLSearchParams();
    if (mode) params.set("mode", mode);
    if (asOfMonth !== undefined) params.set("as_of_month", String(asOfMonth));
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<ProjectDashboardResponse>(`/api/projects/${projectId}/assumptions${qs}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  submitReviewSignOff: (
    projectId: string,
    payload: {
      reviewer_name: string;
      checklist: ReviewChecklistModel;
      notes: string;
      approved: boolean;
    }
  ) =>
    apiFetch<ProjectDashboardResponse>(`/api/projects/${projectId}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  submitPilotFeedback: (projectId: string, payload: PilotFeedbackPayload) =>
    apiFetch<PilotFeedbackItem>(`/api/projects/${projectId}/pilot-feedback`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getPilotSummary: () => apiFetch<PilotSummaryResponse>("/api/pilot/summary"),

  exportPilotCsv: async (): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch("/api/pilot/export-csv", {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new Error(`CSV export failed (${resp.status})`);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : "PLANIE_Pilot_KPI_Feedback.csv";
    return { blob: await resp.blob(), filename };
  },

  getChatHistory: (projectId: string) =>
    apiFetch<ChatHistoryResponse>(`/api/projects/${projectId}/chat`),

  sendChatMessage: (projectId: string, message: string, activeMode?: ViewModeType) =>
    apiFetch<{
      user_message: ChatMessageItem;
      assistant_message: ChatMessageItem;
      provider_used: string;
      latency_ms: number;
      citations: ChatCitation[];
      fallback_used?: boolean;
      fallback_notice?: string | null;
    }>(`/api/projects/${projectId}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, active_mode: activeMode ?? null }),
    }),

  streamChatMessage: async (
    projectId: string,
    message: string,
    activeMode: ViewModeType | undefined,
    handlers: {
      onStage?: (stage: string, label: string) => void;
      onCitation?: (citation: ChatCitation) => void;
      onToken?: (delta: string) => void;
      onDone?: (payload: {
        user_message: ChatMessageItem;
        assistant_message: ChatMessageItem;
        provider_used: string;
        model_name?: string | null;
        tool_invoked?: string | null;
        latency_ms: number;
        citations: ChatCitation[];
        fallback_used?: boolean;
        fallback_notice?: string | null;
      }) => void;
    },
    signal?: AbortSignal
  ): Promise<void> => {
    const token = getStoredToken();
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    };
    if (token) headers.Authorization = `Bearer ${token}`;

    const resp = await fetch(`/api/projects/${projectId}/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify({ message, active_mode: activeMode ?? null }),
      signal,
    });
    if (!resp.ok || !resp.body) {
      let detail = `Streaming request failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = String(err.detail);
      } catch {
        // ignore parse failure
      }
      throw new Error(detail);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchBlock = (block: string) => {
      let eventType = "message";
      const dataLines: string[] = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith("event:")) {
          eventType = rawLine.slice(6).trim();
        } else if (rawLine.startsWith("data:")) {
          dataLines.push(rawLine.slice(5).trim());
        }
      }
      if (!dataLines.length) return;
      try {
        const parsed = JSON.parse(dataLines.join("\n"));
        const kind = eventType !== "message" ? eventType : String(parsed.type || "message");
        if (kind === "stage" && handlers.onStage) {
          handlers.onStage(String(parsed.stage || ""), String(parsed.message || ""));
        } else if (kind === "citation" && handlers.onCitation && parsed.citation) {
          handlers.onCitation(parsed.citation as ChatCitation);
        } else if (kind === "token" && handlers.onToken && typeof parsed.delta === "string") {
          handlers.onToken(parsed.delta);
        } else if (kind === "done" && handlers.onDone) {
          handlers.onDone(parsed);
        }
      } catch {
        // ignore malformed chunk
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let sepIdx = buffer.indexOf("\n\n");
      while (sepIdx !== -1) {
        const block = buffer.slice(0, sepIdx).trim();
        buffer = buffer.slice(sepIdx + 2);
        if (block) dispatchBlock(block);
        sepIdx = buffer.indexOf("\n\n");
      }
    }
    if (buffer.trim()) {
      dispatchBlock(buffer.trim());
    }
  },

  exportPptx: async (
    projectId: string,
    draftPreview: boolean,
    activeMode: ViewModeType,
    asOfMonth?: number
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/projects/${projectId}/export-pptx`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        draft_preview: draftPreview,
        active_mode: activeMode,
        as_of_month: asOfMonth ?? null,
        include_wbs: true,
      }),
    });
    if (!resp.ok) {
      let detail = `Export failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = err.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : `PLANIE_Export_${draftPreview ? "DRAFT" : "FINAL"}.pptx`;
    const blob = await resp.blob();
    return { blob, filename };
  },

  exportMspdiXml: async (
    projectId: string,
    activeMode: ViewModeType
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/projects/${projectId}/export/mspdi-xml?mode=${encodeURIComponent(activeMode)}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new Error(`MS Project XML export failed (${resp.status})`);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    return { blob: await resp.blob(), filename: match ? match[1] : "PLANIE_Schedule_WBS.xml" };
  },

  exportExcel: async (
    projectId: string,
    activeMode: ViewModeType,
    asOfMonth?: number
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const params = new URLSearchParams({ mode: activeMode });
    if (asOfMonth !== undefined) params.set("as_of_month", String(asOfMonth));
    const resp = await fetch(`/api/projects/${projectId}/export/excel?${params.toString()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new Error(`Excel export failed (${resp.status})`);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    return { blob: await resp.blob(), filename: match ? match[1] : "PLANIE_Schedule.xlsx" };
  },

  exportOnePagerPdf: async (
    projectId: string,
    draftPreview: boolean,
    activeMode: ViewModeType,
    asOfMonth?: number
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/projects/${projectId}/export/onepager-pdf`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        draft_preview: draftPreview,
        active_mode: activeMode,
        as_of_month: asOfMonth ?? null,
      }),
    });
    if (!resp.ok) {
      let detail = `One-Pager PDF export failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = err.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : `PLANIE_OnePager_${draftPreview ? "DRAFT" : "FINAL"}.pdf`;
    return { blob: await resp.blob(), filename };
  },

  listFormulas: (params?: { category?: string; calc_type?: "quantity" | "cost" }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.calc_type) qs.set("calc_type", params.calc_type);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<FormulaTemplate[]>(`/api/formulas${suffix}`);
  },

  createFormula: (payload: FormulaTemplateCreatePayload) =>
    apiFetch<FormulaTemplate>("/api/formulas", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  previewFormula: (payload: {
    expression: string;
    inputs: Record<string, number>;
    rounding_mode: FormulaRoundingMode;
    ref_values?: Record<string, number>;
    params?: Record<string, number>;
  }) =>
    apiFetch<FormulaPreviewResponse>("/api/formulas/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProjectBoq: (projectId: string, mode?: ViewModeType) => {
    const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
    return apiFetch<BOQSummaryResponse>(`/api/projects/${projectId}/boq${qs}`);
  },

  evaluateProjectBoq: (
    projectId: string,
    items: BOQItemInput[],
    mode?: ViewModeType,
    outlineParams?: BOQOutlineParams
  ) => {
    const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
    return apiFetch<BOQSummaryResponse>(`/api/projects/${projectId}/boq/evaluate${qs}`, {
      method: "POST",
      body: JSON.stringify({ items, outline_params: outlineParams ?? null }),
    });
  },

  saveProjectBoq: (
    projectId: string,
    items: BOQItemInput[],
    expectedBoqVersion?: number,
    mode?: ViewModeType,
    outlineParams?: BOQOutlineParams
  ) => {
    const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
    return apiFetch<BOQSummaryResponse>(`/api/projects/${projectId}/boq${qs}`, {
      method: "PUT",
      body: JSON.stringify({
        items,
        expected_boq_version: expectedBoqVersion ?? null,
        outline_params: outlineParams ?? null,
      }),
    });
  },

  exportBoqExcel: async (
    projectId: string,
    activeMode?: ViewModeType
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const qs = activeMode ? `?mode=${encodeURIComponent(activeMode)}` : "";
    const resp = await fetch(`/api/projects/${projectId}/boq/export/excel${qs}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      let detail = `BOQ Excel export failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = err.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    return {
      blob: await resp.blob(),
      filename: match ? match[1] : "PLANIE_BOQ.xlsx",
    };
  },

  syncBoqFromSchedule: (projectId: string, mode?: ViewModeType) => {
    const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
    return apiFetch<BOQSummaryResponse>(`/api/projects/${projectId}/boq/sync-schedule${qs}`, {
      method: "POST",
    });
  },

  previewTeCalculators: (
    projectId: string,
    bundle: Record<string, unknown>,
    outlineParams?: BOQOutlineParams,
    mode?: ViewModeType
  ) => {
    const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
    return apiFetch<Record<string, unknown>>(`/api/projects/${projectId}/boq/te-calculators/preview${qs}`, {
      method: "POST",
      body: JSON.stringify({ outline_params: outlineParams ?? null, bundle }),
    });
  },

  listPrivateRates: (params?: { category?: string; section_code?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.section_code) qs.set("section_code", params.section_code);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<PrivateRateItem[]>(`/api/rates${suffix}`);
  },

  createPrivateRate: (payload: PrivateRateCreatePayload) =>
    apiFetch<PrivateRateItem>("/api/rates", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deletePrivateRate: (rateCode: string) =>
    apiFetch<{ rate_code: string; is_active: boolean }>(
      `/api/rates/${encodeURIComponent(rateCode)}`,
      { method: "DELETE" }
    ),

  resolvePrivateRateTier: (rateCode: string, lookupValue: number) =>
    apiFetch<PrivateRateTierResolveResponse>(
      `/api/rates/${encodeURIComponent(rateCode)}/resolve-tier`,
      {
        method: "POST",
        body: JSON.stringify({ lookup_value: lookupValue }),
      }
    ),

  importPrivateRates: async (
    file: File,
    sourceTag = "ui_upload"
  ): Promise<PrivateRateImportResponse> => {
    const token = getStoredToken();
    const formData = new FormData();
    formData.append("file", file);
    formData.append("source_tag", sourceTag);
    const resp = await fetch("/api/rates/import", {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: formData,
    });
    if (!resp.ok) {
      let detail = `Rate import failed (${resp.status})`;
      try {
        const err = await resp.json();
        if (err?.detail) detail = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return resp.json();
  },

  downloadPrivateRateTemplate: async (
    format: "xlsx" | "csv" = "xlsx"
  ): Promise<{ blob: Blob; filename: string }> => {
    const token = getStoredToken();
    const resp = await fetch(`/api/rates/template?format=${format}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new Error(`Template download failed (${resp.status})`);
    }
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    return {
      blob: await resp.blob(),
      filename: match ? match[1] : `PLANIE_Private_Rate_Template.${format}`,
    };
  },
};
