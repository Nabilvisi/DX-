# PLANIE v2.0 — Shimizu Corporation Indonesia Enterprise Deployment Guide

## 1. Air-Gapped On-Premise Linux Deployment (`docker-compose.prod.yml`)

PLANIE deploys as a hardened **6-service isolated Docker Compose stack** with **zero outbound internet egress at runtime**:

| Service | Image / Build | Network | Exposed Host Port | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `frontend` | `frontend/Dockerfile` (Nginx 1.27 Alpine) | `planie_ingress`, `planie_internal` | `80:80` *(TLS `443:443` ready)* | **Only** externally reachable container. Unbuffered SSE location block for `/api/projects/.+/chat/stream$`. |
| `backend` | `backend/Dockerfile` (`planie` UID `10001`) | `planie_internal` only | None | FastAPI + Alembic `upgrade head` entrypoint, `no-new-privileges`, `REDIS_URL`, `OUTBOX_SYNC_FALLBACK=false`. |
| `worker` | `backend/Dockerfile` (`planie` UID `10001`) | `planie_internal` only | None | Durable outbox runner (`python -m backend.workers.runner`) sharing `planie_uploads` volume with `backend`. |
| `db` | `pgvector/pgvector:pg16` | `planie_internal` only | None | PostgreSQL 16 with `pgvector` pre-installed for v3.0 RAG readiness. |
| `redis` | `redis:7-alpine` (`--appendonly yes`) | `planie_internal` only | None | Shared sliding-window rate limiter & cache across multi-worker deployments (`WEB_CONCURRENCY > 1`). |
| `ai_engine` | `ollama/ollama:latest` | `planie_internal` only | None | Internal open-source inference (`OLLAMA_KEEP_ALIVE=30m`, `OLLAMA_NUM_PARALLEL=4`, `OLLAMA_MAX_LOADED_MODELS=2`). |

### Step-by-Step On-Premise Launch

1. Copy `.env.example` to `.env` in the repository root and set strong values for:
   - `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`
   - `JWT_SECRET` (non-default, minimum 32 random bytes; startup **aborts** in `APP_ENV=production` otherwise)
   - `CORS_ALLOWED_ORIGINS` (e.g., `https://planie.shimizu-id.internal`)
   - `TRUSTED_PROXY_IPS` (IP/CIDR of your reverse proxy / Nginx container)
   - `AUTO_LOCAL_SESSION=false`
2. *(Air-gapped server only)* Pre-load Ollama models exported from staging (zero internet needed):
   ```bash
   ./scripts/load_models_offline.sh /opt/bundles/ollama_models_bundle.tar.gz
   ```
3. *(Optional GPU host)* Uncomment the `deploy.resources.reservations.devices` NVIDIA block in `docker-compose.prod.yml`.
4. Start the production stack:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```
   *(For staging/local Compose evaluation on port `8080`, run `docker compose up -d --build`.)*
5. Place internal TLS certificates (`fullchain.pem` / `privkey.pem`) under `./certs/`, enable the `443:443` port and certificate volume mount in `docker-compose.prod.yml`, and verify `https://<internal-host>/api/health`.
6. Schedule daily automated backups via cron:
   ```cron
   0 2 * * * /opt/planie/scripts/backup_daily.sh >> /var/log/planie_backup.log 2>&1
   ```
   `scripts/backup_daily.sh` runs `pg_dump -Fc`, archives `uploads`, writes SHA-256 checksums, and enforces 30-day retention.

---

## 2. Zero-PAYG Open-Source AI Policy (`D02` / `G3` / `SEC05`)

- **No paid public cloud API fallbacks:** Public `gemini` and `openai` calls are hard-blocked in both chat and vision (`backend/services/ai_engine.py`, `backend/services/vision_extractor.py`). Any stray `GEMINI_API_KEY` or `OPENAI_API_KEY` is ignored with a policy warning.
- **`AI_POLICY_MODE`:**
  - `local_only` *(default)*: `local_llm` (Ollama / Foundry Local / vLLM) -> deterministic `rule_engine`.
  - `enterprise_approved`: allows approved private `azure_openai` endpoint when explicitly configured.
