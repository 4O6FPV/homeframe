# Homeframe for iPhone and iPad

**In development, not yet released.** One Swift and SwiftUI app for iPhone
and iPad that does what the Android app (`tv-app/tablet`) does, with the same
two uses: someone's **personal app** (their board, opened and left like any
app) or a **screen for a room** (kiosk mode: always on, full screen, night
dimming, a hidden exit behind a PIN). It pairs with your Homeframe server by
code. What it does and does not do yet, for the people who will use it:
[docs/IPAD-APP.md](../docs/IPAD-APP.md).

No third-party dependencies, English only with every string in a String
Catalog.

**It is for old devices first.** The deployment target is iOS and iPadOS
15.0: every iPhone from the 6s and first SE, every iPad from the Air 2 and
mini 4. Keep it there: no API newer than iOS 15 without an `#available`
check and a fallback (`ObservableObject`, not `@Observable`; `NavigationView`,
not `NavigationStack`). Xcode 26 can build down to iOS 12, but iOS 12 to 14
have no async URLSession and too little of SwiftUI; the devices that stop
there (iPhone 5s and 6, iPad Air, mini 2 and 3) use Safari and the server's
basic view. On iOS 15.0 to 15.3 the app runs and the web view is too old for
the boards: the server's own page sends it to the basic view
(`backend/homeframe/pages/wall-boot.js`), with nothing for the app to do.

## Build and test in the simulator

You need a Mac with Xcode 16 or later (the project was made with Xcode 26).
No Apple Developer account, no signing and no extra tools:

```bash
cd ios-app

# Build for the simulator.
xcodebuild -project Homeframe.xcodeproj -scheme Homeframe \
  -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath build CODE_SIGNING_ALLOWED=NO build

# Run the unit tests in a simulator (pick one from: xcrun simctl list devices).
xcodebuild test -project Homeframe.xcodeproj -scheme Homeframe \
  -sdk iphonesimulator -destination 'platform=iOS Simulator,name=iPad (A16)' \
  -derivedDataPath build CODE_SIGNING_ALLOWED=NO

# Install and start it in a booted simulator.
xcrun simctl boot 'iPad (A16)'
xcrun simctl install booted build/Build/Products/Debug-iphonesimulator/Homeframe.app
xcrun simctl launch booted app.homeframe.ios
```

Or open `Homeframe.xcodeproj` in Xcode, choose a simulator and press Run.

Test on an old runtime and a small screen before you change a screen: the
oldest simulator runtime Xcode 26 offers is iOS 16.0 (`xcodebuild
-downloadPlatform iOS -buildVersion 16.0`), and an iPhone 8 or iPhone SE is
the smallest glass.

The tests never touch a network: the server's endpoints are a small fake in
the test target (`HomeframeTests/Doubles.swift`). They are not part of
`scripts/ci.sh`, which runs on Linux.

**One command for both:** `ios-app/scripts/test.sh` builds the `Homeframe`
scheme (every target in it, so extra targets need no change here) and runs
the tests on the newest iPhone simulator it finds (`HF_IOS_SIM_ID=<udid>`
picks another). GitHub's `ios` workflow (`.github/workflows/ios.yml`, only
when `ios-app/` changes) runs this same script on a macOS runner. From a
machine that is not a Mac, set `HF_IOS_SSH=user@your-mac` and the script
copies `ios-app/` to the Mac (`HF_IOS_REMOTE_DIR`, default
`~/homeframe-build/ios-app`) and runs there.

### A server to pair with

Any Homeframe server the simulator can reach, for example the demo
([docs/DEMO.md](../docs/DEMO.md)). In a debug build these launch arguments
skip the steps that need a real network:

| Argument | What it does |
| --- | --- |
| `-hf.debug.server http://192.0.2.10:8080` | Asks that server for a code at once, without searching the network |
| `-hf.debug.skipDiscovery YES` | Skips the search of the network |
| `-hf.debug.reset YES` | Forgets a saved pairing at launch |
| `-hf.debug.roomServer http://192.0.2.10:8080` | Starts as a room's screen of that server without pairing (nothing is saved) |
| `-hf.debug.use room` or `personal` | Answers the first screen's question |
| `-hf.debug.quietPermissions YES` | Never asks for the microphone or for notifications |
| `-hf.debug.provisionalNotifications YES` | Takes iOS's no-question notification permission (delivered quietly), so alarms can wait as notifications in a simulator nobody taps |

`simctl` cannot tap. Allow the microphone with `xcrun simctl privacy booted
grant microphone app.homeframe.ios`, and press the app's own alarm ring with
`xcrun simctl spawn booted notifyutil -p app.homeframe.debug.alarm.snooze`
(or `.dismiss`); debug builds only (`Room/DebugHooks.swift`).

```bash
xcrun simctl launch booted app.homeframe.ios -hf.debug.server http://192.0.2.10:8080
```

