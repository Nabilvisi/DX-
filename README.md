# PLANIE v2.0 — One-Click AI-Powered Technical Estimation Platform

**PLANIE** (*Plan + Genie*) is a production-ready technical estimation and project planning platform built for **Shimizu Corporation Indonesia — Engineering & Planning Department**.

PLANIE ingests consultant technical specifications and drawings (`.pdf`, `.dxf`, `.png`, `.jpg`) and/or MS Project schedules (`.xlsx`, `.csv`, MSPDI `.xml`), benchmarks them against Shimizu's historical data bank (`weight_coverage` + `<70%` weak-match flagging), runs deterministic Python schedule/equipment/manpower/cost engines, and delivers:
- Interactive RBAC-filtered dashboard with a **WBS Task Editor** (optimistic locking via `expected_task_version` -> `409 Conflict`)
- **AI Genie Assistant** with real-time **SSE streaming**, read-only **WBS Tool Calling** (`check_wbs_draft`), `<UNTRUSTED_DOCUMENT_DATA>` prompt-injection delimiters, and **100% open-source local inference** (zero pay-as-you-go cloud billing)
- **Mandatory Human Review Gate** (no pre-filled approvals or rubber-stamp shortcuts)
- **Executive Exports:** 1-page A4 **Executive One-Pager PDF** (`reportlab`), **PowerPoint (`.pptx`)**, **Excel (`.xlsx`)** (formula-injection safe), and **MS Project MSPDI (`.xml`)**
- **Production Scaling Core:** Redis shared rate-limiting/caching, immutable `estimate_versions`, durable `outbox_jobs` worker, and air-gapped 6-service Docker Compose hosting

---

## 1. Quick Start & Local Development

### Prerequisites
- **Python 3.12+** (`backend/.venv`)
- **Node.js 22+** (`frontend/` — fonts bundled locally via `@fontsource/inter` & `@fontsource/plus-jakarta-sans` for air-gapped builds)

### Windows 16 GB RAM Laptop Startup
```powershell
# 1. Optional: Configure 100% local Ollama (qwen2.5:3b + qwen2.5:7b, RAM-safe limits)
powershell -ExecutionPolicy Bypass -File .\scripts\setup_ollama_16gb.ps1

# (Alternative local SLM runtime: Microsoft Foundry Local)
# powershell -ExecutionPolicy Bypass -File .\scripts\setup_local_llm.ps1

# 2. Start FastAPI (:8000) + Vite (:5173) with canonical backend\planie.db Alembic check
powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1

# 3. Safely reset canonical backend\planie.db (backs up existing DB; warns if legacy root planie.db exists)
powershell -ExecutionPolicy Bypass -File .\scripts\reset_demo.ps1
```
- **Frontend UI:** http://127.0.0.1:5173
- **Backend API & Swagger Docs:** http://127.0.0.1:8000/docs

### Google Colab Single-Port Preview (Synthetic Data Only)
Open [notebooks/planie_colab_preview.ipynb](notebooks/planie_colab_preview.ipynb) in Google Colab (**T4 GPU** runtime) for 1-click live preview with Ollama, Redis, the validated 15-project synthetic benchmark pack (`backend/data/shimizu_benchmarks_15_anonymized.xlsx`), and a `cloudflared` HTTPS tunnel — or run locally on Linux:
```bash
./scripts/colab_run_preview.sh
```
Serves both the built React SPA (`frontend/dist`) and `/api/*` on port `8000` (`SERVE_FRONTEND_DIST=true`).

---

## 2. Demo Credentials & Role-Based Access Control (RBAC)

When `AUTH_MODE=hybrid` or `local` (with `AUTO_LOCAL_SESSION=false` by default), local demo accounts use password `planie2026`:

| Role | Demo Account | Authorized Modes & Guardrails |
| :--- | :--- | :--- |
| **Project Manager / Tender PM** | `pm@shimizu-dx.com` | Full access to **PM**, **Construction**, and **Procurement** modes; System Readiness & SharePoint Sync; Assumptions & WBS Task Editor; Human Review Sign-Off; Pilot KPI Summary & CSV Export; Final `.pptx` & One-Pager `.pdf` Exports. |
| **Construction Manager (CM)** | `cm@shimizu-dx.com` | **Construction Mode** only. Deny-by-default allowlist (`backend/services/rbac_sanitizer.py`) strips all commercial cost, unit rate (`$/m2`), margin, contingency, and cash-flow fields across dashboard, `/status`, `/chat`, `/chat/stream`, `audit_trail`, `document_snippets`, LLM outputs, `.pptx`, `.xlsx`, and One-Pager `.pdf`. |
| **Procurement Manager** | `procurement@shimizu-dx.com` | **Procurement Mode** only: S-Curve, Monthly Progress Claims, Long-Lead Equipment/Material PO dates & Cash Flow schedule. |

