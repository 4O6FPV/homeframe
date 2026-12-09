#!/usr/bin/env bash
# Capture the demo house for the in-browser demo (docs/DEMO.md, "In-browser
# demo"): run the real demo (the server, the mock Home Assistant and the
# seeder: demo/run.py), open every screen, a phone and the admin in a headless
# browser, and write what the server answered (tools/demo/capture.py).
#
#   scripts/demo-capture.sh                 into frontend/demo/fixtures/: capture.json, eink/*.png
#   scripts/demo-capture.sh --out DIR       into DIR instead (tools/demo/drift.py compares the two)
#
# Where it runs, as scripts/ci.sh (docs/CI.md, "Runner"):
#   CI_RUNNER=user@host   on that host (an error if it cannot be reached)
#   CI_RUNNER=local       here, capped at CI_CPUS cores (3; 0 lifts it)
#   (unset)               the host in ~/.config/homeframe-ci/runner when it answers, else here
# On a runner it gets the tree (tracked and untracked files, no .git) in its own
# directory, ~/ci/capture (never a ci.sh lane), runs there, and the files come
# back here. One capture per runner at a time (a lock in the CI state dir here).
#
# Three containers at reduced CPU weight, as scripts/admin-crawl.sh: node builds
# the runtime and the admin the server serves (and installs frontend/node_modules
# when the lockfile moved); python runs the demo; the Playwright image captures
# it, sharing the demo's network namespace (nothing listens outside the
# container). Environment: CI_CPU_SHARES (512), CI_CPUS, CI_DOCKER_LABEL,
# HOMEFRAME_DEMO_PY_VOLUME, HOMEFRAME_CI_PW_VOLUME, HOMEFRAME_CI_STATE.
#
# The demo runs on a set clock (demo/clock.py): HOMEFRAME_DEMO_NOW, a Tuesday at
# 09:00 in the demo house's zone (America/New_York, the mock's) unless set, so
# the brief, the calendar, the countdowns and the greeting answer the same at
# any hour and the drift check compares shapes, not times of day. The browser
# demo moves the capture to the visitor's now (frontend/demo/shim/time.js); the
# day is near the capture's so the seasons it lists stay true for a while.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
DEMO_NOW="${HOMEFRAME_DEMO_NOW:-2026-12-01T09:00:00-05:00}"
# time-machine moves the demo's clock (demo/clock.py); the capture's venv only.
TIME_MACHINE="time-machine==2.16.0"
OUTDIR="$ROOT/frontend/demo/fixtures"
while [ $# -gt 0 ]; do
  case "$1" in
    --out) shift; OUTDIR="${1:?--out needs a directory}" ;;
    --out=*) OUTDIR="${1#--out=}" ;;
    -h|--help) sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "demo-capture: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done
mkdir -p "$OUTDIR"
OUTDIR="$(cd "$OUTDIR" && pwd)"
# A capture into the committed fixtures says which tree it was captured from
# ($STATE/captured, scripts/ci_reuse.py capture-stamp): ci.sh's demo drift step
# does not capture that same tree a second time (docs/CI.md, "Demo drift").
stamp_capture() {
  [ "$OUTDIR" = "$ROOT/frontend/demo/fixtures" ] && [ -e "$ROOT/.git" ] || return 0
  python3 "$ROOT/scripts/ci_reuse.py" capture-stamp --state "${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}" \
    --clock "${HOMEFRAME_DEMO_NOW:-}" | sed 's/^/demo-capture: /' || true
}

# --- where it runs ------------------------------------------------------------
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
runner_ok() { ssh "${SSH_OPTS[@]}" "$1" 'docker info >/dev/null 2>&1 && command -v rsync >/dev/null && command -v python3 >/dev/null' 2>/dev/null; }
RUNNER=""
case "${CI_RUNNER:-}" in
  local) ;;
  "")
    conf="$(sed -n '/^[^#[:space:]][^=]*$/{p;q}' "${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}" 2>/dev/null || true)"
    if [ -n "$conf" ]; then
      if runner_ok "$conf"; then RUNNER="$conf"
      else echo "demo-capture: the runner $conf does not answer: running here (CPU cap ${CI_CPUS:-3})"; fi
    fi ;;
  *)
    runner_ok "$CI_RUNNER" || { echo "demo-capture: CI_RUNNER=$CI_RUNNER does not answer (ssh, docker, rsync, python3)" >&2; exit 2; }
    RUNNER="$CI_RUNNER" ;;
