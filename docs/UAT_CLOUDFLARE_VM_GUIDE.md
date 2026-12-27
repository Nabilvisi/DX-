# PLANIE v2.0 — 20–50 User UAT Hosting Guide (Windows VM + Cloudflare Tunnel + Local Open-Source LLM)

> **Zero Paid AI APIs:** Runs 100% open-source local inference (**Ollama** inside an isolated Docker network) with `AI_POLICY_MODE=local_only`. No Gemini, Azure OpenAI, Claude, or ChatGPT API keys are used or billed.

> **Data Governance Guardrail:**
> - **External / personal cloud VM (no IT sign-off):** Upload **anonymized / synthetic project files only** (the stack defaults to `shimizu_benchmarks_15_anonymized.xlsx`).
> - **In-office Shimizu Engineering GPU PC / IT-approved server:** Files never leave the office LAN and are safe for real internal project data once approved by your department/IT.

---

## 1. Recommended VM Specs (20–50 Concurrent Testers)

With 20–50 testers browsing dashboards, WBS tables, and PDF/PPTX exports, typically **3–6 users** send AI Genie prompts at the exact same second.

| Tier | Example Host | Local Model | Concurrent AI Streams | Est. Cost (1-Week UAT, 4 hrs/day) |
|---|---|---|---|---|
| **Recommended (GPU)** | Windows 11 Pro / Server 2022 VM with RTX 4060 Ti 16 GB / 3090 / 4090 / L4 24 GB (WSL 2 GPU passthrough) | `qwen2.5:14b` (24 GB+) / `qwen2.5:7b` (16 GB) | `4` (`OLLAMA_NUM_PARALLEL=4`) | Rp 0 on office PC *(or ~\$8–\$16 cloud)* |
| **Budget (T4 GPU)** | Cloud Windows/Linux GPU VM (1× T4 16 GB) | `qwen2.5:7b` | `4` | ~\$6–\$10 total |
| **CPU Fallback** | 8 vCPU 16–32 GB RAM Windows VM (no GPU) | `qwen2.5:1.5b` | `2` | \$0–\$20/mo *(dashboards fast; chat slower under bursts)* |

*(Tip: Schedule VM start/stop for UAT hours only — e.g. Mon–Fri 08:00–12:00 / 13:00–17:00 WIB — so you never pay for idle GPU hours overnight.)*

---

## 2. Configure Cloudflare Named Tunnel & Zero Trust Access (Free ≤ 50 Users)

1. **Create a Cloudflare Named Tunnel (Free):**
   - Sign in to Cloudflare Zero Trust Dashboard → **Networks → Tunnels → Create a tunnel**.
   - Name it `planie-uat`, choose **Docker**, and copy the **`CLOUDFLARE_TUNNEL_TOKEN`** value.
   - Add a **Public Hostname** (e.g., `uat-planie.yourdomain.com`) pointing to:
     - **Service Type:** `HTTP`
     - **URL:** `frontend:80` *(Nginx inside `planie_ingress` — no inbound port needed on Windows Defender Firewall!)*
2. **Lock It Down with Cloudflare Zero Trust Access (Free up to 50 users):**
   - Go to **Access → Applications → Add an application → Self-hosted**.
   - Set domain to `uat-planie.yourdomain.com`.
   - Policy Action: **Allow** → Include **Emails** (paste your 20–50 tester email addresses, or `@shimizu.co.id`).
   - Authentication: **One-time PIN (Email OTP)** — zero Microsoft Entra / IT setup required.
   - Cloudflare verifies tester identity **before** a single request reaches your VM.

---

## 3. Deploy PLANIE v2.0 on a Windows VM (Primary Path)

### Prerequisites on Windows 10/11 Pro or Windows Server 2022
- **Docker Desktop for Windows** with the **WSL 2 backend** enabled (Docker Compose v2 included).
- **Git for Windows** and **Python 3.11+** (only needed on host if running `scripts/load_test_uat.py`).
- **If using an NVIDIA GPU:** Install the latest Windows NVIDIA driver (WSL 2 GPU support is automatic — verify `nvidia-smi` works inside PowerShell and Docker Desktop has GPU access enabled).
- **Windows Defender Firewall:** Keep inbound ports `80`, `443`, `5432`, `6379`, `8080`, and `11434` **closed** — Cloudflare Tunnel uses outbound HTTP/2 only.

### 1-Command PowerShell Bootstrap
Open **PowerShell** (non-admin is fine once Docker Desktop is running):

