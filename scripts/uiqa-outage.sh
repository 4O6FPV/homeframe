#!/usr/bin/env bash
# The outage checks (#134, tools/uiqa/crawl/outage.py): a bedside screen in
# Chromium against the demo server, the server process stopped and started
# again, then the demo house's Home Assistant. An alarm must ring with the
# server down, and the screen must say so calmly and catch up when it is back.
#
#   scripts/uiqa-outage.sh [OUT]
#
# Two containers, at reduced CPU weight: the demo image (deploy/Dockerfile
# --target demo) with its outage control on 127.0.0.1:8125 (demo/run.py), and
# the Playwright image driving Chromium on the demo's network. Run it on the CI
# runner (ci.sh `step outage`), not on a house server. Exit status: nonzero on
# any failed check. Takes about four minutes (it waits for an alarm's minute).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.uiqa-outage}"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL" --init)
PW_IMAGE=mcr.microsoft.com/playwright/python:v1.62.0-noble
DEMO_IMAGE=homeframe-demo:outage
DEMO="hf-outage-demo-$$"
cleanup() { docker rm -f "$DEMO" >/dev/null 2>&1 || true; }
trap cleanup EXIT
mkdir -p "$OUT"

nice -n 10 docker build -q --target demo -f deploy/Dockerfile -t "$DEMO_IMAGE" . >"$OUT/demo-build.log" 2>&1 \
  || { tail -20 "$OUT/demo-build.log"; exit 2; }
# The real clock (no HOMEFRAME_DEMO_NOW): the alarm rings at a real minute.
docker run -d --name "$DEMO" --label homelab.ephemeral=true "${LIMITS[@]}" \
  -e HOMEFRAME_DEMO_CONTROL_PORT=8125 "$DEMO_IMAGE" >/dev/null
for _ in $(seq 1 90); do
  docker logs "$DEMO" 2>&1 | grep -q '^demo: ready' && break
  sleep 1
done
docker logs "$DEMO" 2>&1 | grep -q '^demo: ready' || { docker logs "$DEMO" 2>&1 | tail -20; echo "uiqa-outage: the demo did not start"; exit 2; }

rc=0
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host --network "container:$DEMO" \
  -v "$ROOT/tools:/w/tools:ro" -v "$OUT:/out" -w /w "$PW_IMAGE" \
  sh -c 'pip -q install --break-system-packages --root-user-action=ignore playwright==1.62.0 >/dev/null 2>&1; \
         nice -n 10 python3 -m tools.uiqa.crawl.outage /out --server http://127.0.0.1:8080 --control http://127.0.0.1:8125; rc=$?; \
         chown -R '"$(id -u):$(id -g)"' /out; exit $rc' || rc=$?
docker logs "$DEMO" >"$OUT/demo.log" 2>&1 || true
exit $rc