Then adopt the code it shows under **Screens → Add a screen** in the admin.

## On a real iPhone or iPad

Signing is yours, and none of it is in this repository. Copy
`Config/Local.xcconfig.example` to `Config/Local.xcconfig` (git ignores it) and
put your Apple Developer team id in it, and a bundle id of your own if
`app.homeframe.ios` is not yours to register. Then choose your device in Xcode
and press Run. On iOS 16 and later, turn on Developer Mode first (Settings →
Privacy & Security); iOS 15 has no such switch.

## How it is laid out

| Folder | What |
| --- | --- |
| `Homeframe/Core` | The logic with no UIKit in it: addresses, the pairing answers, directives, the screen's state, the report, the two uses (`Use.swift`: which address to reach, which links stay, the admin's QR code). All unit-tested. |
| `Homeframe/Net` | The server's endpoints: pairing (`/api/pair/…`), the agent protocol (`/api/agent/config`, `/report`, `/ws`, `/personal`, `/use`), finding the server (Bonjour, then known names). |
| `Homeframe/Store` | What the device keeps: the server's address and its use in the app's defaults, the device key in the keychain (a simulator build made without signing has no keychain, so there, and only there, the key falls back to the app's defaults). Nothing else ([ENDPOINT-CONTRACT.md](../ENDPOINT-CONTRACT.md)). |
| `Homeframe/Alarms` | A room's screen's alarms: the rules (`AlarmModel.swift`, pure and unit-tested, the Android app's `Alarms.kt`), the engine that carries them out (`AlarmCenter.swift`), the sound, the notifications, the app's own ringing screen. |
| `Homeframe/Intercom` | A call's sound: what a directive means (`IntercomModel.swift`, pure), the socket and the message upload (`IntercomEngine.swift`), the microphone and speaker (`IntercomAudio.swift`). |
| `Homeframe/Room` | `RoomFeatures.swift` joins those two to `RoomModel` and to the board's page; `DebugHooks.swift` is debug builds only. |
| `Homeframe/UI` | The screens: the first question, pairing, the scanner, the board (a `WKWebView`), the waiting face, the settings. |
| `Homeframe/*.swift` | The models that join them: `AppModel`, `PairingModel`, `RoomModel` (the board in either use). |
| `HomeframeTests` | XCTest, with the fake server and a fake glass. |
| `Config` | Build settings, `Info.plist`, and the example of the untracked signing file. |

Strings: add one to `Homeframe/L10n.swift` with its id and its US English, and
to `Homeframe/Localizable.xcstrings` with a comment for translators (Xcode
adds it when it builds the app).

## How it talks to the server

The same way the Android app does; nothing on the server is special to iOS
except knowing the words `ios` and `guided_access`
([ENDPOINT-CONTRACT.md](../ENDPOINT-CONTRACT.md)):

1. **Pairing** (`docs/ADD-A-SCREEN.md`, "the pairing protocol"):
   `POST /api/pair/start` with `kind: "tablet"`, `platform: "ios"`, `form`
   (`phone` or `tablet`), `use` (`room` or `personal`) and the QR code's
   `invite` when one was scanned, then `POST /api/pair/wait` until the admin
   adopts the code. The answer carries the screen's id, its device key and
   the `use` the admin gave it, which wins.
2. **The board:** `<server>/panel?token=<key>` in a web view.
3. **As a screen for a room**, the agent protocol: `GET /api/agent/config`,
   `POST /api/agent/report` every 30 seconds (`platform: "ios"`, the app's
   version, the battery, `lockdown` for Guided Access), and the directive
   socket `WS /api/agent/ws` for `screen_power`, `screensaver`, `brightness`,
   `navigate`, `reload`, `use`, `intercom` and `alarms`. Its alarms are the
   `alarms` block of the config and of each report's reply, answered with
   `POST /api/agent/alarms/{id}/snooze|dismiss`; a call's sound goes over
   `WS /api/intercom/ws?call=…` ([docs/IPAD-APP.md](../docs/IPAD-APP.md)).
4. **As a personal app:** `GET /api/agent/personal?form=…` on every open (its
   use, its person, the house's public address), and none of the above. The
   board's menu opens the app's settings through `window.HomeframeApp`, the
   same object the Android app gives it (`frontend/src/core/app-bridge.js`).
5. **Switching the use:** `POST /api/agent/use`; the admin's switch arrives as
   the `use` directive or at the next check-in.

The settings of a room's screen are five taps in the top left corner within
three seconds, then the exit PIN, exactly as on Android: with no PIN set in
the admin nothing opens and the app says so. The app never claims to lock the
device: that is Guided Access, which it can see
(`UIAccessibility.isGuidedAccessEnabled`) and report, and cannot start
([docs/IPAD-APP.md](../docs/IPAD-APP.md)).
