# PLANIE v2.0 — Zero-Cost Online Hosting & Packaged Local AI Guide (\$0/mo)

> **Purpose:** Prove PLANIE v2.0 works live online — **100% open-source local AI, zero paid AI APIs, zero IT handoff required** — using **synthetic/anonymized data only**.

---

## Honest Architecture Comparison (\$0 Tiers)

Free PaaS tiers (Vercel, Render Free, Fly.io free) have **no GPUs, tiny RAM (512 MB), and sleep when idle**, so they cannot host Ollama (`qwen2.5:7b`). Choose one of these **3 realistic \$0 setups**:

| Option | Cost | Uptime | Local AI Speed | Best For |
|---|---|---|---|---|
| **Option A — Oracle Cloud Always Free ARM** (`4 OCPU / 24 GB RAM / 200 GB SSD`) | **\$0/mo** *(card verification only)* | **24/7 Always On** | `qwen2.5:1.5b` CPU (~2–4s) • **<20 ms cached** | Always-on UAT link for 20–50 testers (dashboards, WBS, exports, feedback) |
| **Option B — Colab Pro GPU + Fixed Named Tunnel** *(your existing Colab Pro plan)* | **\$0 extra** | During demo/UAT hours | `qwen2.5:7b` / `14b` GPU (**~1.5s!**) • **<20 ms cached** | Fast live demos to IT, Dept. Head & Management on a fixed URL |
| **Option C — Hybrid \$0 Combo (Recommended for IT Proof)** | **\$0 extra** | **24/7 App** + **GPU on demand** | **~1.5s GPU** during demos; automatic `rule_engine` (<50 ms) when Colab is off | Best possible proof to Shimizu IT with zero monthly server bill |

> **Governance Reminder:** Keep **synthetic/anonymized data only** (`shimizu_benchmarks_15_anonymized.xlsx`) on any non-IT cloud host. Real Shimizu drawings/BOQs wait for IT's on-premise Linux server.

---

## Built-In Speed Optimizations (Active Across All Options)

- **Shared HTTP Keep-Alive Pool:** Reuses persistent connections to Ollama (removes per-turn TCP/TLS handshake latency).
- **Hot Model `keep_alive` (`30m`):** Keeps Ollama weights loaded in RAM/VRAM between tester questions.
- **Smart WBS Tool-Schema Gating (`LLM_SMART_TOOL_GATING=true`):** Attaches `check_wbs_draft` only on WBS/schedule/dependency/milestone queries (EN & ID), cutting prompt prefill latency ~20–40% on general questions.
- **Role- & Version-Scoped AI Cache (`AI_CHAT_CACHE_TTL_SECONDS=600`):** Repeated/suggested questions return in **<20 ms** via Redis with zero GPU load. Scoped strictly by `(project_id, task_version, review_status, role, active_mode, model)` so `pm` and `cm` replies **never** cross over, and WBS edits immediately invalidate stale answers.
- **Token Cap (`LLM_MAX_TOKENS=320`, `280` on Free ARM):** Keeps engineering replies crisp and ~35% faster on CPU/small GPUs.
- **Nginx `gzip` + Immutable `/assets/` Caching:** Cuts initial bundle download over Cloudflare Tunnel from **~1.1 MB → ~310 kB (~3.5× faster first load on phone/Wi-Fi)** while keeping `gzip off;` on SSE streams for instant token rendering.
- **Faster Pipeline Pacing (`PIPELINE_STAGE_PACING_SECONDS=0.15`):** Removes ~1.4s of artificial stage sleep per project creation.

---

## Option A — 24/7 Always-On Oracle Cloud Always Free ARM (\$0/mo)

1. **Create Free ARM VM:**
   - Oracle Cloud Free Tier → Compute → **Create Instance**.
   - Image: **Ubuntu 24.04 (aarch64)** | Shape: **`VM.Standard.A1.Flex`** (`4 OCPU`, `24 GB RAM`, `100–200 GB boot volume`).
   - Keep inbound firewall ports `80/443/5432/6379/8080/11434` **closed** (only SSH `22` open for setup).
