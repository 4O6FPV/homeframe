#!/usr/bin/env bash
# The in-browser demo (docs/DEMO.md, "In-browser demo"): build it from the
# frontend (frontend/vite.demo.config.js) and check it boots in a headless
# browser (tools/demo/smoke.py): every device's screen, the landing page's
# switches and the admin, with nothing leaving the page.
#
#   scripts/demo-site.sh [OUT]       OUT/build.log and OUT/smoke (screenshots);
#   DEMO_SITE_KEEP=DIR scripts/demo-site.sh   also keeps the built site in DIR
#
# Two containers at reduced CPU weight, as scripts/uiqa-crawl.sh: node builds,
# the Playwright image checks. Needs frontend/node_modules (scripts/ci.sh's
# npm-deps step installs them).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.demo-check}"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
NODE_IMAGE=node:22-bookworm
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy
PW_VOLUME="${HOMEFRAME_CI_PW_VOLUME:-homeframe-admincrawl-pw}"
SITE="${DEMO_SITE_KEEP:-$(mktemp -d)}"
[ -n "${DEMO_SITE_KEEP:-}" ] || trap 'rm -rf "$SITE"' EXIT
mkdir -p "$SITE" "$OUT/smoke"

[ -d frontend/node_modules/vite ] || { echo "demo-site: no frontend/node_modules (scripts/ci.sh installs them)"; exit 2; }

echo "demo-site: building"
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e DEMO_OUT=/out \
  -v "$ROOT:/repo" -v "$SITE:/out" -w /repo/frontend \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  "$NODE_IMAGE" nice -n 10 npx vite build --config vite.demo.config.js >"$OUT/build.log" 2>&1 \
  || { tail -30 "$OUT/build.log"; exit 2; }
du -sh "$SITE/demo" | sed 's/^/demo-site: built /'

echo "demo-site: smoke test"
docker volume create "$PW_VOLUME" >/dev/null
docker run --rm -v "$PW_VOLUME":/pylib alpine chown "$(id -u):$(id -g)" /pylib >/dev/null
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PW_VOLUME":/pylib "$PW_IMAGE" \
  sh -c '[ -d /pylib/playwright ] || pip -q install --target /pylib playwright==1.49.1 >/tmp/pip.log 2>&1 || { cat /tmp/pip.log; exit 3; }'
# No network at all for the check: the demo must not need one.
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network none \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$ROOT/tools/demo:/check:ro" -v "$SITE:/site:ro" -v "$OUT/smoke:/smoke" -v "$PW_VOLUME":/pylib "$PW_IMAGE" \
  nice -n 10 python3 /check/smoke.py /site /smoke
