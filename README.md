# PLANIE v2.0 — One-Click AI-Powered Technical Estimation Platform

**PLANIE** (*Plan + Genie*) is a production-ready technical estimation and project planning platform built for **Shimizu Corporation Indonesia — Engineering & Planning Department**.

PLANIE ingests consultant technical specifications and drawings (`.pdf`, `.dxf`, `.png`, `.jpg`) and/or MS Project schedules (`.xlsx`, `.csv`, MSPDI `.xml`), benchmarks them against Shimizu's historical SharePoint project data bank, renders an interactive RBAC-filtered estimation dashboard with a **WBS Task Editor**, **AI Genie Assistant**, **Mandatory Human Review Gate**, **Pilot KPI Telemetry**, and **1-Click PowerPoint (.pptx) Deck Export**.

---

## 1. Quick Start & Local Development

### Prerequisites
- **Python 3.11+** (`backend/.venv` managed via `uv`)
- **Node.js 22+** (`%LOCALAPPDATA%\Programs\nodejs` or system `PATH`)

### Start Locally (Hybrid Graceful Fallback Mode)
Without any external API keys, PLANIE boots cleanly using local SQLite, `historical_projects.json`, deterministic rule-based AI Genie, and local JWT demo accounts:
```powershell
# Start Backend + Frontend with Alembic migration check & health wait
powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1

# Reset demo SQLite database safely (backs up existing DB & prints demo logins)
powershell -ExecutionPolicy Bypass -File .\scripts\reset_demo.ps1
```
- **Frontend UI:** http://127.0.0.1:5173
- **Backend API & Swagger Docs:** http://127.0.0.1:8000/docs

### Offline Local LLM Quickstart (Microsoft Foundry Local)
Run AI Genie 100% locally on your Windows laptop with zero external API keys or data leaving your machine (weights cache to `%USERPROFILE%\.foundry\cache\models`, outside OneDrive and Git):
```powershell
# 1. One-time setup: installs Foundry Local (user scope), caches model, configures backend/.env
powershell -ExecutionPolicy Bypass -File .\scripts\setup_local_llm.ps1

# 2. Normal startup: automatically syncs Foundry's dynamic localhost port before launching FastAPI
powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1
```
See [docs/LOCAL_LLM_SETUP.md](docs/LOCAL_LLM_SETUP.md) for model choices (`qwen2.5-0.5b-instruct-generic-cpu:4` vs. `phi-4-mini`), `-SkipFoundryCheck`, and `rule_engine` fallback behavior.

---

## 2. Demo Credentials & Role-Based Access Control (RBAC)

When `AUTH_MODE=hybrid` or `local`, quick-switch demo cards are displayed on `/login` (password: `planie2026`):

| Role | Demo Account | Authorized Modes & Guardrails |
| :--- | :--- | :--- |
| **Project Manager / Tender PM** | `pm@shimizu-dx.com` (`Demo PM`) | Full access to **PM**, **Construction**, and **Procurement** modes; System Readiness & SharePoint Sync; Assumptions & WBS Task Editor; Human Review Sign-Off; Pilot KPI Summary & CSV Export; Final `.pptx` Export. |
| **Construction Manager (CM)** | `cm@shimizu-dx.com` (`Demo CM`) | **Construction Mode** only. Commercial cost/margin/cash-flow modules and unit $/m² fields are redacted server-side (`build_dashboard_response()` and AI Genie prompt sanitization). |
| **Procurement Manager** | `procurement@shimizu-dx.com` (`Demo Procurement`) | **Procurement Mode** only: S-Curve, Monthly Progress Claims, Long-Lead Equipment/Material PO dates & Cash Flow schedule. |

---

## 3. Enterprise Configuration & Environment Variables

Copy `.env.example` (or `backend/.env.example`) to `.env`. Never commit `.env` (ignored by `.gitignore`).

