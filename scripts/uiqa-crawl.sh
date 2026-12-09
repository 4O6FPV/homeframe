#!/usr/bin/env bash
# The UI regression gate (tools/uiqa/crawl/gate.py): build the crawl page from
# the fixture house, then crawl every board of the set at its device's glass.
#
#   scripts/uiqa-crawl.sh [fast|full|rtl|webkit-phone] [OUT]
#     fast: scripts/ci.sh; full: on demand (--full), and it ends with the WebKit
#     phone checks that need no server (scripts/uiqa-webkit.sh, checks 3, 4, 6);
#     webkit-phone: the WebKit phone checks alone, all six, with the demo server
#     (CI_UIQA_SET=webkit-phone scripts/ci.sh)
#   UIQA_BOARDS=desk,phone scripts/uiqa-crawl.sh full    only those boards
#   UIQA_ONLY=kitchen@larger-text,phone@* scripts/uiqa-crawl.sh   only those jobs, by their report
#     names (scripts/ci.sh --crawl-only); no board check, theme check or WebKit then
#   UIQA_FIRST=kitchen@larger-text scripts/uiqa-crawl.sh  those jobs first, the rest only when they
#     are green (scripts/ci.sh: the jobs red in the last crawl)
#   UIQA_JOBS=4 scripts/uiqa-crawl.sh                     four board states at once (default 1)
#   UIQA_JOBS=auto UIQA_MAX_JOBS=6 scripts/uiqa-crawl.sh  as many as the host has room for, up to 6
#     (tools/uiqa/crawl/capacity.py); UIQA_STATE_DIR (a directory every crawl on
#     the host shares) adds the runner-wide browser slots and the jobs' last timings
#
# Two containers, both at reduced CPU weight and nice: node builds the page
# (frontend/vite.crawl.config.mjs; scripts/uiqa-harness.sh, which caches it per
# tree), the crawl image (the Playwright image with its Python package baked in,
# built here once per pin) crawls it headless.
# Then the un-themed surface checks (ADMIN-UX-PLAN §16.4): the grid board on
# every device (boardcheck.py) and the window under two contrasting themes
# (themecheck.py: the kitchen at 16:9; the full set adds 16:10 and the phone).
# With more than one job they run beside the gate, not after it (they judge
# colors, not timings; the themecheck alone was a four-minute tail).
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
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
PW_PIN=1.49.1
PW_BASE=mcr.microsoft.com/playwright/python:v$PW_PIN-jammy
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
CI_CPUS="${CI_CPUS:-3}" scripts/uiqa-harness.sh "$WORK/harness" "$OUT/build.log" || exit 2

# The Playwright image ships its browsers but not the Python package: it was
# pip-installed at every crawl's start (3-4 s, and a download). Baked into a
# local image once per pin and recipe; if that build fails, the old way.
RECIPE="FROM $PW_BASE
RUN pip install --no-cache-dir --root-user-action=ignore playwright==$PW_PIN"
CRAWL_IMAGE="homeframe-uiqa-crawl:pw$PW_PIN-$(printf '%s' "$RECIPE" | sha256sum | cut -c1-8)"
PIP=""
if ! docker image inspect "$CRAWL_IMAGE" >/dev/null 2>&1; then
  mkdir -p "$HOME/.cache/homeframe-uiqa"
  (
    flock 9
    docker image inspect "$CRAWL_IMAGE" >/dev/null 2>&1 && exit 0
    echo "uiqa-crawl: building $CRAWL_IMAGE (once per Playwright pin)"
    printf '%s\n' "$RECIPE" | nice -n 10 docker build -q -t "$CRAWL_IMAGE" - >"$OUT/image-build.log" 2>&1 || exit 1
    # Older recipes' images go (one in use by a running crawl stays).
    docker images --format '{{.Repository}}:{{.Tag}}' 'homeframe-uiqa-crawl' | { grep -vxF "$CRAWL_IMAGE" || true; } \
      | xargs -r docker rmi >/dev/null 2>&1 || true
  ) 9>"$HOME/.cache/homeframe-uiqa/image.lock" || { echo "uiqa-crawl: could not build $CRAWL_IMAGE: pip at start"; tail -5 "$OUT/image-build.log"; }
fi
if ! docker image inspect "$CRAWL_IMAGE" >/dev/null 2>&1; then
  CRAWL_IMAGE="$PW_BASE"
  PIP="pip -q install --root-user-action=ignore playwright==$PW_PIN >/dev/null 2>&1; "
fi

# The runner-wide state every lane's crawl shares: browser slots and timings.
STATE_ARGS=()
if [ -n "${UIQA_STATE_DIR:-}" ]; then
  mkdir -p "$UIQA_STATE_DIR/slots"
  STATE_ARGS=(-v "$UIQA_STATE_DIR:/uiqa-state" -e UIQA_SLOTS_DIR=/uiqa-state/slots
              -e UIQA_TIMINGS="/uiqa-state/timings-$SET.json")
fi

rc=0
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
  -e UIQA_BOARDS="${UIQA_BOARDS:-}" -e UIQA_ONLY="${UIQA_ONLY:-}" -e UIQA_FIRST="${UIQA_FIRST:-}" -e UIQA_JOBS="${UIQA_JOBS:-1}" -e UIQA_MAX_JOBS="${UIQA_MAX_JOBS:-}" \
  -e UIQA_HOST_SLOTS="${UIQA_HOST_SLOTS:-}" "${STATE_ARGS[@]}" \
  -v "$ROOT/tools:/w/tools:ro" -v "$ROOT/frontend/node_modules/axe-core:/axe:ro" \
  -v "$WORK/harness:/harness" -v "$OUT:/out" -w /w "$CRAWL_IMAGE" \
  sh -c "$PIP"'\
         side() { r=0; \
           nice -n 10 python3 -m tools.uiqa.crawl.boardcheck /harness /out/boardcheck --devices wall,tablet,tv,phone || r=1; \
           if [ "$0" = full ]; then tb=kitchen,livingtab,phone; else tb=kitchen; fi; \
           nice -n 10 python3 -m tools.uiqa.crawl.themecheck /harness /out/themecheck --boards "$tb" || r=1; return $r; }; \
         rc=0; sp=""; \
         if [ -z "$UIQA_BOARDS$UIQA_ONLY" ] && [ "$UIQA_JOBS" != 1 ]; then side >/out/side.log 2>&1 & sp=$!; fi; \
         nice -n 10 python3 -m tools.uiqa.crawl.gate /harness /out --set "$0" ${UIQA_BOARDS:+--boards "$UIQA_BOARDS"} || rc=1; \
         if [ -n "$sp" ]; then wait $sp || rc=1; cat /out/side.log; \
         elif [ -z "$UIQA_BOARDS$UIQA_ONLY" ]; then side || rc=1; fi; \
         chown -R '"$(id -u):$(id -g)"' /out /harness; \
         if [ -d /uiqa-state ]; then chown -R '"$(id -u):$(id -g)"' /uiqa-state 2>/dev/null; fi; exit $rc' "$SET" || rc=$?

# The full set ends in WebKit at iPhone glasses: the crawl page's checks
# (the keyboard, pinch, landscape under the notch), not the server's.
if [ "$SET" = full ] && [ -z "${UIQA_BOARDS:-}${UIQA_ONLY:-}" ]; then
  UIQA_WEBKIT_SERVER=0 scripts/uiqa-webkit.sh "$OUT/webkit" 3,4,6 || rc=1
fi
exit $rc
