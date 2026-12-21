# PLANIE v2.0 — Product Requirements Document (PRD)

**Product Tagline:** *"Planning from Our Root"*  
**Document Cross-Reference:** See [PLANIE_v2_ARCHITECTURE.md](PLANIE_v2_ARCHITECTURE.md) for system diagrams, component internals, data model ERD, API contracts, and deployment topologies.

---

## 1. Document Control & Executive Summary

### 1.1 Document Metadata

| Attribute | Specification |
| :--- | :--- |
| **Product Name** | **PLANIE** (*Plan + Genie*) — One-Click AI-Powered Technical Estimation Platform |
| **Product Version** | `v2.0.0` (Production & Zero-IT Operational Release) |
| **Document Owner** | Engineering & Planning Department — Shimizu Corporation Indonesia |
| **Lifecycle Status** | Production-Ready / Pilot Rollout Baseline |
| **Target Stakeholders** | Project Managers (PM), Tender Project Managers (Tender PM), Construction Managers (CM), Procurement Leads, Engineering Department Head, Shimizu Management, International Engineering Division (IED) Reviewers |
| **Target Geography** | Indonesia HQ & Regional Operations (scalable to Overseas IED Branches) |
| **Related Architecture Doc** | [docs/PLANIE_v2_ARCHITECTURE.md](PLANIE_v2_ARCHITECTURE.md) |

### 1.2 Vision: *"Planning from Our Root"*

In EPC and high-rise commercial/industrial contracting, early-stage tender planning and project kickoff estimation depend heavily on Shimizu Corporation's institutional engineering roots—decades of completed project records covering tower crane coverage ratios, slab cycle times, trade manpower curves, long-lead equipment procurement windows, and preliminary unit cost benchmarks.

**PLANIE v2.0** transforms those historical SharePoint/Excel records and incoming consultant tender packages (`.pdf`, `.dxf`, `.png`, `.jpg`, `.xlsx`, `.csv`, MSPDI `.xml`) into a **benchmark-grounded, role-filtered estimation workspace** in **under 5 minutes** (`PIPELINE_SLA_SECONDS = 300`), compressing the manual baseline of **±56 working hours (~7 working days)** while enforcing a **mandatory Human-in-the-Loop PM Review Gate** before any client-facing deliverable is finalized.

### 1.3 Strategic KPIs & Success Metrics

| Metric ID | Strategic KPI | Baseline (As-Is) | PLANIE v2.0 Target | Measurement Mechanism in Codebase |
| :--- | :--- | :--- | :--- | :--- |
| **KPI-01** | **Initial Estimation Time Savings** | `56.0 hours` (~7 working days manual) | **80–90% time reduction** | `avg_time_saved_pct` computed in `GET /api/pilot/summary` from `ai_run_seconds + human_review_minutes` vs. `baseline_manual_hours` (`56.0`) |
| **KPI-02** | **AI Generation vs. Human Review Split** | 100% manual assembly | **~10% AI generation / ~90% human engineering review** | `avg_ai_share_pct` telemetry in `PilotSummaryResponse` & visual governance bar in `HumanReviewModal.tsx` |
| **KPI-03** | **Estimation Accuracy Target** | Uncalibrated spreadsheet assumptions | **+30% improvement** (target `<= ±10–14%` confidence band) | Weighted Top-3 similarity matching (`B1`–`B3`), `accuracy_score_1_to_5`, and `estimated_cost_variance_pct` in `pilot_feedback` |
| **KPI-04** | **Automated Pipeline Execution SLA** | Multi-day file consolidation | **`< 5 minutes` (`300 seconds`)** | `ai_generation_seconds < settings.PIPELINE_SLA_SECONDS` (`sla_met` boolean in `PipelineStatusResponse` & `PilotSummaryResponse`) |
| **KPI-05** | **Domestic Pilot Cohort & Adoption** | Ad-hoc individual templates | **`>= 3` distinct PMs + `>= 3` distinct Tender PMs** (50% domestic adoption target) | `pm_target_met`, `tender_pm_target_met` in `GET /api/pilot/summary` |
| **KPI-06** | **IED Usability Sign-Off** | Unstandardized tender outputs | **`APPROVED`** (`avg_usability >= 4.0 / 5.0`) | `ied_usability_status` computed from `reviewer_role == "ied"` rows in `pilot_feedback` |

---

## 2. Problem Statement, As-Is vs. To-Be & Product Scope

### 2.1 Early-Stage Tender & Planning Pain Points

1. **Unstructured Multi-Format Consultant Packages:** Tender packages arrive as heterogeneous PDFs (both native text and scanned blueprint packets), AutoCAD `.dxf` drawings, raster site sketches (`.png`/`.jpg`), Excel BOQ/area sheets, and MS Project schedules (`.xlsx`/`.csv`/`.xml`). Engineers spend days manually transcribing GFA, floor counts, structural systems, and WBS durations.
2. **Tacit Knowledge Silos:** Historical benchmarks (crane hook coverage $\text{m}^2/\text{TC}$, peak workers per $10,000\,\text{m}^2$, MEP vs. CSA ratios, and switchgear/chiller lead times) reside across disconnected SharePoint lists, personal spreadsheets, and senior engineers' experience.
3. **Repetitive Executive Reporting & Rework:** Every assumption tweak (e.g., adding a tower crane, compressing superstructure by 4 weeks, or shifting contingency) requires manual recalculation across S-curves, manpower histograms, cash-flow tables, and PowerPoint slide decks.
4. **Commercial Leakage Risk:** Operational site teams (Construction Managers) need full schedule, plant, logistics, and manpower visibility without exposing sensitive tender cost margins, unit rates, or commercial cash-flow curves.

### 2.2 As-Is vs. To-Be Operational Comparison