```powershell
git clone https://github.com/Nabilvisi/DX-.git planie
cd planie
Copy-Item .env.example .env

# Optional: paste your Cloudflare tunnel token into .env (leave blank for localhost smoke test):
notepad .env

# 1-command bootstrap: generates strong JWT_SECRET & POSTGRES_PASSWORD (UTF-8 no BOM),
# restricts .env ACL via icacls, auto-detects GPU vs CPU, starts Docker stack + cloudflared,
# pulls & warms Ollama, and verifies http://127.0.0.1:8080/api/health.
powershell -ExecutionPolicy Bypass -File .\scripts\deploy_uat_vm.ps1
```

Verify zero public inbound ports are exposed on the Windows VM:
```powershell
Get-NetTCPConnection -State Listen |
  Where-Object { $_.LocalPort -in 80,443,5432,6379,8080,11434 } |
  Select-Object LocalAddress, LocalPort
# Expect ONLY 127.0.0.1:8080 (localhost-only healthcheck)
Invoke-RestMethod -Uri "http://127.0.0.1:8080/api/health"
```

---

## 4. Provision 20–50 Individual Tester Accounts (No Demo Passwords!)

In `APP_ENV=production`, `DEMO_ACCOUNTS_ENABLED` automatically defaults to `false`, so the `planie2026` quick-login buttons are hidden and unseeded. Testers can also rotate their own password anytime via the **Password** button in the top navigation bar (`POST /api/auth/change-password`).

Generate 30 unique tester accounts with strong random passwords:

```powershell
docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml exec -T backend `
  python -m backend.scripts.provision_uat_users --generate-batch 30 --out /tmp/uat_creds.csv

docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml cp backend:/tmp/uat_creds.csv .\uat_creds.csv
icacls .\uat_creds.csv /inheritance:r /grant:r "${env:USERNAME}:(R,W)" "SYSTEM:(F)"
```

Or pass your own team roster CSV (`email,full_name,role,department`) using `--csv testers.csv`.

---

## 5. Run the 30-User Concurrency Load Test

Before inviting testers, validate that logins, dashboards, and simultaneous SSE chats succeed with zero `429` or `5xx` errors:

```powershell
python .\scripts\load_test_uat.py `
  --url http://127.0.0.1:8080 `
  --credentials .\uat_creds.csv `
  --users 30 `
  --chat-concurrency 4
```

Securely delete `.\uat_creds.csv` and remove `/tmp/uat_creds.csv` inside the `backend` container after distributing credentials privately to testers.

---

## 6. Daily Backups & Restore Drill (Windows Task Scheduler)

- **Test a manual backup right away:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\backup_daily.ps1
  ```
- **Schedule daily at 02:00 WIB (Task Scheduler):**
  - Program: `powershell.exe`
  - Arguments: `-ExecutionPolicy Bypass -File "C:\path\to\planie\scripts\backup_daily.ps1"`
  - Start in: `C:\path\to\planie`
- **Run a non-destructive restore drill before UAT starts (and weekly):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\restore_drill.ps1
  ```
  This verifies SHA-256 checksums, restores into an isolated temporary DB `planie_restore_drill_<STAMP>`, compares row counts & Alembic revision against the live DB, validates `uploads` `.tar.gz`, and drops the temporary DB automatically.

---

## 7. Alternative: Ubuntu / Linux VM Deployment

If deploying on an **Ubuntu 22.04 / 24.04** VM or Shimizu's on-premise Linux server:

```bash
git clone https://github.com/Nabilvisi/DX-.git planie
cd planie
cp .env.example .env && chmod 600 .env
# Optionally set CLOUDFLARE_TUNNEL_TOKEN inside .env
bash scripts/deploy_uat_vm.sh
```

- **Daily backup (cron at 02:00 WIB):** `0 2 * * * bash /path/to/planie/scripts/backup_daily.sh`
- **Non-destructive restore drill:** `bash scripts/restore_drill.sh`
- **Load test:** `python3 scripts/load_test_uat.py --url http://127.0.0.1:8080 --credentials ./uat_creds.csv --users 30 --chat-concurrency 4`

---

## 8. Post-UAT Teardown & IT Handoff Checklist

1. Export pilot/UAT feedback CSV (`GET /api/pilot/export-csv`) and run one final backup + restore drill.
2. Revoke the `planie-uat` tunnel token in Cloudflare Zero Trust.
3. Stop/remove the UAT VM and Docker volumes (`docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml down -v`).
4. Share the UAT findings, [IT_APPROVAL_BRIEF.md](IT_APPROVAL_BRIEF.md), and [DEPLOYMENT_SHIMIZU.md](DEPLOYMENT_SHIMIZU.md) with Shimizu IT for permanent on-premise rollout with Microsoft Entra ID SSO.
