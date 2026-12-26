# PLANIE v2.0 — 100% Open-Source Local LLM Setup (Ollama & Foundry Local)

PLANIE runs **AI Genie** chat, read-only WBS review tool calling (`check_wbs_draft`), and optional document vision extraction with **zero pay-as-you-go cloud billing** and **zero public Gemini/OpenAI fallback** (`AI_POLICY_MODE=local_only`, `SEC05`).

---

## 1. Architecture & Security Guarantees

| Component | Behavior | Security / RAM Guard |
| :--- | :--- | :--- |
| **Inference Protocol** | OpenAI-compatible HTTP (`{LOCAL_LLM_BASE_URL}/chat/completions`) | Compatible with **Ollama** (`http://127.0.0.1:11434/v1`), **Microsoft Foundry Local**, and **vLLM**. |
| **Memory Guard** | `LLM_NUM_CTX=4096`, `temperature=0.1` | Prevents KV-cache runaway on 16 GB RAM corporate laptops. |
| **Concurrency Guard** | `AI_MAX_CONCURRENCY=1` (laptop) / `4` (GPU server) | Backed by an async semaphore so simultaneous requests queue cleanly instead of triggering OOM. |
| **Provider Fallback Chain** | `local_only`: `local_llm` -> `rule_engine`<br>`enterprise_approved`: `local_llm` -> `azure_openai` -> `rule_engine` | Public Gemini/OpenAI keys are hard-blocked and ignored with a policy warning. Unreachable local daemons degrade cleanly to `rule_engine` (HTTP `200`). |
| **Instant Kill-Switch** | `LLM_PROVIDER=rule_engine`, `AI_KILL_SWITCH=true`, or `POST /api/system/ai-kill-switch` | Immediately routes all chat to deterministic engineering replies while keeping estimation 100% online. |
| **RBAC & Injection Defense** | Deny-by-default CM sanitizer + `<UNTRUSTED_DOCUMENT_DATA>` delimiters | Commercial cost/margin/contingency text is stripped before prompting AND guarded post-generation across all providers (`SECURITY_CM_OUTPUT_REDACTED`). |

---

## 2. Option A — Windows 16 GB RAM Laptop (Ollama — Recommended)

```powershell
# Pulls qwen2.5:3b (default) + qwen2.5:7b (optional stronger model), sets RAM guards, updates backend\.env
powershell -ExecutionPolicy Bypass -File .\scripts\setup_ollama_16gb.ps1

# Optional: also pull local multimodal vision model (gemma3:4b) for scanned PDFs/drawings
powershell -ExecutionPolicy Bypass -File .\scripts\setup_ollama_16gb.ps1 -PullVision
```

What `scripts\setup_ollama_16gb.ps1` configures:
- User & session env vars: `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=2m`.
- `backend\.env` updates (preserving existing secrets/DB settings): `AI_POLICY_MODE=local_only`, `LLM_PROVIDER=auto`, `LOCAL_LLM_BASE_URL=http://127.0.0.1:11434/v1`, `LOCAL_LLM_MODEL=qwen2.5:3b`, `LOCAL_VISION_MODEL=gemma3:4b`, `LLM_NUM_CTX=4096`, `AI_MAX_CONCURRENCY=1`, `LLM_TIMEOUT_SECONDS=45.0`.
- Verifies `http://127.0.0.1:11434/v1/models` returns HTTP `200`.

Launch the app afterward with:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1
```
*(When `:11434` is configured, `start_planie.ps1` skips Foundry Local port syncing so Ollama settings are preserved.)*

---

## 3. Option B — Windows 16 GB Laptop (Microsoft Foundry Local)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_local_llm.ps1
# Or higher-RAM workstation:
powershell -ExecutionPolicy Bypass -File .\scripts\setup_local_llm.ps1 -Model "phi-4-mini"
```
Weights are cached under `%USERPROFILE%\.foundry\cache\models` (outside OneDrive and Git). Pass `-SkipFoundryCheck` to `start_planie.ps1` to bypass dynamic port sync.

---

## 4. Option C — Google Colab Preview (Ubuntu Linux + T4 GPU, Synthetic Data Only)

Open [notebooks/planie_colab_preview.ipynb](../notebooks/planie_colab_preview.ipynb) on a **T4 GPU** runtime for 1-click setup (Ollama + Redis + validated 15-project Excel benchmark pack + `cloudflared` tunnel), or run the shell helper directly:
```bash
# Assumes Ollama is running locally on Colab (default http://127.0.0.1:11434) with qwen2.5:3b pulled
chmod +x scripts/colab_run_preview.sh
./scripts/colab_run_preview.sh
```
This script verifies `OLLAMA_HOST`, starts `redis-server` if installed, runs Alembic migrations, builds `frontend/dist` if missing, and launches single-port FastAPI + React SPA on port `8000` (`SERVE_FRONTEND_DIST=true`).

> **Security Rule:** Use **anonymized synthetic dummy data only** in Google Colab previews.

---

## 5. Option D — Air-Gapped On-Premise Linux Server (`docker-compose.prod.yml`)

On a staging machine with internet access, populate the `ollama_models` volume (`qwen2.5:3b`, `qwen2.5:7b`, `gemma3:4b`) and export it:
```bash
./scripts/load_models_offline.sh --export /tmp/ollama_models_bundle.tar.gz
```
Transfer the archive and `.sha256` sidecar to the air-gapped server, then load it into the Docker volume with **zero internet access**:
```bash
./scripts/load_models_offline.sh /opt/bundles/ollama_models_bundle.tar.gz
docker compose -f docker-compose.prod.yml up -d ai_engine backend worker frontend
```

---

## 6. Model Selection Matrix

| Environment | Recommended Model | Settings | Notes |
| :--- | :--- | :--- | :--- |
| **Corporate Laptop (16 GB RAM, CPU)** | `qwen2.5:3b` *(Ollama)* or `phi-4-mini` *(Foundry)* | `LLM_NUM_CTX=4096`, `AI_MAX_CONCURRENCY=1` | Responsive local chat & WBS review without starving browser/Excel. |
| **Colab T4 / GPU Workstation** | `qwen2.5:7b` | `LLM_NUM_CTX=4096`, `AI_MAX_CONCURRENCY=2–4` | Stronger grounding and multi-step engineering explanations. |
| **Scanned PDF / Drawing Vision** | `gemma3:4b` | `LOCAL_VISION_MODEL=gemma3:4b` | Falls back cleanly to local Tesseract OCR / `ocr_unavailable_fallback`. |
| **Minimal / Offline CPU-Only** | `rule_engine` | `LLM_PROVIDER=rule_engine` | Zero RAM overhead; deterministic engineering KPIs & citations only. |
