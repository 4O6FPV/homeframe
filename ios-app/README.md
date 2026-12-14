# Homeframe for iPhone and iPad

**In development, not yet released.** One Swift and SwiftUI app for iPhone
and iPad that does what the Android app (`tv-app/tablet`) does, with the same
two uses: someone's **personal app** (their board, opened and left like any
app) or a **screen for a room** (kiosk mode: always on, full screen, night
dimming, a hidden exit behind a PIN). It pairs with your Homeframe server by
code. What it does and does not do yet, for the people who will use it:
[docs/IPAD-APP.md](../docs/IPAD-APP.md).

No third-party packages, English only with every string in a String
Catalog. The one piece of other people's code is the wake word's audio front
end (TensorFlow Lite Micro's microfrontend and KISS FFT, in C, the same files
the Android app builds), with the wake word models; their notices are
`Homeframe/Voice/WakeWord/WAKE-WORD-NOTICE.md`, bundled with them.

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

`CODE_SIGNING_ALLOWED=NO` is enough for the app, its board and the unit
tests. **The widgets and the control need the simulator's own signing** (leave
that setting out; it still needs no Apple account): without it the app and
its widget extension have no app group to share, and every widget says "Open
Homeframe to set up".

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
| `-hf.debug.fakeMicrophone YES` | A generated tone instead of the microphone, for the voice satellite on a Mac with no audio input |
| `-hf.debug.voicePort 16053` | The voice satellite's port, when 6053 is taken |
| `-hf.debug.voiceLoopback YES` | The voice satellite listens and is announced on the Mac's loopback only, so a Home Assistant on your network does not discover a simulator |
| `-hf.debug.provisionalNotifications YES` | Takes iOS's no-question notification permission (delivered quietly), so alarms can wait as notifications in a simulator nobody taps |
| `-hf.debug.settings YES` | Opens the app's settings at launch (a personal app's open from its board's menu, a web page a script cannot tap) |

`simctl` cannot tap. Allow the microphone with `xcrun simctl privacy booted
grant microphone app.homeframe.ios`, and press the app's own alarm ring with
`xcrun simctl spawn booted notifyutil -p app.homeframe.debug.alarm.snooze`
(or `.dismiss`); the voice button with `app.homeframe.debug.voice.talk`.
Debug builds only (`Room/DebugHooks.swift`, `Voice/VoiceButton.swift`).

The alarm sounds in `Homeframe/Alarms/Sounds` are AAC copies of the server's,
made by `tools/make-alarm-sounds.sh` (needs ffmpeg); their sources and
licenses are in `ALARM-SOUNDS-LICENSE.md` beside them.

```bash
xcrun simctl launch booted app.homeframe.ios -hf.debug.server http://192.0.2.10:8080
```

Then adopt the code it shows under **Screens → Add a screen** in the admin.

### The end-to-end run

