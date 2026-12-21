# PLANIE v2.0 — System & Technical Architecture Document

**Product Tagline:** *"Planning from Our Root"*  
**Document Owner:** Engineering & Planning Department — Shimizu Corporation Indonesia  
**Document Cross-Reference:** See [PLANIE_v2_PRD.md](PLANIE_v2_PRD.md) for product vision, KPIs, personas, functional/non-functional requirements (`FR-01`–`FR-09`, `NFR-01`–`NFR-07`), and rollout roadmap.

---

## 1. Architectural Principles & Design Patterns

PLANIE v2.0 is architected as a **3-Tier Modular Monolith** optimized for dual-track deployment: immediate **Zero-IT local workstation operation** on Windows (`SQLite` + OneDrive/Excel + optional Microsoft Foundry Local SLM) and **Enterprise Production container deployment** (`PostgreSQL 16` + `Nginx` + `Entra ID SSO` + `Microsoft Graph SharePoint` + `Azure OpenAI`).

### 1.1 Core Architectural Patterns

1. **3-Tier Modular Monolith:**
   - **Presentation Tier (`frontend/`):** React 18 + TypeScript + Vite SPA using Tailwind CSS and Recharts, served via Vite dev server (`:5173`) locally or Nginx (`1.27-alpine` `:80`, mapped to `:8080`) in Docker.
   - **Application & Domain Tier (`backend/`):** FastAPI (`uvicorn`, `WEB_CONCURRENCY=1` default in Docker until rate limit/cache move to Redis) exposing 33 REST endpoints across 6 modular routers, security middleware, and 9 pure-Python domain services.
   - **Persistence & Adapter Tier:** SQLAlchemy 2.0 ORM + Alembic schema migrations (4 revisions, head `c9f2a4b7e1d0`, 8 tables including `project_members`) supporting `SQLite` (local) and `PostgreSQL 16` (`psycopg` with `pool_pre_ping=True`), plus pluggable adapters for SharePoint, LLMs, and Vision/OCR.
2. **Hybrid Env-Driven Graceful Fallback Pattern:** All five external integration axes resolve dynamically at runtime via `backend/config.py` and report health through `GET /api/system/readiness`.
3. **Defense-in-Depth Server-Side RBAC:** Client-side UI hiding is strictly secondary. Commercial cost/margin/cash-flow stripping occurs on the server inside `build_dashboard_response()`, `list_historical_benchmarks()`, `sanitize_context_for_role()`, `build_project_pptx()`, and `export_schedule_excel()`.
4. **Fail-Closed Authentication & Anti-500 AI Resilience:** Setting `AUTH_MODE=entra` disables local login (`403`), disables demo accounts (`[]`), and forces `auto_local_session=false`. Conversely, AI chat (`POST /api/projects/{id}/chat`) guarantees HTTP `200` under any provider failure via cascading failover to `_deterministic_engineering_reply()`.

### 1.2 Hybrid Subsystem State Matrix (`LOCAL_FALLBACK` vs. `LIVE`)

| Subsystem Key (`/api/system/readiness`) | Zero-IT / `LOCAL_FALLBACK` State | Enterprise `LIVE` State | `MISSING_CONFIG` Trigger |
| :--- | :--- | :--- | :--- |
| **`sharepoint_graph`** | `local_json_mirror` (`historical_projects.json`, 6 seed records) or `local_excel_sync` (`LOCAL_BENCHMARK_XLSX_PATH`) | `microsoft_graph` (OAuth2 `client_credentials` -> SharePoint List REST API) | Partial `SHAREPOINT_*` env vars (1–4 of 5 set) |
| **`llm_provider`** | `rule_engine` (deterministic construction engineering engine) | `azure_openai` -> `local_llm` (Microsoft Foundry Local) — public Gemini/OpenAI blocked (`SEC05`) | Explicit `LLM_PROVIDER` set to blocked public provider or missing credentials/URL |
| **`ocr_vision`** | `local_tesseract` (when `pytesseract` + `tesseract` binary present) | `azure_openai_vision` (public Gemini/OpenAI Vision blocked per `SEC05`) | No Azure OpenAI Vision config and no Tesseract binary (`ocr_unavailable_fallback`) |
| **`auth_mode`** | `local_jwt_demo` (`AUTH_MODE`: `local` or `hybrid` without Entra) | `entra_oidc` (`AUTH_MODE=entra`) or `hybrid_entra_and_local` | `AUTH_MODE=entra` requested without `ENTRA_TENANT_ID`/`ENTRA_CLIENT_ID` |
| **`database_engine`** | `sqlite` (`backend/planie.db`, `check_same_thread=False`) | `postgresql` (`psycopg` pool, `pool_size=5`, `max_overflow=10`) | `DATABASE_URL` points to PostgreSQL but `SELECT 1` fails |

---

## 2. High-Level System Architecture (C4 Context & Container Diagrams)

### 2.1 System Context & Container Architecture

```mermaid
flowchart TB
    subgraph Users["Shimizu Organizational Users"]
        PM["Project Manager / Tender PM<br/>(PM, Construction & Procurement Modes)"]
        CM["Construction Manager<br/>(Construction Mode — Commercial Redacted)"]
        PROC["Procurement Lead<br/>(Procurement Mode — Claims & Lead Times)"]
        IED["Dept. Head / Management / IED<br/>(Pilot KPI & Usability Evaluation)"]
    end

    subgraph Frontend["Presentation Tier (frontend/)"]
        SPA["React 18 + TypeScript + Vite SPA<br/>(Recharts, MSAL Browser, Tailwind CSS)"]
        NGINX["Nginx 1.27 Reverse Proxy (:80/:8080)<br/>(Static Dist + /api/ Proxy + Sec Headers)"]
    end

    subgraph Backend["Application Tier (backend/ FastAPI :8000)"]
        MW["Security & Rate-Limit Layer<br/>(MaxBodySize, SecurityHeaders, CORS, RateLimiter)"]
        ROUTERS["6 REST Routers (29 Endpoints)<br/>(auth, projects, benchmarks, chat, system, pilot)"]
        INGEST["Ingestion & Vision Services<br/>(file_parser.py, vision_extractor.py, sample_presets.py)"]
        EST["Benchmark & Estimation Core<br/>(sharepoint_provider.py, estimation_engine.py, import_benchmarks.py)"]
        AI["AI Orchestration & Exports<br/>(ai_engine.py, pptx_generator.py, schedule_exporter.py)"]
    end

    subgraph Persistence["Data & Migration Tier"]
        ORM["SQLAlchemy 2.0 ORM + Alembic<br/>(7 Normalized Tables)"]
        DB[("SQLite (Local Zero-IT)<br/>or PostgreSQL 16 (Prod)")]
        FILES[("Local Data Bank Files<br/>historical_projects.json / .xlsx")]
    end

    subgraph External["External & Local Integrations"]
        ENTRA["Microsoft Entra ID<br/>(OIDC / JWKS RS256)"]
        GRAPH["Microsoft Graph / SharePoint Online<br/>(OAuth2 Client Credentials)"]
        ONEDRIVE["OneDrive / Local .xlsx Sync<br/>(LOCAL_BENCHMARK_XLSX_PATH)"]
        AOAI["Corporate Azure OpenAI<br/>(Chat + Vision)"]
        SLM["Microsoft Foundry Local SLM<br/>(http://127.0.0.1:PORT/v1)"]
        CLOUDLLM["Gemini / OpenAI APIs<br/>(Optional Fallback Cloud)"]
    end

    PM & CM & PROC & IED --> SPA
    SPA -->|HTTPS / HTTP| NGINX
    NGINX -->|/api/*| MW
    MW --> ROUTERS
    ROUTERS --> INGEST & EST & AI
    ROUTERS --> ORM
    INGEST --> AOAI & CLOUDLLM
    EST --> GRAPH & ONEDRIVE & FILES
    AI --> AOAI & SLM & CLOUDLLM
    ROUTERS -->|RS256 JWKS| ENTRA
    ORM --> DB
```

