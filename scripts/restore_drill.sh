#!/usr/bin/env bash
set -euo pipefail

# PLANIE v2.0 — Non-Destructive Backup Restore Drill (Linux / On-Premise)
# Verifies SHA-256 checksums, restores the latest (or specified) PostgreSQL dump
# into an isolated temporary DB, compares core table row counts & Alembic revision
# against the live DB, validates uploads archive integrity, and drops the temp DB.
#
# Usage:
#   ./scripts/restore_drill.sh
#   ./scripts/restore_drill.sh --stamp 20261227T020000Z --backup-dir /mnt/backups/planie

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
STAMP=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stamp)
      STAMP="$2"
      shift 2
      ;;
    --backup-dir)
      BACKUP_DIR="$2"
      shift 2
      ;;
    --compose-file)
      COMPOSE_FILE="$2"
      shift 2
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -f "${REPO_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
fi

PG_USER="${POSTGRES_USER:-planie}"
PG_DB="${POSTGRES_DB:-planie_db}"

if [[ -z "${STAMP}" ]]; then
  LATEST_DUMP="$(find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'planie_db_*.dump' | sort | tail -n1 || true)"
  if [[ -z "${LATEST_DUMP}" ]]; then
    echo "[ERROR] No planie_db_*.dump backup files found in ${BACKUP_DIR}." >&2
    exit 1
  fi
  STAMP="$(basename "${LATEST_DUMP}" | sed -E 's/^planie_db_(.+)\.dump$/\1/')"
fi

DB_DUMP_FILE="${BACKUP_DIR}/planie_db_${STAMP}.dump"
UPLOADS_ARCHIVE="${BACKUP_DIR}/planie_uploads_${STAMP}.tar.gz"
CHECKSUM_FILE="${BACKUP_DIR}/planie_checksums_${STAMP}.sha256"

if [[ ! -f "${DB_DUMP_FILE}" ]]; then
  echo "[ERROR] Dump file not found: ${DB_DUMP_FILE}" >&2
  exit 1
fi

if [[ -f "${CHECKSUM_FILE}" ]]; then
  echo "[1/5] Verifying SHA-256 checksums (${CHECKSUM_FILE}) ..."
  (cd "${BACKUP_DIR}" && sha256sum -c "$(basename "${CHECKSUM_FILE}")")
else
  echo "[WARN] Checksum file not found (${CHECKSUM_FILE}); skipping SHA-256 verification."
fi

SAFE_STAMP="$(echo "${STAMP}" | tr -cd 'A-Za-z0-9_' | tr '[:upper:]' '[:lower:]')"
DRILL_DB="planie_restore_drill_${SAFE_STAMP}"

cleanup() {
  echo "[CLEANUP] Dropping temporary database '${DRILL_DB}'..."
  docker compose -f "${COMPOSE_FILE}" exec -T db \
    psql -U "${PG_USER}" -d postgres -c "DROP DATABASE IF EXISTS \"${DRILL_DB}\";" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[2/5] Creating isolated drill database '${DRILL_DB}' (live '${PG_DB}' untouched) ..."
docker compose -f "${COMPOSE_FILE}" exec -T db \
  psql -U "${PG_USER}" -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS \"${DRILL_DB}\";" \
  -c "CREATE DATABASE \"${DRILL_DB}\";"

echo "[3/5] Restoring dump into '${DRILL_DB}' ..."
docker compose -f "${COMPOSE_FILE}" exec -T db \
  pg_restore -U "${PG_USER}" -d "${DRILL_DB}" --no-owner --no-acl < "${DB_DUMP_FILE}"

echo "[4/5] Comparing core table counts & Alembic revision (live vs restored) ..."
for tbl in users project_runs project_tasks estimate_versions outbox_jobs pilot_feedback; do
  live_cnt="$(docker compose -f "${COMPOSE_FILE}" exec -T db psql -U "${PG_USER}" -d "${PG_DB}" -tA -c "SELECT COUNT(*) FROM ${tbl};" 2>/dev/null | xargs || echo "N/A")"
  drill_cnt="$(docker compose -f "${COMPOSE_FILE}" exec -T db psql -U "${PG_USER}" -d "${DRILL_DB}" -tA -c "SELECT COUNT(*) FROM ${tbl};" 2>/dev/null | xargs || echo "N/A")"
  echo "  Table ${tbl} -> live=${live_cnt} | restored=${drill_cnt}"
done

live_rev="$(docker compose -f "${COMPOSE_FILE}" exec -T db psql -U "${PG_USER}" -d "${PG_DB}" -tA -c "SELECT version_num FROM alembic_version LIMIT 1;" 2>/dev/null | xargs || echo "N/A")"
drill_rev="$(docker compose -f "${COMPOSE_FILE}" exec -T db psql -U "${PG_USER}" -d "${DRILL_DB}" -tA -c "SELECT version_num FROM alembic_version LIMIT 1;" 2>/dev/null | xargs || echo "N/A")"
echo "  Alembic revision -> live=${live_rev} | restored=${drill_rev}"
if [[ "${live_rev}" != "${drill_rev}" ]]; then
  echo "[WARN] Alembic revision differs between live (${live_rev}) and backup (${drill_rev})."
fi

if [[ -f "${UPLOADS_ARCHIVE}" ]]; then
  echo "[5/5] Verifying uploads archive integrity (${UPLOADS_ARCHIVE}) ..."
  tar -tzf "${UPLOADS_ARCHIVE}" >/dev/null
  echo "  [OK] Uploads archive verified."
else
  echo "[WARN] Uploads archive not found (${UPLOADS_ARCHIVE}); skipped."
fi

echo "[PASS] Restore drill succeeded for stamp ${STAMP}!"