`HomeframeUITests` (its own scheme, not part of `Homeframe`'s tests) drives
the paired personal app in a simulator for the taps `simctl` cannot make: the
notification questions, a message's banner (iOS 16 and later), quick add, the
household inbox from its notification, the settings, the widget gallery, a
chore's tick, the control. `RoomFlowTests` does the same for a room's screen: a call answered
on the board, with the camera in it (a drawn test picture: the simulator has
no camera). Each test is one step; a server must be running
and the app paired to a person first. `TEST_RUNNER_HF_SHOTS=<folder>` keeps a
screenshot of each step:

```bash
TEST_RUNNER_HF_SHOTS=/tmp/shots xcodebuild test -project Homeframe.xcodeproj \
  -scheme HomeframeUITests -sdk iphonesimulator \
  -destination 'platform=iOS Simulator,name=iPhone 17' -derivedDataPath build \
  -only-testing:HomeframeUITests/PersonalFlowTests/testAllowNotifications
```

A push from Apple can be played to a simulator without Apple:
`xcrun simctl push booted app.homeframe.ios payload.json`, with the payload
the server sends (`backend/homeframe/messages/apns.py` `alert_payload`).

Run the unit tests and this on different simulators: the unit tests install
an unsigned app over the signed one, and its widgets lose their app group.

## On a real iPhone or iPad

Signing is yours, and none of it is in this repository. Copy
`Config/Local.xcconfig.example` to `Config/Local.xcconfig` (git ignores it) and
put your Apple Developer team id in it, and a bundle id of your own if
`app.homeframe.ios` is not yours to register. Then choose your device in Xcode
and press Run. On iOS 16 and later, turn on Developer Mode first (Settings →
Privacy & Security); iOS 15 has no such switch.

The app and its widgets share an app group (`group.<bundle id>`) and a
keychain group, so the widgets can read where the server is and the device
key: Xcode registers both with your team when it signs. **Neither has run on
a real device yet.** Push notifications through Apple are a separate, opt-in
entitlement (`Config/HomeframePush.entitlements`, see the example file), so a
free personal team can still sign the app.

## The Apple TV app

A first version of an app for Apple TV lives in the same project
([docs/APPLE-TV.md](../docs/APPLE-TV.md): what it does, and what tvOS does
not allow). It has only run in the simulator (unit tests on tvOS 17.5, 18.5
and 26.2). tvOS 17 or later; Xcode needs
its tvOS platform installed (Xcode → Settings → Components).

```bash
# Build and run its unit tests (pick an Apple TV from: xcrun simctl list devices).
xcodebuild test -project Homeframe.xcodeproj -scheme HomeframeTV \
  -sdk appletvsimulator -destination 'platform=tvOS Simulator,name=Apple TV 4K (3rd generation)' \
  -derivedDataPath build CODE_SIGNING_ALLOWED=NO
```

`scripts/test.sh` does this after the iPhone and iPad app's tests, and skips
it with a message on a Mac with no tvOS simulator (`HF_TVOS_SKIP=1` leaves it
out; `HF_TVOS_SIM_ID` picks the simulator).

To try it, start a server as above and launch a debug build with its
address. The TV listens on the TV port, 8520, not the admin's:

```bash
xcrun simctl install booted build/Build/Products/Debug-appletvsimulator/HomeframeTV.app
xcrun simctl launch booted app.homeframe.ios -hf.debug.server http://192.0.2.10:8520
```

Then choose its room in the admin's waiting list. Debug builds also take
`-hf.debug.skipDiscovery YES`, `-hf.debug.reset YES` (forget the pairing) and
`-hf.debug.screen music` (or `cameras`, `camera:<id>`, `brief`, `lights`).

The Top Shelf reads what the app wrote to the app group, so it needs a
signed build: leave `CODE_SIGNING_ALLOWED=NO` out (a simulator build signs
itself, with no account). An unsigned build runs, with an empty shelf.

`HomeframeTVUITests` (its own scheme) drives a paired app with the remote:
the focus on each screen, a light through the server, the cameras, music, the
brief and the Top Shelf. Like the iPhone's end-to-end run it needs a server
and a paired app, and `TEST_RUNNER_HF_SHOTS=<folder>` keeps screenshots.

| Folder | What |
| --- | --- |
| `Common` | Compiled into the iPhone and iPad app and the Apple TV app: pairing by code (`PairLogic`, `PairClient`, `PairLoop`), finding the server, the HTTP transport, the keychain (`Secrets`), the colors. |
| `HomeframeTV/Core` | The Apple TV app's logic with no UI in it: the server's config for a TV, Home Assistant's states, what the home screen, the cameras, music and the brief show. All unit-tested. |
| `HomeframeTV/Net` | The TV socket (`/api/tv/ws`), the calls made over it, and the music endpoints. |
| `HomeframeTV/UI` | The screens, in SwiftUI, for the focus engine and the Siri Remote. |
| `HomeframeTV/*.swift` | `TVAppModel` (pairing or the house), `TVHouse` (the house as the TV sees it), `TopShelfWriter`. |
| `TVShared` | Compiled into the Apple TV app and its Top Shelf extension: the shelf's data, its files in the app group, its links. |
| `HomeframeTVTopShelf` | The Top Shelf extension. |
| `HomeframeTVTests`, `HomeframeTVUITests` | XCTest with fakes of the socket and the server; the run by remote. |

The app's icons and Top Shelf images come from `tools/make-tv-icons.py`
(needs Pillow). Its strings are in `HomeframeTV/TVL10n.swift` and
`HomeframeTV/Localizable.xcstrings`.

## How it is laid out

| Folder | What |
| --- | --- |
| `Homeframe/Core` | The logic with no UIKit in it: addresses, the pairing answers, directives, the screen's state, the report, the two uses (`Use.swift`: which address to reach, which links stay, the admin's QR code). All unit-tested. |
| `Homeframe/Net` | The server's endpoints: pairing (`/api/pair/…`), the agent protocol (`/api/agent/config`, `/report`, `/ws`, `/personal`, `/use`), finding the server (Bonjour, then known names). |
| `Homeframe/Store` | What the device keeps: the server's address and its use in the app's defaults, the device key in the keychain (a simulator build made without signing has no keychain, so there, and only there, the key falls back to the app's defaults). Nothing else ([ENDPOINT-CONTRACT.md](../ENDPOINT-CONTRACT.md)). |
| `Homeframe/Alarms` | A room's screen's alarms: the rules (`AlarmModel.swift`, pure and unit-tested, the Android app's `Alarms.kt`), the engine that carries them out (`AlarmCenter.swift`), the sound, the notifications, the app's own ringing screen. |
| `Homeframe/Intercom` | A call's sound: what a directive means (`IntercomModel.swift`, pure), the socket and the message upload (`IntercomEngine.swift`), the microphone and speaker (`IntercomAudio.swift`); the front camera in a live call (`CallCamera.swift`: the plan, the picture socket, the capture). |
| `Homeframe/Sleep` | Sleep sounds: the served block, the fade and timer, the looping player (`SleepSound.swift`), and the shipped sounds as AAC (`Sounds/`, made by `tools/make-sleep-sounds.sh`). |
| `Homeframe/Voice` | The Home Assistant voice satellite: the ESPHome native API's messages (`EspWire.swift`, pure), the server Home Assistant connects to (`EspServer.swift`), the run (`VoiceSatellite.swift`, unit-tested with fakes; the wake-word seam is there), the media player entity (`MediaPlayer.swift`), the microphone and the reply's player, the button. |
| `Homeframe/Voice/WakeWord` | The wake word: the Android app's microWakeWord models (`Models/`), its audio front end in C (`MicroFrontend/`, reached through the target's bridging header), a small int8 TensorFlow Lite runner in Swift for those models (`LiteModel.swift`; matches TensorFlow Lite's reference kernels to the bit), and the detector (`WakeWordDetector.swift`). Tests: `WakeWordTests` on recorded clips (`HomeframeTests/Fixtures/wake-*`). |
| `Homeframe/RemoteView` | The admin's look at the screen and its taps: the rules (`RemoteView.swift`), the capture and the notice (`RemoteViewGlass.swift`). |
| `Homeframe/Room` | `RoomFeatures.swift` joins those two to `RoomModel` and to the board's page; `DebugHooks.swift` is debug builds only. |
| `Homeframe/UI` | The screens: the first question, pairing, the scanner, the board (a `WKWebView`), the waiting face, the settings. |
| `Homeframe/Personal` | Someone's own app beyond its board: the check for messages and its notifications (`PersonalSync`, `Notifier`), background refresh and Apple's push token (`PersonalRuntime`), and their settings. |
| `Shared` | Compiled into the app and the widget extension: the widgets' data and the server's fields (`WidgetData`), the app group's files and the shared key (`SharedStore`), the calls a widget makes (`PersonalClient`, `WidgetLoader`). Unit-tested from the app's tests. |
| `HomeframeWidgets` | The widget extension: the three widgets, the chore's tick (iOS 17) and the control (iOS 18). Views only; the logic is in `Shared`. |
| `HomeframeUITests` | The end-to-end steps above. |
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
   `navigate`, `reload`, `use`, `intercom`, `alarms`, `screenshot` (answered
   with `POST /api/agent/screenshot`) and `remote_tap`. The `voice` block of
   the config turns the voice satellite on. Its alarms are the
   `alarms` block of the config and of each report's reply, answered with
   `POST /api/agent/alarms/{id}/snooze|dismiss`; a call's sound goes over
   `WS /api/intercom/ws?call=…` ([docs/IPAD-APP.md](../docs/IPAD-APP.md)).
4. **As a personal app:** `GET /api/agent/personal?form=…` on every open (its
   use, its person, the house's public address), and none of the above. The
   board's menu opens the app's settings through `window.HomeframeApp`, the
   same object the Android app gives it (`frontend/src/core/app-bridge.js`).
   Also as a personal app: the same call again for its notifications and
   widgets (`messages`, `next_event`, and `widgets=chores,household`),
   `POST /api/messages/{id}/seen` for **Got it**, `POST
   /api/agent/personal/do` for a chore ticked on the widget, `GET` and `POST
   /api/agent/tile` for the control, all the Android app's own. One call is
   iOS's alone: `POST /api/agent/personal/push`, its Apple push token.
5. **Switching the use:** `POST /api/agent/use`; the admin's switch arrives as
   the `use` directive or at the next check-in.

The settings of a room's screen are five taps in the top left corner within
three seconds, then the exit PIN, exactly as on Android: with no PIN set in
the admin nothing opens and the app says so. The app never claims to lock the
device: that is Guided Access, which it can see
(`UIAccessibility.isGuidedAccessEnabled`) and report, and cannot start
([docs/IPAD-APP.md](../docs/IPAD-APP.md)).
