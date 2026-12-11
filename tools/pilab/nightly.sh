#!/bin/bash
# The Pi lab unattended, on the machine that has Docker and KVM: every stage
# from this tree, one after another, each with a result line.
#
#   tools/pilab/nightly.sh [stage ...]    matrix taps adopt vm (default: all four); nav
#   tools/pilab/nightly.sh --cleanup      stop what a run left (containers, the VM)
#
#   matrix   matrix.sh: every kiosk start suspected in #189, on Raspberry Pi
#            OS's userland (arm64, emulated)
#   taps     taps.py --skip-window against this tree's demo server
#   adopt    pair_offline.py: a new screen whose server cannot be reached,
#            then can; the agent's own page on a real browser (#252)
#   nav      nav-check.sh under cage and under labwc: the agent sends the
#            kiosk to a board on a slow link, and the glass is watched for a
#            white page (#217). Not in the default run: by name only.
#   vm       the whole Pi under KVM: boot-check.sh, then panel_check.py a
#            stage at a time (devices pair themes touch rest backlight
#            fallback relisten; PILAB_VM_STAGES names others, `offline`
#            among them: it restarts the guest with the server frozen)
#
# Run it only while nothing timed runs on the machine: scripts/pilab-nightly.sh
# on the CI client takes every CI lane first and calls this over ssh. By hand
# on the runner it takes no lock at all.
#
# Each stage prints `::pilab-stage:: <name> <ok|fail|skipped> <seconds> <detail>`
# and the run ends with `::pilab-done:: <failed stages>`. Logs go to
# $PILAB_HOME/logs/<stage>.log (the last run's only). The exit status is the
# number of failed stages. A hangup or a TERM stops the VM and the containers.
#
#   PILAB_HOME           what is kept between runs: the VM's disk, logs
#                        (default ~/pilab/nightly)
#   PILAB_BROWSER_IMAGE  an image with a Chromium for this machine
#                        (default mcr.microsoft.com/playwright/python:v1.49.1-jammy)
#   PILAB_CORES          the cores the lab may use (default: all but the first two)
#   PILAB_VM_STAGES      panel_check.py's stages, in order
#   PILAB_KEEP=1         leave the VM (frozen) and the lab server at the end
#   PILAB_REUSE=1        use the VM and the lab server a PILAB_KEEP=1 run left
#                        (no new disk, no install): one VM stage again, by hand
#   PILAB_STAGE_LIMIT    seconds one stage may take (default 2700)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PILAB_HOME=${PILAB_HOME:-$HOME/pilab/nightly}
BROWSER_IMAGE=${PILAB_BROWSER_IMAGE:-mcr.microsoft.com/playwright/python:v1.49.1-jammy}
VM_STAGES=${PILAB_VM_STAGES:-devices pair themes touch rest backlight fallback relisten}
LIMIT=${PILAB_STAGE_LIMIT:-2700}
LABEL=pilab.nightly=1
LOGS=$PILAB_HOME/logs
VMWORK=$PILAB_HOME/vm
DEMO=pilab-nightly-demo
DEMO_PORT=${PILAB_DEMO_PORT:-18031}
CDP_PORT=${PILAB_TAPS_CDP_PORT:-19231}
last=$(( $(nproc) - 1 ))
first=$(( last >= 3 ? 2 : 0 ))
export PILAB_CORES=${PILAB_CORES:-$first-$last}
export PILAB_DOCKER_LABEL=$LABEL
export SSH_PORT=${SSH_PORT:-12232} PILAB_CDP_PORT=${PILAB_CDP_PORT:-19232}

