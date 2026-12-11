#!/bin/bash
# The agent's navigation on a slow link, on a real kiosk (#217): the
# compositor in the Pi OS userland container (arm64, emulated), a Chromium
# from BROWSER_IMAGE on its Wayland socket (as run-scenario.sh), and in the
# browser's container the agent's own code from this tree:
#
#   pair_offline.py   a new screen pairs, from the kiosk's "Starting" page
#   nav_check.py      which way each move goes (in place within the server,
#                     a new tab from a file or for a dead page), and what the
#                     board's shell paints before its style sheet has come
#   (the browser is stopped and started)
#   nav_check.py restart   the boot page to the board
#
# while glass_watch.py records the compositor's output. It ends with the
# glass's verdict for each stretch: never white, except in the controls.
#
#   COMPOSITOR=cage BROWSER_IMAGE=mcr.microsoft.com/playwright/python:v1.49.1-jammy ./nav-check.sh
#
#   COMPOSITOR     labwc (default) | cage
#   PIOS_IMAGE     default pilab-pios:trixie
#   BROWSER_IMAGE  required; BROWSER_BIN the browser inside it
#   WORK           scratch directory (default ./work); the run's pictures
#                  and logs are left in WORK/out/nav-$COMPOSITOR
#   PILAB_CORES, PILAB_DOCKER_LABEL   as run-scenario.sh
#
# The exit status is the number of parts that failed.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
AGENT=${AGENT_DIR:-$HERE/../../agent}
COMPOSITOR=${COMPOSITOR:-labwc}
PIOS_IMAGE=${PIOS_IMAGE:-pilab-pios:trixie}
WORK=${WORK:-$HERE/work}
BROWSER_IMAGE=${BROWSER_IMAGE:?an image with a Chromium for this machine}
BROWSER_BIN=${BROWSER_BIN:-/ms-playwright/chromium-1234/chrome-linux64/chrome}
last=$(( $(nproc) - 1 ))
CORES=${PILAB_CORES:-$(( last - 1 )),$last}
quiet=(--cpuset-cpus "$CORES")
[ -n "${PILAB_DOCKER_LABEL:-}" ] && quiet+=(--label "$PILAB_DOCKER_LABEL")
n=$$
comp=pilab-nav-comp-$n
browser=pilab-nav-browser-$n
OUT=$WORK/out/nav-$COMPOSITOR
failed=0

cleanup() { docker rm -f "$comp" "$browser" >/dev/null 2>&1; }
trap cleanup EXIT
trap 'exit 143' TERM INT HUP

mkdir -p "$WORK/out" "$WORK/run"
docker run --rm --platform linux/arm64 -v "$WORK:/w" "$PIOS_IMAGE" sh -c \
  "rm -rf /w/out/nav-$COMPOSITOR; mkdir -p /w/out/nav-$COMPOSITOR; chown -R 990:990 /w/out /w/run; chmod 777 /w/out/nav-$COMPOSITOR; chmod 700 /w/run; rm -f /w/run/wayland-*"

# The compositor, with nothing in it yet; it is removed when the checks end.
docker run -d --name "$comp" --platform linux/arm64 "${quiet[@]}" --memory 1500m --shm-size 256m \
  -v "$AGENT:/agent:ro" -v "$HERE:/pilab:ro" -v "$WORK/out:/tmp/pilab-out" -v "$WORK/run:/run/user/990" \
  -e COMPOSITOR="$COMPOSITOR" -e BROWSER=none -e EXTERNAL_WAIT=3000 "$PIOS_IMAGE" /pilab/kiosk-scenario.sh >/dev/null
for _ in $(seq 60); do docker run --rm -v "$WORK/run:/r" --entrypoint sh "$BROWSER_IMAGE" -c 'test -S /r/wayland-0' && break; sleep 1; done
sleep 3