| Dimension | As-Is Manual Workflow | To-Be PLANIE v2.0 Workflow |
| :--- | :--- | :--- |
| **Document & Schedule Ingestion** | Manual reading of PDF specs, CAD title blocks, and Excel/MS Project files (~16–24 hrs) | Automated multi-stage parsing (`native_text`, `vision_ai`, `local_ocr`, `dxf_parser`, `tabular_excel`, `tabular_boq_xlsx`, `mspdi_xml`) with telemetry |
| **Historical Benchmarking** | Ad-hoc lookup of past project folders (~8–12 hrs) | Automated Top-3 similarity scoring (`56%` type, `29%` log GFA, `15%` duration) synced from SharePoint List, OneDrive/Local Excel, or JSON mirror |
| **Estimation Modeling** | Disconnected spreadsheets for S-curve, equipment Gantt, manpower, and cost (~16 hrs) | Unified deterministic estimation engine + 28-task WBS editor (`PATCH /tasks`) & parametric drawer (`PATCH /assumptions`) with instant cross-module recalculation |
| **Role Security & Redaction** | Manual deletion of cost slides before sharing with site teams (error-prone) | Server-enforced RBAC across API payloads, AI Genie prompts/citations, `.pptx` decks, and `.xlsx` exports |
| **Deliverable Generation** | Manual PowerPoint formatting and chart screenshotting (~8–12 hrs) | 1-click 16:9 corporate `.pptx` (200+ DPI charts + paginated WBS), MSPDI `.xml`, and styled `.xlsx` gated by 4-point PM Review Sign-Off |

### 2.3 Product Scope Evolution Matrix

| Capability Area | MVP (`v1.0`) | Production & Zero-IT Operational Release (`v2.0` — Current) | Future Ecosystem (`v3.0` — Planned) |
| :--- | :--- | :--- | :--- |
| **Authentication & Identity** | Local JWT demo login | Dual-path `AUTH_MODE` (`local`, `hybrid`, `entra`) with fail-closed Entra ID RS256 JWKS SSO (`@shimz.biz`), `AUTO_LOCAL_SESSION` Zero-IT mode, and real JWT role switcher | Full conditional-access & automated Entra SCIM group sync |
| **Document & Drawing Parsing** | Text PDF & CSV schedule | Scanned PDF rasterization (`pypdfium2`), Multimodal Vision AI + Tesseract OCR fallback, `.dxf` CAD parser (`ezdxf`), `.xlsx` BOQ/schedule detection, MSPDI `.xml` | Direct BIM / Autodesk Construction Cloud (ACC) quantity take-off & IFC extraction |
| **Benchmark Repository** | Static JSON file | Tri-mode sync: Live MS Graph SharePoint List + Zero-IT OneDrive/Local Excel (`LOCAL_BENCHMARK_XLSX_PATH`) + UI `.xlsx` template download & atomic upload | Automated closed-loop feedback from completed project actuals back into SharePoint |
| **Schedule & Estimation** | Static phase summary | Versioned 28-task WBS `ProjectTask` editor, instant cross-module recalculation, 3 typology presets (`commercial_tower`, `industrial_plant`, `mixed_use_complex`) | Monte Carlo P50/P80 schedule & cost risk simulation |
| **AI Review Assistant** | Single-provider LLM / rule engine | Microsoft-first routing (`Azure OpenAI -> Microsoft Foundry Local SLM -> Rule Engine`; public Gemini/OpenAI blocked per `SEC05`), strict anti-500 fallback, `[P/B/D]` citations, `cm` redaction across all LLM tiers | Multi-document RAG over corporate method statements & contract clauses |
| **Outputs & Telemetry** | Basic 6-slide PPTX | Corporate 16:9 `.pptx` with multi-page WBS pagination, MSPDI `.xml`, styled `.xlsx`, Pilot KPI scorecard & CSV export | Live Power BI Executive Connector & automated tender portfolio analytics |

---

## 3. User Personas & Server-Side RBAC Governance Matrix

### 3.1 Organizational Personas

| Persona | System Role (`users.role` / `pilot_feedback.reviewer_role`) | Primary Responsibilities |
| :--- | :--- | :--- |
| **Project Manager (PM)** | `pm` | Owns end-to-end tender/kickoff planning; configures scope, runs estimation, edits WBS tasks & parametric assumptions, verifies 4-item Review Checklist, signs off final `.pptx` export, manages benchmark sync and readiness checks. |
| **Tender Project Manager** | `pm` (`tender_pm` in Pilot Feedback) | Rapidly evaluates tender alternatives during bidding; benchmarks unit rates & equipment fleets, simulates schedule compression with AI Genie, and logs pilot accuracy/time-saving evaluations. |
| **Construction Manager (CM)** | `cm` | Reviews site execution feasibility: S-curve, 28-task WBS progress, heavy plant Gantt (`TC/PH/CP/EX/MC`), site office/welfare/laydown $\text{m}^2$, CSA/MEP manpower histogram, and slab/concrete targets. **Strictly isolated from commercial cost/margin data.** |
| **Procurement Lead** | `procurement` | Manages long-lead package PO deadlines (`20kV` switchgear, chillers, unitized curtain wall, elevators), monthly progress claims (`5%` retention), and cumulative cash-flow commitments. |
| **Department Head / Management / IED Reviewer** | `pm` (`dept_head` / `management` / `ied` in Pilot Feedback) | Audits estimation methodology, benchmark grounding, governance sign-off trails, Pilot KPI targets, and cross-branch usability (`>= 4.0/5.0` IED threshold). |

### 3.2 Server-Side RBAC Access Control Matrix

Authorization is enforced server-side in `backend/auth.py` (`get_current_user`, `require_pm_user`), `backend/routers/projects_router.py` (`build_dashboard_response`), `backend/services/ai_engine.py` (`sanitize_context_for_role`), `backend/services/pptx_generator.py`, and `backend/services/schedule_exporter.py`.

