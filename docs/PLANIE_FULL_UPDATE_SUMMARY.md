# PLANIE v2.0 — Complete Update Summary (`main` @ `c536f02`)

**Project:** **PLANIE v2.0 ("Planning from Our Root")** — Shimizu Corporation Indonesia (Engineering & Planning Dept.)  
**Repository:** `https://github.com/Nabilvisi/DX-` (`main` @ `c536f02`)  
**AI Policy:** **100% Open-Source Local Inference (`AI_POLICY_MODE=local_only`) — Zero Paid Cloud AI APIs**  
**Latest Verified State:** **13 Merged PRs** • **124 passed, 2 skipped, 0 failed** (`pytest`, 42 test files) • **5/5 GitHub Actions CI jobs green** • **Playwright E2E PASS**

> **Data Governance Rule:**  
> - **Personal laptops, Google Colab, Oracle Free Tier, or non-IT cloud VMs:** Use **anonymized / synthetic data only** (`backend/data/shimizu_benchmarks_15_anonymized.xlsx`).  
> - **In-office Shimizu PC / IT-approved on-premise Linux server:** Safe for real internal Shimizu projects, client drawings, and BOQs.

---

## 1. Executive Impact Snapshot

| Dimension | Before (`0e37cda`) | Now (`c536f02`) |
|---|---|---|
| **AI Cost & Privacy** | Allowed public Gemini/OpenAI fallbacks | **Hard-blocked (`SEC05`)**; 100% local Ollama / Foundry / `rule_engine` fallback |
| **Authentication** | Silent `entra → hybrid` downgrade, default JWT warning only | **Fail-closed** `AUTH_MODE=entra`, mandatory strong `JWT_SECRET` in production, `DEMO_ACCOUNTS_ENABLED=false` in prod, self-service `/api/auth/change-password` |
| **CM Isolation (`SEC06`)** | Partial redaction | **Deny-by-default allowlist** (`rbac_sanitizer.py`) across dashboard, `/status`, `/chat`, `audit_trail`, `document_snippets`, `.pptx`, `.xlsx`, `.pdf`, and `UAT Feedback` (`Cost Var.` hidden & nulled) |
| **Scaling & Data Integrity** | Single-worker in-memory limiter, no job queue | **Redis** rate limiter & cache, `estimate_versions`, durable idempotent **`outbox_jobs`** + worker, **`409` optimistic locking**, **PostgreSQL 16** CI parity |
| **AI Genie UX & Speed** | Non-streaming buffered Ollama call (timed out on CPU) | **True SSE streaming**, HTTP keep-alive pool, `keep_alive: 30m`, **`LLM_MAX_TOKENS=320`**, smart EN/ID WBS tool gating, **`<20 ms`** role/version-scoped cache, mobile landscape drawer |
| **Deliverables & Exports** | `.pptx`, `.xlsx`, `.xml` | Added **1-page A4 Executive One-Pager `.pdf`** (`reportlab` + `matplotlib`), watermarked Drafts, clean `WBS-R01/R02/R03 PASS` across all 3 presets |
| **Hosting Options** | Local dev scripts only | **5 ready stacks:** Colab Pro GPU (Fixed/Quick Tunnel), Oracle Free ARM (`$0/mo` 24/7), Hybrid `$0` GPU combo, **Windows VM UAT** (`deploy_uat_vm.ps1`), and Air-Gapped On-Premise Linux |
| **Frontend & Air-Gap** | External Google Fonts CDN, unsplit bundle | Bundled `.woff2` fonts (`@fontsource`), split Vite chunks (**0** `>500 kB` warnings), Nginx **`gzip` + immutable `/assets/`**, offline PWA (`manifest.webmanifest`) |
| **Testing & CI** | 47 basic pytest tests | **124 passed, 2 skipped** across 42 test files + **5 CI jobs** (`backend-tests`, `backend-postgres16`, `frontend-build`, `compose-and-scripts-validate`, `e2e-playwright`) |

*Overall change footprint since initial upload (`0e37cda..c536f02`): **138 files changed, +73,976 / -1,219 lines** (including **107 files** across the holiday sprint `PR #7`–`PR #13`).*

