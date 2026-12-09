#!/usr/bin/env bash
# Film the product tour on the in-browser demo (tools/media/record.py): the
# README's video and loops and the social card, into docs/media/.
#
#   scripts/media-record.sh [OUT] [record.py options…]    default OUT docs/media
#   scripts/media-record.sh docs/media --only music        one scene's loop
#   scripts/media-record.sh --stills [OUT]                 the docs' still pictures
#                                                          (tools/media/stills.py), default docs/images
#
# Builds the demo (frontend/vite.demo.config.js) in a node container, then films
# it in the recorder's image (tools/media/Dockerfile: Playwright and ffmpeg),
# with no network: the demo needs none. Heavy (a few minutes of Chromium and
# x264): run it on a CI runner, not on a house server.
#
# The promo (tools/media/promo.py: voiceover, music, edited to the beat):
#
#   scripts/media-record.sh --promo [OUT] [--tts kokoro|elevenlabs|silent] [--voice-dir DIR]
#                                         [--outro-url owner.github.io/repo/demo]
#
# speaks the voiceover HERE first (tools/media/voice.py: Kokoro on KOKORO_URL, or
# ElevenLabs with the key in ~/.config/elevenlabs-key, which never enters a
# container, a log or the repository), into DIR (default .media-voice/<engine>,
# kept: a line is spoken again only when its words change), then films and
# edits it in the recorder's image with no network. OUT defaults to .media-promo.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
PROMO=0; STILLS=0
if [ "${1:-}" = "--promo" ]; then PROMO=1; shift; fi
if [ "${1:-}" = "--stills" ]; then STILLS=1; shift; fi
DEFAULT_OUT="$ROOT/docs/media"; [ "$PROMO" = 1 ] && DEFAULT_OUT="$ROOT/.media-promo"; [ "$STILLS" = 1 ] && DEFAULT_OUT="$ROOT/docs/images"
OUT="${1:-$DEFAULT_OUT}"; shift || true
TTS=kokoro; VOICE_DIR=""; PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --tts) TTS="$2"; shift 2 ;;
    --voice-dir) VOICE_DIR="$2"; shift 2 ;;
    *) PASS+=("$1"); shift ;;
  esac
done
set -- "${PASS[@]+"${PASS[@]}"}"
case "$OUT" in /*) ;; *) OUT="$ROOT/$OUT" ;; esac
LIMITS=(--cpu-shares="${CI_CPU_SHARES:-512}")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT" "$WORK/site"

[ -d frontend/node_modules/vite ] || { echo "media-record: no frontend/node_modules (cd frontend && npm ci)"; exit 2; }
echo "media-record: building the demo"
docker run --rm "${LIMITS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e DEMO_OUT=/out \
  -v "$ROOT:/repo" -v "$WORK/site:/out" -w /repo/frontend \
  --tmpfs /repo/frontend/node_modules/.vite:uid="$(id -u)",gid="$(id -g)" \
  --tmpfs /repo/frontend/node_modules/.vite-temp:uid="$(id -u)",gid="$(id -g)" \
  node:22-bookworm npx vite build --config vite.demo.config.js >"$WORK/build.log" 2>&1 \
  || { tail -30 "$WORK/build.log"; exit 2; }

echo "media-record: the recorder's image"
docker build -q -t homeframe-media tools/media >/dev/null

if [ "$PROMO" = 1 ]; then
  VOICE_DIR="${VOICE_DIR:-$ROOT/.media-voice/$TTS}"
  case "$VOICE_DIR" in /*) ;; *) VOICE_DIR="$ROOT/$VOICE_DIR" ;; esac
  if [ ! -f "$VOICE_DIR/voice.json" ] || [ -n "$(find tools/media/promo.json -newer "$VOICE_DIR/voice.json" 2>/dev/null)" ]; then
    echo "media-record: speaking the voiceover ($TTS)"
    python3 tools/media/voice.py tools/media/promo.json "$VOICE_DIR" --tts "$TTS"
  fi
  MUSIC="$(python3 -c 'import json; print(json.load(open("tools/media/promo.json"))["music"]["file"])')"
  echo "media-record: filming and cutting the promo"
  docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network none \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ROOT/tools:/tools:ro" -v "$WORK/site:/site:ro" -v "$VOICE_DIR:/voice:ro" -v "$OUT:/out" homeframe-media \
    python3 /tools/media/promo.py /site /voice "/tools/media/$MUSIC" /out "$@"
  ls -la "$OUT"
  exit 0
fi

if [ "$STILLS" = 1 ]; then
  echo "media-record: taking the stills"
  docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network none \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ROOT/tools:/tools:ro" -v "$WORK/site:/site:ro" -v "$OUT:/out" homeframe-media \
    python3 /tools/media/stills.py /site /out "$@"
  exit 0
fi

echo "media-record: filming"
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network none \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$ROOT/tools:/tools:ro" -v "$WORK/site:/site:ro" -v "$OUT:/out" homeframe-media \
  python3 /tools/media/record.py /site /out "$@"
ls -la "$OUT"