esac

if [ -n "$RUNNER" ]; then
  STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
  mkdir -p "$STATE"
  exec 9>"$STATE/capture-$(printf '%s' "$RUNNER" | tr -c 'A-Za-z0-9.' '_').lock"
  flock -n 9 || { echo "demo-capture: another capture is running on $RUNNER; waiting for it"; flock 9; }
  RDIR="ci/capture"     # relative to the runner user's home; never a ci.sh lane
  LIST="$(mktemp)"; trap 'rm -f "$LIST"' EXIT
  git ls-files -z -co --exclude-standard \
    | python3 -c 'import os,sys; sys.stdout.buffer.write(b"".join(p+b"\0" for p in sys.stdin.buffer.read().split(b"\0") if p and os.path.lexists(p)))' > "$LIST"
  echo "demo-capture: on ${RUNNER#*@} (~/$RDIR)"
  ssh "${SSH_OPTS[@]}" "$RUNNER" "mkdir -p $RDIR/repo && rm -rf $RDIR/out"
  rsync -a -0 --files-from="$LIST" --ignore-missing-args -e "ssh ${SSH_OPTS[*]}" ./ "$RUNNER:$RDIR/repo/"
  rsync -a -e "ssh ${SSH_OPTS[*]}" "$LIST" "$RUNNER:$RDIR/files.list"
  # The runner's tree is exactly this one: drop what the list does not have (a
  # file another branch had), keeping node_modules and the build caches.
  ssh "${SSH_OPTS[@]}" "$RUNNER" "python3 - \$HOME/$RDIR/repo \$HOME/$RDIR/files.list" <<'PY'
import os, sys
root, listing = os.fsencode(sys.argv[1]), sys.argv[2]
with open(listing, "rb") as fh:
    keep = {p for p in fh.read().split(b"\0") if p}
PROTECT = {b"node_modules", b"__pycache__"}
for d, dirs, files in os.walk(root, topdown=True):
    rel = os.path.relpath(d, root)
    dirs[:] = [n for n in dirs if n not in PROTECT and not os.path.islink(os.path.join(d, n))]
    for name in files:
        if os.path.normpath(os.path.join(rel, name)) not in keep:
            os.unlink(os.path.join(d, name))
PY
  ssh "${SSH_OPTS[@]}" "$RUNNER" \
    "cd $RDIR/repo && HOMEFRAME_DEMO_NOW='$DEMO_NOW' CI_RUNNER=local CI_CPUS=${CI_CPUS:-0} CI_CPU_SHARES=${CI_CPU_SHARES:-512} bash scripts/demo-capture.sh --out \$HOME/$RDIR/out"
  rm -rf "$OUTDIR/eink"
  rsync -a -e "ssh ${SSH_OPTS[*]}" "$RUNNER:$RDIR/out/" "$OUTDIR/"
  echo "demo-capture: wrote $OUTDIR/capture.json and $OUTDIR/eink/"
  stamp_capture
  exit 0
fi

# --- here -----------------------------------------------------------------------
SHARES="${CI_CPU_SHARES:-512}"
CPUS="${CI_CPUS:-3}"
LIMITS=(--cpu-shares="$SHARES")
[ "$CPUS" != 0 ] && LIMITS+=(--cpus="$CPUS")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)   # --init: a stopped run's TERM reaches the step
NODE_IMAGE=node:22-bookworm
PY_IMAGE=python:3.12-slim
PY_VOLUME="${HOMEFRAME_DEMO_PY_VOLUME:-homeframe-demo-py312}"
PW_VOLUME="${HOMEFRAME_CI_PW_VOLUME:-homeframe-admincrawl-pw}"
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy
NAME="homeframe-democapture-$$"
WORK="$(mktemp -d)"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT
node_run() {
  docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ROOT:/repo" -w /repo/frontend \
    --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
    --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
    "$NODE_IMAGE" "$@"
}

# node_modules/.ci-stamp: the lockfile hash of the last install (scripts/ci.sh fe_deps).
want="$(sha256sum frontend/package-lock.json | cut -c1-16)"
if [ -d frontend/node_modules/vite ] && [ ! -f frontend/node_modules/.ci-stamp ]; then
  echo "$want" > frontend/node_modules/.ci-stamp   # an install made by hand: trust it once
