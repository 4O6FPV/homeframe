#!/usr/bin/env bash
# The room-screen configs Homeframe writes (backend/homeframe/esp), checked by
# ESPHome itself: `esphome config` on every board with every made-up room in
# backend/homeframe/esp/samples.py, in ESPHome's own container at the version
# the configs are written for (boards.py ESPHOME_VERSION).
#
#   scripts/esphome-check.sh              check every sample config
#   scripts/esphome-check.sh --compile X  also build sample X (a file name
#                                         without .yaml): downloads the ESP32
#                                         toolchain, several GB and many minutes
#   scripts/esphome-check.sh --keep DIR   leave the generated configs in DIR
#
# Needs docker, python3 and the network (the image, and the fonts from Google
# Fonts the first time; they are kept in the homeframe-esphome-check volume).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(sed -n 's/^ESPHOME_VERSION = "\(.*\)"$/\1/p' "$ROOT/backend/homeframe/esp/boards.py")"
IMAGE="${ESPHOME_IMAGE:-esphome/esphome:$VERSION}"
VOLUME="${ESPHOME_CHECK_VOLUME:-homeframe-esphome-check}"
NICE="${NICE:-10}"
COMPILE=""
KEEP=""
while [ $# -gt 0 ]; do
  case "$1" in
    --compile) COMPILE="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    *) echo "usage: $0 [--compile SAMPLE] [--keep DIR]" >&2; exit 2 ;;
  esac
done
[ -n "$VERSION" ] || { echo "esphome-check: no ESPHOME_VERSION in boards.py" >&2; exit 2; }

if [ -n "$KEEP" ]; then
  OUT="$KEEP"; mkdir -p "$OUT"
else
  OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
fi
OUT="$(cd "$OUT" && pwd)"
(cd "$ROOT/backend" && PYTHONDONTWRITEBYTECODE=1 python3 -m homeframe.esp.samples "$OUT" >/dev/null)
chmod -R a+rX "$OUT"

docker volume create "$VOLUME" >/dev/null
# One container for every file: `esphome config` exits non-zero on the first
# config it refuses, and the loop goes on to name every one that fails.
EXTRA=()
[ -n "${CI_DOCKER_LABEL:-}" ] && EXTRA+=(--label "$CI_DOCKER_LABEL")
docker run --rm --init --cpu-shares "${CI_CPU_SHARES:-256}" "${EXTRA[@]}" -e NICE="$NICE" -e COMPILE="$COMPILE" \
  -v "$OUT:/config:ro" -v "$VOLUME:/cache" --entrypoint sh "$IMAGE" -c '
    set -u
    echo "ESPHome $(esphome version)"
    rc=0
    # The configs are read-only; ESPHome writes its downloads beside a copy.
    mkdir -p /cache/work && cp /config/*.yaml /cache/work/ && cd /cache/work || exit 3
    for file in /config/*.yaml; do
      name="$(basename "$file")"
      [ "$name" = secrets.yaml ] && continue
      if nice -n "$NICE" esphome -q config "$name" >"/tmp/$name.log" 2>&1; then
        echo "ok      $name"
      else
        echo "FAILED  $name"; sed "s/^/        /" "/tmp/$name.log" | head -n 25; rc=1
      fi
    done
    if [ "$rc" = 0 ] && [ -n "$COMPILE" ]; then
      echo "== compiling $COMPILE"
      nice -n "$NICE" esphome compile "$COMPILE.yaml" || rc=1
    fi
    exit "$rc"'
