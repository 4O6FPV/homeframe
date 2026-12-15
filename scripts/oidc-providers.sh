#!/usr/bin/env bash
# Signing out, both directions, against real identity providers (#239, from
# #159; docs/OIDC-SIGN-IN.md, "Checked against real providers").
# tools/ci/oidc_e2e.py, run in this branch's Homeframe image, signs in through
# each provider and checks Homeframe-initiated sign-out (RP-initiated logout)
# and the provider's back-channel and front-channel logout, with the AI
# assistant connected in each session.
#
#   scripts/oidc-providers.sh [OUT] [keycloak] [authentik]    (default: both)
#
# Every container is on one Docker network with no way out, under made-up
# names (*.oidc.internal); the providers' accounts, secrets and passwords are
# made up per run and thrown away with the containers. Nothing here talks to a
# real identity provider. Pinned images: bump them here, by hand. Run it on the
# CI runner (ci.sh `step oidc-providers`), not on a house server. About four
# minutes with the images present (Keycloak and Authentik take a minute or two
# to start); the first run pulls about 1.5 GB.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
ROOT="$(pwd)"
OUT="${1:-$ROOT/.oidc-providers}"
shift || true
PROVIDERS=("$@")
[ ${#PROVIDERS[@]} -eq 0 ] && PROVIDERS=(keycloak authentik)
KEYCLOAK_IMAGE=quay.io/keycloak/keycloak:26.8.2
AUTHENTIK_IMAGE=ghcr.io/goauthentik/server:2026.11.0
POSTGRES_IMAGE=postgres:17-alpine
HF_IMAGE=homeframe-oidc-e2e:local
# Chromium for the front-channel frame (tools/ci/oidc_browser.py): the same
# Playwright as the outage check, installed once into a local image.
PW_VERSION=1.62.0
PW_IMAGE="homeframe-oidc-browser:pw$PW_VERSION"
SHARES="${CI_CPU_SHARES:-512}"
LIMITS=(--cpu-shares="$SHARES" --label homelab.ephemeral=true)
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
[ -n "${CI_DOCKER_LABEL:-}" ] && LIMITS+=(--label "$CI_DOCKER_LABEL")
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

RUN="$$"
NET="hf-oidc-$RUN"
STARTED=()
cleanup() {
  for name in "${STARTED[@]}"; do
    docker logs "$name" >"$OUT/$name.log" 2>&1 || true
    docker rm -f "$name" >/dev/null 2>&1 || true
  done
  docker network rm "$NET" >/dev/null 2>&1 || true
  [ -n "${HANDOFF:-}" ] && rm -rf "$HANDOFF"
}
trap cleanup EXIT
secret() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
wants() { case " ${PROVIDERS[*]} " in *" $1 "*) return 0 ;; esac; return 1; }

echo "== images"
nice -n 10 docker build -q --target runtime -f deploy/Dockerfile -t "$HF_IMAGE" . >"$OUT/build.log" 2>&1 \
  || { tail -20 "$OUT/build.log"; exit 2; }
wants keycloak && { docker pull -q "$KEYCLOAK_IMAGE" >/dev/null || exit 2; }
if wants keycloak && ! docker image inspect "$PW_IMAGE" >/dev/null 2>&1; then
  printf 'FROM mcr.microsoft.com/playwright/python:v%s-noble\nRUN pip install -q --break-system-packages --root-user-action=ignore playwright==%s\n' \
    "$PW_VERSION" "$PW_VERSION" | docker build -q --label homelab.ephemeral=false -t "$PW_IMAGE" - >/dev/null || exit 2
fi
wants authentik && { docker pull -q "$AUTHENTIK_IMAGE" >/dev/null && docker pull -q "$POSTGRES_IMAGE" >/dev/null || exit 2; }

# A subnet of 172.16.0.0/16, which Docker's own pools leave alone: when they
# are busy Docker hands out 192.168.x, which the runner's egress firewall
# refuses even between two containers.
made=0
for _ in 1 2 3 4 5 6 7 8; do
  if docker network create --internal --label homelab.ephemeral=true \
      --subnet "172.16.$((RANDOM % 256)).0/24" "$NET" >/dev/null 2>&1; then
    made=1
    break
  fi
done
[ "$made" -eq 1 ] || { echo "oidc-providers: no free subnet for the network"; exit 2; }
ENV=()

if wants keycloak; then
  KC_PASSWORD="$(secret)"
  STARTED+=("oidc-keycloak-$RUN")
  docker run -d --name "oidc-keycloak-$RUN" "${LIMITS[@]}" --memory=1500m \
    --network "$NET" --network-alias keycloak.oidc.internal \
    -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD="$KC_PASSWORD" \
    -e KC_HOSTNAME=http://keycloak.oidc.internal:8080 -e KC_HTTP_ENABLED=true \
    "$KEYCLOAK_IMAGE" start-dev >/dev/null || exit 2
  ENV+=(-e "OIDC_E2E_KEYCLOAK_PASSWORD=$KC_PASSWORD")
  # The real browser, waiting for the driver to hand it Keycloak's front channel.
  HANDOFF="$(mktemp -d)"
  chmod 777 "$HANDOFF"
  STARTED+=("oidc-browser-$RUN")
  docker run -d --name "oidc-browser-$RUN" "${LIMITS[@]}" --ipc=host --network "$NET" \
    --network-alias evil.oidc.internal -v "$HANDOFF:/handoff" \
    -v "$ROOT/tools/ci/oidc_browser.py:/e2e/oidc_browser.py:ro" "$PW_IMAGE" \
    python3 /e2e/oidc_browser.py /handoff >/dev/null || exit 2
  ENV+=(-e OIDC_E2E_HANDOFF=/handoff -v "$HANDOFF:/handoff")
fi

if wants authentik; then
  PG_PASSWORD="$(secret)"
  AK_TOKEN="$(secret)"
  AK_ENV=(-e AUTHENTIK_SECRET_KEY="$(secret)$(secret)" -e AUTHENTIK_POSTGRESQL__HOST=postgres.oidc.internal
          -e AUTHENTIK_POSTGRESQL__USER=authentik -e AUTHENTIK_POSTGRESQL__NAME=authentik
          -e AUTHENTIK_POSTGRESQL__PASSWORD="$PG_PASSWORD" -e AUTHENTIK_BOOTSTRAP_PASSWORD="$(secret)"
          -e AUTHENTIK_BOOTSTRAP_TOKEN="$AK_TOKEN" -e AUTHENTIK_BOOTSTRAP_EMAIL=admin@example.test
          -e AUTHENTIK_WEB__BASE_URL=http://authentik.oidc.internal:9000
          -e AUTHENTIK_ERROR_REPORTING__ENABLED=false -e AUTHENTIK_DISABLE_UPDATE_CHECK=true
          -e AUTHENTIK_DISABLE_STARTUP_ANALYTICS=true)
  STARTED+=("oidc-postgres-$RUN")
  docker run -d --name "oidc-postgres-$RUN" "${LIMITS[@]}" --network "$NET" \
    --network-alias postgres.oidc.internal -e POSTGRES_USER=authentik -e POSTGRES_DB=authentik \
    -e POSTGRES_PASSWORD="$PG_PASSWORD" "$POSTGRES_IMAGE" >/dev/null || exit 2
  STARTED+=("oidc-authentik-$RUN" "oidc-authentik-worker-$RUN")
  docker run -d --name "oidc-authentik-$RUN" "${LIMITS[@]}" --memory=1500m --network "$NET" \
    --network-alias authentik.oidc.internal "${AK_ENV[@]}" "$AUTHENTIK_IMAGE" server >/dev/null || exit 2
  docker run -d --name "oidc-authentik-worker-$RUN" "${LIMITS[@]}" --memory=1500m --network "$NET" \
    "${AK_ENV[@]}" "$AUTHENTIK_IMAGE" worker >/dev/null || exit 2
  ENV+=(-e "OIDC_E2E_AUTHENTIK_TOKEN=$AK_TOKEN")
fi

echo "== Homeframe ($(git rev-parse --short HEAD 2>/dev/null)) against ${PROVIDERS[*]}"
rc=0
docker run --rm --name "oidc-homeframe-$RUN" "${LIMITS[@]}" --network "$NET" \
  --network-alias homeframe.oidc.internal "${ENV[@]}" -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$ROOT/tools/ci/oidc_e2e.py:/e2e/oidc_e2e.py:ro" --entrypoint python "$HF_IMAGE" \
  -I /e2e/oidc_e2e.py "${PROVIDERS[@]}" 2>&1 | tee "$OUT/e2e.log"
rc=${PIPESTATUS[0]}
exit "$rc"
