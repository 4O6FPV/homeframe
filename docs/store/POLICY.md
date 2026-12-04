# Google Play policy audit (2026-12-01)

What each app uses, whether Google Play allows it, what has to be declared in the
Play Console, and what the `play` build changes. Sources are the Play Policy
Center and Play Console Help as of this date; policies move, so re-read the
linked pages at submission time.

**Verdict: both apps can go on Play** as the `play` flavor (README.md, "Two
builds"). The pairing-by-code first run they needed is done (both flavors), and
so is the reviewer path: **Try a demo house** on the first screen of each app
(docs/DEMO.md, "In the apps").

## The audit

| Uses | App | Play allows? | Declaration / form | Play build |
| --- | --- | --- | --- | --- |
| **ADB provisioning** from the server (`ProvisionActivity`, `pm grant`, `appops`) | both | Yes: ADB is the user's own developer tool, and nothing in the app turns it on. | none | Kept as the power-user path. Both `ProvisionActivity`s need `android.permission.DUMP` (ADB shell only); the TV's had **no permission at all** before this work, so any app on the TV could repoint it at another server: fixed in both flavors. |
| **Wireless debugging kept on** (`AdbKeeper`, `WRITE_SECURE_SETTINGS`) | both | No. A store app switching ADB on weakens the device (Device and Network Abuse), and the permission can only come from ADB. | — | Removed (manifest) and off (`BuildConfig.DISTRIBUTION`). |
| **Self-update** | both | Play forbids a Play-installed app being updated by any other means than Play. The direct tablet build updates itself as someone's personal app (#111: `REQUEST_INSTALL_PACKAGES`, a `PackageInstaller` session the person confirms); the server pushes to a room's tablet and to TVs over ADB. | none (no `REQUEST_INSTALL_PACKAGES` form: the Play builds do not declare it) | No self-update code (`src/play`'s `SelfUpdate` is empty) and the permission removed in the Play overlay. The app reports `distribution: "play"`; the server refuses to install over it or to offer it a build. Play updates it. |
| **Device owner / kiosk** (`AdminReceiver`, `dpm set-device-owner`, lock task) | tablet | Device admin is allowed with disclosure, but since 2025 Play Protect allowlists custom device policy controllers and can block one. Device owner can only be set over ADB anyway. | — | `AdminReceiver` removed; the panel holds the glass as the home app (immersive, watchdog, `SYSTEM_ALERT_WINDOW`). Lock task stays `if_whitelisted` (inert without device owner). |
| **AccessibilityService** (`KeyService`: the remote's volume and sleep keys in other apps) | TV | Only with an Accessibility API declaration, an in-app prominent disclosure with consent, and a video; launchers are named as *not* accessibility tools. Likely friction. | Accessibility declaration (if ever added back) | Removed. Keys still work while Homeframe is in front. |
| **Notification listener** (`MediaWatch`, reads media sessions) | TV | Allowed in principle, but sensitive, and Google TV hides the switch, so it could never be granted. | — | Removed. |
| **QUERY_ALL_PACKAGES** | TV | Permitted for launchers, with the permission declaration. | Would need the declaration | Replaced by `<queries>` for `LAUNCHER`, `LEANBACK_LAUNCHER` and `HOME` intents: no declaration. |
| **Full-screen launcher** (`HOME` + `LEANBACK_LAUNCHER`) | both | Yes: alternative launchers are on Play for phones and TVs. | none | Kept. |
| **Camera** (face wake, presence counting, the camera stream to the user's NVR) | tablet | Yes, as a runtime permission with in-app disclosure; the stream must be disclosed in Data safety. | Foreground service type `camera` (FGS declaration with a video); Data safety | Asked for on the setup screen after pairing, with what it is for (`AccessPanel`). |
| **Microphone** (HA voice satellite, intercom) | tablet | Yes, runtime permission + disclosure; listening in a foreground service needs the FGS declaration. | FGS type `microphone`; Data safety | Same screen. |
| **Foreground services** | both | Yes, with the FGS declaration per type: `specialUse` (both: the live connection to the server), `camera`, `microphone` (tablet). | FGS declaration: description + video per type (DECLARATIONS.md) | Kept. |
| **Boot start** (`RECEIVE_BOOT_COMPLETED`) | both | Yes. | none | Kept. (Android 15+: a boot receiver may not start a `camera` or `microphone` FGS; the apps start the `specialUse` one and add the others when in use.) |
| **Local network** (cleartext HTTP to the server, NSD/mDNS, multicast) | both | Yes. Cleartext is allowed; Data safety must then say "not encrypted in transit". | Data safety | Kept. |
| **Notifications** (`POST_NOTIFICATIONS`) | both | Yes. | none | Tablet asks on the setup screen. |
| **Full-screen intent** (`USE_FULL_SCREEN_INTENT`, the alarm ring) | tablet | Granted on Android 14+ only to calling and **alarm** apps that declare it. | Full-screen intent declaration ("alarm") | Kept. |
| **Exact alarms** (`USE_EXACT_ALARM`) | tablet | Only for apps whose core is an alarm clock or calendar. A wall panel with alarms is arguable and not worth the review. | (would be the exact-alarm declaration) | Removed; `SCHEDULE_EXACT_ALARM` on all versions, asked for on the setup screen. `AlarmScheduler` already falls back when it is refused. |
| **Battery optimization** (`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`) | tablet | Restricted to listed uses; a kiosk isn't clearly one. | — | Removed; the setup screen opens the battery settings page. |
| **Usage access** (`PACKAGE_USAGE_STATS`) | both | Yes, user-granted special access; disclose. | none | Kept; tablet explains it on the setup screen. |
| **Draw over apps** (`SYSTEM_ALERT_WINDOW`) | both | Yes, user-granted special access. | none | Kept; both explain it: the tablet in its setup, the TV once after pairing and under Settings → Alerts over other apps (`OverlayAccess.kt`, which says so when a TV has no page for it). |
| **WRITE_SETTINGS** (TV screensaver delay) | TV | Yes, user-granted special access (hidden on most TVs: the setting stays the TV's). | none | Kept. |
| **Target API** | both | New apps and updates since 2026-08-31: API 36 for phone/tablet apps, 34 for TV apps. | — | Tablet `play` targets 36; TV stays 35. |

Also checked:

- **Developer verification for sideloaded apps** (Android, 2026–27): enforced in
  Brazil, Indonesia, Singapore and Thailand from 2026-09-30, worldwide in 2027.
  ADB installs stay exempt, so the server's installs keep working; a direct APK
  opened from a browser on a certified device will need the package registered.
  Register both package names in Play Console → *Android developer verification*
  (CHECKLIST.md); the app-signing key being the release key makes the proof of
  ownership the same for both builds.
- **Minimum functionality / reviewer access**: an app that shows only "set up"
  without a server is rejected. Both apps have a built-in demo house on their
  first screen (no server, account or network), so *App access* is "All
  functionality is available without special access" (DECLARATIONS.md).
- **Families**: target audience 18+ (CONTENT-RATING.md). The chores and
  rewards feature is run by parents from their admin; the app is not designed
  for children.
- **Metadata**: no "Google TV", "Android TV" or other brands in titles; "works
  with Home Assistant" in descriptions is nominative use.

## What is left for the Play build to be reviewable

1. ~~A reviewer path~~: done, the built-in demo house in each app.
2. The videos the declarations ask for (DECLARATIONS.md), recorded on a real
   device set up against a server.
3. ~~TV screenshots~~: done, `graphics/screenshots/tv-*.png`, the TV app in the
   demo house.
