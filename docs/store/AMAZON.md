# Amazon Appstore kit (Fire TV and Fire tablets)

Everything needed to list the two Android apps on the Amazon Appstore, except
the developer account and the clicks in the Developer Console (the checklist at
the end). Issue #91.

**Where this stands (2026-12-12):** the listing is prepared and **not
published**: there is no Homeframe on the Amazon Appstore until the owner
submits it. Audited from the code and from Amazon's
developer documentation; built, linted and unit-tested in CI. **Nothing here
has run on a real Fire TV or Fire tablet**: the project has none. The
[real-device checklist](#real-device-checklist) is what a tester with one runs.

| App | Package | Amazon listing | Devices |
| --- | --- | --- | --- |
| Homeframe for TV (`tv-app/app`) | `app.homeframe.tv` | [below](#listing-homeframe-for-tv) | Fire TV on Fire OS 7, 8 and 14 |
| Homeframe Wall Panel (`tv-app/tablet`) | `app.homeframe.tablet` | [below](#listing-homeframe-wall-panel) | Fire tablets on Fire OS 7 and 8; Amazon's 2026 Android 16 tablets |

## What to upload: the same store bundles as Google Play

One store build serves both stores. Upload the **`play` bundles** the release
workflow already makes (artifact `play-bundles`: `homeframe-tv-<version>.aab`,
`homeframe-tablet-<version>.aab`; README.md, "Building"). The Amazon Appstore takes
Android App Bundles as well as APKs for Fire OS (its console only, not its
submission API), so the first submission needs no second build. An `amazon`
flavor exists for one case only: a reviewer who objects to the launcher intent
or "Display over other apps" ([below](#if-a-reviewer-objects-to-the-launcher-intent-or-the-overlay-permission));
it is built and checked in CI, and each release's `play-bundles` artifact
carries its two AABs (`homeframe-*-amazon-<version>.aab`), not uploaded until then.

Why the store build and not the direct APK from the GitHub release:

- **Amazon signs every app again with its own key** (one per developer
  account). An Appstore install can therefore never be updated by the server
  over ADB or by the tablet app's own updater, whichever build was uploaded,
  and a sideloaded install can never take an Appstore update without being
  uninstalled first. This is unlike Google Play, where the project's own key
  is the app-signing key.
- The `play` build already leaves out what a store app should not carry: the
  ADB keeper, the self-updater, the accessibility key service, the
  notification listener, the device-owner receiver (README.md has the table).

The apps find out at runtime where they came from (`FireOs.kt` in each app):
an install whose installer is the Amazon Appstore (`com.amazon.venezia`)
reports `distribution: amazon`, and the server treats it as it treats `play`
(`core/app_stores.py`): no ADB install over it, no self-update offer, "kept up
to date by the Amazon Appstore" on the Device health page, "updated by the
Amazon Appstore" from **Update all**. No Play-only code runs anywhere: neither
app has a Google Play services, Firebase, billing, review or install-referrer
dependency.

## The audit

Sources, all read 2026-12-12 (Amazon's pages carry their own dates):

- Fire OS versions and Google-service differences: <https://developer.amazon.com/docs/fire-tv/fire-os-overview.html> (modified 2026-10-16)
- Fire TV device table (model, Fire OS, API level): <https://developer.amazon.com/docs/device-specs/device-specifications-fire-tv-streaming-media-player.html> and the smart TV pages beside it
- Fire tablet device table: <https://developer.amazon.com/docs/device-specs/ft-device-specifications-firehd-models.html>
- Detecting a Fire TV: <https://developer.amazon.com/docs/device-specs/identify-fire-tv-devices.html>
- Target API levels and device filtering: <https://developer.amazon.com/docs/app-submission/device-filtering-and-compatibility.html>, <https://developer.amazon.com/docs/app-submission/supported-filters-on-the-amazon-appstore.html> (modified 2025-09-30)
- Fire OS 8, 14 and 16 behavior changes: <https://developer.amazon.com/docs/fire-tv/fire-os-8.html>, <https://developer.amazon.com/docs/fire-tv/fire-os-14.html>, <https://developer.amazon.com/docs/fire-tv/fire-os-16.html>
- Signing, size, 64-bit: <https://developer.amazon.com/docs/app-submission/understanding-submission.html>
- Listing fields and image sizes: <https://developer.amazon.com/docs/app-submission/add-store-listing-information.html>
- Privacy labels: <https://developer.amazon.com/docs/app-submission/appstore-privacy-labels.html> (modified 2026-11-16)
- Device and System Abuse policy: <https://developer.amazon.com/docs/policy-center/device-and-system-abuse.html> (modified 2025-09-03)
- Test criteria: <https://developer.amazon.com/docs/app-testing/test-criteria.html>
- ADB on Fire TV: <https://developer.amazon.com/docs/fire-tv/connecting-adb-to-device.html>
- Not Amazon's own, used only where Amazon's pages are silent (the overlay setting, the home screen, device owner): signage and kiosk vendors' Fire OS setup guides and AFTVnews. Those rows are marked *reported*.

### Which Fire devices the apps can run on

Both apps need Android 9 (`minSdk 28`), which is **Fire OS 7 or later**.

| Fire OS | Android API | Fire TV | Fire tablets | Runs the apps? |
| --- | --- | --- | --- | --- |
| 5, 6 | 22, 25 | Sticks and sets to 2020, Stick 4K 1st gen (2018), Cube 1st gen | Tablets to 2017 | No (below Android 9) |
| 7 | 28 | Stick 3rd gen and Lite (2020), Stick 4K Max 1st gen (2021), **Stick HD (2024)**, **Cube 2nd and 3rd gen**, Omni and 4-Series (2021), Omni QLED (2022), 2-Series (2023), many partner sets; Echo Show 15 and 21 | Fire 7 (2019), HD 8 (2018, 2020), HD 10 (2019, 2021) | **Yes**, since `minSdk` 28: tried only on an Android 9 emulator |
| 8 | 30 | **Stick 4K 2nd gen (2023), Stick 4K Max 2nd gen (2023), Stick 4K Plus (2025)**, Amazon 2-Series, 4-Series and Omni QLED (2025), Ember Artline (2026), partner sets from 2024 (Panasonic, JVC, TCL, Xiaomi and others) | **Fire 7 (2022), HD 8 (2022, 2024), HD 10 (2023), Max 11 (2023)** | **Yes** |
| 14 | 34 | 2026 partner sets (Hisense U7, TCL QM64L, Onida 4K) | none listed | **Yes** |
| 16 | 36 | none listed yet | none (Amazon's 2026 Alexa Tablet 8, 11, 12 Pro and Kids tablets are listed as plain "Android 16", API 36) | Tablet app: yes (its store build targets 36). TV app: not until it targets 36 |
| Vega OS | not Android | **Stick 4K Select (2025), Stick HD (2026), Stick 4K 3rd gen (2026)** | none | **No**: Vega runs no Android apps and takes apps only from the Appstore |

Most Fire TV sticks in homes today are on Fire OS 7 or older, or on Vega.
With `minSdk` 28 (#272) the apps reach the Fire OS 7 generation too: the
Stick 3rd gen and Lite, the Stick HD (2024), the Cubes and the 2020-2023 sets
and tablets. What Android 9 lacks, the apps do without: no exit reasons in the
restart log (a start says "started"), no "come back to the screen it was on"
after a crash on the TV, no hang watch for the tablet's page (its freeze check
still reloads it), and the home-app check reads the default home activity
instead of the home role. On Android 9 and 10 the TV app opens its home screen
by name when it is not the default home (the Home intent it uses from Android 11
never showed there). Proven on Android 9 emulators only (an Android TV and a
tablet image), not on Fire hardware.

Amazon's minimum `targetSdkVersion` per Fire OS version: 30 for Fire OS 8, 34
for Fire OS 14, 36 for Fire OS 16 ("For Fire OS 16 devices, Amazon requires
that you set targetSdkVersion to 36"). The TV app targets 35 and the tablet
store build 36, so both pass for Fire OS 7, 8 and 14.

### The table

**Works as is** (from the code and Amazon's documentation; still unproven on hardware):

| Area | Why |
| --- | --- |
| No Google services | No `com.google.android.gms`, Firebase, Play billing, in-app review or install referrer in either app. The only `com.google` libraries are MediaPipe (on-device vision) and ZXing (QR), which need no Google service. Updates and messages come from the user's server; the personal app polls with Android's job scheduler, not push. |
| Fire TV launcher entry | Fire TV honors `LEANBACK_LAUNCHER` and `LAUNCHER` intents; the app has both, a banner, and `touchscreen` not required (what Amazon asks for a Fire TV app). |
| D-pad | Every TV screen is D-pad navigated (the Android TV requirement); Back leaves each screen, as Amazon's test criteria 4.3 to 4.5 ask. |
| Pairing | A code on the first screen; the server is found by mDNS (`NsdManager`), with the address typed by hand as the fallback. |
| Foreground services | Every service declares its type and permission (`specialUse` on the TV; `specialUse`, `camera`, `microphone` on the tablet), as Fire OS 14 and 16 require. |
| Exact alarms (tablet) | The store build asks for `SCHEDULE_EXACT_ALARM` and checks `canScheduleExactAlarms()` (the access screen says when it is refused and what goes wrong). Fire OS 7 and 8 are Android 9 and 11, where exact alarms need no permission at all. |
| Predictive Back (tablet) | `enableOnBackInvokedCallback` is on; Fire OS 16 asks for it. |
| Start on boot | `BOOT_COMPLETED` starts the hub service (TV) and the agent (tablet), both as `specialUse`, which Android 14 and later still allow at boot (the camera and microphone types are added later, when used). Whether Fire OS delivers the broadcast to a sideloaded app is for the device checklist. |
| 64-bit | The TV app has no native code; the tablet ships `arm64-v8a` and `armeabi-v7a`, the pair Amazon asks for. |
| Microphone on a Fire TV remote | Not used: the TV app records no audio. The remote's Alexa button stays Amazon's. |

**Changed in this work:**

| Area | Change |
| --- | --- |
| Knowing it is Fire OS | `FireOs.kt` in both apps: the `amazon.hardware.fire_tv` feature (Amazon's advice over reading the model) or `Build.MANUFACTURER == "Amazon"`. The TV manifest names the feature with `required="false"`, which no store filters on. |
| Who updates it | `distribution: amazon` for an Appstore install (above); the server and the admin handle it like a Play install, and the ADB keeper stays off. |
| Alerts over other apps on Fire TV | Fire TV's settings have no "Display over other apps" page (*reported*). The TV app already showed alerts inside itself and explained the ADB command when no page exists; it now also tells the server (`overlay`, `fire_os` in its hello), and the admin's Device health page says, without a warning, that this TV shows the doorbell, cameras and messages only while Homeframe is on screen, and why. |
| Home screen on a Fire tablet | The access screen says that Fire tablets usually keep Amazon's home screen, where the button might do nothing. The panel's lockdown already reports `none` to the admin. |

**Cannot work on Fire OS:**

| Area | Why |
| --- | --- |
| Homeframe as the TV's home screen | Fire TV always returns to Amazon's launcher (its test criteria: "the Home button navigates the user to the Home section of the Fire TV launcher"). Homeframe is an app you open; the `HOME` intent in the manifest does nothing there. |
| The doorbell over another app, from an Appstore install | Needs "Display over other apps", which Fire TV does not offer in settings (*reported*). With a sideloaded build and ADB, `appops set app.homeframe.tv SYSTEM_ALERT_WINDOW allow` grants it. |
| Keeping a Fire tablet locked to the panel | Fire OS does not let another app be the default home screen (*reported*, since Fire OS 7.3.2.2), and device-owner setup is reported not to work without Google's management services. The panel still runs full screen, and comes back to the front if "Display over other apps" is allowed. |
| Vega OS Fire TVs | Not Android. See [Vega OS](#vega-os). |
| Server-side updates of an Appstore install | Amazon's signature (above). |

**Unknown until a real device:** the [checklist](#real-device-checklist).

### Policy risks to know before submitting

- **Launchers and floating windows.** Amazon's Device and System Abuse policy
  prohibits "apps that override or alter the native device OS or user
  experience (e.g., lockscreens, widgets, launchers, floating windows...)".
  Both apps declare the `HOME` intent and `SYSTEM_ALERT_WINDOW`. On Fire OS
  neither takes effect without the user going out of their way (the home
  screen cannot be replaced; the overlay needs ADB on Fire TV), and the
  listings below do not promise either. A reviewer may still object to the
  manifest. What to answer, and the fallback if they insist, are in the
  [submission checklist](#if-a-reviewer-objects-to-the-launcher-intent-or-the-overlay-permission).
- **The word "Plex"** appears in two TV screenshots (a row title, "New in
  Plex"). Amazon asks for proof of rights to third-party IP. If asked, use the
  other four screenshots (three are the minimum).
- **`android.software.leanback` is required** in the TV store build (Play
  needs it). It is not in Amazon's list of supported manifest filters, so it
  should not exclude Fire TVs; the console shows the supported devices after
  upload. If it lists no Fire TV, that is the cause.
- **Fire OS 16 and mDNS.** Amazon's Fire OS 16 page says discovery (mDNS,
  `NsdManager`) needs the `NEARBY_WIFI_DEVICES` permission there. Neither app
  asks for it; on such a device the server would not be found by itself and
  the address is typed instead. To do with the TV app's move to target 36.

## Vega OS

Fire TV Stick 4K Select (2025), Fire TV Stick HD (2026) and Fire TV Stick 4K
3rd gen (2026) run Vega OS, Amazon's Linux-based system. It runs no Android
apps and installs only from the Appstore, so neither app can be put on it by
any route. A Vega app would be a separate web-based app (Vega apps are built
with React Native and WebView), which Homeframe does not have. Whether a
user-facing browser on those sticks can open a Homeframe board (the browser
path every other device has, [BASIC-FACE.md](../BASIC-FACE.md)) is not
confirmed by Amazon's documentation and not tested by us: unsupported until
someone reports it.

## Listing: Homeframe for TV

Free, no ads, no in-app purchases. Category: **Home & Garden** (or Utilities
if the console's list has no closer one). Privacy policy
`https://homeframe.github.io/homeframe/PRIVACY/`. Support: the project's
public address and `https://homeframe.github.io/homeframe/`.

| Field | Value |
| --- | --- |
| App title / display title | **Homeframe for TV** |
| Short description (Fire TV shows the first 200 characters) | **Your home on the big screen: the room's lights, cameras, music and photos, run by your own Homeframe server and Home Assistant. No account, no cloud.** |
| Keywords | home assistant, smart home, home automation, dashboard, cameras, photo frame, self-hosted |

Product feature bullets (3 to 5):

```text
The lights, blinds, speakers and thermostat of the room the TV is in, with the remote
Your security cameras full screen, and house alerts while Homeframe is open
Music mode: what is playing in the house, with volume for every room
Photos from your own library, a morning brief and the weather
Open source and self-hosted: no account, no cloud, no tracking, no ads
```

Long description (limit 4,000 characters; shown on tablets and the website, not on Fire TV):

```text
Homeframe for TV puts your house on a Fire TV: a calm screen run by your own Homeframe server and Home Assistant.

What it shows
• Your favorite apps, the time and the weather, and the people who are home
• The lights, blinds, speakers and thermostat of the room the TV is in, with the remote
• Your security cameras full screen
• The doorbell, timers and messages from the house, while Homeframe is open
• Music mode: what is playing in the house, with volume for every room
• Photos from your own library
• A morning brief and a dark night screen

How it works
Homeframe is open source (Apache-2.0) and self-hosted. You run the Homeframe server on your own network (a Home Assistant add-on or a Docker container), and every screen in your home follows it: wall tablets, Raspberry Pi touchscreens, phones, TVs and e-ink. The TV talks only to your server and your Home Assistant, on your own network.

Setting up
1. Install the Homeframe server (see the website).
2. Open this app on the TV. It finds your server by itself and shows a six-letter code.
3. In the Homeframe admin, open Screens → Add a screen and type the code. Pick the room. Done.

Nothing to type with the remote unless the server can't be found automatically.

No server yet? Choose "Try a demo house" on the first screen: the whole app on a made-up house, with nothing to set up and nothing sent anywhere.

Made for the remote
Every screen works with the D-pad. Homeframe is an app you open from your Fire TV's home screen; Back returns you there.

Privacy
No account, no cloud, no tracking, no ads. The people who make Homeframe receive nothing from your TV. Read the privacy policy on the website.

You need
• A Homeframe server on your home network
• Home Assistant for the house features (optional for photos and apps)
• A Fire TV on Fire OS 7 or later (for example Fire TV Stick 3rd generation, Fire TV Stick 4K Max, Fire TV Stick 4K Plus, Fire TV Cube)

Homeframe is not affiliated with Amazon or Home Assistant.
```

Not said on purpose, because Fire TV does not allow them from a store install:
being the TV's home screen, and the doorbell popping up over another app.

Release notes: `First release on the Amazon Appstore. Set the TV up with a code from the Homeframe admin.`

### Images (Fire TV)

| Amazon asks for | File | Notes |
| --- | --- | --- |
| App icon, 1280×720 PNG, no transparency | `graphics/tv-banner-1280x720.png` | As is (24-bit). The mark and title sit inside Amazon's 882×448 safe area. |
| Screenshots, 1920×1080, JPG or 24-bit PNG, no transparency, 3 to 10 | `graphics/amazon/tv-*-1920x1080.jpg` (six) | The Play screenshots are 32-bit PNG with an alpha channel, which Amazon refuses; these are the same pictures flattened to JPG. |
| Background image, 1920×1080, no transparency | `graphics/amazon/tv-home-1920x1080.jpg` | The home screen; Amazon dims it behind the listing's text. `tv-weather-1920x1080.jpg` is the calmer alternative. |

## Listing: Homeframe Wall Panel

Free, no ads, no in-app purchases. Same category, policy URL and support as
the TV app.

| Field | Value |
| --- | --- |
| App title / display title | **Homeframe Wall Panel** |
| Short description | **Turn a Fire tablet into a calm wall panel for your home: lights, cameras, music, calendar and photos, run by your own Homeframe server and Home Assistant. No account, no cloud.** |
| Keywords | home assistant, smart home, wall panel, home automation, dashboard, kiosk, alarm clock, self-hosted |

Product feature bullets:

```text
Shows the board you designed in the Homeframe admin, full screen
The room's lights, blinds, music and cameras, the family calendar, chores and meals
Rings alarms on time, even if the server is away
Optional: wake when someone walks up, a Home Assistant voice assistant, an intercom between rooms
Open source and self-hosted: no account, no cloud, no subscription
```

Long description: the Play text in [listing-tablet.md](listing-tablet.md) with
four changes: "an Android tablet" becomes "a Fire tablet or Android tablet";
"and keeps it there" is dropped from the first bullet (a Fire tablet keeps
Amazon's home screen); "Android 9 or later" becomes "Fire OS 7 or later (Fire
7 2019 and later, Fire HD 8 2018 and later, Fire HD 10 2019 and later, Fire Max 11)"; the last
line becomes "Homeframe is not affiliated with Amazon, Home Assistant or
Google."

Release notes: `First release on the Amazon Appstore. Set the tablet up with a code from the Homeframe admin.`

### Images (tablet)

| Amazon asks for | File | Notes |
| --- | --- | --- |
| Small icon, 114×114 PNG | `graphics/amazon/icon-114.png` | The 512 icon scaled down. |
| Large icon, 512×512 PNG | `graphics/icon-512.png` | As is. |
| Screenshots, 3 to 10, one of 800×480, 1024×600, 1280×720, 1280×800, 1920×1080, 1920×1200, 2560×1600 | `graphics/screenshots/tablet7-*.png` (1920×1200, two), `graphics/screenshots/tablet10-*.png` (2560×1600, two) | As is: four, 24-bit. The phone screenshots are not an Amazon size; leave them out. |
| Promotional image, 1024×500 (optional) | `graphics/feature-graphic-1024x500.png` | As is; its text is more than 50 px from the edges. |

## Content rating

Amazon's questionnaire (App Setup → Content rating) is its own, not IARC's.
The answers match [CONTENT-RATING.md](CONTENT-RATING.md):

| Subject | Answer |
| --- | --- |
| Violence, cartoon violence, drugs, alcohol, tobacco, nudity, sexual content, profanity, intolerance, mature themes | **None** for every one |
| Gambling, simulated or real | **No** |
| Account creation or personal data collection | **No account.** Data goes only to the user's own server (privacy answers below) |
| Advertising | **No** |
| Location detection or location-based services | **No** |
| User-generated content or user-to-user communication | TV: **No**. Tablet: **Yes**, limited to the household's own screens (the intercom); no strangers, nothing public |
| Web browser or unrestricted internet access | **No** |
| Directed at children under 13 | **No**; target audience adults |

Expected: the lowest maturity rating ("All Ages" / "Guidance Suggested" for
the tablet's intercom answer).

## Privacy labels

Amazon's questionnaire (App Setup → User data privacy), required for every
new app since 2025. Its rule: disclose data "associated with an individual
user" that the app collects, and separately what is transferred to third
parties. The project receives nothing, and nothing goes to a third party; as
on Play ([DATA-SAFETY.md](DATA-SAFETY.md)), the answers take the conservative
reading and declare what goes to the user's **own** server.

| Question | Answer |
| --- | --- |
| Does your app collect user data or transfer user data to third parties? | **Yes** (collects; see below) |
| Transfers to third parties | **None**, for every type |
| Purpose, for every type | **App functionality** only (not analytics, advertising, personalization or marketing) |
| Privacy policy URL | `https://homeframe.github.io/homeframe/PRIVACY/` |

| Amazon's type | TV | Tablet |
| --- | --- | --- |
| Device or other IDs | Yes: the TV's address on the home network | Yes: the tablet's address; a made-up id for the voice assistant |
| App info and performance → Crash logs | Yes | Yes |
| App info and performance → Diagnostics | Yes: app and system version, model | Yes: version, battery, temperature, memory |
| App activity → App interactions | Yes: what is on screen, screen on or off | Yes: touches, screen on or off |
| App activity → Other actions | Yes, optional: voice searches started on the TV | Yes, optional: alarms set on the panel |
| Photos or Videos → Videos | No | Yes, optional: the camera stream, only when turned on, only to the address the user sets |
| Audio files → Voice or sound recordings | No | Yes, optional: speech after the wake word, and intercom calls |
| User Info → Other user info | No | Yes, optional: room occupancy counts, no images |
| Everything else (name, email, address, phone, financial, health, location, web browsing, contacts, calendar, messages, files, advertising ID, installed apps) | No | No |

## Device targeting

In the console, after the upload, Amazon lists the devices the manifest
supports. Choose:

| App | Tick | Leave unticked |
| --- | --- | --- |
| TV | Every Fire TV the console offers (Fire OS 7, 8 and 14: Stick 3rd gen and Lite, Stick HD 2024, Stick 4K Max, Stick 4K 2nd gen, Stick 4K Plus, the Cubes, the 2020-2026 sets) | Fire tablets and non-Amazon Android devices (the TV app is for a TV) |
| Tablet | Every Fire tablet the console offers (Fire OS 7 and 8: Fire 7 2019 and 2022, HD 8 2018 to 2024, HD 10 2019 to 2023, Max 11; the 2026 Android 16 tablets) | Fire TV; non-Amazon Android devices (Google Play serves those, with the project's own signature) |

Fire OS 6 and older devices, and Vega devices, are not offered: the console
filters them by `minSdk 28`. DRM: **No** (open source; the app is free).

## Submission checklist

The owner's steps, in order. About 1½ hours for both apps, plus Amazon's
review (usually a few days).

| # | Step |
| --- | --- |
| 1 | Create the Amazon developer account at <https://developer.amazon.com> (free), with the project's public address, not a personal one. Amazon mails review results to the account owner only. Fill in the developer name ("Homeframe") and support contact. |
| 2 | Take the two AABs from the newest release's `play-bundles` artifact (the same files uploaded to Google Play). |
| 3 | **Add a new app → Android**, title "Homeframe for TV". Upload `homeframe-tv-<version>.aab`. Let Amazon sign it (there is no choice) and answer **No** to DRM. |
| 4 | Check the supported-device list the console shows: Fire TVs must be in it (see "Policy risks", leanback). Tick as in "Device targeting". |
| 5 | Content rating: the table above. |
| 6 | User data privacy: the tables above, TV column. |
| 7 | Store listing: title, short and long description, bullets, keywords from "Listing: Homeframe for TV"; images from its table. |
| 8 | Availability and pricing: free, every country Amazon offers. |
| 9 | Testing instructions for the reviewer: paste the "App access" text from [DECLARATIONS.md](DECLARATIONS.md) (the first screen has **Try a demo house**: the whole app with no server, account or network). Add: "This app is a screen for a self-hosted server. It does not replace the Fire TV home screen and draws nothing over other apps on Fire TV." |
| 10 | Before sending for review, if a Fire device is at hand: **Live App Testing** (a private track; invite your own Amazon account) installs the Amazon-signed build from the Appstore. Run the real-device checklist on it. Without a device, submit and say so in the issue: testers wanted. |
| 11 | Submit. Repeat steps 3 to 11 for "Homeframe Wall Panel" with `homeframe-tablet-<version>.aab`, the tablet column and the tablet listing. |
| 12 | If a reviewer objects to the `HOME` intent or `SYSTEM_ALERT_WINDOW` (the launcher and floating-window policy): answer with "If a reviewer objects" below. |
| 13 | After it is live: each release, upload the new AABs to both apps (the version code always goes up). Appstore installs show "kept up to date by the Amazon Appstore" in the admin. |

### If a reviewer objects to the launcher intent or the overlay permission

**What to answer** (paste, per app):

```text
Homeframe does not replace or alter the Fire OS home screen or user interface. The HOME intent in its manifest is for Android TV and Android tablets, where the owner may choose Homeframe as the home app in Android's own settings; Fire OS does not offer that choice, and on Fire devices Homeframe is an ordinary app opened from Your Apps, left with Back or Home. SYSTEM_ALERT_WINDOW is used only for a doorbell or camera notice from the owner's own home server, and only if the owner grants "Display over other apps" themselves; the app never asks for it on Fire TV, where no such setting exists, and shows those notices inside its own screens instead. The app draws no lock screen, widget or launcher on Fire OS.
```

**The fallback if they insist: the `amazon` build, ready.** A third product
flavor beside `direct` and `play` (`tv-app/app` and `tv-app/tablet`,
`build.gradle.kts`): the play build, with Play's manifest removals repeated in
`src/amazon/AndroidManifest.xml`, and also without:

| Entry removed | App | What it costs on Fire OS | What the app says |
| --- | --- | --- | --- |
| The `HOME` category on `HomeActivity` / `KioskActivity` (a manifest placeholder, `homeCategory`: the other builds keep `HOME`, the amazon one gets a category of Homeframe's own that no intent asks for) | both | Nothing on Fire TV and Fire OS 7 and 8 tablets (they never honor it). On Amazon's 2026 Android 16 tablets, if those let an app be the home app, the panel could no longer be it. | Tablet, Access screen → Home screen: "Not in the Amazon Appstore version of Homeframe. After a restart, open Homeframe from its icon; everything else works the same." No button. |
| `SYSTEM_ALERT_WINDOW` | TV | An Appstore install can never show the doorbell over another app, even with the ADB command (a permission that is not declared cannot be granted). Sideloaded installs keep it. | Settings → "Alerts over other apps · Not in this version"; its page says the Amazon Appstore version leaves it out and offers no settings button or ADB command. No prompt after pairing. The hello reports `overlay: false`, so the admin's Device health line about alerts reads as for any TV without it. |
| `SYSTEM_ALERT_WINDOW` | tablet | The watchdog cannot bring the panel back to the front when another app was left open, and a ringing alarm relies on the full-screen notification alone. | Access screen → Display over other apps: "Not in the Amazon Appstore version of Homeframe. When another app is left open, the panel stays behind it until someone opens Homeframe again, and an alarm rings through its notification." No button. |

`BuildConfig.DISTRIBUTION` is `amazon` (an Appstore install already reported
it), and `BuildConfig.OVERLAY` / `HOME_APP` are false. The TV keeps its
`<queries>` entry for the overlay settings page: looking a page up is not
asking for the permission, and the amazon build never opens it.

**Proven in CI** (the `android-tv` and `android-tablet` steps, and the GitHub
workflow's lint job): `lintAmazonDebug`, `bundleAmazonRelease`, and
`checkAmazonReleaseStoreManifest`, which fails if the merged amazon manifest
declares `SYSTEM_ALERT_WINDOW` or any activity with the `HOME` category, beside
`checkPlayReleaseStoreManifest`, which fails if the play one lost either. **Not
proven:** a Fire device running it (the project has none), and Amazon's review.

**If a reviewer insists:** take the release's amazon bundles (or build
`gradle bundleAmazonRelease` with `upload-keystore.properties`, as for the play
bundles; Amazon signs it again anyway), upload `homeframe-tv-amazon-<version>.aab` / `homeframe-tablet-amazon-<version>.aab` in place of the
play bundle for that app, and say in the reply that this build declares
neither. From then on each release uploads the amazon bundle to Amazon: the
release workflow builds it beside the play bundles, in the same `play-bundles`
artifact (`homeframe-tv-amazon-<version>.aab`, `homeframe-tablet-amazon-<version>.aab`),
after the same manifest checks. A Play install and an Appstore
install stay apart as before (Amazon's signature).

A Fire device already running a sideloaded Homeframe must have it uninstalled
before installing from the Appstore (different signatures), and paired again.

## Real-device checklist

For a tester with a Fire TV on Fire OS 7 or later, or a Fire tablet on Fire OS
7 or 8. Each line is something the documentation could not settle. Report the
device model, the Fire OS version (Settings → My Fire TV → About, or Device
Options → System Updates) and what happened.

Fire TV:

1. The app installs (sideload: [ADD-A-TV.md](../ADD-A-TV.md#fire-tv); or from the Appstore) and its tile shows in Your Apps with the banner.
2. Pairing: the server is found by itself and the six-letter code pairs; if not, typing the address with the remote works.
3. D-pad: every screen is reachable, focus is always visible, Back leaves each screen, Home goes to the Fire TV launcher and Homeframe is still running when opened again.
4. Settings → Alerts over other apps: it says the TV has no page and shows the ADB command (not a button that goes nowhere or a crash).
5. After `adb shell appops set app.homeframe.tv SYSTEM_ALERT_WINDOW allow`: the doorbell pops up over another app, and the admin's Device health line about alerts goes away.
6. Without it: a doorbell while Homeframe is open shows; one while Netflix is open does not, and the admin's Device health page says why.
7. After a restart of the Fire TV: the app reconnects by itself (the admin shows it connected) without being opened, or only once opened. Say which.
8. Cameras play (how many at once), music mode, the photo screensaver (Fire TV may not let an app be the screensaver: say what the setting offers).
9. An Appstore install: the admin's Device health says "kept up to date by the Amazon Appstore", and **Update all** skips it.
10. The remote's Alexa and volume keys behave as before while Homeframe is open.

Fire tablet:

1. The app installs and pairs by code; "Scan a code" opens the camera.
2. The access screen: each row opens a settings page and comes back; the Home screen row shows the Fire note; say whether Fire OS offers Homeframe as the home screen at all.
3. "Display over other apps" can be allowed, and the panel then comes back to the front after another app is left open.
4. An alarm set on the panel rings on time with the screen off, after a night on the charger (Fire OS battery optimization: say whether "Battery" in the access screen opened a page and whether the alarm was late).
5. The screen sleeps and wakes when the server says so; the Show Mode or lock screen ads do not cover the panel.
6. Voice (wake word), the intercom, face wake and the camera stream, each if you use it.
7. After a restart: the panel does not come back by itself (expected on Fire OS); opening it from its icon works.
8. Over ADB: `adb shell dpm set-device-owner app.homeframe.tablet/.AdminReceiver` on a sideloaded build with no accounts: say what Fire OS answers.
9. An Appstore install: the admin says "kept up to date by the Amazon Appstore".
