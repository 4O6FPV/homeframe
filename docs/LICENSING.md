# Licensing

Homeframe's own code is open source under the license in [LICENSE](../LICENSE)
(Apache-2.0, chosen over MIT: see [Verdict: MIT or Apache-2.0](#verdict-mit-or-apache-20)).
Everything else it ships (libraries, fonts, sounds, models, the operating
system inside its images) keeps its own license. This page is the audit of
those licenses, how CI keeps it true, and how to change the project's license.

The full list is [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). It is
generated, checked by CI, copied into the server image as
`/app/THIRD_PARTY_NOTICES.md`, and attached to every GitHub release.

## The audit (2026-11-30)

### By ecosystem

| What | Where it ships | Count | Licenses |
| --- | --- | --- | --- |
| npm, shipped | the admin and the screen runtime (bundled JavaScript and CSS) | 110 | MIT 101, ISC 8, 0BSD 1 |
| npm, build and test only | nowhere (build tools) | 271 | MIT, Apache-2.0, ISC, BSD, BlueOak-1.0.0, MPL-2.0 (axe-core, lightningcss), Python-2.0 |
| pip | the server image (and the add-on and demo images) | 42 | MIT 15, BSD-3-Clause 10, Apache-2.0, PSF-2.0, MPL-2.0 (certifi), MIT-CMU (Pillow), dual-licensed packages; **EPL-2.0 (asyncssh)**, **LGPL-2.1+ (zeroconf)** and **LGPL-3.0+ (recurring-ical-events, x-wr-timezone)** below |
| pip, test only | nowhere (the backend's test environment) | | pytest and its plugins, aiohttp, httpx; `mcp` 1.30.0 (MIT, the official MCP SDK, used only as the client in the MCP server's protocol test) and what it pulls in: httpx-sse (MIT), sse-starlette (BSD-3-Clause), jsonschema (MIT), PyJWT (MIT). The server itself speaks MCP without it. |
| Gradle (Android) | the TV app and the tablet app (APKs) | 161 | Apache-2.0 157, BSD-3-Clause 2 (protobuf), MIT 1 (checker-qual), GPL-2.0-with-classpath-exception **or** MIT 1 (checker-compat-qual, taken as MIT) |
| Code copied into the repo | the tablet app | 4 | Apache-2.0 (Ava, TensorFlow Lite Micro), MIT (aioesphomeapi protos), BSD-3-Clause (KISS FFT) |
| Fonts | screen runtime, TV app, e-ink renderer; design comps | 7 families | all SIL OFL-1.1 |
| Sounds | server image, TV app, tablet app, iPhone and iPad app (AAC copies of the 22 alarm sounds) | 37 + 3 + 2 | CC0-1.0 (alarm sounds: synthesized, or recorded from Freesound), **CC-BY-4.0** (Voice PE sounds), **unconfirmed** (TV chime, tick) |
| Icons | admin (lucide-react, ISC, via npm), TV app (Meteocons, MIT), integration icon (ours) | | |
| Models | tablet app | 6 | Apache-2.0 (microWakeWord models, MediaPipe EfficientDet-Lite0) |
| Server image OS | server, add-on and demo images | | Debian packages (GPL, LGPL and permissive: bash, coreutils, glibc, ffmpeg, curl, CPython); **Google's adb prebuilt** on x86-64 |
| Updater helper image OS (optional) | the updater helper image | | Alpine packages (BusyBox and apk-tools GPL-2.0, musl MIT, the Docker CLI and Compose Apache-2.0), CPython (PSF-2.0), cosign (Apache-2.0) |
| Device images | Raspberry Pi image, mini PC image (the setup stick) and its text installer | | Raspberry Pi OS / Debian: GPL and LGPL, Chromium (BSD-3-Clause and others), plus redistributable firmware and processor microcode (Debian's `non-free-firmware`) |
| Screen agent | Raspberry Pis | 0 | standard library only; the kiosk (Chromium, cage, labwc) is installed by the Pi from Debian's repositories, not redistributed by us |
| Wall screen sound and voice (optional) | a Pi or mini PC screen; Homeframe device images | 28 pip + 7 Debian | PipeWire and its tools from Debian; ffmpeg from Debian (LGPL with GPL parts, a separate program) for a screen's camera as a house camera; the voice satellite linux-voice-assistant (Apache-2.0) in its own virtual environment with permissive packages plus **LGPL (zeroconf, python-mpv)**; Apache-2.0 wake word models, CC-BY-4.0 sounds. See *A wall screen's voice satellite* below |

Nothing shipped is under AGPL, SSPL, a non-commercial license, or an unknown
license, apart from the items flagged below.

### Flagged items

**High: decide before publishing images**

- **H1. Google's Android platform-tools inside the server image — resolved.**
  The image used to unzip Google's prebuilt platform-tools r35.0.2 on x86-64.
  Those binaries come under the *Android Software Development Kit License
  Agreement*, which does not allow redistributing them. Every architecture now
  installs **Debian's `adb` package** (34.0.5, built from AOSP's Apache-2.0
  source), which has `adb pair` for Android 11+ wireless debugging. Verified
  on a real Google TV Streamer (Android 14) with the new image: pair by code,
  connect over TLS, install the TV app.
- **H2. GPL source for the device images.** The Raspberry Pi image (pi-gen)
  and the mini PC images (a Debian 13 system on the setup stick; Debian
  netinst as the text installer) redistribute a whole operating system:
  the Linux kernel (GPL-2.0), BusyBox, the GNU userland and more. Redistributing
  GPL binaries obliges us to offer the matching source. Before the first image
  release: publish, beside each image, the exact package list (`dpkg -l`
  manifest) and either the source packages themselves or a **written offer**
  valid for three years, plus a pointer to Debian's and Raspberry Pi's source
  archives for those versions. Raspberry Pi's firmware blobs and Debian's
  non-free firmware are redistributable under their own licenses; their
  packages' copyright files (in `/usr/share/doc`) must stay in the image, so do
  not strip `/usr/share/doc` to save space. Owner: the install-media
  work, before images are published.
  Done so far: the written offer and the source pointers
  ([SOURCE-OFFER.md](SOURCE-OFFER.md)), attached to every release, and the
  release's per-image package lists for the container images, the Pi image
  and both mini PC ISOs (`pi-arm64-`, `pc-amd64-` and
  `pc-amd64-text-packages.txt`, written by the builds in `image/`). The setup
  stick keeps `/usr/share/doc` (only man pages are left out), so every
  firmware package's license is in the image.

**Medium: fix before the first release**

- **M1. GPL programs inside the server image.** The image is
  `python:3.13-slim` (Debian) plus `ffmpeg`, `curl` and `adb`. Debian's
  ffmpeg is built with GPL parts, and the base has bash, coreutils and glibc.
  These are separate programs that Homeframe runs or sits beside; this is mere
  aggregation, so **they do not affect Homeframe's license**. Publishing the
  image does carry their source obligation; the usual and sufficient practice
  is a notice naming the Debian packages and versions, with Debian's sources
  (sources.debian.org, snapshot.debian.org) as where to get them.
  THIRD_PARTY_NOTICES.md lists them. The optional updater helper's image is
  the same case on Alpine (BusyBox, apk-tools; `deploy/updater`), with its
  own package list. Done: each release attaches every
  container image's package list (`*-packages.txt`, per architecture), the
  Raspberry Pi image's and the two mini PC images' (`pi-arm64-packages.txt`,
  `pc-amd64-packages.txt`, `pc-amd64-text-packages.txt`, attached by
  `.github/workflows/images.yml`) and
  [SOURCE-OFFER.md](SOURCE-OFFER.md).
- **M2. TV app sounds with no provenance — resolved.** `chime.wav` and
  `tick.wav` arrived with the TV app with no record of where they came from.
  They are now made by `scripts/make_tv_sounds.py` from arithmetic alone (the
  same two-note G5–C6 chime and 30 ms tick, at the old loudness), and are the
  project's own.
- **M3. Notices inside the APKs — resolved.** The TV and tablet apps ship OFL
  fonts (Inter), CC-BY-4.0 sounds (Voice PE, which require credit), Apache-2.0
  code with a NOTICE (Ava, TensorFlow Lite Micro) and 161 libraries. Each APK
  now carries its own notices: `scripts/third-party-notices.py apps` writes
  `licences.json` into each app's assets (what that app ships, the license
  texts, and Homeframe's LICENSE), and each app shows it on an "Open-source
  licenses" screen: on the TV, Settings → Open-source licenses; on the
  tablet, the hidden exit's dialog (five taps in the top-left corner) →
  Open-source licenses, with or without a PIN.

**Low: noted, acceptable as they are**

- **asyncssh** (pip) is `EPL-2.0 OR GPL-2.0-or-later`; we take EPL-2.0, a
  file-level copyleft. It is used unmodified as its own package, and its source
  ships in the image. Only changes to asyncssh itself would have to be
  published.
- **zeroconf** (pip) is LGPL-2.1-or-later, imported unmodified. The LGPL is
  satisfied: the source is in the image, and a user can swap the package.
- **recurring-ical-events** and its helper **x-wr-timezone** (pip) are
  LGPL-3.0-or-later, imported unmodified for calendars by link without Home
  Assistant (`homeframe/standalone/ics.py`). As with zeroconf, the source is in
  the image and a user can swap the package.
- **certifi** (MPL-2.0, pip) and the MPL-2.0 build tools (axe-core,
  lightningcss): file-level copyleft, used unmodified.
- **CC-BY-4.0 sounds** in the tablet app need their credit, which the tablet's
  NOTICE and THIRD_PARTY_NOTICES.md give. See M3 for carrying it inside the APK.
- **OFL-1.1 fonts.** OFL needs the license text to travel with the fonts.
  THIRD_PARTY_NOTICES.md carries the full text and is in the image and the
  release; `backend/homeframe/eink/fonts/OFL.txt` also sits beside the e-ink
  fonts. The screen runtime's fonts are Latin subsets (modified versions): none
  of Geist, Plus Jakarta Sans or Inter declares a Reserved Font Name, so a subset
  may keep its name.
- **The "alexa" wake word model** is Apache-2.0, but "Alexa" is Amazon's
  trademark. Offering it as a wake word is fine; do not use it in branding.
- **EfficientDet-Lite0** (tablet, Apache-2.0) is not in the tablet's NOTICE
  file yet; it is in THIRD_PARTY_NOTICES.md. Add it to
  `tv-app/third_party/ava/NOTICE`'s list when that file is next touched.
- **Build-only packages** are listed but not policy-checked: nothing of theirs
  is distributed.

### A wall screen's voice satellite (#232)

A wall screen that is a voice assistant runs
[linux-voice-assistant](https://github.com/OHF-Voice/linux-voice-assistant)
(Apache-2.0, the Open Home Foundation), version 2.1.1 at a pinned commit and
sha256. It is not on PyPI and not in this repository: the screen downloads the
source archive and its 28 Python wheels (`agent/voice/requirements.txt`, every
one pinned by hash) into `/opt/hadash-voice`, and a Homeframe device image
carries them already. The design is in [WALL-VOICE.md](WALL-VOICE.md).

- **A separate program.** The agent starts and stops it as a systemd unit and
  talks to it over a local socket; nothing of it is imported or linked into
  Homeframe's code, so its dependencies' licenses do not reach ours.
- **LGPL:** zeroconf (LGPL-2.1+) and python-mpv (GPL-2.0+ or LGPL-2.1+, taken
  under the LGPL), as unmodified wheels in a virtual environment the owner can
  change. libmpv2 itself is Debian's package.
- **Wake word models:** only the microWakeWord models (Apache-2.0) are kept.
  The archive's openWakeWord models are deleted on install: some are
  CC-BY-NC-SA-4.0, which the policy does not allow, and the rest state no
  license.
- **Sounds:** the Voice Preview Edition sounds, CC-BY-4.0, credited in
  THIRD_PARTY_NOTICES.md as the tablet's are.
- **Open:** the per-package licenses in the inventory were written by hand
  from each project's statement. Confirm them against the installed metadata
  on a screen before a device image that carries them is released.

### Verdict: MIT or Apache-2.0

**Nothing in the dependency set constrains the choice.** Every shipped
dependency is permissive, attribution-only, or weak copyleft used unmodified,
and the GPL items are separate programs aggregated in images. All of that is
compatible with either MIT or Apache-2.0 as the project license. In detail:

- No GPLv2-only *library* is linked into Homeframe's code. That is the one case
  where Apache-2.0 would be a problem: the FSF considers Apache-2.0
  incompatible with GPLv2-only. The only GPLv2 option in the set,
  checker-compat-qual, is dual-licensed with MIT.
- The flagged items (H1, H2, M1 to M3) are obligations of distributing images
  and APKs. They apply the same under either license.

What changes with **Apache-2.0**:

- **Explicit patent grant.** Every contributor licenses any patents their
  contribution needs, and loses that license if they sue over it. MIT says
  nothing about patents. This is the main reason projects prefer Apache-2.0.
- **A NOTICE file.** Redistributors must keep the project's NOTICE (attribution
  only). `scripts/set-licence.sh Apache-2.0` writes one.
- **Stating changes.** Modified files must say they were changed. This costs
  forks a little, and costs us nothing.
- **Compatibility.** Apache-2.0 code can go into GPLv3 projects but not
  GPLv2-only ones; MIT code can go into both. This matters only to people
  reusing Homeframe's code, not to Homeframe itself.
- **Ecosystem fit.** Home Assistant and Android (AOSP) are Apache-2.0. Most of
  the TV and tablet app's libraries, and Ava, are Apache-2.0 already.
- Contributions are inbound=outbound under either license (CONTRIBUTING.md),
  so a switch before the first public commit needs no one's permission but the
  maintainer's. After outside contributions arrive, relicensing MIT code to
  Apache-2.0 remains possible (MIT permits sublicensing), but say so in the
  release notes.

## How it is kept true

- `scripts/third-party-notices.py` collects npm (frontend/package-lock.json
  plus each installed package.json), pip (backend/requirements.lock plus the
  installed metadata), Gradle (the TV and tablet apps' release runtime
  classpaths plus each library's POM) and `licensing/inventory.toml`, which
  lists by hand everything that is not a package. It writes
  THIRD_PARTY_NOTICES.md. `apps` writes the TV and tablet apps' slices of
  the same entries (the committed Android snapshot plus the inventory) into
  `tv-app/app/src/main/assets/licences.json` and
  `tv-app/tablet/src/main/assets/licences.json`; `apps --check` and the
  `licences` tools suite fail when either is out of date.
- **The policy** (`--check`): anything shipped must be under an allowed
  license (permissive, OFL, CC0 or CC-BY, MPL), or have a reviewed exception
  with its reason in `licensing/allowlist.toml`. GPL, AGPL, LGPL, SSPL, EUPL,
  CC-BY-SA, non-commercial and unknown licenses fail. So does any font, sound,
  image or model file missing from the inventory, and any exception whose item
  is gone.
- **CI** (`.github/workflows/ci.yml`, job `licences`) runs it on every push.
  The Android job resolves the classpaths, and the job fails when the
  committed THIRD_PARTY_NOTICES.md or `licensing/android-deps.json` is out of
  date. The run's artifact `third-party-notices` holds the current copies to
  commit.
- **Locally**, `scripts/ci.sh` runs the `licences` tools suite
  (`tools/licences/tests`) whenever a lockfile, a Gradle build, `licensing/` or
  any asset changes. It checks the inventory and the Android snapshot, and
  its `notices` step regenerates THIRD_PARTY_NOTICES.md from this tree's npm
  and pip packages. When a Gradle build, the Gradle wrapper,
  `licensing/android-deps.json`, the apps' `licences.json` or the notices
  script changes, the `android-notices` step does what GitHub's job does with
  the Android job's list: it resolves both apps' release classpaths in the
  android lanes' Gradle home, and fails when `licensing/android-deps.json`,
  THIRD_PARTY_NOTICES.md or either `licences.json` is out of date. The current
  files are in the run's logs (`logs/<sha>/notices/`, at their own paths): copy
  them over the committed ones. By hand, the npm and pip parts need their
  installs:

  ```bash
  python3 scripts/third-party-notices.py npm -o /tmp/npm.json        # after npm ci in frontend/
  python3 scripts/third-party-notices.py pip --python <venv>/bin/python -o /tmp/pip.json
  python3 scripts/third-party-notices.py report --in /tmp/npm.json --in /tmp/pip.json \
    --out THIRD_PARTY_NOTICES.md --check
  ```

### Adding a dependency or an asset

- A new npm, pip or Gradle dependency needs nothing by hand when its license is
  allowed. Commit the regenerated THIRD_PARTY_NOTICES.md (CI's artifact has
  it); for a Gradle one, also the refreshed `licensing/android-deps.json` and
  the apps' `licences.json` (`scripts/third-party-notices.py apps`).
- A new font, sound, image, icon set or model needs an entry in
  `licensing/inventory.toml` (license, copyright, source, where it ships). Our
  own screenshots and icons are `LicenseRef-Project`.
- Anything copyleft, non-commercial or unclear needs a decision first. Ask in
  the pull request; an exception goes in `licensing/allowlist.toml` with the
  reason, and gets a line in [Flagged items](#flagged-items).

### Code copied into the repo and code scanning

GitHub's code scanning (CodeQL) reads every file in the repository, including
third-party code we carry as source. What we copy is kept to what is built:

- **KISS FFT** (`tv-app/microfeatures/src/main/cpp/kissfft`): only the files
  the tablet app's CMake build compiles (`kiss_fft.c`, `tools/kiss_fftr.c` and
  their headers). Upstream's other tools (`psdpng.c`, `kiss_fftndr.c`,
  `fftutil.c` and the rest) were never compiled and were removed; take them from
  upstream if they are ever needed. The iPhone and iPad app carries the same
  files, and the microfrontend's, in `ios-app/Homeframe/Voice/WakeWord/MicroFrontend`
  (only what the front end is built from; no `kissfft.hh`, no tests).
- **websocket-client** (`agent/hadash_agent/_vendor/websocket`): the release
  wheel, byte for byte (its hash is in `_vendor/__init__.py`), so it is not
  patched here. An alert in it is fixed upstream and arrives with the next
  vendored release; one that cannot happen in the agent (its trace logging is
  never switched on) is dismissed with that reason.

## Changing the project license

`LICENSE` is the source of truth. The notices generator reads its first line,
so THIRD_PARTY_NOTICES.md and the server image follow it. To switch:

```bash
scripts/set-licence.sh Apache-2.0      # or MIT
# then regenerate THIRD_PARTY_NOTICES.md (above) and the apps' notices:
python3 scripts/third-party-notices.py apps
# review git diff, commit
scripts/set-licence.sh --check         # lists anything still naming the old licence
```

It rewrites:

| File | Change |
| --- | --- |
| `LICENSE` | the full license text (Apache-2.0 from `licensing/texts/Apache-2.0.txt`) |
| `NOTICE` (new for Apache-2.0, removed for MIT) | "Homeframe / Copyright 2026 The Homeframe contributors", pointing at THIRD_PARTY_NOTICES.md |
| `docs/ROADMAP.md` | "Local, open source (MIT), no subscription." and "MIT license" in the Ship-it list |
| `tv-app/third_party/ava/NOTICE` | "Homeframe is MIT-licensed (LICENSE at the repository root)." |
| `mkdocs.yml` | the docs site's copyright line |
| `README.md` | the license badge and the License section |
| `deploy/Dockerfile`, `scripts/addon-test-repo.sh` | NOTICE copied into the server image and the add-on build beside LICENSE |
| `frontend/package.json`, `backend/pyproject.toml` | the SPDX `license` field (`agent/pyproject.toml` has none: the Pi image builds it offline with Debian's setuptools, too old for a PEP 639 license string) |
| `THIRD_PARTY_NOTICES.md` | its first paragraph, by regenerating it |
| the apps' `licences.json` | Homeframe's own entry and LICENSE text, by `scripts/third-party-notices.py apps` |

`CONTRIBUTING.md` refers to LICENSE and this page without naming the license,
so it needs no change. `--check` fails on any other line naming the old license
for the project (the generated notices and `licences.json` files are left to
the generator). The integration's `manifest.json` and the add-on's
`config.yaml` have no license field in Home Assistant's schemas; HACS and the
add-on store show what GitHub detects from LICENSE. If a manifest gains one
later, add it to `PLACES` in `scripts/set-licence.sh`.

GitHub detects the license from `LICENSE` by itself. HACS and the add-on store
show what GitHub detects.