---

## 2. Complete Pull Request Changelog (`PR #1` – `PR #13`)

### Foundation & Engineering Hardening Wave (`2026-12-21`)

| PR | Commit | Summary |
|---|---|---|
| **#1** | `ae465e5` | **PostgreSQL 16 Parity (`DB06`):** Added PG16 CI service, Alembic schema drift verification, and `db_reconciliation.py` dump/restore parity check. |
| **#2** | `e49d743` | **ENG02 & AI01–AI04:** S-curve earned-progress calibration, read-only deterministic `wbs_checker.py` (`WBS-R01/R02/R03`), and OpenAI-compatible WBS tool calling. |
| **#3** | `2275b89` | **DATA01 & QA01:** Tracked benchmark `defaulted_fields`, weak-match (`<70%`) flags, and split pilot timing metrics (first-output vs. review-ready draft). |
| **#4** | `7612b70` | **OPS01 & APP02 (Backend):** Operational known-limits runbook, project search/filter/pagination/archive/delete API, and local load tester. |
| **#5** | `c6bab78` | **APP02 & DATA01 (Frontend):** Project CRUD UI (search/filter/paginate/archive/delete) and benchmark provenance badges. |
| **#6** | `22a63e0` | **Docs Reconciliation:** Synced `README.md` and `PLANIE_v2_ARCHITECTURE.md` with PRs #1–#5. |

### Holiday Sprint — Production Hardening, Local AI, UAT & Speed Wave (`2026-12-26` – `2026-12-27`)

| PR | Commit | Summary |
|---|---|---|
| **#7** | `0c5bf8d` | **Master Checkpoints 1–6:** `.dockerignore`, `.gitignore`, canonical `backend/planie.db`, pinned `requirements.txt` & `requirements-dev.txt`, bundled `@fontsource` fonts, fail-closed Entra/JWT/public-AI blocking (`SEC05`), deny-by-default CM allowlist `rbac_sanitizer.py` + project ACL (`SEC06`), Redis rate limiter/cache, Alembic `estimate_versions` & `outbox_jobs` + `workers/runner.py`, `409` optimistic locking, benchmark `weight_coverage`, MSPDI link integrity, `PipelineProcessingPage` stop/retry, clean `HumanReviewModal`, React `ErrorBoundary`, SSE `/chat/stream`, 1-page A4 `onepager_pdf_generator.py`, `SERVE_FRONTEND_DIST`, 6-service `docker-compose.prod.yml`, Nginx SSE config, Windows/Linux ops scripts, 15-project anonymized Excel pack, and Colab preview notebook. |
| **#8** | `a7d3e16` | **Colab Pro, Visual Audit & Playwright E2E:** Upgraded Colab notebook for **A100/L4/T4/CPU** GPU tiers, split Vite vendor chunks (0 warnings), visually audited 9 PDFs + 6 PPTX decks (fixed translucent watermark, footer dict repr, duration truncation, weak-match badge, `UNABLE TO ASSESS` label), and added real headless Chrome E2E (`scripts/run_e2e_playwright.py`). |
| **#9** | `c2725b0` | **Ollama Streaming & Mobile Fix:** Fixed live `ReadTimeout` by implementing true streamed Ollama SSE (`_stream_local_llm_turn`) with streamed `tool_calls` reassembly, HTTP `400` no-tools retry, strict CM buffering before emitting tokens, `LLM_TIMEOUT_SECONDS=90.0` (`120s` Colab), mobile landscape `AiChatDrawer` (`h-dvh`), and Colab CPU/GPU auto-downshift guardrails. |
| **#10** | `38d3cd4` | **Colab Cell 5 Fix (Confirmed Live on Tablet):** Added Google Colab Native Proxy URL + `cloudflared --protocol http2` retry. Verified live at `latency=1834ms`, `provider=local_llm`, `model=qwen2.5:7b`, `fallback=False`. |
| **#11** | `0d54839` | **20–50 User UAT Hosting Stack:** CIDR-aware `is_trusted_proxy()` + `CF-Connecting-IP` rate limiting, `DEMO_ACCOUNTS_ENABLED` (auto-`false` in prod), `docker-compose.uat.yml` (localhost-only `127.0.0.1:8080` + isolated HTTP/2 `cloudflared` named tunnel), `docker-compose.uat.gpu.yml`, `provision_uat_users.py`, `deploy_uat_vm.sh`, `load_test_uat.py`, and `UAT_CLOUDFLARE_VM_GUIDE.md`. |
| **#12** | `c69e8cb` | **Bundles A+B+C + Windows VM UAT Ops:** Self-service `POST /api/auth/change-password` + `ChangePasswordModal.tsx`, role-safe `is_uat_draft` feedback (CM/Procurement enabled, CM `Cost Var.` hidden/nulled), PM-only `GET /api/system/metrics` + **Live UAT Telemetry (24h)** UI card, clean `WBS-R01/R02/R03 PASS` + `Calendar_Name` across all 3 sample presets (`28`/`17`/`20` rows preserved), mobile FAB clearance + offline PWA (`manifest.webmanifest` + `planie-icon.svg`), Windows VM scripts (`deploy_uat_vm.ps1`, `backup_daily.ps1`, `restore_drill.ps1`) + Linux `restore_drill.sh`, CI expanded to **5 jobs** (added `compose-and-scripts-validate` & `e2e-playwright`), and IT handoff docs (`IT_APPROVAL_BRIEF.md`, `UAT_TEST_SCRIPT_EN_ID.md`, `REAL_DATA_EXCEL_MAPPING_GUIDE.md`). |
| **#13** | `c536f02` | **Speed Boost + `$0` Online Hosting:** Pooled keep-alive `httpx.AsyncClient` for Ollama, `keep_alive: "30m"`, `LLM_MAX_TOKENS=320` (`280` Free ARM), bilingual smart WBS tool gating (`should_attach_wbs_tool`), role- & version-scoped AI chat cache (`AI_CHAT_CACHE_TTL_SECONDS=600`, `<20 ms` hits), `PIPELINE_STAGE_PACING_SECONDS=0.15`, Nginx `gzip` + immutable `/assets/` cache (`gzip off;` on SSE), `docker-compose.free-arm.yml` + `scripts/deploy_oracle_free_arm.sh`, Colab Pro fixed `CLOUDFLARE_TUNNEL_TOKEN` support (synced to Drive), and `ZERO_COST_ONLINE_HOSTING.md`. |