### 2.2 Module & Directory Ownership Table

| Path | Layer | Architectural Responsibility |
| :--- | :--- | :--- |
| `backend/main.py` | API Bootstrap | FastAPI app factory, `lifespan` startup (`Base.metadata.create_all` if `DB_AUTO_CREATE`, `seed_demo_users`, sample PDF generation, SharePoint warm-up thread), middleware registration, `GET /api/health`. |
| `backend/config.py` | Configuration | Pydantic `Settings` (`BaseSettings`) loading `.env` / `backend/.env`, normalizing blank strings to `None`, computing `sharepoint_configured`, `azure_openai_configured`, `local_llm_configured`, `entra_configured`, `effective_auth_mode`. |
| `backend/database.py` | Persistence | `build_engine()` dual dialect builder (`sqlite` vs. `postgresql`), `SessionLocal`, `Base`, `get_db()` generator. |
| `backend/models.py` | Data Model | 8 SQLAlchemy ORM models (`User`, `ProjectRun`, `ProjectMember`, `ProjectTask`, `PilotFeedback`, `ReviewRecord`, `ChatMessage`, `AuditLog`). |
| `backend/schemas.py` | Contracts | Pydantic v2 request/response DTOs (`ProjectDashboardResponse`, `AssumptionsModel`, `ProjectTaskInput`, `PilotSummaryResponse`, `SystemReadinessResponse`, etc.). |
| `backend/security.py` | Hardening | `SecurityHeadersMiddleware`, `MaxBodySizeMiddleware`, `RateLimiter` (thread-safe sliding window with `TRUSTED_PROXY_IPS`), `validate_upload()`, `sanitize_spreadsheet_cell()` formula-injection escaping. |
| `backend/auth.py` | Identity & RBAC | PBKDF2-SHA256 password hashing, HS256 session JWTs, `EntraTokenVerifier` (RS256 JWKS), `resolve_entra_role()`, `provision_entra_user()`, `get_current_user()`, `require_pm_user()`, `ROLE_ALLOWED_MODES`. |
| `backend/routers/auth_router.py` | Auth API | `/api/auth/config`, `/demo-accounts`, `/login` (rate-limited), `/entra/session`, `/me`. |
| `backend/routers/projects_router.py` | Project API | Project creation, 4-stage `run_estimation_pipeline()`, `build_dashboard_response()` RBAC sanitizer, WBS `tasks`, `assumptions`, `review`, `pilot-feedback`, `.pptx`/`.xml`/`.xlsx` exports. |
| `backend/routers/benchmarks_router.py` | Benchmarks API | `GET /api/benchmarks` (with CM cost stripping), `POST /sync`, `GET /template`, `POST /upload-excel`, `GET /sample-files/{filename}`. |
| `backend/routers/chat_router.py` | AI Chat API | `GET /chat` history & suggested prompts, `POST /chat` (rate-limited, anti-500 emergency fallback). |
| `backend/routers/system_router.py` | Ops API | `GET /api/system/readiness` (5-component status, zero secret leakage), `POST /api/system/test-llm` (PM-only). |
| `backend/routers/pilot_router.py` | Telemetry API | `GET /api/pilot/summary`, `GET /api/pilot/export-csv` (PM-only). |
| `backend/services/file_parser.py` | Ingestion | Native PDF (`pdfplumber`/`pypdf`), scanned PDF rasterization (`pypdfium2`), OCR/Vision dispatch, `ezdxf` CAD parsing, `.xlsx`/`.csv` schedule & BOQ detection, `defusedxml` MSPDI `.xml` parsing. |
| `backend/services/vision_extractor.py` | Vision AI | Structured JSON extraction from rasterized PDFs/drawings via Azure OpenAI Vision only (`SEC05` blocks public Gemini/OpenAI); falls back to local Tesseract OCR / `ocr_unavailable_fallback`. |
| `backend/services/sharepoint_provider.py` | Benchmarks | `SharePointDataProvider` ABC, `LocalJsonSharePointProvider` (JSON + `LOCAL_BENCHMARK_XLSX_PATH`), `MicrosoftGraphSharePointProvider` (OAuth2, pagination, backoff, TTL cache), Top-3 similarity matching with `DATA01` `match_quality`, `is_weak_match` (`< 70%`), `defaulted_fields`, and `provenance_status`. |
| `backend/services/estimation_engine.py` | Modeling Core | `CALIBRATION_DEFAULTS` (`ENG02`), `seed_tasks_from_parsed()`, `generate_project_estimation()` (earned-progress-anchored S-curve with zero synthetic lag, cost, equipment Gantt, site logistics, CSA/MEP manpower, cash flow, procurement, `calibration_metadata`), `evaluate_estimation_snapshot()`. |
| `backend/services/ai_engine.py` | AI Genie | Enterprise routing (`azure_openai -> local_llm -> rule_engine`, public Gemini/OpenAI blocked), `AI04` read-only `check_wbs_draft` tool loop with `expected_project_id` scope lock, `sanitize_context_for_role()`, `[P/B/D]` citations, non-blocking `_run_with_timeout()`, `_deterministic_engineering_reply()`. |
| `backend/services/pptx_generator.py` | PPTX Export | 16:9 PowerPoint builder (`python-pptx`) + 220 DPI `matplotlib` charts, 10-row WBS pagination, draft watermarking, CM Slide 6 omission. |
| `backend/services/schedule_exporter.py` | Schedule Export | `export_mspdi_xml()` (`http://schemas.microsoft.com/project` XML) and `export_schedule_excel()` (4-sheet styled `openpyxl` workbook with CM redaction). |
| `backend/services/sample_presets.py` | Presets | 3 multi-typology sample generators (`commercial_tower`, `industrial_plant`, `mixed_use_complex`). |
| `backend/scripts/import_benchmarks.py` | Data Tooling | 25-column `.xlsx` template generator, `BenchmarkRowInput` Pydantic validator (`DATA01` `defaulted_fields` & `provenance_status`), atomic `.json.tmp` merge, SharePoint CSV exporter. |
| `backend/scripts/db_reconciliation.py` | DB Tooling | `DB03`/`DB06` row-count, PK/FK integrity, canonical JSON SHA-256 checksum, PostgreSQL sequence `setval` repair (`--fix-sequences`), and `--compare` parity CLI. |
| `backend/scripts/load_test_local.py` | Load Testing | `APP02` concurrent HTTP smoke load tester reporting p50/p95/p99 latency, RPS, and error rate. |
| `backend/services/wbs_checker.py` | WBS Review | Read-only deterministic WBS validation (`check_wbs_draft`, `WBS_CHECK_TOOL_SCHEMA`, Rules `WBS-R01` missing predecessor, `WBS-R02` milestone consistency, `WBS-R03` calendar assumptions; `proposed_pending_engineering_signoff`). |
| `backend/alembic/` | Migrations | Alembic `env.py` (SQLite batch mode + PostgreSQL) and 4 revisions: `6813d1f86ba5` (initial v2), `a7c4e9b2d1f0` (task links/milestone/calendar), `b8e5f1a3c2d9` (`project_members`), `c9f2a4b7e1d0` (`project_runs.is_archived` / `archived_at`). |
| `frontend/src/` | SPA UI | `App.tsx`, `AuthContext.tsx`, `entraAuth.ts`, `api/client.ts`, 4 route pages, and 14 domain/visualization components. |

---

## 3. Frontend Architecture (`frontend/src/`)

### 3.1 Route Map & Access Guards (`App.tsx`)

