#!/usr/bin/env bash
# Run the audio-capture lab (lab.py) in its container. Makes no sound: the
# container has no sound card. OUT gets the logs and results.json.
# `run.sh agent` runs the agent's own stream instead (agent_stream.py).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OUT="${OUT:-$here/out}"
mkdir -p "$OUT"
script=lab.py
[[ "${1:-}" == agent ]] && script=agent_stream.py
docker build -q -t pilab-audio:trixie "$here" >/dev/null
exec docker run --rm --network none --cpus "${CPUS:-2}" --shm-size 512m \
  -e LAB_SECONDS="${LAB_SECONDS:-40}" \
  -v "$here":/lab:ro -v "$here/../../../agent":/agent:ro -v "$OUT":/out \
  pilab-audio:trixie dbus-run-session -- python3 "/lab/$script"