---

## 3. Hosting & Deployment Options Summary

| Track | Compose / Script | Cost | Best Use Case |
|---|---|---|---|
| **Colab Pro GPU (Fixed or Quick Tunnel)** | [`notebooks/planie_colab_preview.ipynb`](../notebooks/planie_colab_preview.ipynb) | **`$0` extra** | Fastest live demo (~1.5s `qwen2.5:7b`/`14b` GPU); supports optional fixed `CLOUDFLARE_TUNNEL_TOKEN` |
| **Oracle Cloud Always Free ARM (24/7)** | [`docker-compose.free-arm.yml`](../docker-compose.free-arm.yml) + [`scripts/deploy_oracle_free_arm.sh`](../scripts/deploy_oracle_free_arm.sh) | **`$0/mo`** | Always-on 24/7 UAT link (`4 OCPU / 24 GB RAM`), `qwen2.5:1.5b` CPU + `<20 ms` cache |
| **Hybrid `$0` Combo (Recommended for IT Proof)** | Oracle Free ARM / Windows VM + Colab Pro GPU endpoint | **`$0` extra** | 24/7 app + ~1.5s GPU during live IT meetings; auto-fallback to `rule_engine` when GPU stops |
| **Windows VM UAT (20–50 testers)** | [`docker-compose.uat.yml`](../docker-compose.uat.yml) + [`scripts/deploy_uat_vm.ps1`](../scripts/deploy_uat_vm.ps1) | VM cost only | Windows 10/11 Pro or Server 2022 + Docker Desktop WSL 2 + Cloudflare Email OTP |
| **Shimizu On-Premise Linux Production** | [`docker-compose.prod.yml`](../docker-compose.prod.yml) + [`DEPLOYMENT_SHIMIZU.md`](DEPLOYMENT_SHIMIZU.md) | Internal infra | Air-gapped VLAN, **real Shimizu data**, Entra ID SSO, corporate TLS, daily `pg_dump` |

