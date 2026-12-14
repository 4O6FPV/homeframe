#!/usr/bin/env bash
# The custom tiles' sandbox inside the tablet app's WebView (#269, docs/CUSTOM-TILES.md,
# "Android WebView"): frontend/e2e/custom-tiles-sandbox.spec.mjs, the same tests
# scripts/tiles-sandbox.sh runs in Chromium, Firefox and WebKit, run in the WebView of
# the tablet app on an Android emulator, with the app set up over ADB to show the
# spec's server as a house's server would set it up.
#
#   scripts/tiles-webview.sh [OUT]                    a room's screen (KioskActivity)
#   HF_TILES_ANDROID_USE=personal scripts/tiles-webview.sh    someone's own (PersonalActivity)
#   APK=path/to/tablet-direct-debug.apk scripts/tiles-webview.sh    a build you already have
#   PW_ARGS='-g "hostile"' scripts/tiles-webview.sh   more arguments for playwright
#   HF_TILES_ANDROID_ALL=1 scripts/tiles-webview.sh   every test, tiles started though the
#       board would not start them there: what else differs (the run that decides is without)
#
# By hand, on the CI runner (it needs /dev/kvm; CI has no emulator lane), never on a
# house server. Needs frontend/node_modules (npm ci) and Docker. Builds, when missing:
# the tablet's debug APK (Gradle in homeframe-android; a debug build has the WebView's
# DevTools on, which is how the tests reach it) and the emulator image
# (tv-app/build-env/Dockerfile.emulator: Android 14, a Pixel Tablet, the system
# image's own WebView). Two containers on a network of their own with no way out: the
# emulator (and its adb server), and Playwright in the emulator container's network,
# where the spec's servers listen and the emulator reaches them at 10.0.2.2.
# About ten minutes. Exit status: nonzero on any failed check. A screenshot of the
# tablet at the end: OUT/screen.png.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT="${1:-$ROOT/.tiles-webview}"
USE="${HF_TILES_ANDROID_USE:-room}"
case "$USE" in room|personal) ;; *) echo "tiles-webview: HF_TILES_ANDROID_USE is room or personal" >&2; exit 2 ;; esac
[ -e /dev/kvm ] || { echo "tiles-webview: no /dev/kvm here (run it on the CI runner)" >&2; exit 2; }
PW_PIN="$(sed -n 's/^ *"version": "\(.*\)",$/\1/p' frontend/node_modules/@playwright/test/package.json 2>/dev/null | head -n 1)"
[ -n "$PW_PIN" ] || { echo "tiles-webview: no @playwright/test in frontend/node_modules (cd frontend && npm ci)" >&2; exit 2; }
mkdir -p "$OUT"
PW_IMAGE="mcr.microsoft.com/playwright:v$PW_PIN-noble"
# The spec runs the server's tile code with python3, which Playwright's image
# stopped shipping in 1.66: added once per version, as scripts/tiles-sandbox.sh does.
if ! docker run --rm "$PW_IMAGE" sh -c 'command -v python3' >/dev/null 2>&1; then
  LOCAL_IMAGE="homeframe/tiles-sandbox:$PW_PIN"
  if ! docker image inspect "$LOCAL_IMAGE" >/dev/null 2>&1; then
    printf 'FROM %s\nRUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*\n' "$PW_IMAGE" |
      docker build -q --label homelab.ephemeral=false -t "$LOCAL_IMAGE" - >/dev/null
  fi
  PW_IMAGE="$LOCAL_IMAGE"
fi

docker image inspect homeframe-android >/dev/null 2>&1 \
  || docker build -q -t homeframe-android -f tv-app/build-env/Dockerfile.android tv-app/build-env >/dev/null
docker image inspect homeframe-emulator >/dev/null 2>&1 \
  || docker build -q -t homeframe-emulator -f tv-app/build-env/Dockerfile.emulator tv-app/build-env >/dev/null

