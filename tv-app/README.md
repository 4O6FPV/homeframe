# Homeframe for TV

The Android TV app: a home screen for Android TV and Google TV (NVIDIA Shield,
Chromecast with Google TV, Google TV Streamer) that shows the room's lights,
speaker and cameras, the calendar, a photo screensaver and messages, all from
the Homeframe server it connects to on port 8520. The server installs and
updates it over ADB (Admin → Screens → TV app); see
[docs/ADD-A-TV.md](../docs/ADD-A-TV.md).

It lived in its own repository (`homeframe/app`) until it moved here, history
included, under `tv-app/`.

## Build

Nothing is installed on the host; the toolchain is a container
(`build-env/Dockerfile.android`: Gradle 8.10.2, JDK 17, Android SDK 35).

A debug build and the unit tests, unsigned, with no keys:

```
docker build -t homeframe-android -f build-env/Dockerfile.android build-env
docker run --rm -v "$PWD":/src -v homeframe-gradle:/home/gradle/.gradle \
  -e GRADLE_USER_HOME=/home/gradle/.gradle -w /src homeframe-android \
  gradle --no-daemon testDirectDebugUnitTest assembleDirectDebug
```

A signed release, copied into the running server's APK store:

```
scripts/build.sh 1.6.0                              # into the `screens` container
SERVER_CONTAINER=homeframe scripts/build.sh 1.6.0   # a stock docker-compose.yml install
```

Signing keys never enter this repository. The properties file
(`signing.properties`, else `keystore.properties`) and the keystore and lineage it
names live in `~/homeframe-keys` (or `$HOMEFRAME_KEYS`) and are mounted into the
build container; all are in `.gitignore`. Every update must use the same key, or
Android refuses to install it over the old one; after a key rotation,
`scripts/sign-apk.sh` adds the lineage that lets installs signed with the previous
key take it (docs/RELEASING.md, "Rotating the app key").

CI builds the debug APKs and runs the unit tests of both modules (the `tv-app` job in
`.github/workflows/ci.yml`; the APKs are kept as build artifacts for a week).

`scripts/hub.sh` drives the retired standalone hub on `:8521` and is kept only
for reference; the server's admin does all of it now.

## Homeframe for tablets (`:tablet`)

A second module in this Gradle project, `tablet/` (`app.homeframe.tablet`),
replaces Fully Kiosk Browser on wall tablets: a full-screen WebView on the
server's `/panel`, driven over the Pi agent's protocol (`/api/agent/*`). The
design and its current state are in [docs/TABLET-APP.md](../docs/TABLET-APP.md).
It shares nothing with the TV app but the toolchain and the signing key.

The debug build and tests above cover both modules; one module alone is
`gradle --no-daemon :tablet:testDirectDebugUnitTest :tablet:assembleDirectDebug`. A signed
release into the server's tablet APK store (`/data/tablet/apk/`):

```
scripts/build-tablet.sh 0.1.0
SERVER_CONTAINER=homeframe scripts/build-tablet.sh 0.1.0
```

## The application id

The app is `app.homeframe.tv` (`applicationId` and `namespace`), next to the
tablet app's `app.homeframe.tablet`. An install that ran builds under an older id
names it in the `tv_legacy_package` setting (docs/ARCHITECTURE.md, "Legacy
names"). Android can't rename an installed app, so the server moves a TV still
on that id as part of its next update
(`backend/homeframe/tv/migrate.py`): it installs the new app with the same
grants, hands it the TV's room, server, Home Assistant details and a fresh
token over ADB (no pairing at the TV), makes it the home app and screensaver
where the old one was, waits for it to connect, then removes the old app — or
puts the old one back if the new one doesn't connect within 3 minutes. The
signing key is unchanged.

## Names that stay as they are (for now)

- mDNS: the app browses `_hadash._tcp`, the name the project had, which every
  server still announces next to `_homeframe._tcp`. Switching it waits until
  every TV runs a build that knows both.
- Home Assistant names the TVs use (`sensor.homeframe_<room>_tv`,
  `script.homeframe_*`, `homeframe_command` events) already carry the name.