| Capability / Resource | `pm` (PM / Tender PM) | `cm` (Construction Manager) | `procurement` (Procurement Lead) | Enforcement Mechanism |
| :--- | :---: | :---: | :---: | :--- |
| **Allowed View Modes** | `pm`, `construction`, `procurement` | `construction` only | `procurement` only | `ROLE_ALLOWED_MODES` in `auth.py`; HTTP `403` on unauthorized `?mode=` |
| **Create Project Estimation (`POST /api/projects`)** | Allowed | Allowed (`construction` mode) | Allowed (`procurement` mode) | `create_project_estimation` validates `selected_mode in allowed_modes` |
| **KPI Strip: Preliminary Cost & Unit Rate ($\$/\text{m}^2$)** | Visible (`pm`/`procurement`) | **Redacted (`null`)** — replaced by *Typical Slab Cycle* | Visible | `build_dashboard_response()` sets `cost_restricted=True` and nulls cost KPIs |
| **Module 4: Cost Breakdown & Cash Flow** | Visible | **Redacted (`null`)** — replaced by `construction_ops_module` | Visible (Progress Claims & Lead Times) | `cost_module=None`, `procurement_module=None` when `cost_restricted=True` |
| **Edit Assumptions (`PATCH /assumptions`) & WBS (`PATCH /tasks`)** | Allowed | **Blocked (HTTP `403`)** | **Blocked (HTTP `403`)** | `Depends(require_pm_user)` |
| **Mandatory Human Review Sign-Off (`POST /review`)** | Allowed | **Blocked (HTTP `403`)** | **Blocked (HTTP `403`)** | `Depends(require_pm_user)` |
| **Export Final `.pptx` (`draft_preview=false`)** | Allowed *only after* `review_status == "approved"` | **Blocked (HTTP `403`)** | **Blocked (HTTP `403`)** | Explicit check in `export_project_powerpoint()` |
| **Export Draft `.pptx` (`draft_preview=true`)** | Allowed (with Draft watermark) | Allowed (`construction` mode: **Slide 6 & `$` omitted**) | Allowed | `build_project_pptx()` omits Slide 6 & cost KPIs when `cost_restricted=True` |
| **Export MSPDI `.xml` & Excel `.xlsx`** | Allowed | Allowed (`.xlsx` **omits cost columns & Cost Breakdown sheet**) | Allowed | `export_schedule_excel()` checks `cost_restricted` |
| **Benchmark Sync, Template, Excel Upload & LLM Test** | Allowed | **Blocked (HTTP `403`)** | **Blocked (HTTP `403`)** | `Depends(require_pm_user)` on `/benchmarks/*` write & `/system/test-llm` |
| **Benchmark List (`GET /api/benchmarks`)** | Full fields | `unit_cost_usd_per_sqm` & `cost_distribution_pct` stripped | Full fields | `list_historical_benchmarks()` strips cost keys when `role == "cm"` |
| **AI Genie Chat (`POST /chat`)** | Full context + `[P3]` cost citation | **Commercial keys recursively stripped; `[P3]` omitted** | Full context | `sanitize_context_for_role()` & `_strip_sensitive_recursive()` |
| **Pilot Summary & CSV Export (`/api/pilot/*`)** | Allowed | **Blocked (HTTP `403`)** | **Blocked (HTTP `403`)** | `Depends(require_pm_user)` |
| **Project-Level ACL (`project_members`)** | Owner or assigned member only | Owner or assigned member only | Owner or assigned member only | `ensure_project_access()` in `projects_router.py` (HTTP `403` for unassigned users) |

---

## 4. Detailed Functional Requirements (`FR-01` – `FR-09`)

### `FR-01`: Authentication, Zero-IT Auto-Local Session & Fail-Closed Entra ID SSO

- **Objective:** Support both frictionless Zero-IT local workstation operation (`AUTH_MODE=local|hybrid`; set `AUTO_LOCAL_SESSION=true` explicitly for local demos, defaults to `false` for security) and strict enterprise Microsoft Entra ID SSO (`AUTH_MODE=entra`) for `@shimz.biz` accounts without code changes.
- **User Flow:**
  1. On app load, `AuthContext.tsx` calls `GET /api/auth/config` to inspect `auth_mode`, `local_login_enabled`, `demo_accounts_enabled`, `auto_local_session`, and `entra_enabled`.
  2. When `auto_local_session` is `true` (and no valid token is cached in `localStorage`), the SPA automatically logs in as the neutral `Project Manager` local account (`pm@shimizu-dx.com`) and displays the `Switch Role` menu in `Navbar.tsx`.
  3. Switching roles in `Navbar.tsx` invokes `POST /api/auth/login` for the selected role (`Project Manager`, `Construction Manager`, `Procurement Lead`), replacing the stored HS256 JWT with a real server-signed token scoped to that role.
  4. In Entra SSO mode (`AUTH_MODE=entra` or user-initiated SSO in `hybrid`), `entraAuth.ts` uses `@azure/msal-browser` (`loginRedirect`) to acquire an access token for `api://<ENTRA_CLIENT_ID>/access_as_user`, then exchanges it via `POST /api/auth/entra/session` (or sends the `RS256` Bearer token directly to protected endpoints).
