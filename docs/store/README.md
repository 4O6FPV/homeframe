# Google Play kit

Everything needed to put the two Android apps on Google Play, except the clicks
in the Play Console (those are in [CHECKLIST.md](CHECKLIST.md)).

| App | Package | Play form factor | Listing |
| --- | --- | --- | --- |
| Homeframe for TV (`tv-app/app`) | `app.homeframe.tv` | Android TV (TV only) | [listing-tv.md](listing-tv.md) |
| Homeframe for tablets (`tv-app/tablet`) | `app.homeframe.tablet` | Phone and tablet | [listing-tablet.md](listing-tablet.md) |

| File | What it is |
| --- | --- |
| [POLICY.md](POLICY.md) | The policy audit: what each app uses, whether Play allows it, which declaration it needs, what the Play build changes |
| [CHECKLIST.md](CHECKLIST.md) | The Play Console steps, in order, with times |
| [listing-tv.md](listing-tv.md), [listing-tablet.md](listing-tablet.md) | Titles, short and full descriptions, category, tags, contact |
| [DATA-SAFETY.md](DATA-SAFETY.md) | The Data safety form, question by question, per app |
| [CONTENT-RATING.md](CONTENT-RATING.md) | The IARC questionnaire answers, target audience, ads, app access |
| [DECLARATIONS.md](DECLARATIONS.md) | Permission and foreground-service declarations, with the text to paste and the videos to record |
| [APPLE.md](APPLE.md) | iPhone and iPad: the web app today, a thin iPad app later |
| [AMAZON.md](AMAZON.md) | The Amazon Appstore (Fire TV, Fire tablets): the Fire OS audit, the listing, images, rating and privacy answers, device targeting, the submission and real-device checklists. The same `play` bundles are uploaded there |
| [graphics/](graphics/) | Icon 512×512, feature graphic 1024×500, TV banner 1280×720, screenshots; `make.py` renders them again |
| [../PRIVACY.md](../PRIVACY.md) | The privacy policy, published on the docs site (the URL Play asks for) |

## Two builds: `direct` and `play`

Both apps have two product flavors (`tv-app/app/build.gradle.kts`,
`tv-app/tablet/build.gradle.kts`):

- **`direct`**: what the server installs over ADB and what the GitHub release
  carries. Everything is in it. It is the default, and nothing about it changed
  for the Play work except where it is built from (the flavor) and its version
  code (below).
- **`play`**: the Google Play build, an Android App Bundle (AAB). It leaves out
  what Play does not allow a store app, or what only ADB could grant
  (`src/play/AndroidManifest.xml` in each module):

| Left out of `play` | App | Why | What the Play build does instead |
| --- | --- | --- | --- |
| `KeyService` (AccessibilityService) | TV | Play's Accessibility API policy: a launcher is explicitly not an accessibility tool, so it would need a declaration, a video and an in-app consent | The remote's volume and sleep keys work while Homeframe is in front, not over other apps |
| `MediaWatch` (notification listener) | TV | Reads other apps' media sessions; Google TV hides the switch that grants it, so it could never be on | Plex links are not double-checked for playback |
| `QUERY_ALL_PACKAGES` | TV | A permission declaration; `<queries>` for launcher and home intents covers what the app list needs | Same app list |
| `WRITE_SECURE_SETTINGS`, wireless-debugging keeper | both | Only ADB can grant it; turning ADB on is not a store app's to do (Device and Network Abuse) | `AdbKeeper` is off (`BuildConfig.DISTRIBUTION`) |
| `AdminReceiver` (device owner) | tablet | Play Protect allowlists device policy controllers since 2025 | Lockdown is the home app (immersive, watchdog); `lockTaskMode` stays `if_whitelisted`, which does nothing without device owner |
| `USE_EXACT_ALARM` | tablet | Only for apps whose core is an alarm clock or calendar | `SCHEDULE_EXACT_ALARM` on every version; the setup screen asks for "Alarms and reminders" |
| `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` | tablet | Restricted to a list of uses | The setup screen opens the battery settings |
| `android.software.leanback` not required | TV | — | Required in `play`, so Play offers the TV app to TVs only |

The Play build also **never updates over ADB**: each app reports
`distribution: "play"` (the TV in its hello, the tablet in its report), and the
server refuses to install over it (`tv/deploy.py from_store`,
`panels/android.py from_store`; "Update all" says "updated by Google Play").
An install made by the Amazon Appstore reports `amazon` and is treated the
same ([AMAZON.md](AMAZON.md)).
Play's Device and Network Abuse policy forbids a Play app from being updated
any other way.

