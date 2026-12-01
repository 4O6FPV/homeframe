#!/usr/bin/env bash
# Capture the demo house for the in-browser demo (docs/DEMO.md, "In-browser
# demo"): run the real demo (the server, the mock Home Assistant and the
# seeder: demo/run.py), open every screen, a phone and the admin in a headless
# browser, and write what the server answered to frontend/demo/fixtures/.
#
#   scripts/demo-capture.sh [OUT_JSON]     default frontend/demo/fixtures/capture.json
#
# Three containers at reduced CPU weight, as scripts/admin-crawl.sh: node builds
# the runtime and the admin the server serves; python runs the demo; the
# Playwright image captures it, sharing the demo's network namespace (nothing
# listens outside the container). Needs frontend/node_modules (scripts/ci.sh
# installs them) and the backend venv volume (its pytest step), or makes its own.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/frontend/demo/fixtures/capture.json}"
SHARES="${CI_CPU_SHARES:-512}"
CPUS="${CI_CPUS:-3}"
LIMITS=(--cpu-shares="$SHARES")
[ "$CPUS" != 0 ] && LIMITS+=(--cpus="$CPUS")
NODE_IMAGE=node:22-bookworm
PY_IMAGE=python:3.12-slim
PY_VOLUME="${HOMEFRAME_DEMO_PY_VOLUME:-homeframe-demo-py312}"
PW_VOLUME="${HOMEFRAME_CI_PW_VOLUME:-homeframe-admincrawl-pw}"
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy
NAME="homeframe-democapture-$$"
WORK="$(mktemp -d)"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT

[ -d frontend/node_modules/vite ] || { echo "demo-capture: no frontend/node_modules (cd frontend && npm ci)"; exit 2; }

echo "demo-capture: building the runtime and the admin"
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$ROOT:/repo" -w /repo/frontend \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  "$NODE_IMAGE" sh -c 'nice -n 10 npm run --silent build:runtime && nice -n 10 npm run --silent build:admin' \
  >"$WORK/build.log" 2>&1 || { tail -20 "$WORK/build.log"; exit 2; }

echo "demo-capture: the demo's venv ($PY_VOLUME)"
docker volume create "$PY_VOLUME" >/dev/null
want="$(sha256sum backend/requirements.lock | cut -c1-16)"
docker run --rm "${LIMITS[@]}" -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv" "$PY_IMAGE" sh -c '
  [ "$(cat /venv/.demo-stamp 2>/dev/null)" = "$1" ] && exit 0
  { [ -x /venv/bin/python ] || python -m venv /venv; } &&
  /venv/bin/pip -q install -r /repo/backend/requirements.lock && echo "$1" > /venv/.demo-stamp' sh "$want"

echo "demo-capture: starting the demo house"
mkdir -p "$WORK/data"
docker run -d --name "$NAME" --label homelab.ephemeral=true "${LIMITS[@]}" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONPATH=/repo/backend:/repo -e PYTHONDONTWRITEBYTECODE=1 \
  -e HOMEFRAME_DATA_DIR=/data -e HOMEFRAME_PORT=8080 -e HOMEFRAME_HOST=127.0.0.1 \
  -e HOMEFRAME_LOG_LEVEL=warning -e HOMEFRAME_LOG_FORMAT=console \
  -v "$WORK/data:/data" -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv:ro" -w /repo "$PY_IMAGE" \
  nice -n 10 /venv/bin/python -m demo.run >/dev/null
for _ in $(seq 1 180); do
  docker logs "$NAME" 2>&1 | grep -q 'demo: ready' && break
  docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null | grep -q true || { docker logs --tail 30 "$NAME"; exit 2; }
  sleep 1
done
docker logs "$NAME" 2>&1 | grep -q 'demo: ready' || { echo "demo-capture: the demo never said ready"; docker logs --tail 30 "$NAME"; exit 2; }
cp "$WORK/data/demo-screens.json" "$WORK/tokens.json"

echo "demo-capture: capturing"
docker volume create "$PW_VOLUME" >/dev/null
docker run --rm -v "$PW_VOLUME":/pylib alpine chown "$(id -u):$(id -g)" /pylib >/dev/null
mkdir -p "$WORK/out"
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
  --network "container:$NAME" --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$ROOT/tools/demo:/capture:ro" -v "$WORK:/work" -v "$PW_VOLUME":/pylib "$PW_IMAGE" \
  sh -c '[ -d /pylib/playwright ] || pip -q install --target /pylib playwright==1.49.1 >/tmp/pip.log 2>&1 || { cat /tmp/pip.log; exit 3; };
         nice -n 10 python3 /capture/capture.py /work/out/capture.json /work/tokens.json'
mkdir -p "$(dirname "$OUT")"
cp "$WORK/out/capture.json" "$OUT"
echo "demo-capture: wrote $OUT"
