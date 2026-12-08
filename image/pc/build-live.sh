#!/usr/bin/env bash
# Build the Homeframe setup stick for a mini PC: a live Debian 13 (amd64) that
# starts straight into Homeframe's own setup screen and installs from itself,
# with no network (image/pc/live/README.md says how it is put together).
#
#   image/pc/build-live.sh            -> image/pc/out/homeframe-pc-amd64-setup.iso (+ .sha256)
#                                        and pc-amd64-setup-packages.txt: every
#                                        package on the stick (`name version`),
#                                        read from the system itself.
#   HF_TEST=1 NAME=homeframe-pc-amd64-setup-TEST.iso image/pc/build-live.sh
#                                     a TEST build: a root shell on the serial
#                                     port, hostapd and the test hooks
#                                     (image/pc/test-vm-live.sh). Never publish.
#   HF_EXTRA="homeframe.server=http://host:8080"   added to the kernel command line
#   HF_SNAPSHOT=20261201T000000Z      packages from snapshot.debian.org at that
#                                     time (a build that can be repeated)
#   HF_FAST=1                         light compression (a quick test build)
#
# Runs in Docker (debian:trixie), niced, on at most CI_CPUS cores. The
# container needs CAP_SYS_ADMIN: installing packages into the new system
# mounts its /proc. Signing is the release workflow's job; this writes the
# sha256.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="${OUT:-image/pc/out}"
NAME="${NAME:-homeframe-pc-amd64-setup.iso}"
mkdir -p "$OUT"
# A build with a root shell must never look like a release.
if [[ "${HF_TEST:-0}" == 1 && "$NAME" != *TEST* ]]; then
  echo "HF_TEST=1 opens a root shell on the serial port: NAME must contain TEST" >&2
  exit 2
fi
if [[ "${HF_TEST:-0}" != 1 && "$NAME" == *TEST* ]]; then
  echo "NAME says TEST but HF_TEST is not 1" >&2
  exit 2
fi
case "$NAME" in
  *TEST*) MANIFEST="${NAME%.iso}-packages.txt" ;;
  homeframe-pc-amd64.iso) MANIFEST=pc-amd64-packages.txt ;;
  *) MANIFEST=pc-amd64-setup-packages.txt ;;
esac
docker volume create homeframe-live-cache >/dev/null
SRC="$(mktemp -d)"; trap 'rm -rf "$SRC"' EXIT
# Only what git tracks (an archive made here): no local venv, token or key.
git archive --format=tar HEAD agent > "$SRC/agent.tar"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' agent/hadash_agent/__init__.py)"
docker run --rm --cpus="${CI_CPUS:-3}" --cpu-shares=512 \
  --cap-add SYS_ADMIN --security-opt apparmor=unconfined --security-opt seccomp=unconfined \
  -e HF_TEST="${HF_TEST:-0}" -e HF_EXTRA="${HF_EXTRA:-}" -e HF_SNAPSHOT="${HF_SNAPSHOT:-}" \
  -e HF_FAST="${HF_FAST:-0}" -e NAME="$NAME" -e MANIFEST="$MANIFEST" -e VERSION="$VERSION" \
  -e OWNER="$(id -u):$(id -g)" -e SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" \
  -v "$SRC/agent.tar:/src/agent.tar:ro" -v "$PWD/image/pc/live:/src/live:ro" \
  -v "$PWD/image/pc/files:/src/files:ro" -v "$PWD/image/brand:/src/brand:ro" \
  -v "$PWD/tv-app/app/src/main/res/font:/src/fonts:ro" \
  -v "$PWD/$OUT:/out" -v homeframe-live-cache:/cache \
  debian:trixie nice -n 10 bash /src/live/build-in-container.sh
