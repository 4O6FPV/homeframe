#!/usr/bin/env bash
# The deploy, as one command: gate, build, start, prove.
#
#   deploy/deploy.sh [--yes] [--skip-gate] [gate.sh arguments, e.g. --e2e]
#
# 1. scripts/gate.sh — lint, typecheck, vitest, both pytest suites, the bundle
#    build and its budget; `--e2e` adds Playwright (daytime).
# 2. deploy/build.sh — the image, tagged by commit.
# 3. docker compose up -d server — every wall reloads once when the build id
#    moves, which is why this asks before it does it: a resting kitchen shows
#    its board for a second and re-enters the saver. Do it at a quiet hour.
# 4. /healthz — the build id before and after, from the server, so "deployed"
#    means the server is serving the new bundle and not that a command exited 0.
#
# What it does NOT do: change a served browser flag on a panel. Flags land
# only when an agent restarts (its sync runs at start and adoption; heartbeat
# replies carry none), so a tiers.py change is paired with
# `systemctl restart hadash-agent` on each Pi at uptime > 600 s — see
# docs/UPGRADE.md.

set -euo pipefail
cd "$(dirname "$0")/.."

HOMEFRAME_URL="${HOMEFRAME_URL:-http://127.0.0.1:8080}"
YES=0
SKIP_GATE=0
GATE_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --yes) YES=1 ;;
    --skip-gate) SKIP_GATE=1 ;;
    *) GATE_ARGS+=("$arg") ;;
  esac
done

build_id() {
  curl -fsS "${HOMEFRAME_URL}/healthz" | python3 -c 'import json,sys; print(json.load(sys.stdin)["build"])'
}

# A rollback pin left in .env would make the next plain `docker compose up`
# flip back to the old image after this deploy. Refuse rather than deploy
# something the next restart undoes.
if [ -f .env ] && grep -qE '^HOMEFRAME_BUILD=.+' .env; then
  echo "deploy.sh: .env pins HOMEFRAME_BUILD=$(grep -E '^HOMEFRAME_BUILD=' .env | cut -d= -f2-)." >&2
  echo "deploy.sh: remove the pin (the rollback is over) before deploying a new build." >&2
  exit 1
fi

if [ "${SKIP_GATE}" -eq 0 ]; then
  scripts/gate.sh "${GATE_ARGS[@]}"
else
  echo "deploy.sh: gate skipped on request"
fi

TAG="$(deploy/build.sh | tail -n 1)"
BEFORE="$(build_id || echo none)"

echo
echo "deploy.sh: about to start ${TAG} (serving build ${BEFORE})."
echo "deploy.sh: every connected wall reloads once when the build id changes."
if [ "${YES}" -ne 1 ]; then
  read -r -p "deploy.sh: continue? [y/N] " answer
  case "${answer}" in y|Y|yes) ;; *) echo "deploy.sh: stopped before starting"; exit 1 ;; esac
fi

HOMEFRAME_BUILD=latest docker compose up -d server

# Healthy, and serving a different bundle than before.
for _ in $(seq 1 30); do
  if curl -fsS "${HOMEFRAME_URL}/healthz" >/dev/null 2>&1; then break; fi
  sleep 2
done
AFTER="$(build_id)"
echo "deploy.sh: healthz build ${BEFORE} -> ${AFTER}"
if [ "${AFTER}" = "${BEFORE}" ]; then
  echo "deploy.sh: the build id did not move — the bundle is unchanged, or the old container is still serving" >&2
fi
PREVIOUS="$(docker images homeframe-local/server --format '{{.Tag}}' | grep -vE '^(latest|0\.1\.0)$' | sed -n 2p || true)"
echo "deploy.sh: rollback with  HOMEFRAME_BUILD=${PREVIOUS:-<previous sha>} docker compose up -d server"
echo "deploy.sh: then check one panel picked up the new bundle (frontend/e2e/which-bundle.mjs)."
