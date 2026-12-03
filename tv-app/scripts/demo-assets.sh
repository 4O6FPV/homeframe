#!/usr/bin/env bash
# The demo house both apps bundle for "Try a demo house" (docs/DEMO.md, "In the apps"),
# made at build time from the in-browser demo's fixtures, so the apps' demo and the web
# demo are one house and cannot drift. Into tv-app/demo-assets/ (never committed), which
# the Gradle builds take as assets; a release build refuses to go without it.
#
#   tv-app/scripts/demo-assets.sh [tv|tablet|all]     (default: all)
#
# tv:     demo-assets/tv/demo/house.json (tools/demo/app_house.py, from
#         frontend/demo/fixtures/capture.json) and the album's pictures
#         (backend/homeframe/pictures/samples). Needs python3 only.
# tablet: demo-assets/tablet/demo/ (the board page, its code, pictures and the capture),
#         built by frontend/vite.demo.config.js with DEMO_ONLY=app. Needs
#         frontend/node_modules (npm ci); node runs in the node:22 container, or the
#         node on PATH with DEMO_NODE=local (the release workflow).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
OUT="$ROOT/tv-app/demo-assets"
WHAT="${1:-all}"
case "$WHAT" in tv|tablet|all) ;; *) echo "usage: $0 [tv|tablet|all]" >&2; exit 2 ;; esac

if [ "$WHAT" != tablet ]; then
  rm -rf "$OUT/tv"
  mkdir -p "$OUT/tv/demo/pictures"
  python3 -I tools/demo/app_house.py frontend/demo/fixtures/capture.json "$OUT/tv/demo/house.json"
  cp backend/homeframe/pictures/samples/*.jpg "$OUT/tv/demo/pictures/"
  echo "demo-assets: tv $(du -sh "$OUT/tv" | cut -f1)"
fi

if [ "$WHAT" != tv ]; then
  [ -d frontend/node_modules/vite ] || { echo "demo-assets: no frontend/node_modules (cd frontend && npm ci)" >&2; exit 2; }
  rm -rf "$OUT/tablet"
  mkdir -p "$OUT/tablet"
  if [ "${DEMO_NODE:-docker}" = local ]; then
    (cd frontend && DEMO_ONLY=app DEMO_OUT="$OUT/tablet" npx vite build --config vite.demo.config.js)
  else
    LIMITS=(--cpu-shares="${CI_CPU_SHARES:-512}")
    [ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
    [ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
    docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e DEMO_ONLY=app -e DEMO_OUT=/out \
      -v "$ROOT:/repo" -v "$OUT/tablet:/out" -w /repo/frontend \
      --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
      --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
      node:22-bookworm nice -n 10 npx vite build --config vite.demo.config.js
  fi
  [ -f "$OUT/tablet/demo/app/index.html" ] || { echo "demo-assets: the board page was not built" >&2; exit 1; }
  echo "demo-assets: tablet $(du -sh "$OUT/tablet" | cut -f1)"
fi
