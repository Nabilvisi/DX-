# PLANIE v2.0 — Shimizu Corporation Indonesia IT Security & Architecture Approval Brief

**Audience:** Shimizu Indonesia IT Department, Information Security, Engineering Dept. Head, and IED Reviewers  
**Platform:** PLANIE v2.0 (*"Planning from Our Root"* — One-Click AI Technical Estimation Platform)  
**AI Policy:** **100% Open-Source Local Inference (`AI_POLICY_MODE=local_only`) — Zero Paid Cloud AI APIs**

---

## 1. Executive Summary

PLANIE v2.0 accelerates early-stage tender and planning deliverables (WBS schedule, S-curve, equipment Gantt, manpower histogram, preliminary cost & cash flow, 1-page Executive PDF, 6-slide PPTX, Excel WBS, and MS Project MSPDI `.xml`) from days of manual preparation to under one minute of deterministic Python generation plus human engineering sign-off.

- **Zero External AI Data Leakage:** Public Gemini, OpenAI, Claude, and ChatGPT API calls are hard-blocked at code level (`SEC05`). Even if an API key is present in environment variables, PLANIE ignores it.
- **Zero Pay-as-You-Go Token Cost:** Runs open-source **Ollama** (`qwen2.5:7b` / `qwen2.5:14b`) on Shimizu-controlled hardware inside an isolated Docker internal network with zero outbound internet egress required at runtime.
- **Deterministic Engineering Core:** Python (`estimation_engine.py`, `sharepoint_provider.py`, `wbs_checker.py`) owns 100% of calculations. AI Genie is strictly read-only, grounded, citation-backed, and fail-closed.

---

## 2. Security & Governance Architecture

| Control | Implementation |
|---|---|
| **Network Isolation** | `planie_internal` Docker bridge keeps PostgreSQL 16 (`5432`), Redis 7 (`6379`), and Ollama (`11434`) unreachable from host LAN. Only Nginx (`80`/`443` or `127.0.0.1:8080` behind Cloudflare Tunnel during UAT) is exposed. |
| **Air-Gapped Frontend** | Zero external CDN calls. `Inter` and `Plus Jakarta Sans` `.woff2` fonts are bundled locally; offline `manifest.webmanifest` and SVG icon are served locally. |
| **Authentication (Fail-Closed)** | Production supports **Microsoft Entra ID SSO** (`AUTH_MODE=entra`, `RS256` JWKS verification, `oid`-first user linking). Missing Entra config aborts startup (`fail-closed`). UAT uses local random-password accounts (`DEMO_ACCOUNTS_ENABLED=false`) behind Cloudflare Zero Trust Access Email OTP. |
| **Self-Service Password Hygiene** | Local UAT accounts can rotate passwords via `POST /api/auth/change-password` (min 10 chars, letter + digit, rate-limited, PBKDF2-SHA256, logged as `PASSWORD_CHANGED`). |
| **Role-Based Access Control (`SEC06`)** | Deny-by-default allowlist (`rbac_sanitizer.py`). Construction Managers (`cm`) **never** receive commercial costs, unit rates, margins, contingency, or cash flow in dashboards, `/status`, `/chat`, `audit_trail`, `document_snippets`, `.pptx`, `.xlsx`, `.pdf`, or UAT feedback forms. |
| **Project-Level ACL** | Every `/api/projects/{id}*` route enforces owner/team authorization (`403 Forbidden` on unauthorized cross-project access). |
| **Prompt Injection & Output Guard** | Uploaded document snippets are wrapped in `<UNTRUSTED_DOCUMENT_DATA>` boundaries. All LLM providers pass through commercial-term output redaction in `cm` mode. |
| **Spreadsheet Formula Safety** | CSV/Excel exports sanitize cells starting with `=`, `+`, `-`, `@`, `\t`, `\r` (`SEC05`). |
| **Mandatory Human Review Gate** | Final unwatermarked `.pptx` and Executive One-Pager `.pdf` require explicit PM sign-off (4 unchecked verification checkboxes, zero "Check All" shortcut). |
| **Observability & Audit** | Full `audit_logs` trail plus PM-only DB-backed `GET /api/system/metrics` (AI chat latency, p95, fallback rate %, WBS tool runs, outbox queue state). |

---

## 3. Data Governance Boundary (UAT vs. Production)

| Phase | Hosting Environment | Allowed Data | Auth Layer |
|---|---|---|---|
| **Pre-IT UAT (20–50 testers)** | Windows VM (Docker Desktop WSL 2) + Cloudflare Named Tunnel (HTTP/2 outbound-only) | **Synthetic / anonymized data only** (`shimizu_benchmarks_15_anonymized.xlsx`) | Cloudflare Zero Trust Access (Email OTP, free ≤ 50 users) + unique local passwords |
| **Production (IT-Approved)** | Shimizu On-Premise Linux Server (air-gapped VLAN) | Real historical Shimizu projects, client BOQs & specs | Corporate Microsoft Entra ID SSO (`AUTH_MODE=entra`) + internal TLS certificate |

---

## 4. Recommended On-Premise Server Sizing

| Users | Recommended Host | Database / Cache | Local LLM Runtime |
|---|---|---|---|
| **20–50 (UAT / Dept Pilot)** | Windows 11 Pro / Server 2022 VM or Linux VM: 8 vCPU, 32 GB RAM, 1× 16–24 GB NVIDIA GPU (e.g. RTX 4060 Ti 16 GB / L4), 120 GB SSD | PostgreSQL 16 (`pgvector/pgvector:pg16`) + Redis 7 (`appendonly yes`) | Ollama (`qwen2.5:7b` or `qwen2.5:14b`, `OLLAMA_NUM_PARALLEL=4`) |
| **100–200 (Company-Wide v3.0)** | On-Premise Linux Server: 16 vCPU, 64 GB RAM, 1–2× 24–48 GB GPU (L40S / A100), 500 GB NVMe | PostgreSQL 16 + `pgvector` hybrid RAG + Redis 7 | **vLLM** continuous batching profile (post-UAT roadmap) |

---

## 5. Backup, Restore & Disaster Recovery

- **Daily Automated Backup:** `scripts/backup_daily.sh` (Linux cron) or `scripts/backup_daily.ps1` (Windows Task Scheduler) creates PostgreSQL custom-format dump (`pg_dump -Fc`), uploads archive (`.tar.gz`), and SHA-256 checksums with 30-day retention.
- **Non-Destructive Restore Drill:** `scripts/restore_drill.sh` / `scripts/restore_drill.ps1` restores into an isolated temporary DB (`planie_restore_drill_<STAMP>`), validates table counts & Alembic revision parity against live DB, verifies uploads archive integrity, and drops the temp DB automatically.

---

## 6. IT Go-Live Checklist (Remaining Manual Steps)

1. Provision target on-premise Linux server (Docker Engine + Compose v2 + NVIDIA Container Toolkit if GPU attached) on internal LAN VLAN with outbound internet disabled at runtime.
2. Provide Microsoft Entra ID App Registration values (`ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_AUDIENCE`, role group mappings).
3. Install internal corporate TLS certificate on Nginx reverse proxy (and disable Cloudflare Tunnel).
4. Load pre-downloaded Ollama model archive offline via `scripts/load_models_offline.sh`.
5. Configure cron for `scripts/backup_daily.sh` and execute initial `scripts/restore_drill.sh` sign-off.
6. Engineering & Cost Planning team loads 10–15 validated real historical projects using [REAL_DATA_EXCEL_MAPPING_GUIDE.md](REAL_DATA_EXCEL_MAPPING_GUIDE.md).
