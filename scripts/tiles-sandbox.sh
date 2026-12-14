#!/usr/bin/env bash
# The custom tiles' sandbox, in a real browser (#42, docs/CUSTOM-TILES.md):
# frontend/e2e/custom-tiles-sandbox.spec.mjs runs hostile tiles in Chromium,
# Firefox and WebKit (frontend/playwright.tiles.config.mjs)
# against the frame document and policy the server's own code builds
# (backend/homeframe/tiles/frame.py) and the board's bridge
# (frontend/src/core/custom-tiles.js), and fails when a tile reaches the
# board's page, its cookies or storage, the network, or anything it was not
# given.
#
#   scripts/tiles-sandbox.sh [OUT]
#   PW_ARGS='-g "name lookups"' scripts/tiles-sandbox.sh    more arguments for playwright
#   PW_ARGS='--project=webkit' scripts/tiles-sandbox.sh    one engine (chromium, firefox, webkit)
#   HF_TILES_MEMORY=1 PW_ARGS='-g memory' scripts/tiles-sandbox.sh   the memory tiles, under a 3 GB limit
#
# One container at reduced CPU weight: the Playwright image of the pinned
# @playwright/test (Node, Python and the browsers; no backend, and a network
# that reaches nothing but the spec's own servers). Needs frontend/node_modules as
# scripts/ci.sh installs them. Run it on the CI runner (ci.sh `step
# tiles-sandbox`), not on a house server. Exit status: nonzero on any failed
# check. About seven minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.tiles-sandbox}"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)
# By hand only: the two tiles that take memory without end, under a limit of their own.
[ -n "${HF_TILES_MEMORY:-}" ] && LIMITS+=(--memory=3g --memory-swap=3g)
SPEC=e2e/custom-tiles-sandbox.spec.mjs
mkdir -p "$OUT"

# The image whose browsers are the ones the installed @playwright/test drives.
PW_PIN="$(sed -n 's/^ *"version": "\(.*\)",$/\1/p' frontend/node_modules/@playwright/test/package.json 2>/dev/null | head -n 1)"
[ -n "$PW_PIN" ] || { echo "tiles-sandbox: no @playwright/test in frontend/node_modules (scripts/ci.sh installs them)"; exit 2; }
PW_IMAGE="mcr.microsoft.com/playwright:v$PW_PIN-noble"

# The spec runs the server's tile code with python3, which Playwright's image
# stopped shipping in 1.66. Add it once per version, before the run cuts the network.
if ! docker run --rm "$PW_IMAGE" sh -c 'command -v python3' >/dev/null 2>&1; then
  LOCAL_IMAGE="homeframe/tiles-sandbox:$PW_PIN"
  if ! docker image inspect "$LOCAL_IMAGE" >/dev/null 2>&1; then
    printf 'FROM %s\nRUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*\n' "$PW_IMAGE" |
      docker build -q --label homelab.ephemeral=false -t "$LOCAL_IMAGE" - >/dev/null
  fi
  PW_IMAGE="$LOCAL_IMAGE"
fi

# A network of its own with no way out: the browser must believe it is online
# (offline, it makes none of the lookups and early connections the spec's
# controls need to see), and nothing it tries may leave this host.
NET="hf-tiles-sandbox-$$"
cleanup() { docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker network create --internal --label homelab.ephemeral=true "$NET" >/dev/null

rc=0
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network "$NET" \
  -e CI=1 -e PW_ARGS -e HF_TILES_MEMORY -e NO_COLOR=1 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$ROOT/frontend:/w/frontend:ro" -v "$ROOT/backend/homeframe/tiles:/w/backend/homeframe/tiles:ro" \
  -v "$OUT:/out" -w /w/frontend "$PW_IMAGE" \
  sh -c 'nice -n 10 npx playwright test --config playwright.tiles.config.mjs --output /out/results ${PW_ARGS:-} '"$SPEC"' >/out/sandbox.log 2>&1; rc=$?; \
         chown -R '"$(id -u):$(id -g)"' /out; exit $rc' || rc=$?
cat "$OUT/sandbox.log" 2>/dev/null || true
exit $rc