APK="${APK:-}"
if [ -z "$APK" ]; then
  APK="tv-app/tablet/build/outputs/apk/direct/debug/tablet-direct-debug.apk"
  docker volume create homeframe-tiles-webview-gradle >/dev/null
  docker run --rm --cpus="${CI_CPUS:-3}" -v "$ROOT/tv-app:/src" -v homeframe-tiles-webview-gradle:/home/gradle/.gradle \
    -e GRADLE_USER_HOME=/home/gradle/.gradle -w /src homeframe-android \
    gradle --no-daemon -q --max-workers=2 :tablet:assembleDirectDebug
fi
[ -f "$APK" ] || { echo "tiles-webview: no APK at $APK" >&2; exit 2; }
cp "$APK" "$OUT/tablet.apk"

NET="hf-tiles-webview-$$"
EMU="hf-tiles-webview-emu-$$"
cleanup() {
  docker rm -f "$EMU" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create --internal --label homelab.ephemeral=true "$NET" >/dev/null

# The emulator: booted, the app installed, then kept until the tests are done.
docker run -d --name "$EMU" --label homelab.ephemeral=true --device /dev/kvm --network "$NET" \
  --cpus="${CI_CPUS:-3}" -v "$OUT:/out" homeframe-emulator sh -c '
    adb start-server >/dev/null 2>&1
    /opt/android-sdk/emulator/emulator -avd tablet -no-window -no-audio -no-boot-anim -no-snapshot \
      -gpu swiftshader_indirect -memory 3072 -cores 2 -accel on >/out/emulator.log 2>&1 &
    adb wait-for-device
    for i in $(seq 1 300); do [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d "\r")" = 1 ] && break; sleep 2; done
    adb shell settings put system screen_off_timeout 1800000
    adb shell svc power stayon true
    adb shell input keyevent KEYCODE_WAKEUP
    adb shell wm dismiss-keyguard
    adb install -r -g /out/tablet.apk >/out/install.log 2>&1
    # Someone'"'"'s own app asks for notifications first (Android 13 on): answered here.
    adb shell pm grant app.homeframe.tablet android.permission.POST_NOTIFICATIONS
    adb shell dumpsys package com.google.android.webview | grep -m1 versionName >/out/webview-version.txt
    touch /out/ready
    sleep infinity' >/dev/null
rm -f "$OUT/ready"
for _ in $(seq 1 300); do
  [ -f "$OUT/ready" ] && break
  docker inspect -f '{{.State.Running}}' "$EMU" 2>/dev/null | grep -q true || { echo "tiles-webview: the emulator stopped"; tail -20 "$OUT/emulator.log" 2>/dev/null; exit 1; }
  sleep 2
done
[ -f "$OUT/ready" ] || { echo "tiles-webview: the emulator did not boot in ten minutes"; tail -20 "$OUT/emulator.log"; exit 1; }
echo "tiles-webview: Android System WebView $(sed 's/.*versionName=//' "$OUT/webview-version.txt"), the app as a $USE screen"

rc=0
docker run --rm --label homelab.ephemeral=true --cpus="${CI_CPUS:-3}" --ipc=host --network "container:$EMU" \
  -e CI=1 -e PW_ARGS -e NO_COLOR=1 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -e HF_TILES_ANDROID=1 -e HF_TILES_ANDROID_USE="$USE" -e HF_TILES_ANDROID_ALL \
  -v "$ROOT/frontend:/w/frontend:ro" -v "$ROOT/backend/homeframe/tiles:/w/backend/homeframe/tiles:ro" \
  -v "$OUT:/out" -w /w/frontend "$PW_IMAGE" \
  sh -c 'npx playwright test --config playwright.tiles-webview.config.mjs --output /out/results ${PW_ARGS:-} >/out/sandbox.log 2>&1; rc=$?; \
         chown -R '"$(id -u):$(id -g)"' /out; exit $rc' || rc=$?
docker exec "$EMU" sh -c 'adb exec-out screencap -p >/out/screen.png; adb logcat -d >/out/logcat.txt; chown -R '"$(id -u):$(id -g)"' /out' || true
cat "$OUT/sandbox.log" 2>/dev/null || true
exit $rc
