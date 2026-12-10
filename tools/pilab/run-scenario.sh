#!/bin/bash
# One kiosk scenario (kiosk-scenario.sh) from the host: the compositor in the
# Pi OS userland container (arm64, emulated), and the browser either in the
# same container (Raspberry Pi OS's own Chromium, when the image has it) or,
# with BROWSER_IMAGE set, a Chromium from that image on the host's own
# architecture, talking to the compositor over the shared Wayland socket.
# Settings are kiosk-scenario.sh's, passed through the environment:
#
#   COMPOSITOR=labwc FLAGS=served POKES="wlopm-off wlopm-on" ./run-scenario.sh
#
#   PIOS_IMAGE     default pilab-pios:trixie
#   BROWSER_IMAGE  e.g. mcr.microsoft.com/playwright/python:v1.62.0-noble
#   BROWSER_BIN    the browser inside BROWSER_IMAGE
#   WORK           scratch directory (default ./work)
#   AGENT_DIR      the agent/ directory to install from (default: this repo's)
#   PILAB_DOCKER_LABEL  a label for the two containers (nightly.sh's cleanup)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PIOS_IMAGE=${PIOS_IMAGE:-pilab-pios:trixie}
WORK=${WORK:-$HERE/work}
BROWSER_IMAGE=${BROWSER_IMAGE:-}
BROWSER_BIN=${BROWSER_BIN:-/ms-playwright/chromium-1234/chrome-linux64/chrome}
SERVED="--kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble --hide-crash-restore-bubble --disable-features=Translate,TranslateUI --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required --disable-renderer-accessibility --enable-features=VaapiVideoDecoder"
# Kept off the rest of the machine: two cores, lowest CPU weight.
last=$(( $(nproc) - 1 ))
CORES=${PILAB_CORES:-$(( last - 1 )),$last}
quiet=(--cpuset-cpus "$CORES" --cpu-shares 2)
[ -n "${PILAB_DOCKER_LABEL:-}" ] && quiet+=(--label "$PILAB_DOCKER_LABEL")
n=$$
mkdir -p "$WORK/out" "$WORK/run"
docker run --rm --platform linux/arm64 -v "$WORK:/w" "$PIOS_IMAGE" sh -c 'chown 990:990 /w/out /w/run; chmod 700 /w/run; rm -f /w/run/wayland-*'

pass=()
for v in COMPOSITOR RCXML FLAGS CURSOR URL POKES PRE OUTPUTS OUTPUT_MODE HOLD LABWC_ARGS EXTERNAL_WAIT SHOT; do
  [ -n "${!v+x}" ] && pass+=(-e "$v=${!v}")
done
[ -n "$BROWSER_IMAGE" ] && pass+=(-e BROWSER=none)

docker run -d --name "pilab-comp-$n" --platform linux/arm64 "${quiet[@]}" --memory 1500m --shm-size 256m \
  -v "${AGENT_DIR:-$HERE/../../agent}:/agent:ro" -v "$HERE:/pilab:ro" -v "$WORK/out:/tmp/pilab-out" -v "$WORK/run:/run/user/990" \
  "${pass[@]}" "$PIOS_IMAGE" /pilab/kiosk-scenario.sh >/dev/null
if [ -n "$BROWSER_IMAGE" ]; then
  for _ in $(seq 40); do docker run --rm -v "$WORK/run:/r" --entrypoint sh "$BROWSER_IMAGE" -c 'test -S /r/wayland-0' && break; sleep 1; done
  sleep "${BROWSER_DELAY:-3}"
  flags=$SERVED; [ "${FLAGS:-served}" = empty ] && flags=""
  cursor=(-e XCURSOR_THEME=hadash-none -e XCURSOR_SIZE=24); [ "${CURSOR:-none}" = default ] && cursor=()
  # The shipped start line's flags (agent/kiosk/hadash-browser), then the served ones.
  # shellcheck disable=SC2086
  docker run -d --name "pilab-browser-$n" "${quiet[@]}" --memory 1500m --shm-size 512m --user 990:990 \
    -v "$WORK/run:/run/user/990" -e XDG_RUNTIME_DIR=/run/user/990 -e WAYLAND_DISPLAY=wayland-0 -e HOME=/tmp "${cursor[@]}" \
    --entrypoint "$BROWSER_BIN" "$BROWSER_IMAGE" \
    --no-sandbox --disable-gpu --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \
    --disable-features=TranslateUI --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required \
    --enable-features=VaapiVideoDecoder --ozone-platform=wayland --remote-debugging-port=9222 \
    --user-data-dir=/tmp/kiosk $flags "${URL:-about:blank}" >/dev/null
fi
rc=$(docker wait "pilab-comp-$n")
docker logs "pilab-comp-$n" 2>&1
if [ -n "$BROWSER_IMAGE" ]; then
  [ "$rc" != 0 ] && docker logs --tail 5 "pilab-browser-$n" 2>&1 | cut -c1-200
  docker rm -f "pilab-browser-$n" >/dev/null 2>&1
fi
docker rm -f "pilab-comp-$n" >/dev/null 2>&1
exit "$rc"
