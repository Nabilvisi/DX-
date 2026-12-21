# PLANIE v2.0 — Known-Limits Sheet & Operational Runbook (`OPS01` Draft)

> **Status:** Draft ready for Engineering & Corporate IT review before Gate `G2` Go/No-Go.
> Placeholders marked `[TBD]` require named owners from Shimizu Engineering / Corporate IT.

---

## 1. Known System Limits (Pilot v1)

| Area | Current Limit / Behavior | Operational Impact & Mitigation |
| :--- | :--- | :--- |
| **File Uploads** | `MAX_UPLOAD_MB=50.0` per request/file, `MAX_UPLOAD_FILES=10`, strict extension + magic-byte allowlist. | Reverse proxy (`Nginx` / `IIS` / `Traefik`) must set `client_max_body_size >= 50m`. Split oversized tender packages. |
| **Raw File Storage** | Uploaded files are parsed **in-memory** during the pipeline run; `backend/uploads/` is not used for persistent raw file retention in Pilot v1. | Keep authoritative source PDFs/DXFs/XMLs in corporate SharePoint/EDMS. Raw persistence is scoped under `D03`/`APP02`. |
| **Excel / CSV Intake** | `.xlsx` parsing displays a truncation notice when a sheet exceeds `2,000` rows. | Split very large BOQ workbooks to relevant summary tabs prior to upload. |
| **Scanned PDF / OCR** | `OCR_MAX_PAGES=10`; Vision routing uses **Azure OpenAI Vision** or local **Tesseract OCR** only (`SEC05`). Public Gemini/OpenAI APIs are blocked. | When neither Azure OpenAI nor Tesseract is available, scanned images report `ocr_unavailable_fallback`; selectable text PDFs & `.dxf` continue working. |
| **Worker Scaling** | `WEB_CONCURRENCY=1` default in `backend/docker-entrypoint.sh`. | In-memory `rate_limiter` and SharePoint provider cache are process-local. Move both to **Redis** before scaling `WEB_CONCURRENCY > 1`. |
| **Engineering Ratios** | Core ratios are centralized in `CALIBRATION_DEFAULTS` (`backend/services/estimation_engine.py`) with `status: "pending_engineering_signoff"`. | Treat outputs as **preliminary draft estimates** requiring mandatory 4-item PM Human Review before client publication. |
| **WBS Checker (`AI01`–`AI02`)** | Rules `WBS-R01` (missing predecessor), `WBS-R02` (required milestone), `WBS-R03` (calendar consistency) are read-only and marked `proposed_pending_engineering_signoff`. | Schedules from `benchmark_template` return `unable_to_assess`; CSV schedules without calendar columns skip `WBS-R03` cleanly. |
| **Benchmark Matching (`DATA01`)** | Benchmarks carry `defaulted_fields`, `provenance_status`, and `is_weak_match` (`similarity_pct < 70%`). | Flag weak matches and defaulted records during PM review. Expand seed data to 10–15 verified Shimizu projects (`DATA02`/`DATA03`). |
| **Pilot Time Metrics (`QA01`)** | Reports **Time to First Output (AI)** separately from **Time to Review-Ready Draft (AI + Human Review)**. | Do not cite unverified fixed savings percentages; enter actual measured manual baseline hours per evaluation. |

---

## 2. AI Kill-Switch Procedure

Use when Azure OpenAI experiences an outage, unacceptable latency, cost overrun, or suspected prompt-injection / data-policy incident:

1. **Immediate Disable (Zero Code Change):**
   - Set environment variable `LLM_PROVIDER=rule_engine` on the backend service/container.
   - Restart the backend container:
     ```bash
     docker compose restart backend
     ```
2. **Verify Active Mode:**
   - Call `GET /api/health` and confirm `"ai_provider": "rule_engine"`.
   - Call `GET /api/system/readiness` (PM role) and confirm `components.llm_provider.active_provider == "rule_engine"`.
3. **Impact:**
   - Core estimation, WBS editor, exports (`.pptx`, `.xml`, `.xlsx`), and deterministic chat assistant remain fully operational with **zero external AI egress**.
   - Scanned PDF OCR falls back to local `tesseract-ocr` inside the container.
4. **Re-Enable:**
   - Restore `LLM_PROVIDER=azure_openai` (or `auto`) only after IT Security/AI Platform confirms incident resolution and `POST /api/system/test-llm` passes.

---

## 3. Backup, Restore & Rollback Runbook (`DB04` / `DB06`)

### Backup (PostgreSQL 16)
```bash
docker exec <pg-container> pg_dump -U "$POSTGRES_USER" -Fc -d "$POSTGRES_DB" > "planie_$(date -u +%Y%m%dT%H%M%SZ).dump"
python backend/scripts/db_reconciliation.py \
  --database-url "$DATABASE_URL" \
  --output "planie_baseline_$(date -u +%Y%m%dT%H%M%SZ).json"
```

### Isolated Restore & Parity Verification
```bash
pg_restore -h <restore-host> -U "$POSTGRES_USER" -d <restore-db> --no-owner --no-acl planie_<timestamp>.dump
python backend/scripts/db_reconciliation.py \
  --database-url "$RESTORE_DATABASE_URL" \
  --fix-sequences \
  --compare planie_baseline_<timestamp>.json
```
Expected result: `"healthy": true`, `"parity_ok": true`, `"comparison_mismatches": []`, exit code `0`.

### Application Rollback
1. Deploy the previous known-good **pinned container image tag** (never `latest`).
2. Only run `alembic downgrade` if the release introduced a schema migration and rollback compatibility has been verified against a backup snapshot.
3. Run smoke tests: `GET /api/health`, login, `GET /api/system/readiness`, sample project creation, and `GET /api/projects/{id}/wbs-check`.

---

## 4. Incident Ownership & Escalation Matrix (Template)

| Tier / Role | Scope | Named Owner | Target Response SLA |
| :--- | :--- | :--- | :--- |
| **Release Approver** | G2/G4 Core & G3 AI Go/No-Go sign-off | `[TBD — Product Owner / Eng Head]` | Per release gate |
| **L1 Support** | User onboarding, login/Entra access checks, tender upload guidance | `[TBD — Engineering Ops]` | `[TBD — e.g. 4 bus. hrs]` |
| **L2 Support** | Container restarts, AI kill-switch, benchmark import validation, log triage | `[TBD — App Support / Backend]` | `[TBD — e.g. 2 bus. hrs]` |
| **L3 Support** | PostgreSQL restore, Entra ID/Graph config, TLS/proxy, security incidents | `[TBD — Corporate IT / DBA / Sec]` | `[TBD — e.g. 1 hr crit]` |