- **Business Rules:**
  - **Fail-Closed Guarantee:** `AUTH_MODE=entra` never silently falls back to `hybrid` even when `ENTRA_TENANT_ID`/`ENTRA_CLIENT_ID` are missing (`GET /api/system/readiness` reports `MISSING_CONFIG`, local login returns HTTP `403`, and `auto_local_session` is forced `false`).
  - When `effective_auth_mode == "entra"`, `GET /api/auth/demo-accounts` returns `[]`, `POST /api/auth/login` returns HTTP `403`, HS256 tokens with `prov != "entra"` are rejected (`401`), and `seed_demo_users()` is skipped.
  - Entra tokens are verified against Microsoft OpenID JWKS (`RS256`), audience (`ENTRA_AUDIENCE`, `api://<ENTRA_CLIENT_ID>`, or `<ENTRA_CLIENT_ID>`), and tenant issuer (`v2.0` or `sts.windows.net`). Roles/groups claims are mapped via `ENTRA_ROLE_MAP_JSON` using priority `pm > procurement > cm`; unmapped tokens receive HTTP `403`.
  - Neutral role titles (`Project Manager`, `Construction Manager`, `Procurement Lead`) are seeded and enforced; legacy personal names are scrubbed automatically in `seed_demo_users()`.
- **Edge Cases & Fallbacks:**
  - If `AUTH_MODE=entra` is set without `ENTRA_TENANT_ID`/`ENTRA_CLIENT_ID`, local login stays strictly disabled (fail-closed) and `GET /api/system/readiness` flags `auth_mode` as `MISSING_CONFIG`.
  - `/api/auth/login` is rate-limited (`RATE_LIMIT_LOGIN_PER_MINUTE = 10`) returning HTTP `429` with `Retry-After`.
- **Acceptance Criteria:**
  - Verified by `test_entra_oidc_session_provisioning_and_rbac`, `test_cors_security_headers_and_login_rate_limit`, and `test_auth_config_auto_local_session_fail_closed_for_entra` (including assertion that zero personal names appear in `/api/auth/demo-accounts`).

### `FR-02`: Multi-Format Document & Drawing Ingestion (`/configure`)

- **Objective:** Allow users to configure project scope and ingest up to `MAX_UPLOAD_FILES` (`10`) multi-format engineering documents (`.pdf`, `.xlsx`, `.csv`, `.xml`, `.dxf`, `.png`, `.jpg`, `.jpeg`) up to `MAX_UPLOAD_MB` (`50.0` MB per file), or launch from 3 built-in typology presets.
- **User Flow:**
  1. User enters Project Title, Client/Stakeholder, Building Type (`high_rise_commercial`, `industrial_factory`, `residential`, `infrastructure`, `mixed_use`), Gross Floor Area ($\text{m}^2$, `1,000`–`1,000,000`), Target Duration (`6`–`72` months), and selects an authorized Output Mode (`pm`, `construction`, `procurement`).
  2. User either drags-and-drops files or picks one of 3 **Sample Typology Presets** (`commercial_tower` 62,000 $\text{m}^2$ / 24m, `industrial_plant` 48,000 $\text{m}^2$ / 16m, `mixed_use_complex` 82,000 $\text{m}^2$ / 28m) and submits `POST /api/projects`.
- **Business Rules:**
  - **Upload Security (`validate_upload`):** Enforces extension allowlist, per-file size limit (`413`), total body size middleware (`MaxBodySizeMiddleware`), and magic-byte verification (`%PDF`, `PK\x03\x04` for `.xlsx`, PNG/JPEG headers, `<` for `.xml`, no NUL bytes for `.csv`, `AutoCAD Binary DXF` or `SECTION` for `.dxf`).
  - **Multi-Stage Extraction:**
    - Native PDFs (`chars/page >= OCR_TEXT_DENSITY_THRESHOLD` = `40`): extracted via `pdfplumber` / `pypdf` (`native_text`).
    - Scanned PDFs & `.png`/`.jpg` drawings: rasterized via `pypdfium2` at `2.0x` scale (capped at `OCR_MAX_PAGES = 10`) and routed to Azure OpenAI Vision (`vision_ai`; public Gemini/OpenAI blocked per `SEC05`) -> local Tesseract OCR (`local_ocr`) -> graceful `ocr_unavailable_fallback`.
    - CAD `.dxf`: parsed via `ezdxf` (`TEXT`, `MTEXT`, `INSERT` block attributes, layers/blocks, `dxf_parser`).
    - Spreadsheets (`.xlsx`, `.csv`): auto-detected as schedule (`tabular_excel`) or non-schedule BOQ/area breakdown (`tabular_boq_xlsx`).
    - MS Project `.xml`: parsed safely via `defusedxml` (`mspdi_xml`), ignoring root/summary tasks (`UID=0` / `Summary=1`) and converting ISO-8601 `PT...` durations.
- **Edge Cases & Fallbacks:**
  - Indonesian/European thousands separators (e.g., `78.500 m²`) are parsed cleanly by `_parse_area_number()`.
  - If OCR and Vision AI are both unavailable, scanned PDFs/images never fail the pipeline; they emit `extraction_method="ocr_unavailable_fallback"` with a clear `notice` and fall back to metadata parameters.
- **Acceptance Criteria:**
  - Verified by `test_parsers.py`, `test_file_parser_v2.py`, `test_multifile_stress.py`, and `test_sample_presets.py`.

### `FR-03`: Historical Benchmark Engine & Tri-Mode Sync

- **Objective:** Match every project against Shimizu's Historical Project Data Bank using quantitative similarity scoring, supporting Enterprise SharePoint Online (Graph), Zero-IT OneDrive/Local Excel, and offline JSON seed modes.
- **User Flow:**
  1. During pipeline Stage 2 (`GENERATE`), PLANIE ranks all benchmarks and selects the Top 3 matches (`B1`–`B3`).
  2. PMs can inspect connector readiness via the `System: X/5 LIVE` button (`SystemStatusModal.tsx`), trigger `Sync SharePoint Now` (`POST /api/benchmarks/sync`), download the standardized 25-column Excel template (`GET /api/benchmarks/template`), or upload a populated `.xlsx` workbook (`POST /api/benchmarks/upload-excel`).
