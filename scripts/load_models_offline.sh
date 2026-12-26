#!/usr/bin/env bash
set -euo pipefail

# PLANIE v2.0 — Air-Gapped Ollama Model Archive Loader (Zero Internet Access)
#
# Staging machine (with internet) export example:
#   ./scripts/load_models_offline.sh --export /tmp/ollama_models_bundle.tar.gz
#
# Air-gapped Shimizu Linux server import example:
#   ./scripts/load_models_offline.sh /opt/bundles/ollama_models_bundle.tar.gz

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
VOLUME_NAME="${OLLAMA_VOLUME_NAME:-}"

usage() {
  echo "Usage:"
  echo "  Import (air-gapped): $0 <path/to/ollama_models_bundle.tar.gz>"
  echo "  Export (staging)   : $0 --export <path/to/output_bundle.tar.gz>"
  exit 1
}

if [[ $# -lt 1 ]]; then
  usage
fi

detect_volume_name() {
  if [[ -n "${VOLUME_NAME}" ]]; then
    echo "${VOLUME_NAME}"
    return
  fi
  local project_name
  project_name="$(basename "${REPO_ROOT}" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_-]//g')"
  local candidate="${project_name}_ollama_models"
  if docker volume inspect "${candidate}" >/dev/null 2>&1; then
    echo "${candidate}"
    return
  fi
  # Fall back to Compose-prefixed lookup or create explicit default
  docker volume ls --format '{{.Name}}' | grep -E '_ollama_models$' | head -n 1 || echo "${candidate}"
}

if [[ "$1" == "--export" ]]; then
  if [[ $# -ne 2 ]]; then
    usage
  fi
  OUT_ARCHIVE="$2"
  VOL="$(detect_volume_name)"
  echo "[EXPORT] Archiving Docker volume '${VOL}' -> '${OUT_ARCHIVE}' ..."
  OUT_DIR="$(cd "$(dirname "${OUT_ARCHIVE}")" && pwd)"
  OUT_BASE="$(basename "${OUT_ARCHIVE}")"
  docker run --rm \
    -v "${VOL}:/source:ro" \
    -v "${OUT_DIR}:/backup" \
    alpine:3.20 \
    tar -czf "/backup/${OUT_BASE}" -C /source .
  sha256sum "${OUT_ARCHIVE}" > "${OUT_ARCHIVE}.sha256"
  echo "[OK] Exported archive and checksum: ${OUT_ARCHIVE}"
  exit 0
fi

ARCHIVE_PATH="$1"
if [[ ! -f "${ARCHIVE_PATH}" ]]; then
  echo "[FAIL] Model archive not found: ${ARCHIVE_PATH}" >&2
  exit 1
fi

if [[ -f "${ARCHIVE_PATH}.sha256" ]]; then
  echo "[1/4] Verifying SHA-256 checksum ..."
  (cd "$(dirname "${ARCHIVE_PATH}")" && sha256sum -c "$(basename "${ARCHIVE_PATH}.sha256")")
else
  echo "[1/4] No .sha256 sidecar found; skipping checksum check."
fi

VOL="$(detect_volume_name)"
echo "[2/4] Ensuring Docker volume '${VOL}' exists ..."
docker volume create "${VOL}" >/dev/null

ARCH_DIR="$(cd "$(dirname "${ARCHIVE_PATH}")" && pwd)"
ARCH_BASE="$(basename "${ARCHIVE_PATH}")"
echo "[3/4] Importing '${ARCHIVE_PATH}' into volume '${VOL}' (offline) ..."
docker run --rm \
  -v "${VOL}:/target" \
  -v "${ARCH_DIR}:/backup:ro" \
  alpine:3.20 \
  sh -c "tar -xzf \"/backup/${ARCH_BASE}\" -C /target"

echo "[4/4] Verifying imported models in ai_engine container (if running) ..."
if docker compose -f "${COMPOSE_FILE}" ps --status running ai_engine 2>/dev/null | grep -q ai_engine; then
  docker compose -f "${COMPOSE_FILE}" exec -T ai_engine ollama list
else
  echo "  -> INFO: ai_engine container is not running yet. Start with: docker compose -f ${COMPOSE_FILE} up -d"
fi

echo "[OK] Offline Ollama models loaded into volume '${VOL}'."