---

## 4. Architecture & Repository Inventory

- **Docker Compose Stacks (6):** [`docker-compose.yml`](../docker-compose.yml), [`docker-compose.dev.yml`](../docker-compose.dev.yml), [`docker-compose.prod.yml`](../docker-compose.prod.yml), [`docker-compose.uat.yml`](../docker-compose.uat.yml), [`docker-compose.uat.gpu.yml`](../docker-compose.uat.gpu.yml), [`docker-compose.free-arm.yml`](../docker-compose.free-arm.yml)
- **Backend Routers (6):** [`auth_router.py`](../backend/routers/auth_router.py), [`benchmarks_router.py`](../backend/routers/benchmarks_router.py), [`chat_router.py`](../backend/routers/chat_router.py), [`pilot_router.py`](../backend/routers/pilot_router.py), [`projects_router.py`](../backend/routers/projects_router.py), [`system_router.py`](../backend/routers/system_router.py)
- **Backend Services (12) + Worker (1):** `ai_engine.py`, `estimation_engine.py`, `file_parser.py`, `onepager_pdf_generator.py`, `pptx_generator.py`, `rbac_sanitizer.py`, `sample_presets.py`, `schedule_exporter.py`, `sharepoint_provider.py`, `vision_extractor.py`, `wbs_checker.py`, `workers/runner.py`
- **Backend CLI Scripts (5):** `db_reconciliation.py`, `generate_kickoff_deck.py`, `import_benchmarks.py`, `load_test_local.py`, `provision_uat_users.py`
- **Alembic Migrations (5):**
  1. `6813d1f86ba5` — `v2_initial_schema`
  2. `a7c4e9b2d1f0` — `add_task_links_milestone_calendar`
  3. `b8e5f1a3c2d9` — `add_project_members`
  4. `c9f2a4b7e1d0` — `add_project_archived_at`
  5. `d4a8e2c1f7b3` — `add_outbox_estimate_versions_and_chat_telemetry`
- **Frontend Pages (4):** `LoginPage.tsx`, `UploadConfigurePage.tsx`, `PipelineProcessingPage.tsx`, `DashboardPage.tsx`
- **Frontend Components (15):** `AiChatDrawer.tsx`, `AssumptionsDrawer.tsx`, `ChangePasswordModal.tsx`, `CostCashFlowCard.tsx`, `EquipmentGanttCard.tsx`, `ErrorBoundary.tsx`, `HumanReviewModal.tsx`, `KpiStrip.tsx`, `ManpowerChartCard.tsx`, `Navbar.tsx`, `PilotFeedbackModal.tsx`, `PilotKpiSummaryModal.tsx`, `SCurveScheduleCard.tsx`, `SystemStatusModal.tsx`, `TaskEditorDrawer.tsx`
- **Ops & QA Scripts (16):**
  - *Windows PowerShell:* `deploy_uat_vm.ps1`, `backup_daily.ps1`, `restore_drill.ps1`, `setup_ollama_16gb.ps1`, `setup_local_llm.ps1`, `start_planie.ps1`, `start_dev.ps1`, `reset_demo.ps1`
  - *Linux Shell:* `deploy_oracle_free_arm.sh`, `deploy_uat_vm.sh`, `backup_daily.sh`, `restore_drill.sh`, `load_models_offline.sh`, `colab_run_preview.sh`
  - *Python QA:* `run_e2e_playwright.py`, `load_test_uat.py`