- **Business Rules:**
  - **Similarity Scoring (`SIMILARITY_WEIGHTS`):** `56%` building type (`1.0` exact, `0.78` related typology, `0.45` unrelated) + `29%` log-GFA Gaussian decay + `15%` duration Gaussian decay, clamped to `[35.0%, 99.0%]`.
  - **Tri-Mode Provider Resolution (`get_sharepoint_provider()`):**
    1. *Enterprise SharePoint Graph (`MicrosoftGraphSharePointProvider`):* Active when all 5 `SHAREPOINT_*` env vars are set; uses OAuth2 `client_credentials`, `@odata.nextLink` pagination (`$top=200`, max 50 pages), exponential backoff on `429`/`5xx`, and `SHAREPOINT_CACHE_TTL_SECONDS` (`300s`) cache. Falls back to local mirror on any error.
    2. *Zero-IT OneDrive/Local Excel (`local_excel_sync`):* Active when `LOCAL_BENCHMARK_XLSX_PATH` is set; validates rows via `BenchmarkRowInput` and merges into memory, falling back to `historical_projects.json` on missing/malformed files.
    3. *UI Excel Upload + Local JSON Mirror (`excel_ui_upload` / `local_json_mirror`):* Validates every row atomically via `BenchmarkRowInput`; if any row fails, returns HTTP `422` with row-level diagnostics and leaves `historical_projects.json` untouched. Valid uploads deduplicate by `project_code` / `name` (case-insensitive) and replace `historical_projects.json` atomically via `.json.tmp`.
- **Acceptance Criteria:**
  - Verified by `test_sharepoint_graph.py`, `test_local_excel_sync.py`, `test_benchmark_importer.py`, and `test_benchmark_ui_upload.py`.

### `FR-04`: 4-Stage Pipeline Processing Tracker (`/projects/:id/processing`)

- **Objective:** Provide transparent, real-time execution visibility across the 4 estimation stages while verifying compliance with the `< 5 minute` SLA.
- **User Flow:**
  1. After `POST /api/projects` returns `201 Created`, the UI navigates to `/projects/:projectId/processing` and polls `GET /api/projects/{projectId}/status` every `400 ms`.
  2. Stages progress sequentially: `PLAN` (25%) -> `GENERATE` (55%) -> `REVIEW` (82%) -> `LAUNCH` (100%) (or `FAILED` on unhandled error).
  3. Upon `LAUNCH`, the user sees total `ai_generation_seconds` vs. `300s` SLA, per-stage elapsed timings, and three action controls: **Edit Schedule Tasks (WBS)** (PM only), **Quick Export Draft Deck (.pptx)**, and **Continue to Dashboard**, plus a persistent **Auto-continue** toggle (`localStorage`). Polling stops automatically once `is_ready` or `stage === "FAILED"`.
- **Business Rules:**
  - `run_estimation_pipeline()` persists real `PipelineMilestone` records and `parsing_telemetry` to `project_runs` after each stage commit.
  - `sla_met` is evaluated server-side as `ai_generation_seconds < settings.PIPELINE_SLA_SECONDS`.
- **Acceptance Criteria:**
  - Verified by `test_task_editor.py` (`is_ready == True`, `len(milestones) == 4`, `ai_generation_seconds > 0`, `sla_met == True`).

### `FR-05`: Interactive Estimation Dashboard & 28-Task WBS Editor (`/projects/:id/dashboard`)

- **Objective:** Deliver a role-filtered, interactive 4-module estimation workspace with live temporal slicing (`As-Of Date`) and granular WBS schedule editing.
- **User Flow:**
  1. Dashboard loads `GET /api/projects/{id}?mode=...&as_of_month=...`, recording `dashboard_first_opened_at` on the PM's first visit to enable accurate human review time telemetry.
  2. Top **KPI Strip** (`KpiStrip.tsx`) displays 4 cards: Overall Progress %, Schedule Variance (days), Equipment Utilization %, and either Total Preliminary Cost (`$M`, `±%`, `$/m²`) or Typical Slab Cycle (`days/floor` in `cm` mode).
  3. **Module 1 (`SCurveScheduleCard.tsx`):** Planned vs. Projected vs. Actual-to-Date S-curve with `Today` reference line controlled by the `Date` dropdown (`M1..Mn`), 4-phase duration strip, and work-package progress bars. Clicking **Edit Schedule Tasks (WBS)** opens `TaskEditorDrawer.tsx` (28 seeded tasks for Commercial Tower), allowing PMs to add, delete, edit WBS codes, work packages (`Substructure`, `Superstructure`, `Façade`, `Finishing`, `MEP`), start/finish dates, duration weeks, weight % (auto-normalized to `100%`), and `% Done`.
  4. **Module 2 (`EquipmentGanttCard.tsx`):** Heavy plant deployment Gantt (`TC` Tower Crane, `PH` Passenger Hoist, `CP` Concrete Pump, `EX` Hydraulic Excavator, `MC` Mobile Crane) with adaptive inside/outside bar label positioning (`fitsInside` / `placeOnLeft` logic) plus Site Office, Welfare/Canteen, and Rebar/Formwork Laydown Yard $\text{m}^2$ sizing.
  5. **Module 3 (`ManpowerChartCard.tsx`):** Stacked monthly workforce histogram toggleable between **By Trade** (`Formwork`, `Rebar`, `Concrete`, `MEP`, `Steel / Façade`) and **CSA vs. MEP**, plus cumulative man-months cards.
  6. **Module 4 (`CostCashFlowCard.tsx`):** Toggleable tabs for **Cost Donut** (5 cost divisions), **Cash Flow / Progress Claims** (monthly bar + cumulative curve, 5% retention), and **Lead Times** (long-lead PO deadlines & dynamic `as_of_month` status badges: `Scheduled`, `Action Required — Tender Award`, `PO Released / Fabrication`, `Delivered on Site`). In `cm` mode, renders **Field Execution & Operational Productivity** instead.
