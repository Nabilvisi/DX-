#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "=================================================================="
echo "  PLANIE v2.0 — Google Colab Single-Port Preview Mode (Port 8000)"
echo "  *** SYNTHETIC DATA ONLY — DO NOT UPLOAD REAL CLIENT FILES ***"
echo "=================================================================="

OLLAMA_HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"
echo "[1/5] Checking Ollama at ${OLLAMA_HOST} ..."
if curl -fsS --max-time 3 "${OLLAMA_HOST%/}/api/tags" >/dev/null 2>&1; then
  echo "  -> OK: Ollama reachable at ${OLLAMA_HOST}"
else
  echo "  -> WARN: Ollama not reachable at ${OLLAMA_HOST}. AI Genie will degrade cleanly to rule_engine."
fi

echo "[2/5] Checking Redis ..."
if command -v redis-server >/dev/null 2>&1; then
  if command -v redis-cli >/dev/null 2>&1 && redis-cli ping >/dev/null 2>&1; then
    echo "  -> OK: redis-server already running."
  else
    redis-server --daemonize yes --save "" --appendonly no || true
    sleep 1
    echo "  -> Started redis-server daemon for shared rate-limit/cache state."
  fi
  export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:6379/0}"
else
  echo "  -> INFO: redis-server not installed; using in-memory rate limiter (single-worker preview)."
  export REDIS_URL="${REDIS_URL:-}"
fi

export SERVE_FRONTEND_DIST=true
export APP_ENV="${APP_ENV:-development}"
export AI_POLICY_MODE="${AI_POLICY_MODE:-local_only}"
export AUTO_LOCAL_SESSION="${AUTO_LOCAL_SESSION:-false}"
export LOCAL_LLM_BASE_URL="${LOCAL_LLM_BASE_URL:-${OLLAMA_HOST%/}/v1}"
export LOCAL_LLM_MODEL="${LOCAL_LLM_MODEL:-qwen2.5:3b}"
export LOCAL_VISION_MODEL="${LOCAL_VISION_MODEL:-gemma3:4b}"
export LLM_NUM_CTX="${LLM_NUM_CTX:-4096}"
export AI_MAX_CONCURRENCY="${AI_MAX_CONCURRENCY:-1}"
export OUTBOX_SYNC_FALLBACK="${OUTBOX_SYNC_FALLBACK:-true}"
export WEB_CONCURRENCY=1

PYTHON_BIN="python3"
ALEMBIC_BIN="alembic"
if [[ -x "${REPO_ROOT}/backend/.venv/bin/python" ]]; then
  PYTHON_BIN="${REPO_ROOT}/backend/.venv/bin/python"
fi
if [[ -x "${REPO_ROOT}/backend/.venv/bin/alembic" ]]; then
  ALEMBIC_BIN="${REPO_ROOT}/backend/.venv/bin/alembic"
fi

echo "[3/5] Applying Alembic migrations (canonical SQLite backend/planie.db or DATABASE_URL) ..."
"${ALEMBIC_BIN}" -c "${REPO_ROOT}/backend/alembic.ini" upgrade head

echo "[4/5] Verifying built frontend bundle (frontend/dist) ..."
if [[ ! -f "${REPO_ROOT}/frontend/dist/index.html" ]]; then
  echo "  -> frontend/dist missing; building React SPA ..."
  (cd "${REPO_ROOT}/frontend" && npm ci --no-audit --no-fund && npm run build)
else
  echo "  -> OK: frontend/dist/index.html found."
fi

PORT="${PORT:-8000}"
echo "[5/5] Launching single-port FastAPI + React SPA on http://0.0.0.0:${PORT} ..."
echo "  -> Tunnel tip (Colab): cloudflared tunnel --url http://127.0.0.1:${PORT}"
echo "  -> REMINDER: Use anonymized synthetic dummy data only in Colab preview!"
exec "${PYTHON_BIN}" -m uvicorn backend.main:app --host 0.0.0.0 --port "${PORT}"
