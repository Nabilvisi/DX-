#!/usr/bin/env bash
set -euo pipefail

# Turnkey bootstrap & startup script for PLANIE v2.0 UAT (20-50 concurrent users)
# Runs 100% open-source local LLM (Ollama) behind Cloudflare Named Tunnel (zero paid AI APIs).
#
# SECURITY REMINDER:
#   - On personal/external cloud VMs without IT sign-off, use ANONYMIZED/SYNTHETIC data ONLY.
#   - .env is created with chmod 600 and secrets are never printed to stdout.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] Docker is not installed. Install Docker Engine + Compose plugin first." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "[ERROR] Docker Compose v2 plugin is missing." >&2
  exit 1
fi

# Detect NVIDIA GPU tier to pick Compose overlay and sustainable local model
USE_GPU=false
GPU_NAME="CPU"
GPU_VRAM_MIB=0
DEFAULT_MODEL="qwen2.5:1.5b"
DEFAULT_CTX="4096"
DEFAULT_AI_CONC="2"

if command -v nvidia-smi >/dev/null 2>&1; then
  GPU_LINE="$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits | head -n1 || true)"
  if [[ -n "${GPU_LINE}" ]]; then
    GPU_NAME="$(echo "${GPU_LINE}" | cut -d',' -f1 | xargs)"
    GPU_VRAM_MIB="$(echo "${GPU_LINE}" | cut -d',' -f2 | awk '{print int($1)}' || echo 0)"
    if (( GPU_VRAM_MIB >= 22000 )); then
      USE_GPU=true
      DEFAULT_MODEL="qwen2.5:14b"
      DEFAULT_CTX="8192"
      DEFAULT_AI_CONC="4"
    elif (( GPU_VRAM_MIB >= 12000 )); then
      USE_GPU=true
      DEFAULT_MODEL="qwen2.5:7b"
      DEFAULT_CTX="4096"
      DEFAULT_AI_CONC="4"
    fi
  fi
fi

echo "[DETECT] Hardware: ${GPU_NAME} (${GPU_VRAM_MIB} MiB VRAM) | GPU Overlay: ${USE_GPU} | Default Model: ${DEFAULT_MODEL}"

# Create or validate .env without printing secret values
ENV_FILE="${REPO_ROOT}/.env"
if [[ ! -f "${ENV_FILE}" ]]; then
  cp "${REPO_ROOT}/.env.example" "${ENV_FILE}"
  chmod 600 "${ENV_FILE}"
  echo "[INIT] Created .env from .env.example (chmod 600)."
fi

set_env_if_missing_or_placeholder() {
  local key="$1"
  local val="$2"
  local current=""
  current="$(grep -E "^${key}=" "${ENV_FILE}" | tail -n1 | cut -d'=' -f2- || true)"
  if [[ -z "${current}" || "${current}" == replace-* || "${current}" == change-me* ]]; then
    if grep -qE "^${key}=" "${ENV_FILE}"; then
      sed -i "s|^${key}=.*|${key}=${val}|" "${ENV_FILE}"
    else
      echo "${key}=${val}" >> "${ENV_FILE}"
    fi
  fi
}

gen_hex() {
  local bytes="$1"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "${bytes}"
  else
    python3 -c "import secrets; print(secrets.token_hex(${bytes}))"
  fi
}

set_env_if_missing_or_placeholder "JWT_SECRET" "$(gen_hex 32)"
set_env_if_missing_or_placeholder "POSTGRES_USER" "planie"
set_env_if_missing_or_placeholder "POSTGRES_PASSWORD" "$(gen_hex 16)"
set_env_if_missing_or_placeholder "POSTGRES_DB" "planie"
set_env_if_missing_or_placeholder "APP_ENV" "production"
set_env_if_missing_or_placeholder "AUTH_MODE" "local"
set_env_if_missing_or_placeholder "AUTO_LOCAL_SESSION" "false"
set_env_if_missing_or_placeholder "DEMO_ACCOUNTS_ENABLED" "false"
set_env_if_missing_or_placeholder "AI_POLICY_MODE" "local_only"
set_env_if_missing_or_placeholder "LLM_PROVIDER" "local_llm"
set_env_if_missing_or_placeholder "LOCAL_LLM_MODEL" "${DEFAULT_MODEL}"
set_env_if_missing_or_placeholder "LLM_NUM_CTX" "${DEFAULT_CTX}"
set_env_if_missing_or_placeholder "AI_MAX_CONCURRENCY" "${DEFAULT_AI_CONC}"
set_env_if_missing_or_placeholder "WEB_CONCURRENCY" "4"
set_env_if_missing_or_placeholder "LLM_TIMEOUT_SECONDS" "120.0"
set_env_if_missing_or_placeholder "TRUSTED_PROXY_IPS" "172.16.0.0/12,10.0.0.0/8,127.0.0.1"
chmod 600 "${ENV_FILE}"