- **Documentation Suite (`docs/`):**
  - *Key Runbooks & Briefs:* [`IT_APPROVAL_BRIEF.md`](IT_APPROVAL_BRIEF.md), [`ZERO_COST_ONLINE_HOSTING.md`](ZERO_COST_ONLINE_HOSTING.md), [`UAT_CLOUDFLARE_VM_GUIDE.md`](UAT_CLOUDFLARE_VM_GUIDE.md), [`UAT_TEST_SCRIPT_EN_ID.md`](UAT_TEST_SCRIPT_EN_ID.md), [`REAL_DATA_EXCEL_MAPPING_GUIDE.md`](REAL_DATA_EXCEL_MAPPING_GUIDE.md), [`DEPLOYMENT_SHIMIZU.md`](DEPLOYMENT_SHIMIZU.md), [`LOCAL_LLM_SETUP.md`](LOCAL_LLM_SETUP.md), [`OPS01_KNOWN_LIMITS_AND_RUNBOOK.md`](OPS01_KNOWN_LIMITS_AND_RUNBOOK.md), [`PLANIE_v2_ARCHITECTURE.md`](PLANIE_v2_ARCHITECTURE.md), [`PLANIE_v2_PRD.md`](PLANIE_v2_PRD.md)
  - *Executive Assets:* `PLANIE_v2_DeptHead_Kickoff.pptx`, `Planie - Development Strategy, ROI and Implementation Roadmap.pdf`, `Planie_Master_Development_Schedule_v3.xlsx`
  - *Validated Benchmark Pack:* [`backend/data/shimizu_benchmarks_15_anonymized.xlsx`](../backend/data/shimizu_benchmarks_15_anonymized.xlsx) (15 synthetic projects, 3 per typology, 100% weight coverage)

---

## 5. Latest CI & Automated Verification Gate (`PR #13` / `c536f02`)

| Check | Result |
|---|---|
| `backend-tests` (SQLite, 42 test files) | **PASS** (`59s`) — locally `124 passed, 2 skipped, 0 failed` |
| `backend-postgres16` (Alembic + PG16 + `pg_dump`/`pg_restore` parity) | **PASS** (`1m20s`) |
| `frontend-build` (`tsc --noEmit && vite build`) | **PASS** (`16s`) — 0 warnings, 0 external fonts |
| `compose-and-scripts-validate` (5 Compose stacks + `bash -n` + 8 `.ps1` checks + PWA/air-gap) | **PASS** (`5s`) |
| `e2e-playwright` (real Chromium PM/CM/SSE/exports/409/manifest/modals) | **PASS** (`1m24s`) |

---

## 6. Next Manual Steps & v3.0 Roadmap

### Immediate (Zero IT Handoff Needed)
1. **Run 1 real Windows VM test** with `.\scripts\deploy_uat_vm.ps1` and `.\scripts\restore_drill.ps1` *(`.ps1` scripts were statically verified on Linux, not executed on Windows)*.
2. **Stand up your `$0` live link** using [`ZERO_COST_ONLINE_HOSTING.md`](ZERO_COST_ONLINE_HOSTING.md) — **Option B** (Colab Pro + fixed Cloudflare Named Tunnel) for quick ~1.5s GPU demos, or **Option A/C** (Oracle Always Free ARM) for 24/7 uptime.
3. **Run your 20–50 user UAT** using [`UAT_TEST_SCRIPT_EN_ID.md`](UAT_TEST_SCRIPT_EN_ID.md), collect **UAT Feedback**, and monitor **Live UAT Telemetry (24h)**.

### For Shimizu Indonesia IT Handoff
1. Share [`IT_APPROVAL_BRIEF.md`](IT_APPROVAL_BRIEF.md) + [`DEPLOYMENT_SHIMIZU.md`](DEPLOYMENT_SHIMIZU.md) to provision the air-gapped on-premise Linux server.
2. Configure Microsoft Entra ID App Registration (`ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_AUDIENCE`, role group mappings) + internal TLS certificate.
3. Load pre-downloaded Ollama models offline (`scripts/load_models_offline.sh`) and run initial `backup_daily.sh` + `restore_drill.sh`.
4. Seed **10–15 real historical Shimizu projects** via [`REAL_DATA_EXCEL_MAPPING_GUIDE.md`](REAL_DATA_EXCEL_MAPPING_GUIDE.md).

### v3.0 Roadmap (Post-UAT, On-Premise)
- **`pgvector` Hybrid RAG** over real uploaded specs, BOQs, and historical lessons learned (role-filtered).
- **`vLLM` GPU profile** for 100–200 concurrent Shimizu staff (high-throughput continuous batching).
- **Optional `force_password_change` flag** for local accounts if strict first-login rotation is required.