---

## 3. Key Environment Variables & Security Defaults

Copy `.env.example` (or `backend/.env.example`) to `.env`. Never commit `.env` or `*.db`.

| Module | Key Variables | Default / Policy |
| :--- | :--- | :--- |
| **Database & Outbox** | `DATABASE_URL`, `DB_AUTO_CREATE`, `OUTBOX_SYNC_FALLBACK`, `REDIS_URL`, `WEB_CONCURRENCY` | Blank `DATABASE_URL` uses canonical `backend/planie.db`. Production multi-worker requires `REDIS_URL` (fail-closed). |
| **Open-Source AI (`D02` / `G3`)** | `AI_POLICY_MODE=local_only\|enterprise_approved`, `LLM_PROVIDER=auto\|local_llm\|azure_openai\|rule_engine`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL`, `LOCAL_VISION_MODEL`, `LLM_NUM_CTX=4096`, `AI_MAX_CONCURRENCY=1`, `AI_KILL_SWITCH=false` | Public Gemini/OpenAI fallbacks are hard-blocked (`SEC05`). Degrades cleanly to `rule_engine`. |
| **Auth & Security** | `AUTH_MODE=local\|entra\|hybrid`, `AUTO_LOCAL_SESSION=false`, `JWT_SECRET`, `TRUSTED_PROXY_IPS`, `ENTRA_*` | `AUTH_MODE=entra` fails closed without Entra config. `APP_ENV=production` aborts startup on default or `<32`-char `JWT_SECRET`. |
| **Serving & Data Bank** | `SERVE_FRONTEND_DIST=false`, `SHAREPOINT_*`, `LOCAL_BENCHMARK_XLSX_PATH` | Single-port SPA serving for Colab (`true`) or Nginx (`false`). `weight_coverage` exposed with `<70%` weak-match flag. |
| **OCR & Vision** | `OCR_MAX_PAGES`, `OCR_TEXT_DENSITY_THRESHOLD`, `TESSERACT_CMD` | Local Tesseract OCR or `LOCAL_VISION_MODEL` (`gemma3:4b`); falls back to `ocr_unavailable_fallback`. |

---

## 4. On-Premise Docker Compose Hosting (Air-Gapped Linux)

```bash
# Staging / local Compose stack (6 isolated services, UI on http://localhost:8080)
docker compose up -d --build

# Production air-gapped Shimizu Linux stack (pgvector PG16, Redis 7, Ollama, Backend, Worker, Nginx)
./scripts/load_models_offline.sh /opt/bundles/ollama_models_bundle.tar.gz
docker compose -f docker-compose.prod.yml up -d --build

# Automated daily backup (pg_dump -Fc + uploads tarball + SHA-256 + 30-day retention)
./scripts/backup_daily.sh
```
Only `frontend` (Nginx 1.27 Alpine with unbuffered SSE location block) exposes a host port. `db`, `redis`, `ai_engine`, `backend`, and `worker` run exclusively on the internal bridge network (`planie_internal`, `internal: true`).

---

## 5. Automated Verification Commands

```bash
# Backend pytest suite (SQLite + fakeredis + respx mocked Ollama)
backend/.venv/bin/pytest backend/tests -v

# Alembic schema migration & zero drift check
alembic -c backend/alembic.ini upgrade head

# Frontend TypeScript & air-gapped Vite build
cd frontend && npm run build

# Docker Compose validation
docker compose config && docker compose -f docker-compose.prod.yml config
```

---

## 6. Documentation Index

- [docs/DEPLOYMENT_SHIMIZU.md](docs/DEPLOYMENT_SHIMIZU.md) — Air-gapped on-premise Linux hosting, TLS, Entra ID SSO, SharePoint Graph, and IT Go-Live Checklist
- [docs/LOCAL_LLM_SETUP.md](docs/LOCAL_LLM_SETUP.md) — Zero-PAYG Ollama (16 GB Windows), Foundry Local, Google Colab T4, and offline Docker model loading
- [docs/OPS01_KNOWN_LIMITS_AND_RUNBOOK.md](docs/OPS01_KNOWN_LIMITS_AND_RUNBOOK.md) — Known Limits, AI Kill-Switch & Rollback Runbook
- [docs/PLANIE_v2_PRD.md](docs/PLANIE_v2_PRD.md) — Product Requirements Document
- [docs/PLANIE_v2_ARCHITECTURE.md](docs/PLANIE_v2_ARCHITECTURE.md) — System & Technical Architecture Document
