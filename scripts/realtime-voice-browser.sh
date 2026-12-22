#!/usr/bin/env bash
# Realtime voice on a wall screen, end to end (#241, docs/REALTIME-VOICE.md):
# this tree's demo image (the server and its made-up house) and headless
# Chromium as the kitchen wall's kiosk, its microphone a WAV file. The page is
# handed the wake word with the agent's own script, opens the server's
# realtime session, streams the WAV, plays the answer and stops it when talked
# over (tools/ci/realtime_browser.py says what is checked); then, with the
# pretend provider, the same wall on Home Assistant's pipeline, talked over
# (tools/ci/ha_voice_browser.py).
#
#   scripts/realtime-voice-browser.sh [OUT]                 the pretend provider (CI)
#   RT_KEY_FILE=~/.config/... RT_WAV=request.wav RT_MODEL=gpt-realtime-2.1-mini \
#     scripts/realtime-voice-browser.sh OUT openai          one live run (by hand)
#   RT_BROWSER=host RT_PYTHON=/path/to/venv/bin/python ...  Chromium from that
#                                                           Python's Playwright, not the image
#
# The pretend provider (HOMEFRAME_REALTIME_STUB=1, backend voice/realtime/stub.py)
# runs on a Docker network with no way out: nothing leaves the host. A live
# run needs the provider, so its server has a network that reaches out; the
# key is read from RT_KEY_FILE inside the browser's check, given to the
# server's settings, never printed, and gone with the containers. Run the CI
# form on the CI runner (ci.sh `step realtime-browser`), not on a house server.
# A few minutes, most of it building the image.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
ROOT="$(pwd)"
OUT="${1:-$ROOT/.realtime-browser}"
PROVIDER="${2:-stub}"
case "$PROVIDER" in stub|openai|gemini) ;; *) echo "realtime-browser: stub, openai or gemini" >&2; exit 2 ;; esac
HF_IMAGE=homeframe-realtime-demo:local
PW_VERSION=1.62.0
PW_IMAGE="homeframe-oidc-browser:pw$PW_VERSION"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES" --label homelab.ephemeral=true)
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL")
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
RUN="$$"
NET="hf-realtime-$RUN"
SERVER="rt-homeframe-$RUN"
STARTED=()
cleanup() {
  for name in "${STARTED[@]}"; do
    docker logs "$name" >"$OUT/$name.log" 2>&1 || true
    docker rm -f "$name" >/dev/null 2>&1 || true
  done
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== images"
nice -n 10 docker build -q --target demo -f deploy/Dockerfile -t "$HF_IMAGE" . >"$OUT/build.log" 2>&1 \
  || { tail -20 "$OUT/build.log"; exit 2; }
if [ "${RT_BROWSER:-image}" != host ] && ! docker image inspect "$PW_IMAGE" >/dev/null 2>&1; then
  printf 'FROM mcr.microsoft.com/playwright/python:v%s-noble\nRUN pip install -q --break-system-packages --root-user-action=ignore playwright==%s\n' \
    "$PW_VERSION" "$PW_VERSION" | docker build -q --label homelab.ephemeral=false -t "$PW_IMAGE" - >/dev/null || exit 2
fi

# A subnet of 172.16.0.0/16 (scripts/oidc-providers.sh says why); internal
# for the pretend provider, so the server cannot reach anything.
# (A browser on the host needs a published port, which an internal network has not.)
INTERNAL=(--internal)
[ "$PROVIDER" != stub ] || [ "${RT_BROWSER:-image}" = host ] && INTERNAL=()
made=0
for _ in 1 2 3 4 5 6 7 8; do
  if docker network create "${INTERNAL[@]}" --label homelab.ephemeral=true \
      --subnet "172.16.$((RANDOM % 256)).0/24" "$NET" >/dev/null 2>&1; then
    made=1
    break
  fi
done
[ "$made" -eq 1 ] || { echo "realtime-browser: no free subnet for the network"; exit 2; }

STUB=()
# The pretend provider takes as long to open as a real one (RT_STUB_OPEN_MS).
[ "$PROVIDER" = stub ] && STUB=(-e HOMEFRAME_REALTIME_STUB=1 -e "HOMEFRAME_REALTIME_STUB_OPEN_MS=${RT_STUB_OPEN_MS:-2000}")
PUBLISH=()
[ "${RT_BROWSER:-image}" = host ] && PUBLISH=(-p 127.0.0.1::8080)
STARTED+=("$SERVER")
docker run -d --name "$SERVER" "${LIMITS[@]}" --memory=1500m --network "$NET" \
  --network-alias homeframe.rt.internal "${STUB[@]}" "${PUBLISH[@]}" -e HOMEFRAME_LOG_LEVEL=info \
  -e HOMEFRAME_LOG_FORMAT=json "$HF_IMAGE" >/dev/null || exit 2

echo "== the demo house"
for _ in $(seq 1 120); do
  docker exec "$SERVER" cat /tmp/homeframe-demo/demo-screens.json >"$OUT/screens.json" 2>/dev/null \
    && [ -s "$OUT/screens.json" ] && break
  sleep 1
done
[ -s "$OUT/screens.json" ] || { echo "realtime-browser: the demo never seeded"; docker logs "$SERVER" 2>&1 | tail -20; exit 2; }

WAV="$OUT/request.wav"
if [ "$PROVIDER" != stub ]; then
  [ -f "${RT_WAV:-}" ] && [ -f "${RT_KEY_FILE:-}" ] || { echo "realtime-browser: a live run needs RT_WAV and RT_KEY_FILE" >&2; exit 2; }
  cp "$RT_WAV" "$WAV"
fi
# RT_COLD=1: no connection opened ahead (the screen reports no agent), as before #241's warm pool.
COLD=()
[ "${RT_COLD:-0}" = 1 ] && COLD=(--cold)
ARGS=(--provider "$PROVIDER" --model "${RT_MODEL:-}" --token-file /out/screens.json --wav /out/request.wav --out /out "${COLD[@]}")

echo "== the kitchen wall, ${PROVIDER}"
rc=0
if [ "${RT_BROWSER:-image}" = host ]; then
  PORT="$(docker port "$SERVER" 8080/tcp | head -n 1 | sed 's/.*://')"
  KEY=()
  [ "$PROVIDER" != stub ] && KEY=(--key-file "$RT_KEY_FILE")
  "${RT_PYTHON:-python3}" -I tools/ci/realtime_browser.py --base "http://127.0.0.1:$PORT" \
    --provider "$PROVIDER" --model "${RT_MODEL:-}" --token-file "$OUT/screens.json" \
    --wav "$WAV" --out "$OUT" "${KEY[@]}" "${COLD[@]}" 2>&1 | tee "$OUT/browser.log"
  rc=${PIPESTATUS[0]}
else
  MOUNT=()
  if [ "$PROVIDER" != stub ]; then
    MOUNT=(-v "$RT_KEY_FILE:/keys/key:ro")
    ARGS+=(--key-file /keys/key)
  fi
  docker run --rm --name "rt-browser-$RUN" "${LIMITS[@]}" --ipc=host --network "$NET" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$ROOT/tools/ci/realtime_browser.py:/w/tools/ci/realtime_browser.py:ro" \
    -v "$ROOT/agent:/w/agent:ro" -v "$OUT:/out" "${MOUNT[@]}" \
    "$PW_IMAGE" python3 -I /w/tools/ci/realtime_browser.py --base http://homeframe.rt.internal:8080 \
    "${ARGS[@]}" 2>&1 | tee "$OUT/browser.log"
  rc=${PIPESTATUS[0]}
fi

# Home Assistant's pipeline on the same wall (CI only): talked over, its
# answer stops and a new turn starts (tools/ci/ha_voice_browser.py: the
# agent's own code, a pretend satellite, the same page and server).
if [ "$PROVIDER" = stub ]; then
  echo "== the kitchen wall, Home Assistant's pipeline talked over"
  if [ "${RT_BROWSER:-image}" = host ]; then
    "${RT_PYTHON:-python3}" -I tools/ci/ha_voice_browser.py --base "http://127.0.0.1:$PORT" \
      --token-file "$OUT/screens.json" --wav "$OUT/ha-request.wav" --out "$OUT" 2>&1 | tee "$OUT/ha-browser.log"
    ha=${PIPESTATUS[0]}
  else
    docker run --rm --name "rt-ha-browser-$RUN" "${LIMITS[@]}" --ipc=host --network "$NET" \
      --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
      -v "$ROOT/tools/ci/realtime_browser.py:/w/tools/ci/realtime_browser.py:ro" \
      -v "$ROOT/tools/ci/ha_voice_browser.py:/w/tools/ci/ha_voice_browser.py:ro" \
      -v "$ROOT/agent:/w/agent:ro" -v "$OUT:/out" \
      "$PW_IMAGE" python3 -I /w/tools/ci/ha_voice_browser.py --base http://homeframe.rt.internal:8080 \
      --token-file /out/screens.json --wav /out/ha-request.wav --out /out 2>&1 | tee "$OUT/ha-browser.log"
    ha=${PIPESTATUS[0]}
  fi
  [ "$ha" -eq 0 ] || rc=1
fi

# The server's own word for what was switched, and by whom (ha/service.py
# `service_called`): the kitchen wall's session, through its own gateway.
docker logs "$SERVER" >"$OUT/server.log" 2>&1 || true
if grep -q '"service_called"' "$OUT/server.log" && grep '"service_called"' "$OUT/server.log" \
    | grep '"caller": *"panel:kitchen"' | grep -q '"domain": *"light"'; then
  echo "realtime-browser: the server switched a light for the kitchen wall"
elif [ "$PROVIDER" = stub ]; then
  echo "realtime-browser: FAILED: no light was switched for the kitchen wall"
  rc=1
else
  echo "realtime-browser: (the live model switched nothing)"
fi
# Nothing of the key in the server's log.
if [ "$PROVIDER" != stub ] && grep -qF -f "$RT_KEY_FILE" "$OUT/server.log"; then
  echo "realtime-browser: FAILED: the key is in the server's log"
  rc=1
fi
exit "$rc"