2. **Create Cloudflare Named Tunnel + Zero Trust Access (Free ≤ 50 users):**
   - Cloudflare Zero Trust → **Networks → Tunnels → Create a tunnel (`planie-free`)**.
   - Point Public Hostname (e.g. `planie-demo.yourdomain.com`) to `HTTP` → `frontend:80`.
   - Under **Access → Applications**, require **Email OTP** for your tester list / `@shimizu.co.id`.
3. **1-Command Deploy on the Oracle VM:**
   ```bash
   # Install Docker Engine + Compose plugin, then:
   git clone https://github.com/Nabilvisi/DX-.git planie
   cd planie
   cp .env.example .env && chmod 600 .env
   # Paste CLOUDFLARE_TUNNEL_TOKEN=... into .env
   bash scripts/deploy_oracle_free_arm.sh
   ```
   - *(Tip: Want a smarter local CPU model on 24 GB RAM? Set `LOCAL_LLM_MODEL=qwen2.5:3b` in `.env` and re-run.)*

---

## Option B — Fixed-URL Fast GPU Demo (Existing Colab Pro, \$0 Extra)

1. In Cloudflare Zero Trust, create a Named Tunnel pointing `planie-gpu.yourdomain.com` → `HTTP` → `http://127.0.0.1:8000` (protected by Email OTP).
2. Open [planie_colab_preview.ipynb](https://colab.research.google.com/drive/1BLza0Id9zTU4TvXmEJqO9PsVrwVfrXIA) in Google Colab Pro (select **L4** or **T4** GPU).
3. Run Cells 1–4 normally (automatically applies `LLM_MAX_TOKENS=320`, `AI_CHAT_CACHE_TTL_SECONDS=600`, `PIPELINE_STAGE_PACING_SECONDS=0.15`).
4. In **Cell 5**, paste your `CLOUDFLARE_TUNNEL_TOKEN` and `NAMED_TUNNEL_PUBLIC_URL` (`https://planie-gpu.yourdomain.com`) and run.
   - Leave blank anytime you want the quick disposable `trycloudflare.com` link + Colab Native Proxy URL.

---

## Option C — Hybrid \$0 Architecture (24/7 App + GPU During IT Demos)

Keep **Option A** (or your Windows VM) running **24/7** for dashboards, WBS editing, PDF/PPTX/XLSX/XML exports, and UAT feedback. During a live IT/management demo:
1. Run Colab Pro Cell 1–3 with a private tunnel exposing Ollama (`https://ollama-demo.yourdomain.com`, locked with Cloudflare Access Service Token or temporary secret header).
2. Set `LOCAL_LLM_BASE_URL=https://ollama-demo.yourdomain.com/v1` and `LOCAL_LLM_MODEL=qwen2.5:7b` on the always-on server and restart `backend`.
3. IT sees **~1.5s real GPU local AI** with **\$0 paid AI APIs**. When Colab stops after the meeting, PLANIE automatically falls back to deterministic `rule_engine` (<50 ms, HTTP `200`, zero downtime).

---

## 5-Minute Live Proof Checklist for Shimizu IT

1. **Zero Paid AI Keys:** Open **System Status** → show `ai_policy_mode: local_only`, `llm_provider: local_llm`.
2. **Speed & Cache:** Click any **Suggested Engineering Query** twice in **AI Genie Chat** → show live streamed GPU answer (~1.5s) then instant cached repeat (<20 ms).
3. **Deterministic WBS Guardrail:** Ask *"Periksa aturan WBS jadwal proyek ini."* → show `check_wbs_draft` tool call returning **`WBS-R01/R02/R03 PASS`**.
4. **Zero-`$` CM Isolation:** Log in as CM → verify zero `$`, zero unit cost, zero `Cost Var. (%)` in UI, AI Genie, and **Export One-Pager PDF**.
5. **Live Telemetry:** As PM, open **System Status → Live UAT Telemetry (24h)** → show avg/P95 latency, fallback rate %, and `DEAD: 0` outbox queue.
6. **Clean Handoff Path:** Hand IT [IT_APPROVAL_BRIEF.md](IT_APPROVAL_BRIEF.md) + [DEPLOYMENT_SHIMIZU.md](DEPLOYMENT_SHIMIZU.md) to move the exact same Docker images onto Shimizu's air-gapped on-premise Linux server with Microsoft Entra ID SSO.