- **Business Rules:**
  - Saving tasks via `PATCH /api/projects/{id}/tasks` supports optimistic locking (`expected_version` -> HTTP `409` on stale version), creates an immutable new `ProjectTask` version (`task_version += 1`) preserving predecessors/milestone/calendar metadata, sets `schedule_source = "task_editor"`, recalculates S-curve, phase windows, equipment Gantt spans, manpower monthly envelope, cash flow, and KPIs, and writes a `TASKS_UPDATED` audit log.
  - Read-only WBS validation is exposed via `GET /api/projects/{id}/wbs-check` (`backend/services/wbs_checker.py`, Rule `WBS-R01` missing predecessor; `WBS-R02` & `WBS-R03` backlog pending `AI01`).
- **Acceptance Criteria:**
  - Verified by `test_task_editor.py`, `test_estimation_and_ai.py`, and `test_rbac_and_review.py`.

### `FR-06`: Human-in-the-Loop Governance Gate & Operational Exports

- **Objective:** Enforce engineering accountability before client publication while enabling rapid draft iteration and seamless export to PowerPoint, MS Project, and Excel.
- **User Flow:**
  1. PM opens `AssumptionsDrawer.tsx` to tune Tower Crane fleet override (`auto` or `1`–`6` in UI; `1`–`10` in API), Schedule Duration Buffer (`-20%` to `+30%` UI / `-25%` to `+40%` API), Cost Contingency (`0%` to `25%` UI / `0%` to `30%` API), and Manpower Productivity Factor (`0.80x` to `1.25x` UI / `0.70` to `1.35` API), saving via `PATCH /api/projects/{id}/assumptions`.
  2. PM opens `HumanReviewModal.tsx`, individually verifies all 4 mandatory checklist items (`substructure_duration_verified`, `equipment_quantities_confirmed`, `manpower_histogram_checked`, `cost_contingency_reviewed`; no "Verify All" shortcut or pre-filled notes), enters reviewer name and explicit sign-off notes, and submits `POST /api/projects/{id}/review`.
  3. Once `review_status == "approved"`, **Export Final Deck (.pptx)** unlocks (`POST /api/projects/{id}/export-pptx` with `draft_preview=false`). At any time, authorized roles can download **Draft Preview (.pptx)**, **MS Project (.xml)** (`GET /export/mspdi-xml`), and **Excel (.xlsx)** (`GET /export/excel`).
- **Business Rules:**
  - **Auto-Reset Governance:** Any modification via `PATCH /assumptions` or `PATCH /tasks` while `review_status == "approved"` automatically resets `review_status` to `"draft"` and logs `reset_review_to_draft: true` in `audit_logs`.
  - **PPTX Architecture (`build_project_pptx`):** Generates 16:9 (`13.333" × 7.5"`) slides using `#0F2744` Navy / `#0D9488` Teal palette with `220 DPI` embedded `matplotlib` charts, dynamic **10-row-per-slide WBS pagination**, and Slide `N` of `Total` footers. Drafts carry `DRAFT PREVIEW — PENDING MANDATORY PM HUMAN REVIEW SIGN-OFF`; CM exports omit Slide 6 (Cost & Cash Flow), cost KPIs, contingency values, and all `$` currency figures.
  - **MSPDI `.xml` & `.xlsx`:** `export_mspdi_xml()` outputs valid `http://schemas.microsoft.com/project` XML with `UID=0` root summary, work-package summaries, and sequential Finish-to-Start `PredecessorLink` chains. `export_schedule_excel()` generates 4 styled sheets (`Project KPIs`, `WBS Schedule`, `S-Curve & Cash Flow`, `Cost Breakdown`), omitting cost columns and Sheet 4 in `cm` mode.
- **Acceptance Criteria:**
  - Verified by `test_rbac_and_review.py`, `test_pptx_export.py`, `test_pptx_v2_polish.py` (checking EMU shape bounds & zero `$` leakage in CM PPTX), and `test_schedule_exports.py`.

### `FR-07`: PLANIE Genie — Context-Aware AI Review Assistant

- **Objective:** Provide an engineering-grounded Q&A assistant inside `AiChatDrawer.tsx` that explains equipment sizing, simulates schedule compression, drafts executive risk summaries, and never crashes or leaks commercial data.
- **User Flow:**
  1. User opens `AiChatDrawer.tsx` (`GET /api/projects/{id}/chat`), views role-tailored `suggested_prompts`, and submits a question (`POST /api/projects/{id}/chat`).
  2. Response displays provider badge (`Live Azure OpenAI`, `Local SLM (Foundry / Phi-4)`, or `Local Rule Engine`), response `latency_ms`, formatted answer, and hoverable citation pills (`[P1–P3]`, `[B1–B3]`, `[D1–D2]`).
  3. PMs can probe live LLM connectivity via `Test LLM Connection` (`POST /api/system/test-llm`).
- **Business Rules:**
  - **Microsoft-First Enterprise Routing (`LLM_PROVIDER=auto`, `SEC05`):** Evaluates providers in strict order: `azure_openai` -> `local_llm` (Microsoft Foundry Local / OpenAI-compatible) -> `rule_engine`. Public `gemini` and `openai` providers are blocked by enterprise security policy.
  - **Strict Anti-HTTP-500 Guarantee:** Timeouts (`LLM_TIMEOUT_SECONDS = 30.0`), connection/SSL errors, HTTP `429`/`5xx`, or malformed JSON responses are caught cleanly (and `ThreadPoolExecutor.shutdown(wait=False, cancel_futures=True)` prevents timeout hang), falling back to `_deterministic_engineering_reply()` with HTTP `200`, `fallback_used=True`, and an informative `fallback_notice` banner.
  - **Server-Side RBAC Prompt Redaction:** Before invoking any LLM or rule engine in `cm` / `construction` mode, `sanitize_context_for_role()` removes `cost_module`, `procurement_module`, and recursively strips any key containing `cost`, `usd`, `margin`, `price`, `cash`, `claim`, or `budget`, omits `[P3]`, and replaces any non-rule-engine LLM response containing `$` with the redacted rule-engine summary.
