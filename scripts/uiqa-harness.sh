#!/usr/bin/env bash
# The crawl page (frontend/vite.crawl.config.mjs) into DIR: built once per
# frontend tree, then copied from a cache.
#
#   scripts/uiqa-harness.sh DIR LOG
#
# scripts/uiqa-crawl.sh and scripts/uiqa-webkit.sh both crawl this page (the
# full set runs both), and a run that is retried builds the same tree again.
# The cache key is every file under frontend/ but node_modules and its dot
# files (the lockfile stands for node_modules), and the node image. Entries live
# in UIQA_HARNESS_CACHE (default ~/.cache/homeframe-uiqa/harness), the newest
# few kept; UIQA_HARNESS_CACHE=off builds every time. DIR gets a copy, never the
# cache itself: the gate writes into it.
#
# Environment as scripts/uiqa-crawl.sh: CI_CPU_SHARES, CI_CPUS, CI_DOCKER_LABEL.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
DIR="${1:?uiqa-harness: DIR}"
LOG="${2:?uiqa-harness: LOG}"
NODE_IMAGE=node:22-bookworm
KEEP=4
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
mkdir -p "$DIR"

build() {
  docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e CRAWL_OUT=/out \
    -v "$ROOT:/repo" \
    --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
    --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
    -v "$1:/out" -w /repo/frontend "$NODE_IMAGE" \
    nice -n 10 npx vite build --config vite.crawl.config.mjs >"$LOG" 2>&1 \
    || { tail -20 "$LOG"; return 2; }
}

CACHE="${UIQA_HARNESS_CACHE:-$HOME/.cache/homeframe-uiqa/harness}"
if [ "$CACHE" = off ]; then
  build "$DIR"
  exit
fi

KEY="$( { echo "$NODE_IMAGE"; cd frontend && find . -mindepth 1 \( -path ./node_modules -o -path './.*' \) -prune \
  -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; } | sha256sum | cut -c1-20)"
ENTRY="$CACHE/$KEY"
mkdir -p "$CACHE"
if [ -f "$ENTRY/.complete" ]; then
  cp -a "$ENTRY/." "$DIR/"
  rm -f "$DIR/.complete"
  touch "$ENTRY/.complete"
  echo "uiqa-harness: the crawl page of this tree, from the cache ($KEY)" | tee "$LOG"
  exit 0
fi
build "$DIR"
# Into the cache by rename: a run beside this one sees a whole entry or none.
TMP="$(mktemp -d "$CACHE/.new-XXXXXX")"
if cp -a "$DIR/." "$TMP/" && touch "$TMP/.complete" && mv -T "$TMP" "$ENTRY" 2>/dev/null; then
  :
else
  rm -rf "$TMP"
fi
# The newest KEEP entries stay.
ls -1t "$CACHE" 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do rm -rf "${CACHE:?}/$old"; done
exit 0
