# PLANIE v2.0 — Offline Local LLM Setup (Microsoft Foundry Local)

PLANIE supports 100% offline, on-device **AI Genie** chat and project estimation analysis using **Microsoft Foundry Local** — an OpenAI-compatible inference daemon running on `127.0.0.1` with **zero external cloud calls** and **zero project data leaving your machine**.

---

## 1. Architecture & Data Boundary

| Component | Location / Behavior | Security & Sync Guarantee |
| :--- | :--- | :--- |
| **Foundry Local CLI & Runtime** | Installed via `winget` with `--scope user` (`%LOCALAPPDATA%\Microsoft\WindowsApps\foundry.exe`) | Zero Administrator/UAC prompts required on corporate laptops. |
| **ONNX Model Weights Cache** | `%USERPROFILE%\.foundry\cache\models` | Stored **outside OneDrive** and outside the Git repository so multi-hundred-MB `.onnx` weights never sync to OneDrive or bloat Git commits. |
| **Inference Endpoint** | `http://127.0.0.1:<dynamic_port>/v1` | Loopback-only OpenAI-compatible API; RBAC sanitization (`sanitize_context_for_role()`) still strips commercial cost/margin fields for Construction Managers before prompting. |
| **Provider Fallback Chain** | `azure_openai` -> `local_llm` -> `gemini` -> `openai` -> `rule_engine` | In `LLM_PROVIDER=auto`, if Foundry Local is stopped or unreachable, PLANIE falls back cleanly to configured cloud providers or the deterministic `rule_engine` without HTTP 500 errors. |

---

## 2. One-Command Initial Setup

From the PLANIE root directory in Windows PowerShell 5.1:

```powershell
# Default lightweight CPU model (~822 MB) — recommended for standard 16 GB laptops
powershell -ExecutionPolicy Bypass -File "scripts\setup_local_llm.ps1"
```

To install and configure `phi-4-mini` (~2.2 GB) on higher-RAM / GPU workstations:

```powershell
powershell -ExecutionPolicy Bypass -File "scripts\setup_local_llm.ps1" -Model "phi-4-mini"
```

### What `scripts\setup_local_llm.ps1` Does
1. Checks for `foundry.exe`; if missing, installs `Microsoft.FoundryLocal` strictly in **user scope** (`winget install Microsoft.FoundryLocal --scope user --accept-source-agreements --accept-package-agreements`).
2. Starts the Foundry Local daemon (`foundry server start`) if not running and detects the active loopback endpoint (`http://127.0.0.1:<port>/v1`).
3. Downloads/caches and loads the requested model into `%USERPROFILE%\.foundry\cache\models`.
4. Initializes `backend\.env` from `backend\.env.example` if missing (generating a fresh `JWT_SECRET`), and safely updates **only** `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL`, `LOCAL_LLM_API_KEY=local`, and `LLM_TIMEOUT_SECONDS=45.0` without touching existing secrets, SharePoint keys, or `LOCAL_BENCHMARK_XLSX_PATH`.
5. Verifies `{LOCAL_LLM_BASE_URL}/models` returns **HTTP `200`** and prints a `PASS`/`FAIL` summary.

---

## 3. Automatic Dynamic Port Synchronization (`scripts\start_planie.ps1`)

Microsoft Foundry Local binds an OS-assigned localhost port that can rotate after Windows reboots or daemon restarts.

`scripts\start_planie.ps1` includes a non-blocking **Foundry Local Auto-Port Sync** step right before launching FastAPI (`:8000`):
- Checks if `foundry` is on `PATH` and reads the active endpoint from `foundry server status --output json` (starting the daemon once if stopped).
- Compares the live endpoint against `LOCAL_LLM_BASE_URL` in `backend\.env`; if the port rotated, updates only `LOCAL_LLM_BASE_URL` in place and prints `Foundry Local synced: http://127.0.0.1:<port>/v1`.
- Verifies the configured `LOCAL_LLM_MODEL` is cached/listed in `/v1/models` and prints a reminder if `setup_local_llm.ps1` has not been run yet.
- Never blocks startup: if Foundry Local is not installed or unavailable, PLANIE logs an informational line and continues starting FastAPI (`:8000`) and Vite (`:5173`) using cloud or `rule_engine` fallback.

To bypass the Foundry check intentionally (for example, in headless CI or pure cloud/rule-engine testing):

```powershell
powershell -ExecutionPolicy Bypass -File "scripts\start_planie.ps1" -SkipFoundryCheck
```

---

## 4. Model Selection & Fallback Guidance

| Hardware Profile | Recommended `-Model` | Approximate Size | Notes |
| :--- | :--- | :--- | :--- |
| **Standard Corporate Laptop (16 GB RAM, CPU / iGPU)** | `qwen2.5-0.5b-instruct-generic-cpu:4` *(default)* | ~822 MB | Fast cold-load and responsive local Q&A on CPU without starving Windows/browser memory. |
| **Workstation / Dedicated GPU (32+ GB RAM or NPU/dGPU)** | `phi-4-mini` | ~2.2 GB | Stronger multi-step reasoning and richer technical specification synthesis. |
| **No Local LLM / Air-Gapped Minimal Mode** | *(none — automatic fallback)* | 0 MB | PLANIE automatically uses `rule_engine` for deterministic engineering metrics, schedule variance, and benchmark citations. |

### Troubleshooting
- **Port mismatch in System Readiness:** Re-run `.\scripts\start_planie.ps1` (or `.\scripts\setup_local_llm.ps1`) so `LOCAL_LLM_BASE_URL` in `backend\.env` is synced to the active port.
- **Model timeout on first prompt:** Cold-loading ONNX weights can take several seconds; `setup_local_llm.ps1` sets `LLM_TIMEOUT_SECONDS=45.0` and pre-loads the model into daemon memory.
- **Inspect daemon logs:** Run `foundry status` or `foundry server logs` in PowerShell.