- **Acceptance Criteria:**
  - Verified by `test_ai_rbac_providers.py`, `test_azure_openai_provider.py`, `test_chat_resilience_and_local_llm.py`, and `test_estimation_and_ai.py`.

### `FR-08`: Pilot Telemetry & IED Usability Evaluation

- **Objective:** Quantify real-world pilot KPIs across PM, Tender PM, Department Head, Management, and IED cohorts to govern production scale-up.
- **User Flow:**
  1. After PM Review Sign-Off (`review_status == "approved"`), stakeholders click **Pilot Feedback** (`PilotFeedbackModal.tsx`) to submit Accuracy (1–5), Usability (1–5), Cost Variance %, and comments for their `reviewer_role` (`pm`, `tender_pm`, `dept_head`, `management`, `ied`) via `POST /api/projects/{id}/pilot-feedback`.
  2. PMs open **Pilot KPI** (`PilotKpiSummaryModal.tsx`) to inspect `GET /api/pilot/summary` and download `PLANIE_Pilot_KPI_Feedback.csv` via `GET /api/pilot/export-csv`.
- **Business Rules:**
  - Feedback submission before PM approval returns HTTP `400`.
  - `human_review_minutes` is automatically derived from `(signed_at - dashboard_first_opened_at) / 60` when omitted, and compared against `baseline_manual_hours = 56.0`.
  - `ied_usability_status` evaluates to `PENDING` (0 IED rows), `APPROVED` (average IED usability `>= 4.0`), or `NOT_APPROVED` (`< 4.0`).
  - Cohort targets track `distinct_pm_reviewers >= 3` and `distinct_tender_pm_reviewers >= 3`.
- **Acceptance Criteria:**
  - Verified by `test_pilot.py`.

### `FR-09`: Local Operations Tooling & Enterprise Container Stack

- **Objective:** Enable both 1-click Zero-IT Windows workstation launch and production Linux container deployment.
- **User Flow:**
  - **Zero-IT Local (`scripts/start_planie.ps1`):** Auto-generates `backend/.env` with a cryptographically random 64-char hex `JWT_SECRET` if missing, runs `alembic upgrade head`, starts FastAPI (`:8000`) and Vite (`:5173`), waits for `/api/health`, and opens the browser. `scripts/reset_demo.ps1` safely backs up `planie.db` with a timestamp before recreating a clean seeded schema.
  - **Enterprise Docker (`docker-compose.yml`):** Orchestrates `db` (`postgres:16-alpine` with persistent `planie_pg_data` volume), `backend` (multi-stage `python:3.12-slim` with `tesseract-ocr`, non-root user `planie`, automatic Alembic migration in `docker-entrypoint.sh`, `WEB_CONCURRENCY=1` default for process-local rate limit/cache consistency), and `frontend` (multi-stage `node:22-alpine` -> `nginx:1.27-alpine` serving static SPA + `/api/` reverse proxy on port `8080`). `.dockerignore` excludes `.env`, `*.db`, `.venv`, `docs/`, and `.foundry/`.
- **Acceptance Criteria:**
  - Verified by `test_migrations_and_deploy.py` (`compare_metadata` == `[]`, `docker-compose.yml` services, `.env.example` completeness, `.gitignore` `.env` check).

---

## 5. Non-Functional Requirements (`NFR-01` – `NFR-07`)

| ID | Category | Requirement Specification | Verified Implementation |
| :--- | :--- | :--- | :--- |
| **NFR-01** | **Performance & SLA** | Full 4-stage estimation pipeline must complete in `< 300s` (typically `< 5s` locally); chat inference bounded by `LLM_TIMEOUT_SECONDS` (`30s`). | `PIPELINE_SLA_SECONDS=300`, `ai_generation_seconds` instrumentation, non-blocking `_run_with_timeout()` |
| **NFR-02** | **Enterprise Security** | Strict CORS allowlist, HTTP security headers, upload magic-byte/size validation, rate-limited auth & chat endpoints, non-root container execution, and zero secret leakage. | `SecurityHeadersMiddleware`, `MaxBodySizeMiddleware`, `validate_upload()`, `RateLimiter` (`10/min` login, `30/min` chat), `Dockerfile` user `planie` (`UID 10001`), `GET /api/system/readiness` |
| **NFR-03** | **Availability & Graceful Degradation** | Every external integration (SharePoint Graph, OneDrive Excel, Azure OpenAI, Local SLM, Gemini, OpenAI, Tesseract, Entra ID) must degrade gracefully to local deterministic operation without HTTP 500 crashes. | Hybrid Fallback Pattern across `sharepoint_provider.py`, `ai_engine.py`, `file_parser.py`, `config.py` |
| **NFR-04** | **Auditability & Traceability** | All state-mutating actions (`PROJECT_CREATED`, `TASKS_UPDATED`, `ASSUMPTIONS_UPDATED`, `REVIEW_APPROVED`, `REVIEW_RETURNED_TO_DRAFT`, `PILOT_FEEDBACK_SUBMITTED`, `PPTX_EXPORTED`, `SCHEDULE_EXPORTED`, `BENCHMARKS_SYNCED`) must be persisted with user ID, user name, timestamp, and JSON details. | `audit_logs` table + `_record_audit()` + Dashboard Audit Trail feed |
| **NFR-05** | **Data Privacy & Zero-Leakage AI** | Support 100% offline/on-premises inference (`local_llm` via Microsoft Foundry Local or `rule_engine`) so confidential tender drawings/specs never leave corporate workstations or tenant boundaries. | `LOCAL_LLM_BASE_URL` (localhost OpenAI-compatible runtime), Azure OpenAI corporate tenant priority, `store=False` on Gemini Interactions |
| **NFR-06** | **Maintainability & Schema Governance** | All database schema changes must be managed via versioned Alembic migrations with SQLite batch-mode compatibility and PostgreSQL parity. | `backend/alembic/env.py`, revisions `6813d1f86ba5`, `a7c4e9b2d1f0`, `b8e5f1a3c2d9`, `test_alembic_upgrade_matches_sqlalchemy_metadata` |
| **NFR-07** | **Browser & Viewport Compatibility** | Responsive engineering workspace optimized for modern Chromium/Edge desktop viewports (`1600×900` and `1920×1080`) with tabular numeric alignment (`tabular-nums`). | React 18 + Tailwind CSS (`max-w-[1440px]`, responsive grids, `Recharts`) |

