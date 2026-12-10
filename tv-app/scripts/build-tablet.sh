#!/usr/bin/env bash
# Build a signed release APK of Homeframe for tablets (the :tablet module,
# app.homeframe.tablet) in the toolchain container and hand it to the server's
# tablet APK store.
#   scripts/build-tablet.sh 0.23.0  (versionName; versionCode from it, tablet/build.gradle.kts)
#
# The `direct` build: what the server installs over ADB (docs/store/README.md).
#
# Signing: the key never lives in this repository. The properties file naming it
# (storeFile, storePassword, keyAlias, keyPassword and, after a key rotation,
# lineageFile) and the files it names are mounted from $HOMEFRAME_KEYS (default
# ~/homeframe-keys) at build time: signing.properties when it exists (the key
# tools/signing/rotate-key.sh made, with its lineage), else keystore.properties;
# HOMEFRAME_SIGNING_PROPS names another. With a lineage, scripts/sign-apk.sh signs
# the APK again with the proof of rotation, so apps signed with the previous key
# take it as an update. Without one, every update must be signed with the same key
# or `install -r` fails.
#
# SERVER_CONTAINER is the running server's container (the house's is `screens`;
# a stock docker-compose.yml install calls it `homeframe`).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="${1:-0.23.0}"
KEYS="${HOMEFRAME_KEYS:-$HOME/homeframe-keys}"
SERVER_CONTAINER="${SERVER_CONTAINER:-screens}"
PROPS="${HOMEFRAME_SIGNING_PROPS:-}"
if [ -z "$PROPS" ]; then
  PROPS="$KEYS/keystore.properties"
  [ -f "$KEYS/signing.properties" ] && PROPS="$KEYS/signing.properties"
fi
# The demo board the app bundles ("Try a demo house"; a release build refuses to go without
# it). Needs frontend/node_modules (cd frontend && npm ci).
scripts/demo-assets.sh tablet
docker build -q -t homeframe-android -f build-env/Dockerfile.android build-env >/dev/null
docker run --rm -v "$PWD":/src -v "$KEYS":/keys:ro \
  -v "$PROPS":/src/keystore.properties:ro \
  -v homeframe-gradle:/home/gradle/.gradle -e GRADLE_USER_HOME=/home/gradle/.gradle \
  -e HF_VERSION_NAME="$VERSION" \
  -w /src homeframe-android bash -c 'gradle --no-daemon -q :tablet:testDirectReleaseUnitTest :tablet:assembleDirectRelease \
    && scripts/sign-apk.sh keystore.properties tablet/build/outputs/apk/direct/release/tablet-direct-release.apk'
# Into the server's tablet APK store; then Admin -> Screens. Owned by uid 10001,
# the server image's user.
NAME="homeframe-tablet-$(date +%Y%m%d-%H%M%S).apk"
docker exec -u 0 "$SERVER_CONTAINER" mkdir -p /data/tablet/apk
docker cp tablet/build/outputs/apk/direct/release/tablet-direct-release.apk "$SERVER_CONTAINER:/data/tablet/apk/$NAME"
docker exec -u 0 "$SERVER_CONTAINER" chown 10001:10001 /data/tablet/apk "/data/tablet/apk/$NAME"
echo "$NAME ($VERSION)"