- **Memory & Concurrency Guards:** `LLM_NUM_CTX=4096`, `AI_MAX_CONCURRENCY=1` (16 GB laptop) or `4` (GPU server).
- **Instant AI Kill-Switch:** Set `LLM_PROVIDER=rule_engine`, `AI_KILL_SWITCH=true`, or toggle `POST /api/system/ai-kill-switch` so chat degrades immediately to deterministic engineering replies (HTTP `200`) while core estimation stays 100% online.
- **SSE Streaming & Read-Only WBS Tool Calling:** `POST /api/projects/{id}/chat/stream` streams `stage`, `citation`, `token`, and `done` events through Nginx with `proxy_buffering off;` and `proxy_read_timeout 300s;`. The LLM may invoke only the schema-validated, read-only `check_wbs_draft` tool (`WBS-R01`/`R02`/`R03`).
- **Offline Vision/OCR:** Uses local Tesseract OCR (`tesseract-ocr` pre-installed in `backend/Dockerfile`) or local multimodal Ollama (`LOCAL_VISION_MODEL=gemma3:4b`), degrading gracefully to `ocr_unavailable_fallback`.

---

## 3. Executive Exports & Google Colab Preview

- **Exports (all RBAC-sanitized, deny-by-default CM allowlist):**
  - **1-Page A4 Executive Summary PDF:** `POST /api/projects/{id}/export/onepager-pdf` (`reportlab` + `matplotlib` Agg; draft watermark & `403` review gate mirror PPTX).
  - **PowerPoint Deck (`.pptx`):** `POST /api/projects/{id}/export-pptx`.
  - **Excel Workbook (`.xlsx`):** `GET /api/projects/{id}/export/excel` (formula-injection escaped via `escape_spreadsheet_formula`).
  - **MS Project MSPDI XML (`.xml`):** `GET /api/projects/{id}/export/mspdi-xml` (preserves real WBS links only; zero fabricated chains).
- **Google Colab Single-Port Preview (Synthetic Data Only):**
  - Set `SERVE_FRONTEND_DIST=true` (or run `./scripts/colab_run_preview.sh`) to serve `frontend/dist` and `/api/*` from port `8000` behind a single tunnel.

---

## 4. Microsoft Entra ID (OIDC / SSO) App Registration

1. In **Microsoft Entra admin center** -> **App registrations** -> **New registration** (`PLANIE-Prod`).
2. **Authentication -> Single-page application (SPA):** add Redirect URI `https://<your-planie-host>/login` (and `http://127.0.0.1:5173/login` for staging).
3. **Expose an API:** Application ID URI `api://<ENTRA_CLIENT_ID>`, scope `access_as_user`.
4. **App Roles:** Create `PLANIE.PM`, `PLANIE.CM`, `PLANIE.Procurement`; set `"accessTokenAcceptedVersion": 2`; configure `ENTRA_ROLE_MAP_JSON`:
   ```json
   {"PLANIE.PM":"pm","PLANIE.CM":"cm","PLANIE.Procurement":"procurement"}
   ```
5. Set `AUTH_MODE=entra` (fail-closed: startup aborts if `ENTRA_TENANT_ID`/`ENTRA_CLIENT_ID` or a non-default 32+ char `JWT_SECRET` is missing). Users link `oid`-first (`entra_oid`) before email lookup.

---

## 5. SharePoint / Microsoft Graph Data Bank Setup

1. Configure least-privilege **Application permission** `Sites.Selected` (preferred) or `Sites.Read.All`.
2. Populate `SHAREPOINT_TENANT_ID`, `SHAREPOINT_CLIENT_ID`, `SHAREPOINT_CLIENT_SECRET`, `SHAREPOINT_SITE_ID`, and `SHAREPOINT_LIST_ID` (or provide a local workbook via `LOCAL_BENCHMARK_XLSX_PATH` for `D01` Option A).
3. Benchmark matching exposes `weight_coverage` (0–100%, no silent renormalization) and flags matches below `70%` as `LESS SIMILAR - PM Review`.

---

## 6. IT Go-Live Sign-Off Checklist

- [ ] `JWT_SECRET` rotated (`>= 32` random bytes), `APP_ENV=production`, `AUTO_LOCAL_SESSION=false`
- [ ] `docker-compose.prod.yml` running with zero host ports exposed on `db`, `redis`, `ai_engine`, `backend`, `worker`
- [ ] `REDIS_URL=redis://redis:6379/0` active and `worker` container healthy processing `outbox_jobs`
- [ ] Internal TLS certificates mounted on `frontend` (`443:443`) + `TRUSTED_PROXY_IPS` configured
- [ ] Pre-downloaded Ollama models loaded via `scripts/load_models_offline.sh` and `AI_POLICY_MODE=local_only` confirmed
- [ ] Zero public `GEMINI_API_KEY` / `OPENAI_API_KEY` present in server environment
- [ ] 10–15 historical anonymized Shimizu Excel benchmark rows seeded and verified (`>= 70%` coverage)
- [ ] Entra ID App Registration values configured and `AUTH_MODE=entra` verified via `GET /api/system/readiness`
- [ ] Daily backup cron (`scripts/backup_daily.sh`) enabled and staging `pg_restore` drill completed
