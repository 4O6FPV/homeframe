#!/usr/bin/env bash
# Nightly copy of the Homeframe data volume — the host half of NFR-10.
#
# The admin's JSON export (GET /api/backup) carries every non-secret record
# and a *list* of the media files; it needs an admin session and it does not
# carry image bytes, the secret store or the key. This does not need a session
# and takes the whole volume: store/, people/, images/, albums/, audit.jsonl,
# secrets.enc and secret.key. Together the two are a full restore; either
# alone is not.
#
# It therefore contains the encrypted secret store AND the key that opens it.
# The archive is written 0600 under a root-owned 0700 directory and must not
# leave this host unencrypted. Run by deploy/homeframe-backup.timer; install per
# docs/BACKUP-AND-RESTORE.md ("The volume copy").
#
#   homeframe-backup.sh [volume] [out-dir] [keep-days]

set -euo pipefail

# HADASH_BACKUP_* (the project's old name) still works; HOMEFRAME_* wins.

VOLUME="${1:-${HOMEFRAME_BACKUP_VOLUME:-${HADASH_BACKUP_VOLUME:-homeframe_homeframe-data}}}"
OUT="${2:-${HOMEFRAME_BACKUP_DIR:-${HADASH_BACKUP_DIR:-/var/backups/homeframe}}}"
KEEP_DAYS="${3:-${HOMEFRAME_BACKUP_KEEP_DAYS:-${HADASH_BACKUP_KEEP_DAYS:-14}}}"
STAMP="$(date +%Y-%m-%d-%H%M)"
ARCHIVE="${OUT}/homeframe-data-${STAMP}.tgz"

install -d -m 0700 "${OUT}"

# Read-only mount of the volume; tar runs inside a throwaway container so the
# host needs nothing but docker. The backend keeps running — the JSON store
# writes each record atomically (write-then-rename), so a file is never half
# written, though a multi-record change mid-archive can straddle it. That is
# what the nightly timer's quiet hour is for.
docker run --rm \
  -v "${VOLUME}:/data:ro" \
  -v "${OUT}:/out" \
  alpine:3 \
  sh -c "tar czf /out/homeframe-data-${STAMP}.tgz -C /data . && chmod 0600 /out/homeframe-data-${STAMP}.tgz"

# State the rung, not just the outcome: an archive that is tiny is an archive
# of an empty volume, and the timer would happily report success on it.
SIZE="$(stat -c %s "${ARCHIVE}")"
ENTRIES="$(tar tzf "${ARCHIVE}" | wc -l)"
if [ "${ENTRIES}" -lt 3 ]; then
  echo "homeframe-backup: ${ARCHIVE} holds ${ENTRIES} entries — wrong volume?" >&2
  exit 1
fi
echo "homeframe-backup: wrote ${ARCHIVE} (${SIZE} bytes, ${ENTRIES} entries)"

# Retention: two weeks, oldest first.
find "${OUT}" -maxdepth 1 -name 'homeframe-data-*.tgz' -mtime "+${KEEP_DAYS}" -print -delete \
  | sed 's/^/homeframe-backup: pruned /'
