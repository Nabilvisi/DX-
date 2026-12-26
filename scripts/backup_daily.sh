#!/usr/bin/env bash
set -euo pipefail

# PLANIE v2.0 — Automated Daily Backup (PostgreSQL 16 + Uploaded Files)
# Retains backups for 30 days by default.
# Usage:
#   ./scripts/backup_daily.sh
#   BACKUP_DIR=/mnt/backups/planie RETENTION_DAYS=30 COMPOSE_FILE=docker-compose.prod.yml ./scripts/backup_daily.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

mkdir -p "${BACKUP_DIR}"

if [[ -f "${REPO_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
fi

PG_USER="${POSTGRES_USER:-planie}"
PG_DB="${POSTGRES_DB:-planie_db}"

DB_DUMP_FILE="${BACKUP_DIR}/planie_db_${STAMP}.dump"
UPLOADS_ARCHIVE="${BACKUP_DIR}/planie_uploads_${STAMP}.tar.gz"
CHECKSUM_FILE="${BACKUP_DIR}/planie_checksums_${STAMP}.sha256"

echo "[1/4] Creating PostgreSQL custom-format dump (${DB_DUMP_FILE}) ..."
docker compose -f "${COMPOSE_FILE}" exec -T db \
  pg_dump -U "${PG_USER}" -Fc -d "${PG_DB}" > "${DB_DUMP_FILE}"

echo "[2/4] Archiving uploaded files (${UPLOADS_ARCHIVE}) ..."
docker compose -f "${COMPOSE_FILE}" exec -T backend \
  tar -czf - -C /app/backend uploads > "${UPLOADS_ARCHIVE}"

echo "[3/4] Writing SHA-256 checksums (${CHECKSUM_FILE}) ..."
sha256sum "${DB_DUMP_FILE}" "${UPLOADS_ARCHIVE}" > "${CHECKSUM_FILE}"

echo "[4/4] Applying ${RETENTION_DAYS}-day retention cleanup in ${BACKUP_DIR} ..."
find "${BACKUP_DIR}" -maxdepth 1 -type f \
  \( -name "planie_db_*.dump" -o -name "planie_uploads_*.tar.gz" -o -name "planie_checksums_*.sha256" \) \
  -mtime "+${RETENTION_DAYS}" -print -delete

echo "[OK] Daily backup completed at ${STAMP}:"
ls -lh "${DB_DUMP_FILE}" "${UPLOADS_ARCHIVE}" "${CHECKSUM_FILE}"
