#!/usr/bin/env bash
# Build a signed release APK of Homeframe for TV in the toolchain container and
# hand it to the server's APK store.
#   scripts/build.sh 0.15.0     (versionName; versionCode from it, app/build.gradle.kts versionCodeFor)
#
# The `direct` build: what the server installs over ADB. The Google Play build
# (`play`, an AAB) is made by the release workflow (docs/store/README.md).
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
VERSION="${1:-0.16.4}"
KEYS="${HOMEFRAME_KEYS:-$HOME/homeframe-keys}"
SERVER_CONTAINER="${SERVER_CONTAINER:-screens}"
PROPS="${HOMEFRAME_SIGNING_PROPS:-}"
if [ -z "$PROPS" ]; then
  PROPS="$KEYS/keystore.properties"
  [ -f "$KEYS/signing.properties" ] && PROPS="$KEYS/signing.properties"
fi
# The demo house the app bundles ("Try a demo house"; a release build refuses to go without it)
scripts/demo-assets.sh tv
docker build -q -t homeframe-android -f build-env/Dockerfile.android build-env >/dev/null
# Capped (3 CPUs, 3 Gradle workers, nice): the build host is also the house's server, and an
# uncapped build next to CI pegged it (2026-11-28, voice replies slowed to 7.7 s)
nice -n 10 docker run --rm --cpus=3 -v "$PWD":/src -v "$KEYS":/keys:ro \
  -v "$PROPS":/src/keystore.properties:ro \
  -v homeframe-gradle:/home/gradle/.gradle -e GRADLE_USER_HOME=/home/gradle/.gradle \
  -e HF_VERSION_NAME="$VERSION" \
  -w /src homeframe-android bash -c 'gradle --no-daemon -q -Dorg.gradle.workers.max=3 :app:testDirectReleaseUnitTest :app:assembleDirectRelease \
    && scripts/sign-apk.sh keystore.properties app/build/outputs/apk/direct/release/app-direct-release.apk'
# Into the server's APK store (the old hub on :8521 is retired); then Admin -> TVs.
# Owned by uid 10001, the server image's user (named hadash in images built
# before the rename, homeframe after; the uid is the same).
NAME="homeframe-$(date +%Y%m%d-%H%M%S).apk"
docker cp app/build/outputs/apk/direct/release/app-direct-release.apk "$SERVER_CONTAINER:/data/tv/apk/$NAME"
docker exec -u 0 "$SERVER_CONTAINER" chown 10001:10001 "/data/tv/apk/$NAME"
echo "$NAME ($VERSION)"