fi
if [ "$(cat frontend/node_modules/.ci-stamp 2>/dev/null)" != "$want" ]; then
  echo "demo-capture: npm ci (the lockfile changed, or no node_modules)"
  docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:/repo" -w /repo/frontend \
    "$NODE_IMAGE" sh -c 'nice -n 10 npm ci --no-audit --no-fund --loglevel=error' >"$WORK/npm.log" 2>&1 \
    || { tail -20 "$WORK/npm.log"; exit 2; }
  echo "$want" > frontend/node_modules/.ci-stamp
fi

echo "demo-capture: building the runtime and the admin"
node_run sh -c 'nice -n 10 npm run --silent build:runtime && nice -n 10 npm run --silent build:admin' \
  >"$WORK/build.log" 2>&1 || { tail -20 "$WORK/build.log"; exit 2; }

echo "demo-capture: the demo's venv ($PY_VOLUME)"
docker volume create "$PY_VOLUME" >/dev/null
want="$( { cat backend/requirements.lock; echo "$TIME_MACHINE"; } | sha256sum | cut -c1-16)"
docker run --rm "${LIMITS[@]}" -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv" "$PY_IMAGE" sh -c '
  [ "$(cat /venv/.demo-stamp 2>/dev/null)" = "$1" ] && exit 0
  { [ -x /venv/bin/python ] || python -m venv /venv; } &&
  /venv/bin/pip -q install -r /repo/backend/requirements.lock "$2" && echo "$1" > /venv/.demo-stamp' \
  sh "$want" "$TIME_MACHINE"

echo "demo-capture: starting the demo house (its clock: $DEMO_NOW)"
mkdir -p "$WORK/data"
# The moment the demo's clock reads DEMO_NOW: the demo and the browser count on from it.
DEMO_SINCE="$(date +%s)"
CLOCK=(-e HOMEFRAME_DEMO_NOW="$DEMO_NOW" -e HOMEFRAME_DEMO_NOW_SINCE="$DEMO_SINCE")
docker run -d --name "$NAME" --label homelab.ephemeral=true "${LIMITS[@]}" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONPATH=/repo/backend:/repo -e PYTHONDONTWRITEBYTECODE=1 \
  -e HOMEFRAME_DATA_DIR=/data -e HOMEFRAME_PORT=8080 -e HOMEFRAME_HOST=127.0.0.1 \
  -e HOMEFRAME_LOG_LEVEL=warning -e HOMEFRAME_LOG_FORMAT=console "${CLOCK[@]}" \
  -v "$WORK/data:/data" -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv:ro" -w /repo "$PY_IMAGE" \
  nice -n 10 /venv/bin/python -m demo.run >/dev/null
for _ in $(seq 1 180); do
  docker logs "$NAME" 2>&1 | grep -q 'demo: ready' && break
  docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null | grep -q true || { docker logs --tail 30 "$NAME"; exit 2; }
  sleep 1
done
docker logs "$NAME" 2>&1 | grep -q 'demo: ready' || { echo "demo-capture: the demo never said ready"; docker logs --tail 30 "$NAME"; exit 2; }
# A seeding step that was skipped is a demo missing something: say which.
docker logs "$NAME" 2>&1 | grep 'skipped' || true
cp "$WORK/data/demo-screens.json" "$WORK/tokens.json"

echo "demo-capture: capturing"
docker volume create "$PW_VOLUME" >/dev/null
docker run --rm -v "$PW_VOLUME":/pylib alpine chown "$(id -u):$(id -g)" /pylib >/dev/null
mkdir -p "$WORK/out"
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
  --network "container:$NAME" --user "$(id -u):$(id -g)" -e HOME=/tmp "${CLOCK[@]}" \
  -v "$ROOT/tools/demo:/capture:ro" -v "$ROOT/frontend/admin:/admin-src:ro" -v "$WORK:/work" \
  -v "$PW_VOLUME":/pylib "$PW_IMAGE" \
  sh -c '[ -d /pylib/playwright ] || pip -q install --target /pylib playwright==1.49.1 >/tmp/pip.log 2>&1 || { cat /tmp/pip.log; exit 3; };
         nice -n 10 python3 /capture/capture.py /work/out/capture.json /work/tokens.json'
cp "$WORK/out/capture.json" "$OUTDIR/capture.json"
rm -rf "$OUTDIR/eink"
[ -d "$WORK/out/eink" ] && cp -r "$WORK/out/eink" "$OUTDIR/eink"
echo "demo-capture: wrote $OUTDIR/capture.json and $OUTDIR/eink/"
stamp_capture