Both builds set themselves up the same way: by a pairing code on their first
screen (`Pairing.kt` in each app, docs/ADD-A-SCREEN.md), with ADB as the power
user's path. The tablet asks for camera, microphone, notifications and its
special access on a screen that says what each is for (Play's prominent
disclosure) before Android's own question.

The tablet's `play` build targets API 36 (Play requires it of phone and tablet
apps since 2026-08-31; TV apps need 34, the TV app targets 35). Both tablet
builds handle Back through `OnBackInvokedCallback`
(`android:enableOnBackInvokedCallback="true"`), so `direct` (35) and `play` (36)
behave the same.

**Needs a real tablet before the first Play upload** (CHECKLIST.md has it):
the play build on Android 16 if one is at hand, else on any spare tablet:
pairing by code, the access screen
(each row, each settings page and back), Back in the panel and on a ringing
alarm, an alarm with "Alarms and reminders" allowed and refused, and the
battery and usage-access pages.

## Version codes

From the version name, which comes from the release tag
(`versionCodeFor` in each module's `build.gradle.kts`):

```
versionCode = 1_000_000_000 + major·10^7 + minor·10^4 + patch·10 + stage
stage = 9 for a release, N for -rc.N (1-8; the build refuses -rc.9), 0 for any other suffix
0.17.0 → 1000170009   0.17.1-rc.2 → 1000170012   1.2.3 → 1010020039
```

Every build of one tag gets the same code, in both flavors, and it always goes
up with the version. It is above every timestamp code the apps used before
(`yyDDDHHMM`, under 10^9), so the TVs and tablets already installed take it as
an update. `HF_VERSION_CODE` still overrides it.

## Signing

Play App Signing, with **the project's app key as the app-signing key** and a
separate **upload key**:

- `~/homeframe-keys/homeframe-signing.jks` (certificate `CN=Homeframe,
  O=Homeframe`, made by `tools/signing/rotate-key.sh`; docs/RELEASING.md "The
  app release key") is the key every direct APK is signed with. Uploading it to
  Play as the app-signing key (Play Console: *Use existing app signing key from
  Java keystore*, which takes it through PEPK) makes the Play build and the
  direct build the same app to Android: a TV or tablet can move between them
  without being reset, and the server's ADB guide still works on a Play install
  (it only refuses to *update* it). If Google generated a new key instead, a
  sideloaded install could never take a Play update without uninstalling.
- **Never the first key** (`homeframe-release.jks`): it is retired, and Play
  cannot change an app-signing key without a key upgrade that would put the
  old certificate in Play's lineage. Play needs no lineage: nothing installed
  from it was ever signed with the old key, and the maintainer's own devices,
  rotated by a lineage build (docs/RELEASING.md, "Rotating the app key"), are
  signed by the new key already, so they take Play's builds as updates.
- The **upload key** only signs what is sent to Play. It never signs an APK
  anybody installs, and if it is lost Play can reset it.

Nothing secret is in the repository. The maintainer runs these on the machine that holds the app key:

```bash
# 1. The upload key (one for both apps). Choose a strong store password when asked;
#    PKCS12 has one password for the store and the key.
keytool -genkeypair -v \
  -keystore ~/homeframe-keys/homeframe-upload.jks -storetype PKCS12 \
  -alias homeframe-upload -keyalg RSA -keysize 4096 -validity 10000 \
  -dname "CN=Homeframe upload key"

# 2. Its certificate, which Play asks for when you bring your own app-signing key.
keytool -export -rfc \
  -keystore ~/homeframe-keys/homeframe-upload.jks -alias homeframe-upload \
  -file ~/homeframe-keys/homeframe-upload-cert.pem

# 3. The app-signing key, encrypted for Google with PEPK (once per app: TV, then tablet).
#    Play Console → the app → Test and release → App integrity → App signing →
#    "Use existing app signing key from Java keystore" gives pepk.jar and
#    encryption_public_key.pem. pepk asks for the store and key passwords: both are
#    storePassword in ~/homeframe-keys/signing.properties.
java -jar pepk.jar \
  --keystore=$HOME/homeframe-keys/homeframe-signing.jks --alias=homeframe \
  --output=$HOME/homeframe-keys/homeframe-signing-for-play.zip \
  --include-cert --rsa-aes-encryption \
  --encryption-key-path=encryption_public_key.pem
#    Upload the zip there, and the upload certificate from step 2. Then check the
#    App signing page: its app-signing certificate SHA-256 is the one rotate-key.sh
#    printed (the TV_SIGNING_CERT_SHA256 variable), not the first key's.

# 4. A local properties file, to build a Play bundle on this machine
#    (never committed; .gitignore has it):
cat > ~/homeframe-keys/upload-keystore.properties <<'EOF'
storeFile=/keys/homeframe-upload.jks
storePassword=...
keyAlias=homeframe-upload
keyPassword=...
EOF
chmod 600 ~/homeframe-keys/upload-keystore.properties
```

GitHub repository secrets for the release workflow (`.github/workflows/release.yml`,
job `play-bundles`), set from the key machine (the values come from stdin, never the
command line):

| Secret | Value |
| --- | --- |
| `PLAY_UPLOAD_KEYSTORE_BASE64` | `base64 -w0 ~/homeframe-keys/homeframe-upload.jks \| gh secret set PLAY_UPLOAD_KEYSTORE_BASE64 -R homeframe/homeframe` |
| `PLAY_UPLOAD_KEYSTORE_PASSWORD` | `gh secret set PLAY_UPLOAD_KEYSTORE_PASSWORD -R homeframe/homeframe` (prompts) |
| `PLAY_UPLOAD_KEY_ALIAS` | `homeframe-upload` |
| `PLAY_UPLOAD_KEY_PASSWORD` | the same password as the store (PKCS12) |

The `TV_KEYSTORE_*` secrets (the app key, docs/RELEASING.md) sign the direct
APKs. Without the `PLAY_UPLOAD_*` secrets the release goes on and only says
that no Play bundles were made.

**Back up the upload key** next to the app key (the restic backup of
`~/homeframe-keys`). Losing it is recoverable (Play Console → App signing →
*Request upload key reset*, about two days); losing the app key is not, for
the direct installs.

## Building

| What | Command |
| --- | --- |
| The direct APKs, into the server (as before) | `tv-app/scripts/build.sh 0.17.0`, `tv-app/scripts/build-tablet.sh 0.17.0` |
| CI | `scripts/ci.sh` runs `testDirectDebugUnitTest`, `lintDirectDebug`, `lintPlayDebug` and `bundlePlayRelease` (unsigned) for each app |
| The signed Play bundles | the release workflow on a tag (artifact `play-bundles`: both AABs and the TV app's R8 mapping) |
| A Play bundle by hand | `gradle :app:bundlePlayRelease :tablet:bundlePlayRelease` in the toolchain container with `upload-keystore.properties` mounted at `tv-app/upload-keystore.properties`; out: `*/build/outputs/bundle/playRelease/*.aab` |

## Android TV requirements (TV app)

| Requirement | Where |
| --- | --- |
| `LEANBACK_LAUNCHER` intent | `HomeActivity` (also `HOME`: Homeframe can be the TV's home screen) |
| `android.software.leanback` | declared; `required="true"` in the play build so Play offers it to TVs only |
| `android.hardware.touchscreen` not required | `required="false"` |
| Banner 320×180 dp | `android:banner="@drawable/banner"` (vector); the Play listing's own TV banner is `graphics/tv-banner-1280x720.png` |
| D-pad only, no touch | every screen is D-pad navigated; the pairing screen needs no typing unless the server is not found |
| Landscape | `screenOrientation="landscape"` |
| Target API | 35 (Play asks TV apps for 34 or later) |
| TV screenshots | 1920×1080, at least one: see graphics/README.md |

## Reviewer access and the demo house

Play's reviewers have no Homeframe server: both apps offer **Try a demo house**
on their first screen (docs/DEMO.md, "In the apps"). It runs the whole app on a
built-in made-up house, made at build time from the in-browser demo's fixtures
(`tv-app/scripts/demo-assets.sh`; a release build refuses to go without it),
with no server, account or network, labeled "Demo house", with Leave demo.
*App access* is then "All functionality is available without special access"
(DECLARATIONS.md). The TV screenshots (graphics/) are the TV app in the demo
house.

## Still to do before the first upload

1. The on-device checks above.
2. The videos the declarations ask for (DECLARATIONS.md), recorded on a real
   device (a TV or tablet set up against a server: the doorbell, alarms and
   the camera need one).