| Module | Key Environment Variables | Local Fallback Behavior |
| :--- | :--- | :--- |
| **SharePoint / MS Graph** | `SHAREPOINT_TENANT_ID`, `SHAREPOINT_CLIENT_ID`, `SHAREPOINT_CLIENT_SECRET`, `SHAREPOINT_SITE_ID`, `SHAREPOINT_LIST_ID`, `SHAREPOINT_CACHE_TTL_SECONDS`, `LOCAL_BENCHMARK_XLSX_PATH` | Uses OneDrive/local `.xlsx` if `LOCAL_BENCHMARK_XLSX_PATH` is set, else `backend/data/historical_projects.json` (6 Shimizu benchmarks) |
| **Live AI Genie & Vision** | `LLM_PROVIDER=auto\|azure_openai\|local_llm\|rule_engine`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL` | Public Gemini/OpenAI fallbacks are blocked by enterprise policy (`SEC05`). Degrades cleanly to deterministic engineering rule engine (`rule_engine`). |
| **Scanned PDF / Drawing OCR** | `OCR_MAX_PAGES`, `OCR_TEXT_DENSITY_THRESHOLD`, `TESSERACT_CMD`, `AZURE_OPENAI_*` (Vision AI) | Selectable text PDFs + DXF parsed natively; scanned PDFs fall back to local Tesseract OCR or gracefully with `ocr_unavailable_fallback`. |
| **Microsoft Entra ID SSO** | `AUTH_MODE=local\|entra\|hybrid`, `AUTO_LOCAL_SESSION=false`, `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_AUDIENCE`, `ENTRA_API_SCOPE`, `ENTRA_ROLE_MAP_JSON`, `VITE_ENTRA_*` | Fail-closed when `AUTH_MODE=entra` (local login & demo accounts disabled). In `local`/`hybrid`, local JWT auth is available. |
| **Database & Migrations** | `DATABASE_URL` (`sqlite:///...` or `postgresql+psycopg://...`), `DB_AUTO_CREATE` | Blank `DATABASE_URL` defaults to `backend/planie.db` SQLite; Docker Compose uses PostgreSQL 16 + Alembic (`upgrade head`). |
| **HTTP Security** | `JWT_SECRET`, `CORS_ALLOWED_ORIGINS`, `TRUSTED_PROXY_IPS`, `MAX_UPLOAD_MB`, `RATE_LIMIT_LOGIN_PER_MINUTE`, `RATE_LIMIT_CHAT_PER_MINUTE` | Localhost CORS allowlist, trusted-proxy-aware rate limiting, security headers, formula-injection escaping, and project-level ACL (`project_members`). |

---

## 4. Database Migrations (Alembic) & Docker Deployment

```powershell
# Run Alembic migrations against configured DATABASE_URL
backend\.venv\Scripts\alembic.exe -c backend\alembic.ini upgrade head
backend\.venv\Scripts\alembic.exe -c backend\alembic.ini check

# Production Docker Compose (PostgreSQL 16 + FastAPI single-worker default + Nginx SPA)
docker compose up -d --build
```
See [docs/DEPLOYMENT_SHIMIZU.md](docs/DEPLOYMENT_SHIMIZU.md) for Shimizu internal server setup, Microsoft Entra ID App Registration (`PLANIE.PM` / `PLANIE.CM` / `PLANIE.Procurement`), and SharePoint Graph permissions.

> **CI Pipeline:** `.github/workflows/ci.yml` runs `backend-tests` (SQLite, Python 3.12), `backend-postgres16` (PostgreSQL 16 `alembic upgrade head`, full `pytest`, and `pg_dump`/`pg_restore` parity via `backend/scripts/db_reconciliation.py`), and `frontend-build` (`npx tsc --noEmit` + `npm run build`, Node 22) on every push and PR to `main`.

---

## 5. Automated Tests & Build Verification

```bash
# Backend pytest suite (unit + integration + RBAC + Alembic + PG16 parity + Docker config checks)
pytest backend/tests -q

# Frontend TypeScript & Vite production build
cd frontend
npx tsc --noEmit && npm run build
```

---

## 6. Architecture & Product Documentation

- [docs/PLANIE_v2_PRD.md](docs/PLANIE_v2_PRD.md) — Product Requirements Document (Business KPIs, RBAC Governance Matrix, `FR-01`–`FR-09`, `NFR-01`–`NFR-07`, Dual-Track Roadmap & Risks)
- [docs/PLANIE_v2_ARCHITECTURE.md](docs/PLANIE_v2_ARCHITECTURE.md) — System & Technical Architecture Document (C4 Diagrams, Service Internals, AI/Estimation/Parser Flows, ERD, Security, API & Env Reference)
- [docs/OPS01_KNOWN_LIMITS_AND_RUNBOOK.md](docs/OPS01_KNOWN_LIMITS_AND_RUNBOOK.md) — Pilot v1 Known-Limits Sheet, AI Kill-Switch (`LLM_PROVIDER=rule_engine`), Backup/Restore & Rollback Runbook (`OPS01` draft)
- [docs/DEPLOYMENT_SHIMIZU.md](docs/DEPLOYMENT_SHIMIZU.md) — Shimizu Enterprise Server, Entra ID SSO & SharePoint Graph Deployment Guide
- [docs/LOCAL_LLM_SETUP.md](docs/LOCAL_LLM_SETUP.md) — Offline Microsoft Foundry Local Setup, Model Cache & Dynamic Port Sync Guide