| Route Path | Page Component | Auth Guard | Primary Responsibility |
| :--- | :--- | :--- | :--- |
| `/login` | `LoginPage.tsx` | Public (redirects to `/configure` if authenticated) | Corporate email/password form (when `local_login_enabled`), Entra SSO redirect button (`loginWithEntraRedirect`), and 1-click demo role cards (`demo_accounts_enabled`). |
| `/configure` | `UploadConfigurePage.tsx` | `ProtectedRoute` | Project scope form, 3 sample typology presets, role-aware output mode selector, drag-and-drop multi-file uploader (XHR progress), and recent project runs list. |
| `/projects/:projectId/processing` | `PipelineProcessingPage.tsx` | `ProtectedRoute` | 400ms polling tracker across `PLAN -> GENERATE -> REVIEW -> LAUNCH`, SLA timer badge, `autoContinue` toggle, Quick Draft `.pptx`, and WBS `TaskEditorDrawer`. |
| `/projects/:projectId/dashboard` | `DashboardPage.tsx` | `ProtectedRoute` | Command bar (As-Of Date selector, `SystemStatusModal`, `AssumptionsDrawer`, `HumanReviewModal`, `PilotKpiSummaryModal`, `PilotFeedbackModal`, exports), `KpiStrip`, 2×2 estimation grid, benchmark/telemetry footer, and floating `AiChatDrawer`. |
| `*` | Redirect | — | Redirects unmatched paths to `/configure`. |

### 3.2 State Management, Entra MSAL & HTTP Client (`AuthContext.tsx`, `entraAuth.ts`, `api/client.ts`)

- **Bootstrap Sequence (`AuthContext.tsx`):** Calls `GET /api/auth/config`, conditionally fetches `/api/auth/demo-accounts`, validates any `localStorage` token (`planie_jwt_token`) via `GET /api/auth/me`, and if `cfg.auto_local_session && cfg.local_login_enabled && cfg.demo_accounts_enabled` automatically signs in the neutral `pm` account (`pm@shimizu-dx.com`).
- **Role-Scoped JWT Switcher (`Navbar.tsx`):** When `auto_local_session` is active, displays a **Switch Role** dropdown calling `switchRole(role)`, which executes a genuine `POST /api/auth/login` to obtain a fresh server-signed JWT for `pm`, `cm`, or `procurement` and updates `?mode=` on active dashboards.
- **Microsoft Entra MSAL (`entraAuth.ts`):** Lazily imports `@azure/msal-browser`, initializes `PublicClientApplication` (`sessionStorage` cache, redirect URI `${origin}/login`), triggers `loginRedirect` for `api://<clientId>/access_as_user`, and exchanges the acquired token via `POST /api/auth/entra/session`.
- **Upload & Binary Blob Client (`api/client.ts`):** Uses `XMLHttpRequest` for `createProjectWithProgress()` and `uploadBenchmarkExcel()` (parsing structured HTTP `422` row errors into `BenchmarkUploadError`), and `fetch` + `Content-Disposition` filename extraction for `.pptx`, `.xml`, `.xlsx`, and `.csv` downloads.

### 3.3 Visualization & Interactive Component Hierarchy

- `KpiStrip.tsx`: 4-card top strip rendering Overall Progress, Schedule Variance, Equipment Utilization, and either Total Preliminary Cost or Typical Slab Cycle (`cost_restricted=true`).
- `SCurveScheduleCard.tsx`: Recharts `ComposedChart` (`Area` planned, `Line` projected & actual-to-date, `ReferenceLine` Today marker), Work Package completion bars, 4-phase strip, and PM **Edit Schedule Tasks (WBS)** trigger.
- `EquipmentGanttCard.tsx`: Custom CSS Gantt across `W1..Wtotal` with adaptive label placement (`fitsInside` inside bar vs. left/right outside-bar placement via `placeOnLeft`), plus 3 site facility cards (`Recommended Site Office`, `Welfare & Canteen`, `Rebar / Formwork Yard`).
- `ManpowerChartCard.tsx`: Recharts stacked `BarChart` toggling between **By Trade** (5 trades) and **CSA vs. MEP**, plus cumulative man-months cards.
- `CostCashFlowCard.tsx`: Recharts `PieChart` donut (5 categories), dual-axis `ComposedChart` (Monthly Outflow/Progress Claims + Cumulative curve), and Long-Lead Procurement table—or `Field Execution & Operational Productivity` panel in `cm` mode.
- Drawers & Modals: `TaskEditorDrawer.tsx`, `AssumptionsDrawer.tsx`, `HumanReviewModal.tsx`, `AiChatDrawer.tsx`, `SystemStatusModal.tsx`, `PilotFeedbackModal.tsx`, `PilotKpiSummaryModal.tsx`.

---

## 4. Backend Service & Engine Internals (`backend/`)

### 4.1 Multi-Stage Document Ingestion & Fusion Pipeline (`file_parser.py` & `vision_extractor.py`)

```mermaid
flowchart TD
    IN["Uploaded File(s)<br/>(.pdf, .xlsx, .csv, .xml, .dxf, .png, .jpg)"] --> SEC["validate_upload() Security Gate<br/>(Extension Allowlist + MAX_UPLOAD_MB + Magic Bytes)"]
    SEC -->|Fail| ERR["HTTP 400 / 413 Rejected"]
    SEC -->|Pass| ROUTE{"File Extension Router"}

    ROUTE -->|".pdf"| PDF_TXT["Stage A: pdfplumber / pypdf Text Extraction"]
    PDF_TXT --> DENSITY{"chars/page >= OCR_TEXT_DENSITY_THRESHOLD (40)?"}
    DENSITY -->|Yes| NATIVE["extraction_method = native_text<br/>Regex Entity Extractor (_extract_entities_from_text)"]
    DENSITY -->|No| RASTER["Stage B: pypdfium2 Rasterization<br/>(scale=2.0, max OCR_MAX_PAGES=10)"]

    ROUTE -->|".png / .jpg / .jpeg"| STAGEB
    RASTER --> STAGEB{"Vision AI Keys Configured?<br/>(Azure OpenAI -> Gemini -> OpenAI)"}
    STAGEB -->|Yes & Success| VISION["extraction_method = vision_ai<br/>Structured JSON Schema Extraction"]
    STAGEB -->|No / Failed| TESS{"Local Tesseract Available?"}
    TESS -->|Yes| OCR["extraction_method = local_ocr<br/>pytesseract Word Confidence + Regex Entities"]
    TESS -->|No| FALL["extraction_method = ocr_unavailable_fallback<br/>Graceful Metadata Baseline + Telemetry Notice"]

    ROUTE -->|".dxf"| DXF["ezdxf Modelspace Parser<br/>(TEXT, MTEXT, INSERT Attribs, Layers/Blocks)<br/>extraction_method = dxf_parser"]
    ROUTE -->|".xlsx / .csv"| XLS{"_sheet_looks_like_schedule()?"}
    XLS -->|Yes| SCHED["extraction_method = tabular_excel<br/>Tasks + Phase Buckets + Dates"]
    XLS -->|No| BOQ["extraction_method = tabular_boq_xlsx<br/>Workbook Text + Entity Extraction"]
    ROUTE -->|".xml"| XML["Stage C: defusedxml MSPDI Parser<br/>(Ignore Summary=1 / UID=0, Parse PT Duration)<br/>extraction_method = mspdi_xml"]

    NATIVE & VISION & OCR & FALL & DXF & SCHED & BOQ & XML --> FUSE["_summarize_parsed_files() Fusion<br/>Precedence: specification_pdf > quantity_survey > drawing > schedule<br/>Outputs: GFA, Floors, Basements, Systems, Telemetry, Snippets"]
```

- **Metadata Fusion Precedence:** `_summarize_parsed_files()` sorts non-schedule documents by `doc_priority = {"specification_pdf": 0, "quantity_survey": 1, "drawing": 2, "schedule": 3}` so authoritative specification parameters take precedence for GFA, floor count, basements, structural system, and location while merging unique `detected_systems` across all files.

### 4.2 Historical Benchmark Provider & Tri-Mode Sync (`sharepoint_provider.py` & `benchmarks_router.py`)

