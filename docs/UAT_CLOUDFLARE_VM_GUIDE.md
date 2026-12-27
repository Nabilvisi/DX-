# PLANIE v2.0 — 20–50 User UAT Hosting Guide (Linux VM + Cloudflare Tunnel + Local Open-Source LLM)

> **Zero Paid AI APIs:** Runs 100% open-source local inference (**Ollama** inside an isolated Docker network) with `AI_POLICY_MODE=local_only`. No Gemini, Azure OpenAI, Claude, or ChatGPT API keys are used or billed.

> **Data Governance Guardrail:**
> - **External / personal cloud VM (no IT sign-off):** Upload **anonymized / synthetic project files only** (the stack defaults to `shimizu_benchmarks_15_anonymized.xlsx`).
> - **In-office Shimizu Engineering GPU PC / IT-approved server:** Files never leave the office LAN and are safe for real internal project data once approved by your department/IT.

---

## 1. Recommended VM Specs (20–50 Concurrent Testers)

With 20–50 testers browsing dashboards, WBS tables, and PDF/PPTX exports, typically **3–6 users** send AI Genie prompts at the exact same second.

| Tier | Example Host | Local Model | Concurrent AI Streams | Est. Cost (1-Week UAT, 4 hrs/day) |
|---|---|---|---|---|
| **Recommended (GPU)** | GCP `asia-southeast2` (Jakarta) `g2-standard-8` (1× L4 24 GB) or RTX 4060 Ti 16 GB / 3090 / 4090 PC | `qwen2.5:14b` (24 GB+) / `qwen2.5:7b` (16 GB) | `4` (`OLLAMA_NUM_PARALLEL=4`) | ~\$8–\$16 total *(or Rp 0 on office PC)* |
| **Budget (T4 GPU)** | GCP `n1-standard-8` (1× T4 16 GB) or RunPod Linux VM | `qwen2.5:7b` | `4` | ~\$6–\$10 total |
| **CPU Fallback** | Oracle Always Free ARM / 8 vCPU 16 GB Linux VPS | `qwen2.5:1.5b` | `2` | \$0–\$20/mo *(dashboards fast; chat slower under bursts)* |

*(Tip: Schedule VM start/stop for UAT hours only — e.g. Mon–Fri 08:00–12:00 / 13:00–17:00 WIB — so you never pay for idle GPU hours overnight.)*

---

## 2. Configure Cloudflare Named Tunnel & Zero Trust Access (Free ≤ 50 Users)

1. **Create a Cloudflare Named Tunnel (Free):**
   - Sign in to Cloudflare Zero Trust Dashboard → **Networks → Tunnels → Create a tunnel**.
   - Name it `planie-uat`, choose **Docker**, and copy the **`CLOUDFLARE_TUNNEL_TOKEN`** value.
   - Add a **Public Hostname** (e.g., `uat-planie.yourdomain.com`) pointing to:
     - **Service Type:** `HTTP`
     - **URL:** `frontend:80` *(Nginx inside `planie_ingress` — no inbound port needed on the VM firewall!)*
2. **Lock It Down with Cloudflare Zero Trust Access (Free up to 50 users):**
   - Go to **Access → Applications → Add an application → Self-hosted**.
   - Set domain to `uat-planie.yourdomain.com`.
   - Policy Action: **Allow** → Include **Emails** (paste your 20–50 tester email addresses, or `@shimizu.co.id`).
   - Authentication: **One-time PIN (Email OTP)** — zero Microsoft Entra / IT setup required.
   - Cloudflare verifies tester identity **before** a single request reaches your VM.

---

## 3. Deploy PLANIE v2.0 on the Ubuntu VM

SSH into your Ubuntu 22.04 / 24.04 VM (with Docker Engine + Compose v2 installed; plus NVIDIA Container Toolkit if using a GPU VM):

```bash
git clone https://github.com/Nabilvisi/DX-.git planie
cd planie
cp .env.example .env
chmod 600 .env
# Paste your token from Step 2 (leave blank for localhost-only smoke testing):
sed -i 's|^CLOUDFLARE_TUNNEL_TOKEN=.*|CLOUDFLARE_TUNNEL_TOKEN=PASTE_YOUR_TOKEN_HERE|' .env

# 1-command bootstrap: generates strong JWT_SECRET & POSTGRES_PASSWORD,
# auto-detects GPU vs CPU, starts Docker stack + cloudflared, pulls & warms Ollama.
bash scripts/deploy_uat_vm.sh
```

Verify zero public inbound ports are exposed on the VM:
```bash
ss -tlnp | grep -E ':(80|443|5432|6379|8080|11434)'
# Expect ONLY 127.0.0.1:8080 (localhost-only healthcheck)
curl -fsS http://127.0.0.1:8080/api/health
```

---

## 4. Provision 20–50 Individual Tester Accounts (No Demo Passwords!)

In `APP_ENV=production`, `DEMO_ACCOUNTS_ENABLED` automatically defaults to `false`, so the `planie2026` quick-login buttons are hidden and unseeded.

Generate 30 unique tester accounts with strong random passwords:

```bash
docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml exec -T backend \
  python -m backend.scripts.provision_uat_users \
  --generate-batch 30 \
  --out /tmp/uat_creds.csv

# Copy to host with strict permissions, distribute privately, then delete!
docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml cp backend:/tmp/uat_creds.csv ./uat_creds.csv
chmod 600 ./uat_creds.csv
```

Or pass your own team roster CSV (`email,full_name,role,department`) using `--csv testers.csv`.

---

## 5. Run the 30-User Concurrency Load Test

Before inviting testers, validate that logins, dashboards, and simultaneous SSE chats succeed with zero `429` or `5xx` errors:

```bash
python3 scripts/load_test_uat.py \
  --url http://127.0.0.1:8080 \
  --credentials ./uat_creds.csv \
  --users 30 \
  --chat-concurrency 4
```

Then securely delete `./uat_creds.csv` (`shred -u ./uat_creds.csv` or `rm -f ./uat_creds.csv`) and the copy inside the container once distributed.

---

## 6. Daily Backup & Post-UAT Teardown Checklist

- **Daily backup (cron at 02:00 WIB):**
  ```cron
  0 2 * * * bash /path/to/planie/scripts/backup_daily.sh
  ```
- **When UAT ends:**
  1. Export pilot telemetry CSV (`GET /api/pilot/export-csv`) and run a final backup.
  2. Revoke the `planie-uat` tunnel token in Cloudflare Zero Trust.
  3. Delete or stop the cloud VM and volumes (`docker compose -f docker-compose.prod.yml -f docker-compose.uat.yml down -v`) so zero lingering compute cost or synthetic data remains.
  4. Hand the validated UAT feedback + [DEPLOYMENT_SHIMIZU.md](DEPLOYMENT_SHIMIZU.md) to Shimizu IT for permanent on-premise rollout with Microsoft Entra ID SSO.