stop_vm() {
  local pid
  pid=$(cat "$VMWORK/qemu.pid" 2>/dev/null) || return 0
  # Only a QEMU on this lab's own disk: the pid may be someone else's by now.
  if [ -n "$pid" ] && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -qF "$VMWORK/root-"; then
    kill -TERM "$pid" 2>/dev/null; kill -CONT "$pid" 2>/dev/null     # a frozen one takes the TERM once thawed
    for _ in $(seq 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
    kill -KILL "$pid" 2>/dev/null
  fi
  rm -f "$VMWORK/qemu.pid"
}
cleanup() {
  stop_vm
  docker ps -aq --filter "label=$LABEL" 2>/dev/null | xargs -r docker rm -f >/dev/null 2>&1
}
if [ "${1:-}" = --cleanup ]; then cleanup; exit 0; fi

STAGES=${*:-matrix taps adopt vm}
mkdir -p "$LOGS" "$VMWORK"
[ "${PILAB_REUSE:-}" = 1 ] || cleanup      # what a run that was cut off left
rm -f "$LOGS"/*.log
FAILED=0
finish() {
  trap - EXIT HUP TERM INT
  if [ "${PILAB_KEEP:-}" = 1 ]; then
    # Kept, and the VM frozen: the slot ends here, and the lab may not run
    # beside what comes next on this machine. PILAB_REUSE=1 thaws it. The
    # lab server idles on (paused, it exits when it is let go again).
    kill -STOP "$(cat "$VMWORK/qemu.pid" 2>/dev/null)" 2>/dev/null
    docker ps -a --filter "label=$LABEL" --format '{{.Names}}' 2>/dev/null | grep -vx "$DEMO" | xargs -r docker rm -f >/dev/null 2>&1
  else
    cleanup
  fi
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 143' TERM INT

# One result line; the detail is whatever is left on the line.
stage() { # name status seconds detail...
  local name=$1 status=$2 seconds=$3; shift 3
  [ "$status" = fail ] && FAILED=$((FAILED + 1))
  echo "::pilab-stage:: $name $status $seconds $(echo "$*" | tr '\n' ' ' | cut -c1-300)"
}
# The first bad line of a log, for the result's detail.
why() { grep -m 1 -E "$1" "$2" 2>/dev/null | tr -s ' ' | cut -c1-240; }

browser_bin() {
  docker run --rm --entrypoint sh "$BROWSER_IMAGE" -c 'ls -d /ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | head -n 1'
}

# This tree's demo server on 127.0.0.1:$DEMO_PORT, a new house each time.
demo_up() {
  docker rm -f "$DEMO" >/dev/null 2>&1
  docker build -q --target demo -f "$ROOT/deploy/Dockerfile" -t pilab-demo:nightly "$ROOT" >"$LOGS/demo-build.log" 2>&1 \
    || { tail -n 20 "$LOGS/demo-build.log"; return 1; }
  docker run -d --name "$DEMO" --label "$LABEL" --init -p "127.0.0.1:$DEMO_PORT:8080" pilab-demo:nightly >/dev/null || return 1
  for _ in $(seq 120); do
    docker logs "$DEMO" 2>&1 | grep -q '^demo: ready' && return 0
    sleep 1
  done
  docker logs "$DEMO" 2>&1 | tail -n 20
  return 1
}

run_matrix() {
  local t0=$SECONDS log=$LOGS/matrix.log bin results alive recipe have
  # The Pi OS userland image, built again only when its recipe changes.
  recipe=$(sha256sum "$HERE/Dockerfile.pios" | cut -c1-16)
  have=$(docker image inspect pilab-pios:trixie --format '{{index .Config.Labels "pilab.recipe"}}' 2>/dev/null)
  if [ "$have" != "$recipe" ]; then
    echo "building pilab-pios:trixie (recipe $recipe)"
    if ! docker build -q --platform linux/arm64 --label "pilab.recipe=$recipe" -f "$HERE/Dockerfile.pios" -t pilab-pios:trixie "$HERE" >"$LOGS/pios-build.log" 2>&1; then
      stage matrix fail $((SECONDS - t0)) "the Pi OS image did not build: $(tail -n 1 "$LOGS/pios-build.log")"
      return
    fi
  fi
  bin=$(browser_bin)
  if [ -z "$bin" ]; then stage matrix fail $((SECONDS - t0)) "no Chromium in $BROWSER_IMAGE"; return; fi
  BROWSER_IMAGE=$BROWSER_IMAGE BROWSER_BIN=$bin WORK=$PILAB_HOME/work timeout -k 30 "$LIMIT" "$HERE/matrix.sh" >"$log" 2>&1
  local rc=$?
  results=$(grep -c '^RESULT' "$log"); alive=$(grep -c '^RESULT.*-> alive$' "$log")
  if [ "$rc" -eq 0 ] && [ "$results" -gt 0 ] && [ "$results" -eq "$alive" ]; then
    stage matrix ok $((SECONDS - t0)) "$alive of $results kiosk starts alive"
  else
    stage matrix fail $((SECONDS - t0)) "$alive of $results kiosk starts alive (exit $rc): $(grep '^RESULT' "$log" | grep -v -m 1 -e '-> alive$' | cut -c8-200)"
  fi
}

run_taps() {
  local t0=$SECONDS log=$LOGS/taps.log bin token rc
  bin=$(browser_bin)
  if [ -z "$bin" ]; then stage taps fail 0 "no Chromium in $BROWSER_IMAGE"; return; fi
  if ! demo_up >"$LOGS/demo.log" 2>&1; then stage taps fail $((SECONDS - t0)) "the demo server did not start: $(tail -n 1 "$LOGS/demo.log")"; return; fi
  token=$(docker exec "$DEMO" cat /tmp/homeframe-demo/demo-screens.json 2>/dev/null | python3 -c '
import json, sys
data = json.load(sys.stdin)
rows = data.get("screens", data) if isinstance(data, dict) else data
if isinstance(rows, dict):
    rows = [{"id": k, **(v if isinstance(v, dict) else {"token": v})} for k, v in rows.items()]
print(next((r.get("token", "") for r in rows if r.get("id") == "living-room"), ""))' 2>/dev/null)
  if [ -z "$token" ]; then stage taps fail $((SECONDS - t0)) "no token for the demo's living-room screen"; return; fi
  docker run -d --name pilab-nightly-chromium --label "$LABEL" --init --network host --shm-size 512m \
    --cpuset-cpus "$PILAB_CORES" --entrypoint "$bin" "$BROWSER_IMAGE" \
    --no-sandbox --headless=new --disable-gpu --remote-debugging-address=127.0.0.1 "--remote-debugging-port=$CDP_PORT" \
    --user-data-dir=/tmp/ud about:blank >/dev/null
  for _ in $(seq 60); do
    python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:$CDP_PORT/json/version', timeout=2)" 2>/dev/null && break
    sleep 1
  done
  timeout -k 30 "$LIMIT" python3 "$HERE/taps.py" --server "http://127.0.0.1:$DEMO_PORT" --cdp "127.0.0.1:$CDP_PORT" \
    --screen living-room --token "$token" --skip-window >"$log" 2>&1
  rc=$?
  docker rm -f pilab-nightly-chromium >/dev/null 2>&1
  if [ "$rc" -eq 0 ]; then
    stage taps ok $((SECONDS - t0)) "$(grep -c '"verdict": "ok' "$log") errands ok"
  else
    stage taps fail $((SECONDS - t0)) "exit $rc: $(python3 - "$log" <<'PY'
import json, re, sys
text = open(sys.argv[1], errors="replace").read()
m = re.search(r'\{\s*"errands".*\}\s*$', text, re.S)
try:
    print("; ".join(json.loads(m.group(0))["not_ok"])[:220] if m else text.strip().splitlines()[-1][:220])
except (ValueError, IndexError, KeyError):
    print("see taps.log")
PY
)"
  fi
}

run_adopt() {
  local t0=$SECONDS log=$LOGS/adopt.log bin rc
  bin=$(browser_bin)
  if [ -z "$bin" ]; then stage adopt fail 0 "no Chromium in $BROWSER_IMAGE"; return; fi
  # Started on a page that is not there, as a kiosk whose boot page is gone
  # would be: the agent's page has to replace whatever is up.
  docker run -d --name pilab-nightly-adopt --label "$LABEL" --init --network host --shm-size 512m \
    --cpuset-cpus "$PILAB_CORES" --entrypoint "$bin" "$BROWSER_IMAGE" \
    --no-sandbox --headless=new --disable-gpu --window-size=800,480 --remote-debugging-address=127.0.0.1 \
    "--remote-debugging-port=$CDP_PORT" "--remote-allow-origins=http://127.0.0.1:$CDP_PORT" \
    --user-data-dir=/tmp/ud about:blank >/dev/null
  for _ in $(seq 60); do
    python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:$CDP_PORT/json/version', timeout=2)" 2>/dev/null && break
    sleep 1
  done
  timeout -k 30 300 python3 "$HERE/pair_offline.py" --cdp "127.0.0.1:$CDP_PORT" --out "$LOGS/adopt-shots" >"$log" 2>&1
  rc=$?
  docker rm -f pilab-nightly-adopt >/dev/null 2>&1
  if [ "$rc" -eq 0 ]; then
    stage adopt ok $((SECONDS - t0)) "$(grep -c '^ok ' "$log") checks ok"
  else
    stage adopt fail $((SECONDS - t0)) "exit $rc: $(why '^FAIL|^Traceback' "$log")"
  fi
}

# The agent's navigation on a slow link, on the glass of a kiosk under each
# compositor (#217: nav-check.sh).
run_nav() {
  local t0 c rc bin bad=""
  bin=$(browser_bin)
  if [ -z "$bin" ]; then stage nav fail 0 "no Chromium in $BROWSER_IMAGE"; return; fi
  if ! docker image inspect pilab-pios:trixie >/dev/null 2>&1; then stage nav fail 0 "no pilab-pios:trixie image (the matrix stage builds it)"; return; fi
  rm -rf "$LOGS/nav"; mkdir -p "$LOGS/nav"
  for c in cage labwc; do
    t0=$SECONDS
    COMPOSITOR=$c BROWSER_IMAGE=$BROWSER_IMAGE BROWSER_BIN=$bin WORK=$PILAB_HOME/work timeout -k 30 900 "$HERE/nav-check.sh" >"$LOGS/nav-$c.log" 2>&1
    rc=$?
    cp -r "$PILAB_HOME/work/out/nav-$c" "$LOGS/nav/$c" 2>/dev/null
    if [ "$rc" -eq 0 ]; then
      stage "nav-$c" ok $((SECONDS - t0)) "$(grep -c '^ok ' "$LOGS/nav-$c.log") lines ok"
    else
      stage "nav-$c" fail $((SECONDS - t0)) "$(why '^FAIL' "$LOGS/nav-$c.log")"
    fi
  done
}

run_vm() {
  local t0=$SECONDS recipe have name rc keep
  if [ "${PILAB_REUSE:-}" = 1 ]; then
    if ! kill -0 "$(cat "$VMWORK/qemu.pid" 2>/dev/null)" 2>/dev/null || [ "$(docker inspect -f '{{.State.Running}}' "$DEMO" 2>/dev/null)" != true ]; then
      stage vm-boot fail 0 "PILAB_REUSE=1, and no VM or lab server was left running (PILAB_KEEP=1 first)"
      return
    fi
    kill -CONT "$(cat "$VMWORK/qemu.pid")"
    sleep 20      # the guest finds its clock and its server again
    vm_stages
    return
  fi
  # The lab disk: built when its recipe changes, and every run starts from a
  # copy of it, so no night inherits the one before.
  recipe=$(sha256sum "$HERE/vm/build-rootfs.sh" | cut -c1-16)
  have=$(cat "$PILAB_HOME/rootfs/recipe" 2>/dev/null)
  if [ "$have" != "$recipe" ] || [ ! -s "$PILAB_HOME/rootfs/root-amd64.img" ]; then
    echo "building the lab disk (recipe $recipe)"
    rm -rf "$PILAB_HOME/rootfs.new"
    if timeout -k 30 "$LIMIT" "$HERE/vm/build-rootfs.sh" "$PILAB_HOME/rootfs.new" >"$LOGS/vm-rootfs.log" 2>&1; then
      rmdir "$PILAB_HOME/rootfs.new/mnt" 2>/dev/null
      rm -rf "$PILAB_HOME/rootfs" && mv "$PILAB_HOME/rootfs.new" "$PILAB_HOME/rootfs" && echo "$recipe" > "$PILAB_HOME/rootfs/recipe"
    else
      stage vm-disk fail $((SECONDS - t0)) "$(tail -n 1 "$LOGS/vm-rootfs.log")"
      return
    fi
  fi
  rm -rf "$VMWORK" && mkdir -p "$VMWORK"
  cp --sparse=always "$PILAB_HOME/rootfs/root-amd64.img" "$PILAB_HOME/rootfs/vmlinuz-amd64" "$PILAB_HOME/rootfs/initrd-amd64" \
     "$PILAB_HOME/rootfs/id" "$PILAB_HOME/rootfs/id.pub" "$VMWORK/" \
    || { stage vm-disk fail $((SECONDS - t0)) "the lab disk could not be copied"; return; }
  if ! demo_up >"$LOGS/demo.log" 2>&1; then stage vm-boot fail $((SECONDS - t0)) "the demo server did not start: $(tail -n 1 "$LOGS/demo.log")"; return; fi
  # A VM that is to be kept must outlive this session's hangup.
  keep=(); [ "${PILAB_KEEP:-}" = 1 ] && keep=(setsid)
  "${keep[@]}" "$HERE/vm/run-vm.sh" "$VMWORK" >"$LOGS/vm-qemu.log" 2>&1 &
  echo $! > "$VMWORK/qemu.pid"
  timeout -k 30 "$LIMIT" "$HERE/vm/boot-check.sh" "$VMWORK" "http://10.0.2.2:$DEMO_PORT" >"$LOGS/vm-boot.log" 2>&1
  rc=$?
  # What the screen showed through the restart (vm/splash_watch.py, #217):
  # the first picture of each change, and the line for every picture.
  rm -rf "$LOGS/splash"
  if [ -s "$VMWORK/splash/frames.tsv" ]; then
    mkdir -p "$LOGS/splash" && cp "$VMWORK"/splash/change-*.ppm "$VMWORK/splash/frames.tsv" "$LOGS/splash/" 2>/dev/null
  fi
  if [ "$rc" -ne 0 ]; then
    stage vm-boot fail $((SECONDS - t0)) "$(why '^FAIL' "$LOGS/vm-boot.log")"
    for name in $VM_STAGES; do stage "vm-$name" skipped 0 "the install did not pass"; done
    return
  fi
  stage vm-boot ok $((SECONDS - t0)) "installed with --pair, restarted, the code page is up"
  vm_stages
}

vm_stages() {
  local t name rc rest=""
  for name in $VM_STAGES; do
    if [ -n "$rest" ]; then stage "vm-$name" skipped 0 "$rest"; continue; fi
    t=$SECONDS
    timeout -k 30 "$LIMIT" python3 "$HERE/vm/panel_check.py" --work "$VMWORK" --server "http://127.0.0.1:$DEMO_PORT" \
      --server-container "$DEMO" "$name" >"$LOGS/vm-$name.log" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
      stage "vm-$name" ok $((SECONDS - t)) "$(grep -c '^ok ' "$LOGS/vm-$name.log") checks"
    else
      stage "vm-$name" fail $((SECONDS - t)) "$(why '^FAIL|^Traceback' "$LOGS/vm-$name.log")"
      # Nothing after a failed pairing has a board to use.
      [ "$name" = pair ] && rest="the screen was not paired"
    fi
  done
}

echo "pilab nightly: $STAGES (cores $PILAB_CORES, $PILAB_HOME)"
for s in $STAGES; do
  case "$s" in
    matrix) run_matrix ;;
    taps) run_taps ;;
    adopt) run_adopt ;;
    vm) run_vm ;;
    nav) run_nav ;;
    *) stage "$s" fail 0 "no such stage (matrix, taps, adopt, vm, nav)" ;;
  esac
done
echo "::pilab-done:: $FAILED"
exit "$FAILED"