- **Provider Hierarchy:**
  - `SharePointDataProvider` (ABC): Implements `match_benchmarks()`, `warm_up()`, and `refresh()`.
  - `MicrosoftGraphSharePointProvider`: Acquires `https://graph.microsoft.com/.default` OAuth2 token (cached with `expires_in - 120s` buffer), paginates `items?expand=fields&$top=200` via `@odata.nextLink` (up to 50 pages), retries `429` / `5xx` / `TransportError` with `Retry-After` or exponential backoff (`SHAREPOINT_RETRY_BASE_SECONDS * 2^attempt`, `SHAREPOINT_MAX_RETRIES = 4`), caches results for `SHAREPOINT_CACHE_TTL_SECONDS = 300s`, and supports both full `BenchmarkPayloadJson` and flat SharePoint columns (`BuildingType`, `GFA_sqm`, `DurationMonths`, `UnitCostUSDPerSqm`, `TowerCranes`, `PeakWorkers`, etc.). Falls back to `LocalJsonSharePointProvider` on any error.
  - `LocalJsonSharePointProvider`: Serves `LOCAL_BENCHMARK_XLSX_PATH` (validated & merged via `import_benchmarks.py` with `source = "local_excel_sync"`) or falls back to `backend/data/historical_projects.json` (`local_json_mirror`).
- **UI Excel Upload Flow (`POST /api/benchmarks/upload-excel`):** Validates `.xlsx` magic bytes (`PK\x03\x04`), runs `import_benchmarks_from_excel()` using `BenchmarkRowInput` Pydantic validation across all non-blank rows, returns HTTP `422` with `{"message": ..., "errors": [...]}` on any row failure without touching disk, or deduplicates (case-insensitive `project_code` / `name`) and atomically swaps `.json.tmp -> historical_projects.json`, resets the provider cache, and writes a `BENCHMARKS_SYNCED` audit record.
- **Similarity Matching Formula (`match_benchmarks()`):**

$$\text{raw\_similarity} = 0.56 \cdot S_{\text{type}} + 0.29 \cdot S_{\text{GFA}} + 0.15 \cdot S_{\text{dur}}$$

where:
- $S_{\text{type}} = 1.0$ (exact `project_type`), $0.78$ (in `RELATED_PROJECT_TYPES`), or $0.45$ (otherwise)
- $S_{\text{GFA}} = \exp\!\left(-0.5 \cdot \left(\frac{\ln(\text{GFA} / \text{GFA}_{\text{bench}})}{0.55}\right)^2\right)$
- $S_{\text{dur}} = \exp\!\left(-0.5 \cdot \left(\frac{\text{dur} - \text{dur}_{\text{bench}}}{9.0}\right)^2\right)$
- $\text{similarity\_pct} = \text{round}(\min(99.0, \max(35.0, \text{raw\_similarity} \times 100)), 1)$ and $\text{weight} = \text{raw\_similarity}^2$.

### 4.3 Parametric Estimation & Deterministic WBS Recalculation Engine (`estimation_engine.py`)

- **Benchmark Aggregation:** Normalizes Top-3 benchmark weights and computes weighted averages (`w_avg`) for unit cost ($\$/\text{m}^2$), 5 cost category shares, equipment sizing ratios, peak workers per $10{,}000\,\text{m}^2$, CSA/MEP split, 5-trade weights, and phase windows.
- **Schedule & S-Curve Generation:**
  - When `schedule_tasks` exist (`schedule_source="task_editor"` or uploaded schedule), `effective_dur` scales from task span `(max(start_week + duration_weeks - 1) / 4.345) * (1 + duration_buffer_pct / 100)`, and the monthly planned S-curve integrates weighted linear progress across every task; otherwise `_logistic_scurve(effective_dur, steepness=9.0, midpoint=0.50)` is used.
  - Projected curve applies a smooth mid-project lag $1.25 \sin(\pi t)$ converging to `100.0%` at the final month.
  - `evaluate_estimation_snapshot()` slices `as_of_month` to compute `actual_pct`, `schedule_variance_days`, work-package completion %, and procurement milestone statuses (`Delivered on Site`, `PO Released / Fabrication`, `Action Required — Tender Award`, `Scheduled`).
- **Equipment Gantt & Site Logistics:** Sizes `TC` (`round(GFA / sqm_per_tower_crane)` or PM override, adding `±$320,000` per crane delta), `PH`, `CP`, `EX`, and `MC`, aligning deployment week spans to `Substructure` / `Superstructure` / `Façade` WBS boundaries when edited. Scales site facilities from `peak_workers_actual`:
  - `supervision_staff = max(8, round(peak_workers_actual * 0.145))`
  - `site_office_sqm = round_10(supervision_staff * 9.5 + 80)`
  - `worker_welfare_sqm = round_10(peak_workers_actual * 1.4)`
  - `laydown_area_sqm = round_10(clamp(450, 2200, GFA * 0.015))`
- **Manpower & Cost/Cash Flow:** Computes CSA vs. MEP envelopes (from active WBS task weights when edited, or Gaussian curves peaking at `t=0.44` CSA / `t=0.68` MEP), allocates 5 trades (`formwork`, `rebar`, `concrete`, `mep`, `steel`), applies acceleration (`compression_ratio * 0.35`), contingency, and productivity cost factors, and derives monthly outflows & progress claims (`0.95` interim factor, final month closing to `100%`).
- **Governance Reset Hook:** Both `PATCH /api/projects/{id}/tasks` and `PATCH /api/projects/{id}/assumptions` recalculate the full estimation JSON, reset `review_status` from `"approved"` to `"draft"` if previously approved, and log `TASKS_UPDATED` or `ASSUMPTIONS_UPDATED` in `audit_logs`.

### 4.4 4-Tier Provider-Agnostic AI Orchestration & Anti-500 Resilience (`ai_engine.py` & `chat_router.py`)

```mermaid
sequenceDiagram
    autonumber
    participant U as User (PM / CM / Procurement)
    participant CR as chat_router.py
    participant DB as SQLAlchemy DB
    participant RBAC as sanitize_context_for_role()
    participant ORCH as run_ai_chat() Router
    participant LLM as LLM Tiers (Azure -> Local SLM -> Gemini -> OpenAI)
    participant RULE as _deterministic_engineering_reply()

    U->>CR: POST /api/projects/{id}/chat (message, active_mode)
    CR->>CR: RateLimiter check (30 req/min) & build_dashboard_response()
    CR->>DB: Persist user ChatMessage
    CR->>ORCH: run_ai_chat(message, dash, user_role, active_mode)
    ORCH->>RBAC: Deepcopy + strip cost/margin/cash keys if role == cm or construction mode
    RBAC-->>ORCH: sanitized_ctx + [P1..P3/B1..B3/D1..D2] citations (P3 omitted for CM)
    loop Candidate Order (azure_openai -> local_llm -> gemini -> openai)
        ORCH->>LLM: _run_with_timeout(fn, LLM_TIMEOUT_SECONDS=30s)
        alt Valid Non-Empty Response
            LLM-->>ORCH: Raw text
            opt candidate == local_llm AND cost_restricted AND "$" in reply
                ORCH->>RULE: Replace with redacted deterministic summary
            end
            ORCH-->>CR: AiChatResult(provider_used, latency_ms, fallback_used=false)
        else Timeout / ConnectError / HTTP 429 or 5xx / Bad JSON
            LLM-->>ORCH: Exception caught & logged (error_class only)
        end
    end
    opt All Live LLM Tiers Unavailable or Failed
        ORCH->>RULE: _deterministic_engineering_reply(message, sanitized_ctx, user_role)
        RULE-->>ORCH: Grounded engineering markdown
        ORCH-->>CR: AiChatResult(provider_used="rule_engine", fallback_used=true, fallback_notice)
    end
    CR->>DB: Persist assistant ChatMessage (provider_used, latency_ms, citations)
    CR-->>U: HTTP 200 OK (never HTTP 500)
```

