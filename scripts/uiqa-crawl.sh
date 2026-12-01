#!/usr/bin/env bash
# The UI regression gate (tools/uiqa/crawl/gate.py): build the crawl page from
# the fixture house, then crawl every board of the set at its device's glass.
#
#   scripts/uiqa-crawl.sh [fast|full|webkit-phone] [OUT]
#     fast: scripts/ci.sh; full: on demand (--full), and it ends with the WebKit
#     phone checks that need no server (scripts/uiqa-webkit.sh, checks 3, 4, 6);
#     webkit-phone: the WebKit phone checks alone, all six, with the demo server
#     (CI_UIQA_SET=webkit-phone scripts/ci.sh)
#   UIQA_BOARDS=desk,phone scripts/uiqa-crawl.sh full    only those boards
#   UIQA_JOBS=4 scripts/uiqa-crawl.sh                     four boards at once (default 1)
#
# Two containers, both at reduced CPU weight and nice: node builds the page
# (frontend/vite.crawl.config.mjs), the Playwright image crawls it headless.
# Then the un-themed surface checks (ADMIN-UX-PLAN §16.4): the grid board on
# every device (boardcheck.py) and the window under two contrasting themes
# (themecheck.py: the kitchen at 16:9; the full set adds 16:10 and the phone).
# Exit status: nonzero on any failure of any of them.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
SET="${1:-fast}"
OUT="${2:-$ROOT/.uiqa-crawl}"
SHARES="${CI_CPU_SHARES:-512}"
# A CPU cap here (CI_CPUS, default 3; 0: none, as on a dedicated CI runner) and
# scripts/ci.sh's lane label, so a runner can clear what a lost run left.
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL")
NODE_IMAGE=node:22-bookworm
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy
# Safari's engine: its own script, its own image (docs/UI-SIGNOFF.md).
if [ "$SET" = webkit-phone ]; then
  exec scripts/uiqa-webkit.sh "$OUT"
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT" "$WORK/harness"

# node_modules as scripts/ci.sh keeps them (a volume when the checkout has none).
# node_modules as scripts/ci.sh installs them (its fe_deps step).
[ -d frontend/node_modules/vite ] || { echo "uiqa-crawl: no frontend/node_modules (scripts/ci.sh installs them)"; exit 2; }
# axe-core for the accessibility audit (tools/uiqa/crawl/a11y.py), mounted read-only.
[ -f frontend/node_modules/axe-core/axe.min.js ] || { echo "uiqa-crawl: no axe-core in frontend/node_modules"; exit 2; }
NM=()
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e CRAWL_OUT=/out \
  -v "$ROOT:/repo" "${NM[@]}" \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  -v "$WORK/harness:/out" -w /repo/frontend "$NODE_IMAGE" \
  nice -n 10 npx vite build --config vite.crawl.config.mjs >"$OUT/build.log" 2>&1 \
  || { tail -20 "$OUT/build.log"; exit 2; }

rc=0
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
  -e UIQA_BOARDS="${UIQA_BOARDS:-}" -e UIQA_JOBS="${UIQA_JOBS:-1}" \
  -v "$ROOT/tools:/w/tools:ro" -v "$ROOT/frontend/node_modules/axe-core:/axe:ro" \
  -v "$WORK/harness:/harness" -v "$OUT:/out" -w /w "$PW_IMAGE" \
  sh -c 'pip -q install --root-user-action=ignore playwright==1.49.1 >/dev/null 2>&1; \
         nice -n 10 python3 -m tools.uiqa.crawl.gate /harness /out --set "$0" ${UIQA_BOARDS:+--boards "$UIQA_BOARDS"}; rc=$?; \
         if [ -z "$UIQA_BOARDS" ]; then \
           nice -n 10 python3 -m tools.uiqa.crawl.boardcheck /harness /out/boardcheck --devices wall,tablet,tv,phone || rc=1; \
           if [ "$0" = full ]; then tb=kitchen,livingtab,phone; else tb=kitchen; fi; \
           nice -n 10 python3 -m tools.uiqa.crawl.themecheck /harness /out/themecheck --boards "$tb" || rc=1; \
         fi; chown -R '"$(id -u):$(id -g)"' /out /harness; exit $rc' "$SET" || rc=$?

# The full set ends in WebKit at iPhone glasses: the crawl page's checks
# (the keyboard, pinch, landscape under the notch), not the server's.
if [ "$SET" = full ] && [ -z "${UIQA_BOARDS:-}" ]; then
  UIQA_WEBKIT_SERVER=0 scripts/uiqa-webkit.sh "$OUT/webkit" 3,4,6 || rc=1
fi
exit $rc
