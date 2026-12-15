# PLANIE v2.0 — Shimizu Corporation Enterprise Deployment Guide

## 1. Internal Server Deployment (Docker Compose + PostgreSQL)

1. Copy `.env.example` to `.env` in the repository root and set strong values for `POSTGRES_PASSWORD` and `JWT_SECRET` (minimum 32 random bytes).
2. Configure `CORS_ALLOWED_ORIGINS` to match your internal HTTPS hostname (e.g., `https://planie.shimizu-id.internal`).
3. Build and start the production stack:
   ```bash
   docker compose up -d --build
   ```
   The `backend` entrypoint (`backend/docker-entrypoint.sh`) automatically runs `alembic -c backend/alembic.ini upgrade head` before starting Uvicorn workers behind Nginx (`frontend:80`).
4. Place a corporate TLS reverse proxy (Nginx / Traefik / IIS ARR) in front of port `8080` terminating HTTPS (`X-Forwarded-Proto: https`).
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
5. Set `AUTH_MODE=entra` (strict SSO only) or `AUTH_MODE=hybrid` (SSO + local fallback).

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

## 4. Live LLM & Scanned PDF OCR Setup

- **Gemini / OpenAI:** Set `GEMINI_API_KEY` (default model `gemini-4-hydrogen`) and/or `OPENAI_API_KEY`. This powers both the **PLANIE Genie Chatbot** and **Multimodal Vision AI** extraction for scanned architectural/structural PDFs and PNG/JPG drawings.
- **Offline Tesseract OCR:** Installed automatically inside `backend/Dockerfile` (`tesseract-ocr`). On Windows hosts, install Tesseract and set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`.

---

## 5. IT Go-Live Checklist (`LOCAL_FALLBACK` -> `LIVE`)

- [ ] `JWT_SECRET` rotated to a unique secret and `APP_ENV=production`
- [ ] `DATABASE_URL` pointing to PostgreSQL + `alembic upgrade head` verified
- [ ] `CORS_ALLOWED_ORIGINS` restricted to production domain(s)
- [ ] 5 `SHAREPOINT_*` variables configured + `POST /api/benchmarks/sync` returns `LIVE`
- [ ] `GEMINI_API_KEY` or `OPENAI_API_KEY` configured + `POST /api/system/test-llm` succeeds
- [ ] `ENTRA_*` variables configured + `AUTH_MODE=entra` verified via `GET /api/system/readiness`
