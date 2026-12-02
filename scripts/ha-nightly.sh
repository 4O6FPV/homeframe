#!/usr/bin/env bash
# Homeframe against one of Home Assistant's upcoming releases (docs/CI.md,
# "Home Assistant beta and dev"). The nightly workflow runs it once per channel:
#
#   scripts/ha-nightly.sh beta OUTDIR     ghcr.io/home-assistant/home-assistant:beta
#   scripts/ha-nightly.sh dev OUTDIR      ...:dev (last night's build of core's dev branch)
#
# 1. ha_tests (custom_components/homeframe) inside that image, under
#    pytest-homeassistant from Home Assistant core at the image's own revision
#    (the tag for a beta, the dev commit the image was built from), so the test
#    harness always matches the Home Assistant it tests.
# 2. the websocket contract: the image started with tools/ci/ha-live-config,
#    onboarded, and backend/tests/integration/test_ha_live_contract.py run
#    against it (the backend's client, and the mock Home Assistant compared).
#
# OUTDIR gets each step's log and junit XML, the Home Assistant log and
# result.json (tools/ci/ha_nightly.py result). Exits 1 when a step is red.
# Needs docker, git and python3; nothing here needs a secret.
set -uo pipefail

channel="${1:?usage: ha-nightly.sh beta|dev OUTDIR}"
out="${2:?usage: ha-nightly.sh beta|dev OUTDIR}"
case "$channel" in beta|dev) ;; *) echo "channel must be beta or dev" >&2; exit 2 ;; esac
REPO="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
IMAGE="ghcr.io/home-assistant/home-assistant:$channel"
PY_IMAGE="${HA_NIGHTLY_PY_IMAGE:-python:3.13}"
helper=(python3 -I "$REPO/tools/ci/ha_nightly.py")
work="$(mktemp -d)"
name="homeframe-ha-nightly-$channel-$$"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1
  # The image's root user wrote some of these.
  docker run --rm -v "$work:/w" alpine:3 rm -rf /w/cfg >/dev/null 2>&1
  rm -rf "$work"
}
trap cleanup EXIT

echo "== $IMAGE"
docker pull -q "$IMAGE" || exit 1
label() { docker inspect -f "{{index .Config.Labels \"$1\"}}" "$IMAGE"; }
version="$(label io.hass.version)"
created="$(label org.opencontainers.image.created)"
pypi="$("${helper[@]}" pypi 2>/dev/null || true)"
echo "Home Assistant $version (image built $created; PyPI's newest, betas included: ${pypi:-unknown})"

# --- Home Assistant core at the image's revision (pytest-homeassistant only) ----
core="$work/core"
git init -q "$core" && git -C "$core" remote add origin https://github.com/home-assistant/core.git
if [[ "$version" == *.dev* ]]; then
  # A dev image names no commit: take dev as it was when the image was built.
  since="$(date -u -d "$created - 3 days" +%Y-%m-%dT%H:%M:%SZ)"
  git -C "$core" fetch -q --filter=blob:none --shallow-since="$since" origin dev || exit 1
  ref="$(git -C "$core" rev-list -1 --before="$created" FETCH_HEAD)"
else
  git -C "$core" fetch -q --depth 1 --filter=blob:none origin tag "$version" || exit 1
  ref="$(git -C "$core" rev-parse "refs/tags/$version^{commit}")"
fi
git -C "$core" sparse-checkout set --no-cone /packages/pytest-homeassistant/ && git -C "$core" checkout -q "$ref" || exit 1
echo "core $ref"
meta="$(printf '{"channel":"%s","image":"%s","version":"%s","created":"%s","core_ref":"%s","pypi_latest":"%s"}' \
  "$channel" "$IMAGE" "$version" "$created" "$ref" "$pypi")"

# --- 1. the integration's tests inside the image -------------------------------
echo "== ha_tests"
if docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -e HOST_IDS="$(id -u):$(id -g)" \
    -v "$REPO:/repo:ro" -v "$core/packages/pytest-homeassistant:/pha:ro" -v "$out:/out" \
    --entrypoint sh "$IMAGE" -c '
      set -e
      cp -r /pha /tmp/pha
      python3 -I /repo/tools/ci/ha_nightly.py deps /tmp/pha/pyproject.toml > /tmp/deps.txt
      echo "installing pytest-homeassistant and:"; cat /tmp/deps.txt
      pip install -q --root-user-action=ignore --no-deps /tmp/pha
      [ ! -s /tmp/deps.txt ] || pip install -q --root-user-action=ignore -r /tmp/deps.txt
      cd /repo/ha_tests
      s=0; python3 -m pytest -p no:cacheprovider -q --junitxml=/out/ha_tests.xml || s=$?
      chown "$HOST_IDS" /out/ha_tests.xml 2>/dev/null || true
      exit "$s"' >"$out/ha_tests.log" 2>&1; then
  s_tests=ok
else
  s_tests=fail
fi
tail -n 5 "$out/ha_tests.log"

# --- 2. the websocket contract against the running image ------------------------
echo "== contract"
mkdir -p "$work/cfg" && cp "$REPO/tools/ci/ha-live-config/configuration.yaml" "$work/cfg/"
s_contract=fail
if docker run -d --name "$name" -v "$work/cfg:/config" -p 127.0.0.1::8123 "$IMAGE" >/dev/null; then
  port="$(docker port "$name" 8123/tcp | head -n 1 | sed 's/.*://')"
  url="http://127.0.0.1:$port"
  if "${helper[@]}" wait "$url" --timeout 300 >"$out/contract.log" 2>&1 \
      && HOMEFRAME_LIVE_HA_TOKEN="$("${helper[@]}" onboard "$url" 2>>"$out/contract.log")"; then
    export HOMEFRAME_LIVE_HA_TOKEN
    # The backend's own Python and locked dependencies, as its CI job installs them.
    if docker run --rm --network host -e PYTHONDONTWRITEBYTECODE=1 -e HOST_IDS="$(id -u):$(id -g)" \
        -e HOMEFRAME_LIVE_HA_URL="$url" -e HOMEFRAME_LIVE_HA_TOKEN -e HOMEFRAME_LIVE_HA_VERSION="$version" \
        -e PYTHONPATH=/repo/backend -v "$REPO:/repo:ro" -v "$out:/out" -w /repo/backend "$PY_IMAGE" sh -c '
          set -e
          pip install -q --root-user-action=ignore --disable-pip-version-check -r requirements.lock \
            "pytest>=8.3" "pytest-asyncio>=0.24"
          s=0; python -m pytest -p no:cacheprovider -q --junitxml=/out/contract.xml \
            tests/integration/test_ha_live_contract.py || s=$?
          chown "$HOST_IDS" /out/contract.xml 2>/dev/null || true
          exit "$s"' >>"$out/contract.log" 2>&1; then
      s_contract=ok
    fi
    unset HOMEFRAME_LIVE_HA_TOKEN
  fi
  docker logs "$name" >"$out/ha.log" 2>&1
fi
tail -n 5 "$out/contract.log"

"${helper[@]}" result "$out" --meta "$meta" --step "ha_tests=$s_tests" --step "contract=$s_contract"
