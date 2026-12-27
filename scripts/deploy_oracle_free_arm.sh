#!/usr/bin/env bash
set -euo pipefail

# Turnkey bootstrap for PLANIE v2.0 on Oracle Cloud Always Free ARM
# (VM.Standard.A1.Flex — 4 OCPU / 24 GB RAM / 200 GB SSD, $0/mo)
# Also works on any Ubuntu 22.04/24.04 x86_64 or arm64 CPU VM.
#
# SECURITY REMINDER:
#   - On personal/external cloud VMs without IT approval, use ANONYMIZED/SYNTHETIC data ONLY.
#   - .env is created with chmod 600 and secrets are never printed.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] Docker is not installed. Install Docker Engine + Compose v2 first." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "[ERROR] Docker Compose v2 plugin is missing." >&2
  exit 1
fi

ARCH="$(uname -m || echo unknown)"
MEM_GB="$(awk '/MemTotal/ {printf "%d", $2/1024/1024}' /proc/meminfo 2>/dev/null || echo 0)"
echo "[DETECT] Arch=${ARCH} | RAM=${MEM_GB} GB | Mode=Always-Free CPU + Fast Cache"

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
set_env_if_missing_or_placeholder "POSTGRES_DB" "planie_db"
set_env_if_missing_or_placeholder "APP_ENV" "production"
set_env_if_missing_or_placeholder "AUTH_MODE" "local"
set_env_if_missing_or_placeholder "AUTO_LOCAL_SESSION" "false"
set_env_if_missing_or_placeholder "DEMO_ACCOUNTS_ENABLED" "false"
set_env_if_missing_or_placeholder "AI_POLICY_MODE" "local_only"
set_env_if_missing_or_placeholder "LLM_PROVIDER" "local_llm"
set_env_if_missing_or_placeholder "LOCAL_LLM_BASE_URL" "http://ai_engine:11434/v1"
set_env_if_missing_or_placeholder "LOCAL_LLM_MODEL" "qwen2.5:1.5b"
set_env_if_missing_or_placeholder "LLM_NUM_CTX" "4096"
set_env_if_missing_or_placeholder "LLM_MAX_TOKENS" "280"
set_env_if_missing_or_placeholder "LOCAL_LLM_KEEP_ALIVE" "30m"
set_env_if_missing_or_placeholder "LLM_SMART_TOOL_GATING" "true"
set_env_if_missing_or_placeholder "AI_CHAT_CACHE_TTL_SECONDS" "600"
set_env_if_missing_or_placeholder "PIPELINE_STAGE_PACING_SECONDS" "0.15"
set_env_if_missing_or_placeholder "AI_MAX_CONCURRENCY" "2"
set_env_if_missing_or_placeholder "WEB_CONCURRENCY" "2"
set_env_if_missing_or_placeholder "LLM_TIMEOUT_SECONDS" "120.0"
set_env_if_missing_or_placeholder "TRUSTED_PROXY_IPS" "172.16.0.0/12,10.0.0.0/8,127.0.0.1"
chmod 600 "${ENV_FILE}"

ACTIVE_BASE_URL="$(grep -E '^LOCAL_LLM_BASE_URL=' "${ENV_FILE}" | tail -n1 | cut -d'=' -f2- || echo 'http://ai_engine:11434/v1')"
ACTIVE_MODEL="$(grep -E '^LOCAL_LLM_MODEL=' "${ENV_FILE}" | tail -n1 | cut -d'=' -f2- || echo 'qwen2.5:1.5b')"
CF_TOKEN_SET=false
if grep -qE '^CLOUDFLARE_TUNNEL_TOKEN=.+$' "${ENV_FILE}"; then
  CF_TOKEN_SET=true
fi

COMPOSE_ARGS=(-f docker-compose.prod.yml -f docker-compose.free-arm.yml)
if [[ "${CF_TOKEN_SET}" == "true" ]]; then
  COMPOSE_ARGS+=(--profile cloudflare)
  echo "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN detected -> starting cloudflared HTTP/2 named tunnel."
else
  echo "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN empty -> localhost-only (127.0.0.1:8080)."
fi

echo "[BUILD] Starting PLANIE Free-ARM stack..."
docker compose "${COMPOSE_ARGS[@]}" up -d --build

if [[ "${ACTIVE_BASE_URL}" == http://ai_engine:* ]]; then
  echo "[OLLAMA] Pulling '${ACTIVE_MODEL}' inside local ai_engine container..."
  docker compose "${COMPOSE_ARGS[@]}" exec -T ai_engine ollama pull "${ACTIVE_MODEL}"
  echo "[OLLAMA] Pre-warming '${ACTIVE_MODEL}'..."
  docker compose "${COMPOSE_ARGS[@]}" exec -T ai_engine curl -fsS -X POST http://127.0.0.1:11434/v1/chat/completions \
    -H "Content-Type: application/json" \
    -d "{\"model\":\"${ACTIVE_MODEL}\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply OK\"}],\"max_tokens\":4,\"keep_alive\":\"30m\",\"options\":{\"num_ctx\":4096}}" >/dev/null || \
    echo "[WARN] Model warmup failed; check ai_engine logs."
else
  echo "[HYBRID] LOCAL_LLM_BASE_URL points to remote GPU (${ACTIVE_BASE_URL}); skipping local pull."
fi

echo "[HEALTH] Waiting for http://127.0.0.1:8080/api/health ..."
HEALTH_OK=false
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8080/api/health >/dev/null 2>&1; then
    HEALTH_OK=true
    break
  fi
  sleep 2
done

if [[ "${HEALTH_OK}" != "true" ]]; then
  echo "[ERROR] Health check failed. Check: docker compose ${COMPOSE_ARGS[*]} logs backend" >&2
  exit 1
fi

echo "======================================================================"
echo "  PLANIE v2.0 FREE-ARM STACK IS LIVE (\$0/mo, Zero Paid AI APIs)"
echo "  Local Health : http://127.0.0.1:8080/api/health"
echo "  AI Endpoint  : ${ACTIVE_BASE_URL} (model=${ACTIVE_MODEL})"
echo "  Cloudflare   : $( [[ "${CF_TOKEN_SET}" == "true" ]] && echo 'Enabled (named tunnel)' || echo 'Not set' )"
echo "----------------------------------------------------------------------"
echo "  Tips:"
echo "  - Want smarter local CPU model on 24 GB RAM? Set LOCAL_LLM_MODEL=qwen2.5:3b in .env."
echo "  - Want ~1.5s GPU speed during an IT demo? Set LOCAL_LLM_BASE_URL to your Colab Pro tunnel URL."
echo "  - Provision testers:"
echo "    docker compose ${COMPOSE_ARGS[*]} exec -T backend python -m backend.scripts.provision_uat_users --generate-batch 30 --out /tmp/uat_creds.csv"
echo "======================================================================"
