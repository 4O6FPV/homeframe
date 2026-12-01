#!/usr/bin/env bash
# The updater helper, end to end, on a machine with Docker (opt-in: not part of
# scripts/ci.sh). The real updater image (deploy/updater/Dockerfile) and the
# real release compose file (deploy/compose.release.yml) run a server image
# built from this tree through:
#
#   1. a request for a version that is not the newest release: refused
#   2. update 0.0.1 -> 0.0.2: the data volume copied, .env pinned by digest,
#      the new version healthy, its data migration kept
#   3. a second request at once: refused (one a minute)
#   4. roll back to 0.0.1: the image by digest and the data copy put back, the
#      data as it was before the rollback kept beside it
#   5. update to 0.0.3, which never becomes healthy: the helper puts 0.0.1 and
#      its data back by itself
#   6. update to 0.0.4, signed by a key that is not the project's: refused
#      before anything is downloaded or stopped
#   7. update to 0.0.5, whose digest is 0.0.2's image (signed by the project,
#      but for v0.0.2): refused
#
#   tools/updater-e2e/run.sh                         here (needs docker, python3)
#   E2E_RUNNER=user@host tools/updater-e2e/run.sh    on that host: copies the tree
#                                                    (as scripts/ci.sh does) and runs there
#   E2E_SERVER_BASE=<image> ...                      reuse a server image built from
#                                                    deploy/Dockerfile (target runtime)
#   E2E_KEEP=1 ...                                   leave the containers and images up
#
# GitHub and Sigstore are played locally (shim.py, mounted, never in an image):
# a registry on localhost, a cosign key made for the run, the release's
# answers written as files. Takes about 10 minutes (the helper takes one
# request a minute, and a broken release takes ~90 s to be declared unhealthy).
# Exit 0 only when every check held; the log says which did not.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

if [ -n "${E2E_RUNNER:-}" ]; then
  remote="updater-e2e/repo"
  ssh -o BatchMode=yes "$E2E_RUNNER" "mkdir -p ~/$remote"
  (cd "$ROOT" && git ls-files -co --exclude-standard -z) \
    | rsync -a --from0 --files-from=- "$ROOT/" "$E2E_RUNNER:$remote/"
  exec ssh -o BatchMode=yes "$E2E_RUNNER" \
    "E2E_SERVER_BASE='${E2E_SERVER_BASE:-}' E2E_KEEP='${E2E_KEEP:-}' bash ~/$remote/tools/updater-e2e/run.sh"
fi

command -v docker >/dev/null || { echo "updater-e2e: no docker here"; exit 2; }

RUN="hf-e2e-$(date +%s)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/updater-e2e.XXXXXX")"
PORT="${E2E_REGISTRY_PORT:-$((20000 + RANDOM % 20000))}"
REG="localhost:$PORT"
IMG="$REG/e2e/homeframe"
UPDATER="hf-e2e/updater:$RUN"
BASE="${E2E_SERVER_BASE:-hf-e2e/server:$RUN}"
PROJECT="$WORK/project"
FAILS=0
mkdir -p "$PROJECT" "$WORK/shim" "$WORK/keys/public" "$WORK/keys/private" "$WORK/keys/rogue" "$WORK/release"

log() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*"; }
ok() { log "PASS $*"; }
bad() { log "FAIL $*"; FAILS=$((FAILS + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }

cleanup() {
  local rc=$?
  if [ "${E2E_KEEP:-}" = 1 ]; then
    log "kept: project $PROJECT, registry hf-e2e-registry-$RUN"
    exit $rc
  fi
  (cd "$PROJECT" 2>/dev/null && dc --profile updater down -v --remove-orphans >/dev/null 2>&1) || true
  docker rm -f "hf-e2e-registry-$RUN" >/dev/null 2>&1 || true
  docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -E "^($REG/|hf-e2e/[a-z]+:$RUN$)" \
    | xargs -r docker rmi -f >/dev/null 2>&1 || true
  docker image ls --digests --format '{{.Repository}}@{{.Digest}}' | grep -E "^$REG/" \
    | xargs -r docker rmi -f >/dev/null 2>&1 || true
  # Files the containers wrote as root (the keys) are removed by a container.
  docker run --rm -v "$WORK:/w" alpine:3.20 rm -rf /w/keys >/dev/null 2>&1 || true
  rm -rf "$WORK"
  exit $rc
}
trap cleanup EXIT

# --- images -------------------------------------------------------------------------
log "building the updater image (deploy/updater/Dockerfile) as $UPDATER"
docker build -q -f "$ROOT/deploy/updater/Dockerfile" -t "$UPDATER" "$ROOT" >/dev/null
if [ -z "${E2E_SERVER_BASE:-}" ]; then
  log "building the server image (deploy/Dockerfile, target runtime): several minutes"
  docker build -q -f "$ROOT/deploy/Dockerfile" --target runtime --build-arg HOMEFRAME_BUILD_SHA=e2e \
    -t "$BASE" "$ROOT" >/dev/null
fi
for spec in 0.0.1:ok 0.0.2:ok 0.0.3:broken 0.0.4:ok; do
  v="${spec%%:*}"
  docker build -q -f "$HERE/release.Dockerfile" --build-arg BASE="$BASE" --build-arg VERSION="$v" \
    --build-arg MODE="${spec#*:}" -t "$IMG:$v" "$HERE" >/dev/null
done

log "registry on $REG"
docker run -d --name "hf-e2e-registry-$RUN" -p "127.0.0.1:$PORT:5000" registry:2.8.3 >/dev/null
for _ in $(seq 30); do curl -fsS "http://$REG/v2/" >/dev/null 2>&1 && break; sleep 1; done
declare -A DIGEST
for v in 0.0.1 0.0.2 0.0.3 0.0.4; do
  docker push -q "$IMG:$v" >/dev/null
  DIGEST[$v]="$(docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$IMG:$v" | grep "^$IMG@" | head -1 | cut -d@ -f2)"
  log "  $v = ${DIGEST[$v]}"
done

# Keys made for this run (no password): the project's, and a stranger's.
cosign() { docker run --rm --network host -e COSIGN_PASSWORD= -v "$WORK/keys:/keys" -w /keys \
  --entrypoint cosign "$UPDATER" "$@"; }
cosign generate-key-pair --output-key-prefix private/cosign >/dev/null 2>&1
cosign generate-key-pair --output-key-prefix rogue/cosign >/dev/null 2>&1
docker run --rm -v "$WORK/keys:/keys" alpine:3.20 sh -c 'mv /keys/private/cosign.pub /keys/public/ && chmod -R a+rX /keys/public'
for v in 0.0.1 0.0.2 0.0.3; do
  cosign sign --yes --key private/cosign.key --tlog-upload=false --allow-insecure-registry \
    -a "tag=v$v" "$IMG@${DIGEST[$v]}" >/dev/null 2>&1
done
cosign sign --yes --key rogue/cosign.key --tlog-upload=false --allow-insecure-registry \
  -a "tag=v0.0.4" "$IMG@${DIGEST[0.0.4]}" >/dev/null 2>&1
# 0.0.4 is only in the registry: the helper must never fetch it.
docker rmi "$IMG:0.0.4" "$IMG@${DIGEST[0.0.4]}" >/dev/null 2>&1 || true

# --- the install -----------------------------------------------------------------------
cp "$ROOT/deploy/compose.release.yml" "$PROJECT/compose.yml"
cp "$HERE/compose.override.yml" "$PROJECT/compose.override.yml"
cp "$HERE/shim.py" "$WORK/shim/shim.py"
cat >"$PROJECT/.env" <<EOF
HOMEFRAME_IMAGE=$IMG:0.0.1
HOMEFRAME_DIR=$PROJECT
E2E_DIR=$WORK
E2E_REGISTRY=$REG
E2E_UPDATER_IMAGE=$UPDATER
EOF

release() {  # release VERSION: the newest release on "GitHub" is now VERSION
  local v="$1"
  printf '{"tag_name": "v%s", "draft": false, "prerelease": false, "assets": [{"name": "image-digests.txt", "browser_download_url": "https://github.com/e2e/homeframe-e2e/releases/download/v%s/image-digests.txt"}]}\n' "$v" "$v" >"$WORK/release/release.json"
  printf '%s  %s\n%s  %s-updater\n' "${DIGEST[$v]}" "$IMG" "sha256:$(printf '0%.0s' $(seq 64))" "$IMG" >"$WORK/release/image-digests.txt"
}
release 0.0.1

cd "$PROJECT"
# Compose from the host when it has it, else the updater image's own (the CI
# runner has the Docker engine and CLI only).
if docker compose version >/dev/null 2>&1; then
  dc() { docker compose "$@"; }
else
  dc() { docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PROJECT:$PROJECT" -v "$WORK:$WORK:ro" \
    -w "$PROJECT" --entrypoint docker "$UPDATER" compose "$@"; }
fi
in_updater() { docker exec hf-e2e-updater "$@"; }
in_server() { docker exec hf-e2e-server "$@"; }

wait_healthy() {  # wait_healthy SECONDS
  local end=$((SECONDS + $1)) id
  while [ $SECONDS -lt $end ]; do
    id="$(dc ps -q server 2>/dev/null || true)"
    [ -n "$id" ] && [ "$(docker inspect -f '{{.State.Health.Status}}' "$id" 2>/dev/null)" = healthy ] && return 0
    sleep 3
  done
  return 1
}
status() { in_updater cat /updates/status.json; }
field() { python3 -c 'import json,sys; d=json.load(sys.stdin);
for k in sys.argv[1].split("."): d = d.get(k) if isinstance(d, dict) else None
print("" if d is None else (json.dumps(d) if isinstance(d, (dict, list, bool)) else d))' "$1"; }
ask() {  # ask ACTION [VERSION]: as the server asks (system/server_update.py ask_helper), its id
  in_server python -c 'import sys; from homeframe.system.server_update import ask_helper; print(ask_helper(*sys.argv[1:]))' "$@"
}
wait_request() {  # wait_request ID SECONDS: the helper's last word on it
  local end=$((SECONDS + $2)) s
  while [ $SECONDS -lt $end ]; do
    s="$(status 2>/dev/null || true)"
    if [ "$(printf '%s' "$s" | field request 2>/dev/null)" = "$1" ]; then
      case "$(printf '%s' "$s" | field state)" in done|failed) printf '%s' "$s"; return 0 ;; esac
    fi
    sleep 2
  done
  status
  return 1
}
running_image() { docker inspect -f '{{.Image}}' "$(dc ps -q server)"; }
image_id() { docker image inspect -f '{{.Id}}' "$1"; }
env_image() { grep '^HOMEFRAME_IMAGE=' "$PROJECT/.env" | cut -d= -f2-; }
data_has() { in_updater test -e "/homeframe-data/$1"; }
data_lacks() { ! in_updater test -e "/homeframe-data/$1"; }
owners_ok() {  # every file in the data volume still the server's (uid 10001), and some there
  in_updater python -c 'import os, sys
seen = bad = 0
for root, dirs, files in os.walk("/homeframe-data"):
    for n in dirs + files:
        seen += 1
        bad += os.lstat(os.path.join(root, n)).st_uid != 10001
sys.exit(0 if seen and not bad else 1)'
}
archive_list() { in_updater python -c 'import sys, tarfile; print("\n".join(m.name + " " + str(m.uid) for m in tarfile.open(sys.argv[1]).getmembers()))' "/state/$1"; }
state() { in_updater cat /state/state.json; }
gap() { log "waiting out the helper's one-request-a-minute"; sleep 62; }

log "starting compose with the updater profile"
dc --profile updater up -d >/dev/null 2>&1
check "0.0.1 healthy" wait_healthy 180
for _ in $(seq 30); do status >/dev/null 2>&1 && break; sleep 2; done
check "the helper is alive (status.json, seen by the server)" \
  test -n "$(in_server python -c 'import json; from homeframe.system.server_update import helper_status; s = helper_status(); print(json.dumps(s) if s else "")')"
check "the server told the helper its version" \
  test "$(in_updater cat /updates/server.json | field version)" = 0.0.1
in_server sh -c 'echo seed > /data/e2e-seed'
SEED_KEYS="$(in_updater sh -c 'cd /homeframe-data && find . -type f -name "*.key" -o -type f -name "secret*" | sort | xargs -r sha256sum')"

# 1. not the newest
release 0.0.2
rid="$(ask update 0.0.3)"
s="$(wait_request "$rid" 120)" || true
check "an update to a version that is not the newest is refused" \
  sh -c 'printf "%s" "$1" | grep -q "is not the newest published release"' _ "$s"
gap

# 2. update 0.0.1 -> 0.0.2
started_before="$(docker inspect -f '{{.State.StartedAt}}' hf-e2e-server)"
rid="$(ask update 0.0.2)"
s="$(wait_request "$rid" 600)" || true
check "update 0.0.2: done" test "$(printf '%s' "$s" | field state)" = done
check "update 0.0.2: .env pinned by digest" test "$(env_image)" = "$IMG@${DIGEST[0.0.2]}"
check "update 0.0.2: the server runs 0.0.2's image" test "$(running_image)" = "$(image_id "$IMG@${DIGEST[0.0.2]}")"
check "update 0.0.2: healthy" wait_healthy 60
check "update 0.0.2: the server says 0.0.2" test "$(in_updater cat /updates/server.json | field version)" = 0.0.2
check "update 0.0.2: data kept" data_has e2e-seed
check "update 0.0.2: its migration ran on the data" data_has e2e-written-by-0.0.2
check "update 0.0.2: owners kept" owners_ok
check "update 0.0.2: state current" test "$(state | field current.version)" = 0.0.2
check "update 0.0.2: state previous by digest" test "$(state | field previous.image)" = "$IMG@${DIGEST[0.0.1]}"
check "update 0.0.2: Roll back offered" test "$(status | field can_roll_back)" = true
list="$(archive_list data-before-0.0.1.tar.gz)"
check "update 0.0.2: the copy holds the data as it was" sh -c 'printf "%s\n" "$1" | grep -q "^e2e-seed 10001$"' _ "$list"
check "update 0.0.2: the copy is from before the migration" sh -c '! printf "%s\n" "$1" | grep -q e2e-written-by-0.0.2' _ "$list"
check "update 0.0.2: only the one copy" test "$(in_updater sh -c 'ls /state | grep -c "^data-"')" = 1

# 3. at once again
rid="$(ask rollback)"
s="$(wait_request "$rid" 60)" || true
check "a second request within the minute is refused" sh -c 'printf "%s" "$1" | grep -q "Too soon"' _ "$s"
check "... and nothing moved" test "$(env_image)" = "$IMG@${DIGEST[0.0.2]}"
gap

# 4. roll back
in_server sh -c 'echo later > /data/e2e-after-update'
rid="$(ask rollback)"
s="$(wait_request "$rid" 600)" || true
check "rollback: done" test "$(printf '%s' "$s" | field state)" = done
check "rollback: .env back on 0.0.1 by digest" test "$(env_image)" = "$IMG@${DIGEST[0.0.1]}"
check "rollback: the server runs 0.0.1's image" test "$(running_image)" = "$(image_id "$IMG@${DIGEST[0.0.1]}")"
check "rollback: healthy" wait_healthy 120
check "rollback: the server says 0.0.1" test "$(in_updater cat /updates/server.json | field version)" = 0.0.1
check "rollback: the data copy is back (seed)" data_has e2e-seed
check "rollback: 0.0.2's migration is gone" data_lacks e2e-written-by-0.0.2
check "rollback: what was written since is gone from the data" data_lacks e2e-after-update
check "rollback: owners kept" owners_ok
check "rollback: the server's keys are the ones from before" \
  test "$(in_updater sh -c 'cd /homeframe-data && find . -type f -name "*.key" -o -type f -name "secret*" | sort | xargs -r sha256sum')" = "$SEED_KEYS"
kept="$(archive_list data-before-rollback.tar.gz)"
check "rollback: the data as it was before the rollback is kept" \
  sh -c 'printf "%s\n" "$1" | grep -q "^e2e-after-update 10001$" && printf "%s\n" "$1" | grep -q "^e2e-written-by-0.0.2 "' _ "$kept"
check "rollback: state current 0.0.1, nothing to go back to" \
  test "$(state | field current.version)/$(state | field previous)/$(status | field can_roll_back)" = "0.0.1//false"
gap

# 5. a release that never becomes healthy
release 0.0.3
before_state="$(state)"
rid="$(ask update 0.0.3)"
s="$(wait_request "$rid" 600)" || true
check "broken 0.0.3: failed" test "$(printf '%s' "$s" | field state)" = failed
check "broken 0.0.3: says it put 0.0.1 back" sh -c 'printf "%s" "$1" | grep -q "0.0.3 did not start; the helper put 0.0.1 back"' _ "$s"
check "broken 0.0.3: .env back on 0.0.1" test "$(env_image)" = "$IMG@${DIGEST[0.0.1]}"
check "broken 0.0.3: healthy on 0.0.1 again" wait_healthy 180
check "broken 0.0.3: the server runs 0.0.1's image" test "$(running_image)" = "$(image_id "$IMG@${DIGEST[0.0.1]}")"
check "broken 0.0.3: what it wrote to the data is gone" data_lacks e2e-written-by-0.0.3
check "broken 0.0.3: the data is back (seed)" data_has e2e-seed
check "broken 0.0.3: owners kept" owners_ok
check "broken 0.0.3: state unchanged" test "$(state)" = "$before_state"
check "broken 0.0.3: no copy left behind" test -z "$(in_updater sh -c 'ls -a /state | grep -E "\.(new|part)$"' || true)"
gap

# 6. signed by somebody else
release 0.0.4
started="$(docker inspect -f '{{.State.StartedAt}}' hf-e2e-server)"
rid="$(ask update 0.0.4)"
s="$(wait_request "$rid" 300)" || true
check "0.0.4 signed by another key: refused" test "$(printf '%s' "$s" | field state)" = failed
check "0.0.4: refused at the signature" sh -c 'printf "%s" "$1" | grep -q "cosign verify failed"' _ "$s"
check "0.0.4: never downloaded" sh -c '! docker image inspect "$1" >/dev/null 2>&1' _ "$IMG@${DIGEST[0.0.4]}"
check "0.0.4: the server was never stopped" test "$(docker inspect -f '{{.State.StartedAt}}' hf-e2e-server)" = "$started"
check "0.0.4: .env untouched" test "$(env_image)" = "$IMG@${DIGEST[0.0.1]}"

gap

# 7. the project's own signature, but for another version: 0.0.5 names 0.0.2's
# image, which was signed for v0.0.2 only
DIGEST[0.0.5]="${DIGEST[0.0.2]}"
release 0.0.5
started="$(docker inspect -f '{{.State.StartedAt}}' hf-e2e-server)"
rid="$(ask update 0.0.5)"
s="$(wait_request "$rid" 300)" || true
check "0.0.5 (0.0.2's image, signed for v0.0.2): refused at the signature" \
  sh -c 'printf "%s" "$1" | grep -q "\"state\": \"failed\"" && printf "%s" "$1" | grep -q "cosign verify failed"' _ "$s"
check "0.0.5: the server was never stopped" test "$(docker inspect -f '{{.State.StartedAt}}' hf-e2e-server)" = "$started"
check "0.0.5: .env untouched" test "$(env_image)" = "$IMG@${DIGEST[0.0.1]}"

log "helper's log (last lines):"
docker logs --tail 5 hf-e2e-updater 2>&1 | sed 's/^/  /'
if [ "$FAILS" -gt 0 ]; then
  log "UPDATER-E2E RED: $FAILS check(s) failed"
  exit 1
fi
log "UPDATER-E2E GREEN"