---

## 6. Phased Roadmap, IT Provisioning & Risk Register

### 6.1 Dual-Track Rollout Roadmap

| Phase | Target Window | Track A: Zero-IT Operational Rollout | Track B: Enterprise IT Integration | Exit Gate Criteria |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 1: Core Pilot Baseline** | Dec 2026 | Local workstation deployment (`start_planie.ps1`), SQLite, OneDrive/Excel UI benchmark upload, deterministic Rule Engine / Foundry Local SLM | Submit Entra ID App Registration & SharePoint `Sites.Selected` IT requests | All automated `pytest` checks + `npm run build` green; `<= 5 min` SLA verified |
| **Phase 2: Domestic Pilot Cohort** | Q1 2027 | Pilot across `>= 3` PMs and `>= 3` Tender PMs on live Jakarta/Cikarang tenders; collect `pilot_feedback` CSV telemetry | Provision internal Linux VM/Docker host (`Postgres 16` + TLS Nginx) & Azure OpenAI deployment | `pm_target_met == true`, `tender_pm_target_met == true`, `avg_time_saved_pct >= 80%` |
| **Phase 3: Enterprise SSO & Live Graph** | Q2 2027 | Migrate pilot historical data into SharePoint List (`BenchmarkPayloadJson` / flat columns) | Enable `AUTH_MODE=entra` (`@shimz.biz` OIDC), `SHAREPOINT_*` live Graph sync, `APP_ENV=production` | `GET /api/system/readiness` reports `5/5 LIVE` (`overall_mode == "production"`) |
| **Phase 4: IED Usability & Branch Expansion** | Q2–Q3 2027 | Regional calibration templates for Overseas IED branches | Multi-region SharePoint lists & role mapping expansion | `ied_usability_status == "APPROVED"` (`avg_usability >= 4.0`) |
| **Phase 5: v3.0 Ecosystem** | Q3 2027+ | Closed-loop as-built actuals ingestion from completed projects | Power BI live connector & BIM/ACC quantity extraction integration | Automated variance learning loop operational |

### 6.2 Risk Register & Mitigation Matrix

| Risk ID | Risk Description | Severity | Likelihood | Mitigation Built into PLANIE v2.0 |
| :--- | :--- | :---: | :---: | :--- |
| **RSK-01** | IT provisioning delays for Entra ID, SharePoint Graph, or Azure OpenAI block pilot start | High | High | Dual-track Zero-IT fallback (`AUTO_LOCAL_SESSION`, UI Excel upload / `LOCAL_BENCHMARK_XLSX_PATH`, Microsoft Foundry Local SLM / Rule Engine) runs full workflow day-one |
| **RSK-02** | Commercial cost/margin exposure to Construction Managers or external LLM prompts | Critical | Medium | Server-side RBAC stripping across `build_dashboard_response()`, `sanitize_context_for_role()`, `build_project_pptx()`, and `export_schedule_excel()`, plus `$` output guard on `local_llm` |
| **RSK-03** | Over-reliance on unverified AI estimates in client tender submissions | High | Medium | Mandatory 4-item `HumanReviewModal` checklist sign-off before Final `.pptx` unlock; automatic `approved -> draft` reset on any WBS or assumption edit |
| **RSK-04** | External LLM outages, rate limits (`429`), or network timeouts break user workflow | Medium | High | 4-tier cascading failover to deterministic `_deterministic_engineering_reply()`, guaranteed HTTP `200`, non-blocking timeout executor |
| **RSK-05** | Malformed Excel benchmark uploads corrupt the historical data bank | Medium | Medium | Row-level `BenchmarkRowInput` Pydantic validation (`422` diagnostics) + atomic `.json.tmp` file replacement leaves existing JSON untouched on any error |

### 6.3 Verification & Definition of Done Summary

Release readiness for **PLANIE v2.0** is governed by continuous automated verification across:
- **Backend Automated Suite (`backend/tests/`):** `62 passed` across 27 test modules covering RBAC, project-level ACL (`project_members`), Entra RS256 OIDC fail-closed auth, CORS/trusted-proxy rate-limiting, upload magic-byte & formula-injection security, multi-format parsing & MSPDI link/milestone/calendar preservation, SharePoint Graph & OneDrive Excel sync, UI Excel upload validation, Microsoft-first AI routing (`SEC05`: Azure OpenAI -> Foundry Local SLM -> Rule Engine; public Gemini/OpenAI blocked), 28-task WBS recalculation & optimistic locking (`409`), read-only WBS checker (`WBS-R01`), `.pptx` bounds/pagination/CM-omission, MSPDI `.xml` & `.xlsx` round-trip export integrity, Pilot KPI telemetry, and Alembic-vs-SQLAlchemy schema parity.
- **Database Migration Integrity:** `alembic -c backend/alembic.ini upgrade head` produces zero schema drift (`compare_metadata == []`).
- **Frontend Production Build:** `tsc -b && vite build` (`npm run build`) compiles cleanly with zero TypeScript errors.
