#!/usr/bin/env sh
# Nightly SQLite hot backup helper using sqlite3 .backup / Python sqlite3 API.
set -eu

DB_PATH="${DB_PATH:-/data/db/tripmate.db}"
BACKUP_DIR="${BACKUP_DIR:-/data/backups}"
KEEP_BACKUPS="${KEEP_BACKUPS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/tripmate-${TIMESTAMP}.db"

mkdir -p "${BACKUP_DIR}"

if command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "${DB_PATH}" ".timeout 30000" ".backup '${OUT_FILE}'"
  CHECK_RESULT="$(sqlite3 "${OUT_FILE}" "PRAGMA quick_check;")"
  if [ "${CHECK_RESULT}" != "ok" ]; then
    echo "SQLite backup integrity check failed: ${CHECK_RESULT}" >&2
    rm -f "${OUT_FILE}"
    exit 1
  fi
  # Prune old snapshots beyond KEEP_BACKUPS
  if [ "${KEEP_BACKUPS}" -gt 0 ]; then
    ls -1t "${BACKUP_DIR}"/tripmate-*.db 2>/dev/null | awk "NR>${KEEP_BACKUPS}" | xargs -r rm -f --
  fi
  echo "SQLite backup created and verified: ${OUT_FILE}"
else
  exec python3 "$(dirname "$0")/backup_sqlite.py" \
    --db-path "${DB_PATH}" \
    --backup-dir "${BACKUP_DIR}" \
    --keep "${KEEP_BACKUPS}"
fi
