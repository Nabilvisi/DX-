# PLANIE v2.0 — Shimizu Corporation Enterprise Deployment Guide

## 1. Internal Server Deployment (Docker Compose + PostgreSQL)

1. Copy `.env.example` to `.env` in the repository root and set strong values for `POSTGRES_PASSWORD` and `JWT_SECRET` (minimum 32 random bytes).
2. Configure `CORS_ALLOWED_ORIGINS` to match your internal HTTPS hostname (e.g., `https://planie.shimizu-id.internal`).
3. Build and start the production stack:
   ```bash
   docker compose up -d --build
   ```
   The `backend` entrypoint (`backend/docker-entrypoint.sh`) automatically runs `alembic -c backend/alembic.ini upgrade head` before starting Uvicorn (`WEB_CONCURRENCY=1` by default so in-memory rate limiting and provider caches stay consistent; move rate limiting/caching to Redis before scaling workers) behind Nginx (`frontend:80`).
4. Place a corporate TLS reverse proxy (Nginx / Traefik / IIS ARR) in front of port `8080` terminating HTTPS (`X-Forwarded-Proto: https`) and list its IP(s) in `TRUSTED_PROXY_IPS`.
5. Schedule daily `pg_dump` backups of the `planie_pg_data` PostgreSQL volume.

---

## 2. Microsoft Entra ID (OIDC / SSO) App Registration

1. In **Microsoft Entra admin center** -> **App registrations** -> **New registration** (`PLANIE-Prod`).
2. **Authentication -> Single-page application (SPA):**
   - Add Redirect URI: `https://<your-planie-host>/login` (and `http://127.0.0.1:5173/login` for staging).
3. **Expose an API:**
   - Set Application ID URI: `api://<ENTRA_CLIENT_ID>`
   - Add scope: `access_as_user` (`api://<ENTRA_CLIENT_ID>/access_as_user`)
4. **App Roles (or Security Groups):**
   - Create App Roles: `PLANIE.PM`, `PLANIE.CM`, `PLANIE.Procurement`
   - Ensure manifest sets `"accessTokenAcceptedVersion": 2`
   - Set `ENTRA_ROLE_MAP_JSON` in `.env`:
     ```json
     {"PLANIE.PM":"pm","PLANIE.CM":"cm","PLANIE.Procurement":"procurement"}
     ```
     (You may also map Entra Security Group Object IDs directly in the same JSON object.)
5. Set `AUTH_MODE=entra` (strict SSO only — fail-closed; startup fails if Entra settings or a non-default `JWT_SECRET` are missing) or `AUTH_MODE=hybrid` (SSO + local fallback with `AUTO_LOCAL_SESSION=false`).

---

## 3. SharePoint / Microsoft Graph Data Bank Setup

1. Create an App Registration (or reuse the backend service principal) with **Application permission**:
   - Preferred least-privilege: `Sites.Selected` (grant Read permission specifically to the Engineering Data Bank site)
   - Alternative: `Sites.Read.All` with Tenant Admin Consent
2. Retrieve `SHAREPOINT_SITE_ID` via Graph Explorer:
   `GET https://graph.microsoft.com/v1.0/sites/{hostname}:/sites/{site-path}`
3. Retrieve `SHAREPOINT_LIST_ID` via:
   `GET https://graph.microsoft.com/v1.0/sites/{site-id}/lists`
4. Supported SharePoint List columns (either full JSON in `BenchmarkPayloadJson` or flat columns):

| SharePoint Column | Canonical PLANIE Field | Notes |
| :--- | :--- | :--- |
| `Title` / `ProjectName` | `name` | Project display title |
| `ProjectCode` | `project_code` | Unique code (e.g., `SHZ-JKT-2023-01`) |
| `BuildingType` | `project_type` | Commercial High-Rise, Mixed-Use, Industrial, Residential, Data Center |
| `GFA_sqm` | `gfa_sqm` | Numeric gross floor area ($\text{m}^2$) |
| `DurationMonths` | `actual_duration_months` | Actual completed duration in months |
| `UnitCostUSDPerSqm` | `unit_cost_usd_per_sqm` | Historical USD/$\text{m}^2$ benchmark |
| `PeakWorkers` | `manpower_benchmarks.peak_workers_per_10k_sqm` | Normalized automatically per $10,000\,\text{m}^2$ |
| `TowerCranes`, `PassengerHoists`, `ConcretePumps`, `Excavators`, `MobileCranes` | `equipment_ratios` | Converted into GFA-per-unit ratios |

---

## 4. Enterprise AI & Scanned PDF OCR Setup

- **Azure OpenAI / Local SLM / Rule Engine:** Set `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`, and `AZURE_OPENAI_API_VERSION` (or `LOCAL_LLM_BASE_URL` for offline Foundry Local). Public Gemini and OpenAI endpoints are blocked by enterprise security policy (`SEC05`); when Azure OpenAI is unavailable, chat degrades cleanly to `rule_engine` and vision falls back to local Tesseract OCR / `ocr_unavailable_fallback`.
- **Offline Tesseract OCR:** Installed automatically inside `backend/Dockerfile` (`tesseract-ocr`). On Windows hosts, install Tesseract and set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`.

---

## 5. IT Go-Live Checklist (`LOCAL_FALLBACK` -> `LIVE`)

- [ ] `JWT_SECRET` rotated to a unique secret (`>=32` random bytes), `APP_ENV=production`, and `AUTO_LOCAL_SESSION=false`
- [ ] `DATABASE_URL` pointing to PostgreSQL 16 + `alembic upgrade head` verified
- [ ] `CORS_ALLOWED_ORIGINS` restricted to production domain(s) and `TRUSTED_PROXY_IPS` set to reverse proxy IP(s)
- [ ] `WEB_CONCURRENCY=1` (or Redis-backed rate limiter/cache configured before multi-worker scaling)
- [ ] 5 `SHAREPOINT_*` variables configured (or Excel `D01` Option A confirmed) + `POST /api/benchmarks/sync` returns `LIVE`
- [ ] `AZURE_OPENAI_*` configured (and zero public `GEMINI_API_KEY`/`OPENAI_API_KEY` on server) + `POST /api/system/test-llm` succeeds
- [ ] `ENTRA_*` variables configured + `AUTH_MODE=entra` verified via `GET /api/system/readiness`
