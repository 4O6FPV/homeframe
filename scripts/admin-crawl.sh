#!/usr/bin/env bash
# The admin crawl (tools/admincrawl, ADMIN-UX-PLAN §14.1): a real backend with
# the repo's mock Home Assistant, the built admin, and a headless browser over
# every admin route, first on a fresh install and then on a seeded demo house
# (and that house again in Arabic, right to left); then, on a server of its
# own, a newcomer's first run against a realistic house.
#
#   scripts/admin-crawl.sh [OUT] [--update-baseline]
#
# Three containers, all at reduced CPU weight: node builds the admin and the
# runtime; a Python container runs mock HA + the server + the demo house's
# heartbeats; the Playwright image crawls, sharing that container's network
# namespace (no network is created, nothing listens outside the container).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.admin-crawl}"
UPDATE="${2:-}"
SHARES="${CI_CPU_SHARES:-512}"
CPUS="${CI_CPUS:-3}"
# A CPU cap here (0: none, as on a dedicated CI runner) and scripts/ci.sh's lane label.
LIMITS=(--cpu-shares="$SHARES")
[ "$CPUS" != 0 ] && LIMITS+=(--cpus="$CPUS")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
NODE_IMAGE=node:22-bookworm
PY_IMAGE=python:3.12-slim
PY_VOLUME="${HOMEFRAME_CI_PY_VOLUME:-homeframe-ci-py312-xdist}"
PW_VOLUME="${HOMEFRAME_CI_PW_VOLUME:-homeframe-admincrawl-pw}"
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy
NAME="homeframe-admincrawl-$$"
mkdir -p "$OUT"

[ -d frontend/node_modules/vite ] || { echo "admin-crawl: no frontend/node_modules (scripts/ci.sh installs them)"; exit 2; }
# axe-core for the accessibility audit (tools/uiqa/crawl/a11y.py), mounted read-only.
[ -f frontend/node_modules/axe-core/axe.min.js ] || { echo "admin-crawl: no axe-core in frontend/node_modules"; exit 2; }
# The venv must be the one the lockfile wants (scripts/ci.sh's pytest step stamps it).
want="${HOMEFRAME_CI_PY_STAMP:-$({ cat backend/requirements.lock; echo "pytest>=8.3 pytest-asyncio>=0.24 httpx aiohttp pytest-xdist>=3.6 setuptools>=68 mcp==1.30.0"; } | sha256sum | cut -c1-16)}"
have="$(docker run --rm -v "$PY_VOLUME:/venv:ro" alpine cat /venv/.ci-stamp 2>/dev/null || true)"
[ "$have" = "$want" ] || { echo "admin-crawl: the $PY_VOLUME venv is not current (run scripts/ci.sh's backend step first)"; exit 2; }

echo "admin-crawl: building the admin and the runtime"
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$ROOT:/repo" -w /repo/frontend \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  "$NODE_IMAGE" sh -c 'nice -n 10 npm run --silent build:runtime && nice -n 10 npm run --silent build:admin' \
  >"$OUT/build.log" 2>&1 || { tail -20 "$OUT/build.log"; exit 2; }

FIRST="$NAME-first"
cleanup() { docker rm -f "$NAME" "$FIRST" "$NAME-solo" >/dev/null 2>&1 || true; }
trap cleanup EXIT

# A server and its fake houses, from the source tree, data on a tmpfs: the
# small house on 8123 (fresh, seeded) and, for the first-run crawl's own
# server, the realistic house on 8124.
server() {
  docker run -d --name "$1" --label homelab.ephemeral=true "${LIMITS[@]}" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONPATH=/repo/backend -e PYTHONDONTWRITEBYTECODE=1 \
    -e HOMEFRAME_DATA_DIR=/data -e HOMEFRAME_PORT=8080 -e HOMEFRAME_HOST=127.0.0.1 \
    -e HOMEFRAME_LOG_LEVEL=warning -e HOMEFRAME_LOG_FORMAT=console \
    -e HOMEFRAME_GALLERY_URL=http://127.0.0.1:8125/gallery/ \
    --tmpfs /data:uid="$(id -u)",gid="$(id -g)" \
    -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv:ro" -w /repo/backend "$PY_IMAGE" sh -c '
      /venv/bin/python -u /repo/tools/admincrawl/mockha.py /repo/backend default 8123 >/tmp/mockha.log 2>&1 &
      /venv/bin/python -u /repo/tools/admincrawl/mockha.py /repo/backend house 8124 >/tmp/mockha-house.log 2>&1 &
      # The community gallery as the docs site publishes it, built from gallery/ here.
      /venv/bin/python /repo/tools/gallery/gallery_index.py build /repo/gallery /tmp/gallery-site/gallery >/tmp/gallery.log 2>&1 \
        && /venv/bin/python -m http.server 8125 --bind 127.0.0.1 --directory /tmp/gallery-site >>/tmp/gallery.log 2>&1 &
      exec nice -n 10 /venv/bin/python -m homeframe' >/dev/null
}
server "$NAME"

house() { docker exec "$NAME" /venv/bin/python /repo/tools/admincrawl/house.py "$@"; }
crawl() { crawl_on "$NAME" "$@"; }
crawl_on() {
  local on="$1"; shift
  docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
    --network "container:$on" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ROOT/tools/admincrawl:/crawl" -v "$OUT:/out" -v "$PW_VOLUME":/pylib \
    -v "$ROOT/tools/uiqa/crawl/a11y.py:/a11y/uiqa_a11y.py:ro" -v "$ROOT/frontend/node_modules/axe-core:/axe:ro" "$PW_IMAGE" \
    sh -c '[ -d /pylib/playwright ] || pip -q install --target /pylib playwright==1.49.1 >/tmp/pip.log 2>&1 || { cat /tmp/pip.log; exit 3; };
           nice -n 10 python3 /crawl/crawl.py "$@"' sh "$@"
}

docker volume create "$PW_VOLUME" >/dev/null
docker run --rm -v "$PW_VOLUME":/pylib alpine chown "$(id -u):$(id -g)" /pylib >/dev/null

rc=0
house fresh
crawl fresh /out ${UPDATE:+"$UPDATE"} || rc=1
house standalone
crawl standalone /out ${UPDATE:+"$UPDATE"} || rc=1
house seeded
docker exec -d "$NAME" /venv/bin/python /repo/tools/admincrawl/house.py heartbeat
crawl seeded /out ${UPDATE:+"$UPDATE"} || rc=1
# The same house speaking Arabic: every route again, right to left.
house rtl
crawl seeded-rtl /out ${UPDATE:+"$UPDATE"} || rc=1
# The first run on a server of its own: a newcomer's house, nothing set up yet.
docker rm -f "$NAME" >/dev/null 2>&1 || true
server "$FIRST"
docker exec "$FIRST" /venv/bin/python /repo/tools/admincrawl/house.py firstrun
crawl_on "$FIRST" firstrun /out ${UPDATE:+"$UPDATE"} || rc=1
# And with no Home Assistant at all (docs/STANDALONE.md), on a server of its own.
docker rm -f "$FIRST" >/dev/null 2>&1 || true
SOLO="$NAME-solo"
server "$SOLO"
docker exec "$SOLO" /venv/bin/python /repo/tools/admincrawl/house.py firstrun-solo
crawl_on "$SOLO" firstrun-solo /out ${UPDATE:+"$UPDATE"} || rc=1
[ "$rc" -eq 0 ] && echo "admin-crawl: green" || { echo "admin-crawl: red"; docker logs --tail 30 "$SOLO" 2>&1 | sed 's/^/  server| /'; }
exit "$rc"
