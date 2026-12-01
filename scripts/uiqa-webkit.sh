#!/usr/bin/env bash
# The sign-off's "real phone" checks in WebKit, Safari's engine, at iPhone
# glasses (tools/uiqa/crawl/webkit_phone.py; docs/UI-SIGNOFF.md says what each
# proves and what is still left for a real iPhone).
#
#   scripts/uiqa-webkit.sh [OUT] [CHECKS]     CHECKS: 1,2,3,4,5,6 (default all)
#   UIQA_WEBKIT_SERVER=0 scripts/uiqa-webkit.sh   the crawl page's checks only (3, 4, 6)
#
# Three containers, at reduced CPU weight: node builds the crawl page (as
# scripts/uiqa-crawl.sh does), the demo image (deploy/Dockerfile --target demo:
# the server, the demo house's mock Home Assistant, its public phone account)
# runs for checks 1, 2, 4 and 5, and the Playwright image drives WebKit against
# both, sharing the demo container's network so the server is 127.0.0.1.
# Run it on the CI runner, not on a house server. Exit status: nonzero on any
# failed check.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.uiqa-webkit}"
CHECKS="${2:-1,2,3,4,5,6}"
SERVER="${UIQA_WEBKIT_SERVER:-1}"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL")
NODE_IMAGE=node:22-bookworm
# WebKit 26. The crawl's v1.49 image has WebKit 18.2, whose renderer crashed on
# the real runtime under is_mobile (2026-12-01); its Chromium crawl stays on it.
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.62.0-noble
DEMO_IMAGE=homeframe-demo:uiqa
DEMO="hf-uiqa-demo-$$"
WORK="$(mktemp -d)"
cleanup() { docker rm -f "$DEMO" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT
mkdir -p "$OUT" "$WORK/harness"

[ -d frontend/node_modules/vite ] || { echo "uiqa-webkit: no frontend/node_modules (scripts/ci.sh installs them)"; exit 2; }
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e CRAWL_OUT=/out \
  -v "$ROOT:/repo" \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  -v "$WORK/harness:/out" -w /repo/frontend "$NODE_IMAGE" \
  nice -n 10 npx vite build --config vite.crawl.config.mjs >"$OUT/build.log" 2>&1 \
  || { tail -20 "$OUT/build.log"; exit 2; }

NET=()
ARGS=(--harness /harness)
if [ "$SERVER" != 0 ]; then
  nice -n 10 docker build -q --target demo -f deploy/Dockerfile -t "$DEMO_IMAGE" . >"$OUT/demo-build.log" 2>&1 \
    || { tail -20 "$OUT/demo-build.log"; exit 2; }
  docker run -d --name "$DEMO" --label homelab.ephemeral=true "${LIMITS[@]}" "$DEMO_IMAGE" >/dev/null
  for _ in $(seq 1 90); do
    docker logs "$DEMO" 2>&1 | grep -q '^demo: ready' && break
    sleep 1
  done
  docker logs "$DEMO" 2>&1 | grep -q '^demo: ready' || { docker logs "$DEMO" 2>&1 | tail -20; echo "uiqa-webkit: the demo did not start"; exit 2; }
  NET=(--network "container:$DEMO")
  ARGS+=(--server http://127.0.0.1:8080)
fi

docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host "${NET[@]}" \
  -v "$ROOT/tools:/w/tools:ro" -v "$WORK/harness:/harness" -v "$OUT:/out" -w /w "$PW_IMAGE" \
  sh -c 'pip -q install --break-system-packages --root-user-action=ignore playwright==1.62.0 >/dev/null 2>&1; \
         nice -n 10 python3 -m tools.uiqa.crawl.webkit_phone /out "$@" --checks "$0"; rc=$?; \
         chown -R '"$(id -u):$(id -g)"' /out /harness; exit $rc' "$CHECKS" "${ARGS[@]}"