- **Local SLM Runtime Architecture:** When `LOCAL_LLM_BASE_URL` is configured (e.g., Microsoft Foundry Local user-scope runtime on `http://127.0.0.1:<port>/v1`, model cache stored strictly outside OneDrive to prevent cloud sync bloat), `_build_local_llm_system_instruction()` sends a compact prompt tailored for CPU/ONNX SLMs (`phi-4-mini` / `qwen2.5-0.5b`, `max_tokens=220`) while enforcing the `$` leakage guard for `cm` sessions.

### 4.5 Multi-Format Export Architecture (`pptx_generator.py` & `schedule_exporter.py`)

- **PowerPoint (`build_project_pptx`):** Renders charts in-memory via headless `matplotlib` (`Agg` backend, `220 DPI` PNG `BytesIO`) and builds a `13.333" × 7.5"` (16:9) corporate deck (`#0F2744` Navy, `#334155` Slate, `#0D9488` Teal):
  - Slide 1: Cover with Role Mode pill & Draft/Approved status banner (embedding reviewer name when approved).
  - Slide 2: Executive KPIs & Top-3 Benchmark Calibration (cost card replaced by `SITE LOGISTICS` in `cm` mode).
  - Slide 3: Master Schedule S-Curve + Work Package completion panel.
  - Slide 4: Equipment Gantt + Site Office / Welfare / Laydown Yard sizing.
  - Slide 5: Manpower Histogram (`CSA vs. MEP`) + 5-trade man-months summary.
  - Slide 6: Preliminary Cost Donut & Cash Flow S-Curve (**strictly omitted when `cost_restricted=true`**).
  - Slides 7+: Paginated WBS Master Schedule tables (`WBS_ROWS_PER_SLIDE = 10` rows/slide, dynamically stamped `Slide N of Total`).
- **MS Project MSPDI XML (`export_mspdi_xml`):** Serializes valid `http://schemas.microsoft.com/project` XML with `UID=0` root project task, `OutlineLevel=1` Work Package summary headers, `OutlineLevel=2` leaf tasks, ISO-8601 `PT...H0M0S` durations, and Finish-to-Start (`Type=1`) `PredecessorLink` dependencies.
- **Styled Excel (`export_schedule_excel`):** Generates a formatted `openpyxl` workbook with `Project KPIs`, `WBS Schedule` (with computed Start/Finish dates), `S-Curve & Cash Flow` (or `S-Curve Trajectory` in `cm` mode), and `Cost Breakdown` (omitted in `cm` mode).

---

## 5. Data Architecture & Entity-Relationship Model (`models.py` & `alembic/`)

