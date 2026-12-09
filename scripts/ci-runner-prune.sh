#!/usr/bin/env bash
# Free disk on a CI runner: Docker's build cache and its unused volumes.
#
# A runner's disk fills by itself (issue 205): every image build leaves cache
# layers, and containers that are removed leave their anonymous volumes. This
# removes both, on a schedule (docs/CI.md, "Disk"), and says what it freed:
#
#   - build cache nothing has used for KEEP_HOURS (72): the Android toolchain
#     image, the add-on linter and the demo images rebuild from what is left;
#   - volumes no container uses that have no name. The named ones are the
#     runs' caches (Gradle, pip, npm, the browsers), which a run between two
#     others also "does not use": they are kept. `docker volume prune` only
#     leaves named volumes alone from Docker 23 on, so an older Docker keeps
#     its volumes and this says so.
#
# It never touches a running container, an image that has a tag, or anything
# outside Docker. Safe while a run is in a lane: what a run has open is in use.
#
#   scripts/ci-runner-prune.sh            prune, print before and after
#   scripts/ci-runner-prune.sh --dry-run  print what it would do, remove nothing
#
# Environment: CI_PRUNE_KEEP_HOURS (72).
set -euo pipefail

DRY=0
case "${1:-}" in
  --dry-run) DRY=1 ;;
  '') ;;
  *) echo "usage: ci-runner-prune.sh [--dry-run]" >&2; exit 2 ;;
esac
KEEP_HOURS="${CI_PRUNE_KEEP_HOURS:-72}"
case "$KEEP_HOURS" in ''|*[!0-9]*) echo "ci-runner-prune: CI_PRUNE_KEEP_HOURS must be a number of hours" >&2; exit 2 ;; esac

command -v docker >/dev/null || { echo "ci-runner-prune: no docker here" >&2; exit 2; }
ROOT_DIR="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null)" \
  || { echo "ci-runner-prune: docker does not answer" >&2; exit 2; }

free_gb() { df -Pk "$ROOT_DIR" 2>/dev/null | awk 'NR==2 {printf "%.1f", $4/1048576}'; }
say() { printf '%s ci-runner-prune: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

BEFORE="$(free_gb)"
say "${BEFORE:-?} GB free on Docker's disk ($ROOT_DIR)"

MAJOR="$(docker version -f '{{.Server.Version}}' 2>/dev/null | cut -d. -f1)"
case "$MAJOR" in ''|*[!0-9]*) MAJOR=0 ;; esac

if [ "$DRY" -eq 1 ]; then
  say "dry run: would remove build cache unused for ${KEEP_HOURS}h, and unused volumes without a name"
  docker system df 2>/dev/null || true
  exit 0
fi

rc=0
say "build cache unused for ${KEEP_HOURS}h:"
docker builder prune -f --filter "until=${KEEP_HOURS}h" 2>&1 | tail -n 1 || rc=1

if [ "$MAJOR" -ge 23 ]; then
  say "unused volumes without a name:"
  docker volume prune -f 2>&1 | tail -n 1 || rc=1
else
  say "volumes kept: Docker ${MAJOR} would remove the named caches too (23 or newer leaves them)"
fi

AFTER="$(free_gb)"
say "${AFTER:-?} GB free now (was ${BEFORE:-?})"
exit "$rc"
