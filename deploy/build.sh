#!/usr/bin/env bash
# Build the backend image and name it after the commit it came from.
#
# `docker compose up -d --build` used to be the whole deploy, and it re-tagged
# `homeframe-local/server:0.1.0` in place every time — so the moment a build finished,
# the image that had been serving the walls had no name and nothing to roll
# back to. Every build is now tagged twice: `homeframe-local/server:<sha>` stays
# forever, `homeframe-local/server:latest` moves. `HOMEFRAME_BUILD=<sha> docker compose
# up -d server` is the rollback (docs/UPGRADE.md, "Going back a version").
#
# Refuses a dirty tree: a tag is only worth having if the sha it carries is
# the code in the image. `--allow-dirty` tags `<sha>-dirty` for a local try.
#
#   deploy/build.sh [--allow-dirty] [--no-cache]
#
# Prints the sha tag on its last line, so a wrapper can capture it.

set -euo pipefail
cd "$(dirname "$0")/.."

ALLOW_DIRTY=0
BUILD_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --allow-dirty) ALLOW_DIRTY=1 ;;
    --no-cache) BUILD_ARGS+=(--no-cache) ;;
    *) echo "build.sh: unknown argument $arg" >&2; exit 2 ;;
  esac
done

SHA="$(git rev-parse --short=12 HEAD)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  if [ "$ALLOW_DIRTY" -ne 1 ]; then
    echo "build.sh: the tree has uncommitted changes; commit them or pass --allow-dirty" >&2
    exit 1
  fi
  SHA="${SHA}-dirty"
fi
TAG="homeframe-local/server:${SHA}"

# `HOMEFRAME_BUILD=latest` on the command line beats a rollback pin in .env:
# without it a pinned .env would have this build overwrite the very tag the
# pin was protecting.
echo "build.sh: building ${TAG}"
HOMEFRAME_BUILD=latest docker compose build "${BUILD_ARGS[@]}" \
  --build-arg "HOMEFRAME_BUILD_SHA=${SHA}" server
docker tag homeframe-local/server:latest "${TAG}"

# Say what was built, from the image rather than from this script's memory.
REVISION="$(docker image inspect "${TAG}" \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
if [ "${REVISION}" != "${SHA}" ]; then
  echo "build.sh: image label says ${REVISION:-<none>}, expected ${SHA}" >&2
  exit 1
fi
echo "build.sh: tagged ${TAG} and homeframe-local/server:latest (revision label ${REVISION})"
echo "${TAG}"