### 5.1 Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ project_runs : "creates (created_by_id)"
    users ||--o{ project_tasks : "updates (updated_by_id)"
    users ||--o{ review_records : "signs (reviewer_id)"
    users ||--o{ pilot_feedback : "submits (user_id)"
    users ||--o{ audit_logs : "performs (user_id)"
    project_runs ||--o{ project_tasks : "versions (project_id)"
    project_runs ||--o{ review_records : "gates (project_id)"
    project_runs ||--o{ chat_messages : "logs (project_id)"
    project_runs ||--o{ pilot_feedback : "evaluates (project_id)"
    project_runs ||--o{ audit_logs : "traces (project_id)"

    users {
        int id PK
        string email UK
        string full_name
        string password_hash
        string role "pm | cm | procurement"
        string department
        string title_badge
        string auth_provider "local | entra"
        string entra_oid UK
        datetime created_at
    }

    project_runs {
        string id PK "UUID v4"
        string title
        string client_name
        string project_type
        float gfa_sqm
        int target_duration_months
        string selected_mode
        string pipeline_stage "PLAN|GENERATE|REVIEW|LAUNCH|FAILED"
        int pipeline_progress
        string pipeline_message
        text pipeline_milestones_json
        text uploaded_files_json
        text parsed_inputs_json
        text parsed_tasks_json
        text assumptions_json
        text estimation_json
        text matched_benchmarks_json
        string schedule_source
        int task_version
        float ai_generation_seconds
        float human_review_seconds
        datetime dashboard_first_opened_at
        string review_status "draft | approved"
        bool is_archived "APP02 soft archive"
        datetime archived_at "nullable"
        int created_by_id FK
        datetime created_at
        datetime updated_at
    }

    project_tasks {
        int id PK
        string project_id FK
        int version
        int sort_order
        string wbs_code
        string task_name
        string work_package "Substructure|Superstructure|Facade|Finishing|MEP"
        int start_week
        float duration_weeks
        float weight_pct
        float percent_complete
        int updated_by_id FK
        datetime updated_at
    }

    review_records {
        int id PK
        string project_id FK
        int reviewer_id FK
        string reviewer_name
        text checklist_json
        text notes
        boolean approved
        datetime signed_at
    }

    chat_messages {
        int id PK
        string project_id FK
        string sender "user | assistant"
        text content
        string provider_used
        int latency_ms
        text citations_json
        datetime created_at
    }

    pilot_feedback {
        int id PK
        string project_id FK
        int user_id FK
        string reviewer_name
        string reviewer_role "pm|tender_pm|dept_head|management|ied"
        float ai_run_seconds
        float human_review_minutes
        float baseline_manual_hours
        int accuracy_score_1_to_5
        int usability_score_1_to_5
        float estimated_cost_variance_pct
        text comments
        datetime created_at
    }

    audit_logs {
        int id PK
        string project_id FK "nullable for global syncs"
        int user_id FK
        string user_name
        string action
        text details_json
        datetime created_at
    }
```

### 5.2 Audit Event Taxonomy & Dual-Database Lifecycle

- **Recorded Audit Actions (`audit_logs.action`):** `PROJECT_CREATED`, `TASKS_UPDATED`, `ASSUMPTIONS_UPDATED`, `REVIEW_APPROVED`, `REVIEW_RETURNED_TO_DRAFT`, `PILOT_FEEDBACK_SUBMITTED`, `PPTX_EXPORTED`, `SCHEDULE_EXPORTED`, and `BENCHMARKS_SYNCED` (`project_id=None`).
- **Database Engine & Alembic Lifecycle (`database.py` & `alembic/env.py`):**
  - *Local Zero-IT:* `sqlite:///./backend/planie.db` with `connect_args={"check_same_thread": False}` and Alembic `render_as_batch=True`.
  - *Enterprise Production:* `postgresql+psycopg://...` with `pool_pre_ping=True`, `pool_size=5`, `max_overflow=10`, `DB_AUTO_CREATE=false`, and automatic `alembic -c /app/backend/alembic.ini upgrade head` executed in `backend/docker-entrypoint.sh` (revision `6813d1f86ba5`).

---

## 6. Security, Identity & Compliance Architecture (`auth.py`, `security.py`, `main.py`)

### 6.1 Authentication & RBAC Enforcement Sequence

```mermaid
sequenceDiagram
    autonumber
    participant SPA as React SPA (AuthContext + entraAuth)
    participant API as FastAPI Auth & Projects Routers
    participant ENTRA as Microsoft Entra ID (JWKS)
    participant DB as Users & Estimation DB

    SPA->>API: GET /api/auth/config
    alt AUTH_MODE == local or hybrid (Zero-IT)
        API-->>SPA: local_login_enabled=true, auto_local_session=true/false
        opt auto_local_session == true
            SPA->>API: POST /api/auth/login (neutral PM account)
            API->>DB: Verify PBKDF2-SHA256 hash
            API-->>SPA: HS256 JWT (prov="local", role="pm")
        end
    else AUTH_MODE == entra (Production Fail-Closed)
        API-->>SPA: local_login_enabled=false, auto_local_session=false, entra_enabled=true
        SPA->>ENTRA: MSAL loginRedirect (api://<clientId>/access_as_user)
        ENTRA-->>SPA: RS256 Access Token
        SPA->>API: POST /api/auth/entra/session (Bearer RS256)
        API->>ENTRA: Fetch OpenID JWKS keys (cached 3600s)
        API->>API: Verify RS256 signature, aud, iss (v2.0 / sts.windows.net)
        API->>API: resolve_entra_role() via ENTRA_ROLE_MAP_JSON (pm > procurement > cm)
        alt No Mapped Role Found
            API-->>SPA: HTTP 403 Forbidden
        else Role Resolved
            API->>DB: provision_entra_user() upsert (entra_oid, auth_provider="entra")
            API-->>SPA: Session JWT (prov="entra", role)
        end
    end

    SPA->>API: Protected Call (e.g. GET /api/projects/{id} or PATCH /tasks)
    API->>API: get_current_user() -> reject HS256 local tokens if AUTH_MODE==entra
    alt PM-Only Mutation by CM/Procurement
        API-->>SPA: HTTP 403 Forbidden (require_pm_user)
    else CM Dashboard / Chat / Export
        API-->>SPA: Redacted payload (cost_module=null, no $, Slide 6 omitted)
    end
```

### 6.2 Defense-in-Depth Controls Inventory

| Control Layer | Implementation | Behavior & Guarantees |
| :--- | :--- | :--- |
| **CORS Allowlist** | `CORSMiddleware` (`CORS_ALLOWED_ORIGINS`) | Restricts origins to explicit allowlist; exposes `Content-Disposition` for file downloads. |
| **HTTP Security Headers** | `SecurityHeadersMiddleware` + `frontend/nginx.conf` | Injects `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Permitted-Cross-Domain-Policies: none`. |
| **Upload Hardening** | `MaxBodySizeMiddleware` + `validate_upload()` | Enforces `MAX_UPLOAD_FILES` (`10`), `MAX_UPLOAD_MB` (`50.0` MB -> `413`), extension allowlist, and magic bytes (`%PDF`, `PK\x03\x04`, PNG, JPEG, XML `<`, CSV NUL-free, DXF `SECTION`/binary header -> `400`). |
| **Sliding-Window Rate Limiting** | `RateLimiter` (`security.py`) | Thread-safe IP+subject 60s sliding window: `/api/auth/login` (`10/min`) and `/api/projects/{id}/chat` (`30/min`), returning HTTP `429` + `Retry-After`. |
| **Secret Non-Leakage** | `GET /api/system/readiness` & `main.py` lifespan | Never serializes API keys, client secrets, or DB passwords; logs critical startup warning if `APP_ENV=production` and `JWT_SECRET` is default. |
| **Local LLM IT Compliance** | User-scope Microsoft Foundry Local | Runs without system-wide admin privileges; model weights cached outside OneDrive; binds dynamically on localhost (`127.0.0.1`) with zero external data egress. |

---

## 7. Complete REST API Contract & Configuration Reference

### 7.1 Complete REST API Inventory (29 Endpoints)

| Method | Endpoint | Auth / Role Guard | Request / Query Highlights | Response / Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Public | None | `200` (`status`, `version`, `env`, `ai_provider`, `sharepoint_connector`) |
| `GET` | `/api/auth/config` | Public | None | `200` (`AuthConfigResponse`; `auto_local_session` fail-closed for `entra`) |
| `GET` | `/api/auth/demo-accounts` | Public | None | `200` (`list[DemoAccountInfo]`, empty `[]` when `AUTH_MODE=entra`) |
| `POST` | `/api/auth/login` | Public (Rate-limited) | `LoginRequest` (`email`, `password`) | `200` (`TokenResponse`), `401`, `403` (`entra`), `429` |
| `POST` | `/api/auth/entra/session` | Entra RS256 Bearer | `Authorization: Bearer <entra_token>` | `200` (`TokenResponse`), `401`, `403`, `503` |
| `GET` | `/api/auth/me` | `get_current_user` | Bearer JWT (HS256 or Entra RS256) | `200` (`UserResponse`), `401`, `403` |
| `GET` | `/api/benchmarks` | `get_current_user` | None | `200` (`repository`, `projects`; cost fields stripped for `cm`) |
| `POST` | `/api/benchmarks/sync` | `require_pm_user` | None | `200` (`BenchmarkSyncResponse`) + `BENCHMARKS_SYNCED` audit, `403` |
| `GET` | `/api/benchmarks/template` | `require_pm_user` | None | `200` (`.xlsx` binary), `403` |
| `POST` | `/api/benchmarks/upload-excel` | `require_pm_user` | Multipart `file` (`.xlsx`) | `200` (`BenchmarkExcelUploadResponse`), `400`, `403`, `413`, `422` |
| `GET` | `/api/sample-files/{filename}` | Public | `commercial_tower_schedule.csv` or `..._specs.pdf` | `200` (file stream), `404` |
| `GET` | `/api/projects` | `get_current_user` | `?q=&project_type=&review_status=&include_archived=&offset=&limit=` | `200` (`list[ProjectSummaryItem]` + `X-Total-Count` header) |
| `POST` | `/api/projects/{project_id}/archive` | `require_pm_user` | None | `200` (`ProjectSummaryItem`, `is_archived=true`), `403`, `404` |
| `POST` | `/api/projects/{project_id}/unarchive` | `require_pm_user` | None | `200` (`ProjectSummaryItem`, `is_archived=false`), `403`, `404` |
| `DELETE` | `/api/projects/{project_id}` | `require_pm_user` | None | `204` (cascading delete + `PROJECT_DELETED` audit), `403`, `404` |
| `POST` | `/api/projects` | `get_current_user` | Multipart form (`title`, `gfa_sqm`, `selected_mode`, `sample_preset`, `sync_pipeline`, `files`) | `201` (`id`, `pipeline_stage`, `files_accepted`), `400`, `403`, `413` |
| `GET` | `/api/projects/{project_id}/status` | `get_current_user` | None | `200` (`PipelineStatusResponse` + SLA & telemetry), `404` |
| `GET` | `/api/projects/{project_id}` | `get_current_user` | `?mode=` (`pm`, `construction`, `procurement`) & `&as_of_month=N` | `200` (`ProjectDashboardResponse` RBAC-filtered), `403`, `404`, `409` |
| `GET` | `/api/projects/{project_id}/tasks` | `get_current_user` | None | `200` (`ProjectTasksResponse` with latest version tasks, links, milestones, calendars), `403`, `404` |
| `GET` | `/api/projects/{project_id}/wbs-check` | `get_current_user` | None | `200` (Read-only `WBS-R01`–`WBS-R03` assessment), `403`, `404` |
| `PATCH` | `/api/projects/{project_id}/tasks` | `require_pm_user` | `UpdateProjectTasksRequest` (`expected_version` optimistic lock) + `?mode=&as_of_month=` | `200` (`ProjectDashboardResponse`, resets `approved->draft`), `403`, `404`, `409`, `422` |
| `PATCH` | `/api/projects/{project_id}/assumptions` | `require_pm_user` | `AssumptionsModel` + optional `?mode=&as_of_month=` | `200` (`ProjectDashboardResponse`, resets `approved->draft`), `403`, `404`, `422` |
| `POST` | `/api/projects/{project_id}/review` | `require_pm_user` | `ReviewSignOffRequest` (4 mandatory checklist booleans) | `200` (`ProjectDashboardResponse`), `400`, `403`, `404` |
| `POST` | `/api/projects/{project_id}/pilot-feedback` | `get_current_user` | `PilotFeedbackCreate` (`accuracy_score_1_to_5`, `usability_score_1_to_5`, etc.) | `201` (`PilotFeedbackResponse`), `400` (if not approved), `404` |
| `POST` | `/api/projects/{project_id}/export-pptx` | `get_current_user` (+PM/Approved for final) | `ExportPptxRequest` (`draft_preview`, `active_mode`, `as_of_month`, `include_wbs`) | `200` (`.pptx` bytes), `403`, `404` |
| `GET` | `/api/projects/{project_id}/export/mspdi-xml` | `get_current_user` | `?mode=` | `200` (`.xml` bytes), `403`, `404` |
| `GET` | `/api/projects/{project_id}/export/excel` | `get_current_user` | `?mode=&as_of_month=` | `200` (`.xlsx` bytes, CM-redacted), `403`, `404` |
| `GET` | `/api/projects/{project_id}/chat` | `get_current_user` | None | `200` (`ChatHistoryResponse`), `404` |
| `POST` | `/api/projects/{project_id}/chat` | `get_current_user` (Rate-limited) | `ChatRequest` (`message`, `active_mode`) | `200` (guaranteed via anti-500 fallback), `404`, `429` |
| `GET` | `/api/system/readiness` | `get_current_user` | None | `200` (`SystemReadinessResponse`, 5 components, secrets omitted) |
| `POST` | `/api/system/test-llm` | `require_pm_user` | None | `200` (`LlmTestResponse`), `403` |
| `GET` | `/api/pilot/summary` | `require_pm_user` | None | `200` (`PilotSummaryResponse`), `403` |
| `GET` | `/api/pilot/export-csv` | `require_pm_user` | None | `200` (`text/csv` attachment), `403` |

### 7.2 Environment Variables Reference (`backend/config.py` & `.env.example`)

| Variable | Default Value | Layer | Required in Prod | Description |
| :--- | :--- | :--- | :---: | :--- |
| `APP_NAME` | `PLANIE — One-Click AI-Powered Technical Estimation Platform` | Backend | No | FastAPI & health metadata title |
| `APP_VERSION` | `2.0.0` | Backend | No | Semantic version string |
| `APP_ENV` | `development` (`production` in Docker) | Backend | **Yes** | Triggers production security checks (e.g., default `JWT_SECRET` warning) |
| `JWT_SECRET` | `DEFAULT_JWT_SECRET` (auto-generated by `start_planie.ps1`) | Backend | **Yes** | HS256 signing secret (alias `PLANIE_JWT_SECRET`); must be `>= 32` random bytes in prod |
| `JWT_ALGORITHM` | `HS256` | Backend | No | Local session token signing algorithm |
| `JWT_EXPIRE_HOURS` | `24` | Backend | No | Local session token lifetime |
| `DATABASE_URL` | `sqlite:///...backend/planie.db` | Backend/DB | **Yes** | SQLAlchemy connection URI (alias `PLANIE_DB_URL`; PostgreSQL in Compose) |
| `DB_AUTO_CREATE` | `true` (`false` in Docker) | Backend/DB | **Yes** | Disable in prod so Alembic controls schema migrations exclusively |
| `HISTORICAL_JSON_PATH` | `backend/data/historical_projects.json` | Backend | No | Path to seed/uploaded JSON benchmark data bank (alias `PLANIE_HISTORICAL_JSON`) |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `planie` / *(required)* / `planie_db` | Docker DB | **Yes** | PostgreSQL 16 container bootstrap credentials |
| `WEB_CONCURRENCY` | `1` | Docker API | No | Uvicorn worker count in `backend/docker-entrypoint.sh` (keep `1` until rate limit/cache move to Redis) |
| `LLM_PROVIDER` | `auto` | AI Engine | No | `auto`, `azure_openai`, `local_llm`, `rule_engine` (`gemini`/`openai` blocked per `SEC05`) |
| `AZURE_OPENAI_ENDPOINT` / `_API_KEY` / `_DEPLOYMENT` / `_API_VERSION` | `None` / `None` / `None` / `2024-10-21` | AI & Vision | Recommended | Tier-1 corporate Azure OpenAI chat & vision settings |
| `LOCAL_LLM_BASE_URL` / `_MODEL` / `_API_KEY` | `""` / `phi-4-mini` / `local` | AI Engine | Optional | Tier-2 offline OpenAI-compatible SLM endpoint (Microsoft Foundry Local) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | `None` / `gemini-4-hydrogen` | AI & Vision | Optional | Tier-3 Gemini Interactions API key & model (alias `PLANIE_GEMINI_MODEL`) |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | `None` / `gpt-4o-mini` | AI & Vision | Optional | Tier-4 OpenAI chat & vision settings (alias `PLANIE_OPENAI_MODEL`) |
| `LLM_TIMEOUT_SECONDS` | `30.0` | AI & Vision | No | Hard execution timeout per LLM/Vision request |
| `SHAREPOINT_TENANT_ID` / `_CLIENT_ID` / `_CLIENT_SECRET` / `_SITE_ID` / `_LIST_ID` | `None` | Benchmarks | Recommended | All 5 required for Live Microsoft Graph SharePoint List connector |
| `SHAREPOINT_CACHE_TTL_SECONDS` / `_RETRY_BASE_SECONDS` / `_MAX_RETRIES` | `300` / `0.5` / `4` | Benchmarks | No | Graph TTL cache and exponential retry controls |
| `LOCAL_BENCHMARK_XLSX_PATH` | `""` | Benchmarks | Optional | Zero-IT path to synced OneDrive/local `.xlsx` benchmark workbook |
| `OCR_MAX_PAGES` / `OCR_TEXT_DENSITY_THRESHOLD` / `TESSERACT_CMD` | `10` / `40` / `None` | Ingestion | No | Scanned PDF page cap, native text density cutoff, Windows Tesseract path |
| `AUTH_MODE` | `hybrid` | Security | **Yes** (`entra`) | `local`, `entra` (fail-closed), or `hybrid` |
| `AUTO_LOCAL_SESSION` | `false` | Security | **No** (`false` forced in `entra`) | Explicitly opt in (`true`) for Zero-IT local PM auto-login |
| `ENTRA_TENANT_ID` / `_CLIENT_ID` / `_AUDIENCE` / `_API_SCOPE` / `_ROLE_MAP_JSON` | `None` / `None` / `None` / `None` / `"{}"` | Security | **Yes** (SSO) | Microsoft Entra ID RS256 verification and App Role/Group mapping |
| `VITE_ENTRA_CLIENT_ID` / `_TENANT_ID` / `_API_SCOPE` | `""` | Frontend Build | **Yes** (SSO) | Build-time Vite MSAL config baked into production bundle |
| `CORS_ALLOWED_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | Security | **Yes** | Comma-separated allowed origins |
| `TRUSTED_PROXY_IPS` | `""` | Security | **Yes** (behind proxy) | Comma-separated reverse proxy IPs trusted for `X-Forwarded-For` rate limiting |
| `MAX_UPLOAD_MB` / `MAX_UPLOAD_FILES` | `50.0` / `10` | Security | No | Per-file upload cap and max files per request |
| `RATE_LIMIT_LOGIN_PER_MINUTE` / `RATE_LIMIT_CHAT_PER_MINUTE` | `10` / `30` | Security | No | Per-client sliding-window request limits |
| `PIPELINE_STAGE_PACING_SECONDS` / `PIPELINE_SLA_SECONDS` | `0.5` / `300` | Pipeline | No | Stage UI pacing delay and 5-minute SLA threshold |

---

## 8. Deployment Topologies & Verification Architecture

### 8.1 Dual Deployment Topology (Zero-IT Local vs. Enterprise Production)

```mermaid
flowchart LR
    subgraph TrackA["Track A: Zero-IT Local Workstation (Windows)"]
        PS["scripts/start_planie.ps1<br/>(Auto .env + Alembic + Health Wait)"]
        VITE["Vite Dev Server (:5173)"]
        UVI_LOC["FastAPI Uvicorn (:8000)"]
        SQLITE[("backend/planie.db<br/>(SQLite)")]
        XLSX_LOC["OneDrive / UI .xlsx Upload<br/>+ historical_projects.json"]
        FOUNDRY["Microsoft Foundry Local SLM<br/>(127.0.0.1:PORT/v1) or Rule Engine"]

        PS --> VITE & UVI_LOC
        VITE -->|/api proxy| UVI_LOC
        UVI_LOC --> SQLITE
        UVI_LOC --> XLSX_LOC
        UVI_LOC --> FOUNDRY
    end

    subgraph TrackB["Track B: Enterprise Shimizu Production Stack (Docker Compose)"]
        CORP_TLS["Corporate TLS Proxy<br/>(HTTPS :443 -> X-Forwarded-Proto)"]
        NGX_PROD["frontend Container<br/>(Nginx 1.27 Alpine :80 / Host :8080)"]
        API_PROD["backend Container (Non-Root planie)<br/>(Alembic -> Uvicorn 2+ Workers :8000 + Tesseract)"]
        PG_PROD[("db Container<br/>PostgreSQL 16 Alpine<br/>(planie_pg_data volume)")]
        CLOUD_M365["Microsoft Cloud<br/>(Entra ID :443, Graph SharePoint :443, Azure OpenAI :443)"]

        CORP_TLS --> NGX_PROD
        NGX_PROD -->|/api/*| API_PROD
        API_PROD -->|pool_pre_ping| PG_PROD
        API_PROD -->|HTTPS :443| CLOUD_M365
    end
```

### 8.2 Automated Verification Matrix (`backend/tests/` & Frontend Build)

All checks below are continuously verified by `.github/workflows/ci.yml` (`77 tests collected` across 32 files on both SQLite and PostgreSQL 16 via `backend-postgres16` with `pg_dump`/`pg_restore` reconciliation, `alembic heads` at `c9f2a4b7e1d0`, and `npx tsc --noEmit` + `npm run build` exiting `0`):

| Test / Build Target | Case Count | Architectural Subsystem Guarded |
| :--- | :---: | :--- |
| `backend/tests/test_ai01_ai02_wbs_rules.py` | 1 | 6-case synthetic WBS suite covering `WBS-R01`/`R02`/`R03`, exceptions, incomplete legacy, `403`, Azure-down fallback |
| `backend/tests/test_ai04_tool_calling.py` | 1 | Mocked Azure OpenAI 2-round `check_wbs_draft` tool loop, read-only DB invariant & cross-project IDOR block |
| `backend/tests/test_ai_rbac_providers.py` | 2 | CM prompt cost stripping & `auto` LLM provider fallback chain (`SEC05`) |
| `backend/tests/test_app01_qa01_polish.py` | 3 | WBS optimistic locking (`409`), empty pilot `ai_sla_met=False`, polling stop & ErrorBoundary |
| `backend/tests/test_app02_project_crud.py` | 1 | Project search (`q`), typology/status filtering, pagination (`X-Total-Count`), archive/unarchive, cascading delete, RBAC/ACL |
| `backend/tests/test_azure_openai_provider.py` | 2 | Azure OpenAI Tier-1 priority, CM prompt redaction, and Azure Vision extraction |
| `backend/tests/test_benchmark_importer.py` | 5 | 25-column template generation, atomic Excel merge/deduplication, `422` rejection preservation, Graph CSV round-trip, CLI |
| `backend/tests/test_benchmark_ui_upload.py` | 2 | PM-only template download (`403` CM/Proc), UI `.xlsx` upload validation (`400`/`413`/`422`), live refresh & `AuditLog` |
| `backend/tests/test_chat_resilience_and_local_llm.py` | 5 | Anti-HTTP-500 timeouts/SSL/429/500/bad-JSON fallback, Local SLM routing & `[B1–B3]` citations, CM redaction, fail-closed `AUTO_LOCAL_SESSION` & zero personal names |
| `backend/tests/test_data01_qa01.py` | 2 | `DATA01` `defaulted_fields` & weak-match flags (`< 70%`) and `QA01` split pilot timing metrics & CSV columns |
| `backend/tests/test_db06_pg16_parity.py` | 2 | Canonical JSON SHA-256 reconciliation parity & PostgreSQL 16 sequence `setval` repair |
| `backend/tests/test_eng02_calibration_and_scurve.py` | 7 | Zero synthetic S-Curve lag, earned-progress anchoring, `CALIBRATION_DEFAULTS` metadata & typology bounds |
| `backend/tests/test_entra_security.py` | 2 | Entra RS256 JWKS verification, role mapping (`401`/`403`), `AUTH_MODE=entra` lockouts, CORS allowlist, security headers, `/login` `429` rate limit |
| `backend/tests/test_estimation_and_ai.py` | 2 | Top-3 similarity benchmark calibration & deterministic engineering chatbot queries |
| `backend/tests/test_file_parser_v2.py` | 3 | Scanned PDF `ocr_unavailable_fallback` vs. `vision_ai`, MSPDI `.xml` / `.xlsx` / `.dxf` / `.png` parsing, magic-byte & size (`400`/`413`) upload security |
| `backend/tests/test_int01_schedule_intake.py` | 3 | CSV `Predecessors` preservation, `.xlsx` >2,000-row truncation notice, MSPDI links/milestone/calendar intake |
| `backend/tests/test_int03_export_integrity.py` | 1 | MSPDI `.xml`, `.xlsx`, and `.pptx` export integrity & round-trip checks |
| `backend/tests/test_local_excel_sync.py` | 2 | `LOCAL_BENCHMARK_XLSX_PATH` OneDrive Excel sync, `BENCHMARKS_SYNCED` audit, missing/malformed fallback to JSON |
| `backend/tests/test_migrations_and_deploy.py` | 3 | Alembic `upgrade head` vs. SQLAlchemy `Base.metadata` zero drift (`[]`) on SQLite & PostgreSQL 16, `docker-compose.yml` & `.env.example` completeness |
| `backend/tests/test_multifile_stress.py` | 2 | Multi-file bundle fusion (PDF + DXF + XLSX + XML), S-curve accuracy, 28-task WBS & Indonesian number edge cases |
| `backend/tests/test_parsers.py` | 3 | Core CSV, Excel `.xlsx`, and consultant spec PDF parsers |
| `backend/tests/test_pilot.py` | 1 | `dashboard_first_opened_at` -> `human_review_seconds`, pre-approval `400` block, `ied_usability_status`, Pilot KPI CSV export |
| `backend/tests/test_pptx_export.py` | 1 | Mandatory 4-item Human Review Gate enforcement (`403` pre-approval) & `.pptx` export |
| `backend/tests/test_pptx_v2_polish.py` | 1 | 9-slide PM / 8-slide CM WBS pagination (10 rows/slide), EMU slide bounds check, zero `$`/commercial leakage in CM deck |
| `backend/tests/test_rbac_and_review.py` | 1 | Role-based view mode filtering & assumption override recalculation (`approved -> draft` reset) |
| `backend/tests/test_sample_presets.py` | 4 | Parametrized `commercial_tower` (28 tasks), `industrial_plant` (17 tasks), `mixed_use_complex` (20 tasks), invalid preset `400` |
| `backend/tests/test_schedule_exports.py` | 1 | MSPDI `.xml` WBS serialization & styled `.xlsx` export with CM commercial redaction |
| `backend/tests/test_sec05_inf06_hardening.py` | 5 | Public AI block (`chat`/`vision`), fail-closed auth defaults, trusted-proxy rate limit, formula-injection escaping, `.dockerignore`/CI |
| `backend/tests/test_sec06_acl_and_redaction.py` | 2 | `project_members` ACL blocking unassigned users & CM redaction across `/status`, `/chat`, audit trail, snippets, and LLM guard |
| `backend/tests/test_sharepoint_graph.py` | 4 | Local JSON fallback, Graph OAuth2 token cache / pagination / `429`+`5xx` retry / field mapping, 500 fallback, `/benchmarks/sync` RBAC |
| `backend/tests/test_system_readiness.py` | 1 | 5-component readiness reporting, zero secret leakage, `/test-llm` RBAC |
| `backend/tests/test_task_editor.py` | 1 | 4-stage pipeline milestones, SLA metric, 28-task WBS editor versioning, CM `403`, invalid `422`, `approved -> draft` reset |
| `backend/tests/test_wp2_wbs_checker.py` | 1 | Read-only WBS checker (`WBS-R01`–`WBS-R03`) 5 cases & mocked tool-call dispatch |
| **Frontend Build (`frontend/`)** | `tsc -b && vite build` | Zero TypeScript errors; production Vite bundle (`dist/`) compiled cleanly |