# The browser as the kiosk starts it (agent/kiosk/hadash-browser, then the
# flags a paired screen is served), on the page the installer boots it to.
in_browser() { docker exec "$browser" "$@"; }
start_browser() {
  docker run -d --name "$browser" "${quiet[@]}" --memory 1500m --shm-size 512m --user 990:990 \
    -v "$WORK/run:/run/user/990" -v "$AGENT:/lab/agent:ro" -v "$HERE:/lab/tools/pilab:ro" -v "$WORK/out:/out" \
    -v "$HERE/../../frontend/runtime/index.html:/lab/frontend/runtime/index.html:ro" \
    -e XDG_RUNTIME_DIR=/run/user/990 -e WAYLAND_DISPLAY=wayland-0 -e HOME=/tmp -e XCURSOR_THEME=hadash-none -e XCURSOR_SIZE=24 \
    -e PYTHONDONTWRITEBYTECODE=1 --entrypoint "$BROWSER_BIN" "$BROWSER_IMAGE" \
    --no-sandbox --disable-gpu --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \
    --disable-features=TranslateUI --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required \
    --enable-features=VaapiVideoDecoder --ozone-platform=wayland --remote-debugging-port=9222 \
    --remote-allow-origins=http://127.0.0.1:9222 --user-data-dir=/tmp/kiosk \
    --hide-crash-restore-bubble --disable-features=Translate,TranslateUI --disable-renderer-accessibility \
    file:///lab/agent/kiosk/starting.html >/dev/null
  for _ in $(seq 60); do
    in_browser python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:9222/json/version', timeout=2)" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}
part() { # name, command...: its output to the log, one line here
  local name=$1 rc; shift
  "$@" > "$OUT/$name.log" 2>&1; rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "ok   $COMPOSITOR $name: $(grep -c '^ok ' "$OUT/$name.log") checks"
  else
    failed=$((failed + 1))
    echo "FAIL $COMPOSITOR $name (exit $rc): $(grep -m 1 -E '^FAIL|^Traceback|Error' "$OUT/$name.log" | cut -c1-200)"
  fi
}

# Written from here and from the browser's container (another user).
: > "$OUT/marks.tsv"; chmod 666 "$OUT/marks.tsv"

if ! start_browser; then
  echo "FAIL $COMPOSITOR: the browser did not come up on the compositor"
  docker logs --tail 5 "$browser" 2>&1 | cut -c1-200; docker logs --tail 15 "$comp" 2>&1 | cut -c1-200
  exit 1
fi
sleep 5   # the Starting page drawn

docker exec -d --user 990:990 -e XDG_RUNTIME_DIR=/run/user/990 -e WAYLAND_DISPLAY=wayland-0 "$comp" \
  python3 /pilab/glass_watch.py record --out "/tmp/pilab-out/nav-$COMPOSITOR"
sleep 3

# A new screen pairs: the Starting page, the agent's own page, the code. All
# of them are dark, so is everything between.
t0=$(date +%s.%N)
part pairing in_browser python3 /lab/tools/pilab/pair_offline.py --cdp 127.0.0.1:9222
sleep 2
printf '%s\t%s\t%s\t%s\n' "$t0" "$(date +%s.%N)" "pairing, from the Starting page to the code" dark >> "$OUT/marks.tsv"

part navigation in_browser python3 /lab/tools/pilab/nav_check.py main --cdp 127.0.0.1:9222 --marks "/out/nav-$COMPOSITOR/marks.tsv" --out "/out/nav-$COMPOSITOR"

# The browser stopped and started, as a restart of the kiosk's browser.
docker rm -f "$browser" >/dev/null 2>&1
if start_browser; then
  sleep 5
  part restart in_browser python3 /lab/tools/pilab/nav_check.py restart --cdp 127.0.0.1:9222 --marks "/out/nav-$COMPOSITOR/marks.tsv"
else
  failed=$((failed + 1)); echo "FAIL $COMPOSITOR restart: the browser did not come back"
fi

docker exec --user 990:990 "$comp" touch "/tmp/pilab-out/nav-$COMPOSITOR/stop"
sleep 3
if [ "$(docker inspect -f '{{.State.Running}}' "$comp" 2>/dev/null)" != true ]; then
  failed=$((failed + 1)); echo "FAIL $COMPOSITOR: the compositor did not live through it"; docker logs --tail 15 "$comp" 2>&1 | cut -c1-200
fi
python3 "$HERE/glass_watch.py" report --out "$OUT" > "$OUT/glass.log" 2>&1; rc=$?
sed "s/^\(ok  \|FAIL\|    \) glass/\1 $COMPOSITOR glass/" "$OUT/glass.log"
[ "$rc" -ne 0 ] && failed=$((failed + 1))
echo "nav-check $COMPOSITOR: $([ "$failed" -eq 0 ] && echo "all parts ok" || echo "$failed part(s) failed")"
exit "$failed"