# Read non-secret operational values from .env
ACTIVE_MODEL="$(grep -E '^LOCAL_LLM_MODEL=' "${ENV_FILE}" | tail -n1 | cut -d'=' -f2- || echo "${DEFAULT_MODEL}")"
ACTIVE_CTX="$(grep -E '^LLM_NUM_CTX=' "${ENV_FILE}" | tail -n1 | cut -d'=' -f2- || echo "${DEFAULT_CTX}")"
CF_TOKEN_SET=false
if grep -qE '^CLOUDFLARE_TUNNEL_TOKEN=.+$' "${ENV_FILE}"; then
  CF_TOKEN_SET=true
fi

COMPOSE_ARGS=(-f docker-compose.prod.yml -f docker-compose.uat.yml)
if [[ "${USE_GPU}" == "true" ]]; then
  COMPOSE_ARGS+=(-f docker-compose.uat.gpu.yml)
fi
if [[ "${CF_TOKEN_SET}" == "true" ]]; then
  COMPOSE_ARGS+=(--profile cloudflare)
  echo "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN detected -> starting cloudflared HTTP/2 named tunnel."
else
  echo "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN is empty -> starting localhost-only (127.0.0.1:8080)."
fi

echo "[BUILD] Starting PLANIE UAT stack..."
docker compose "${COMPOSE_ARGS[@]}" up -d --build

echo "[OLLAMA] Ensuring model '${ACTIVE_MODEL}' is pulled inside ai_engine..."
docker compose "${COMPOSE_ARGS[@]}" exec -T ai_engine ollama pull "${ACTIVE_MODEL}"

echo "[OLLAMA] Pre-warming '${ACTIVE_MODEL}' (num_ctx=${ACTIVE_CTX})..."
docker compose "${COMPOSE_ARGS[@]}" exec -T ai_engine curl -fsS -X POST http://127.0.0.1:11434/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d "{\"model\":\"${ACTIVE_MODEL}\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply OK\"}],\"max_tokens\":4,\"options\":{\"num_ctx\":${ACTIVE_CTX}}}" >/dev/null || \
  echo "[WARN] Model warmup request returned non-zero; verify ai_engine logs."

echo "[HEALTH] Checking http://127.0.0.1:8080/api/health ..."
HEALTH_OK=false
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8080/api/health >/dev/null 2>&1; then
    HEALTH_OK=true
    break
  fi
  sleep 2
done

if [[ "${HEALTH_OK}" != "true" ]]; then
  echo "[ERROR] Health check failed. Inspect: docker compose ${COMPOSE_ARGS[*]} logs backend" >&2
  exit 1
fi

echo "======================================================================"
echo "  PLANIE v2.0 UAT STACK IS LIVE (100% Local Open-Source LLM)"
echo "  Local Health : http://127.0.0.1:8080/api/health"
echo "  Active Model : ${ACTIVE_MODEL} (num_ctx=${ACTIVE_CTX})"
echo "  Cloudflare   : $( [[ "${CF_TOKEN_SET}" == "true" ]] && echo 'Enabled (named tunnel)' || echo 'Not configured (set CLOUDFLARE_TUNNEL_TOKEN in .env)' )"
echo "----------------------------------------------------------------------"
echo "  Next Steps:"
echo "  1. Provision UAT testers (no demo passwords in production):"
echo "     docker compose ${COMPOSE_ARGS[*]} exec -T backend python -m backend.scripts.provision_uat_users --generate-batch 30 --out /tmp/uat_creds.csv"
echo "  2. Run 30-user load verification:"
echo "     python3 scripts/load_test_uat.py --url http://127.0.0.1:8080 --credentials /tmp/uat_creds.csv --users 30 --chat-concurrency 4"
echo "  3. Schedule daily backups (cron): 0 2 * * * bash ${REPO_ROOT}/scripts/backup_daily.sh"
echo "======================================================================"
