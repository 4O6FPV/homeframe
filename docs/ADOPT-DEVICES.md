# Adopting devices people already own

Issue #148. Wall panels with a relay behind them, Android photo frames and
e-readers are in many houses already. This page is how each becomes a
Homeframe screen, at an honest level, and what each cannot do.

**Homeframe has run none of these devices.** Everything here was built from
each maker's own pages, the device's Home Assistant integration, the client
projects' source and, where a maker is silent, a named community guide. All of
it was read on **2026-12-12**; the links are below. So every device is **Beta,
not yet reported** in [HARDWARE.md](HARDWARE.md): Homeframe's side is built and
tested, and nobody has run it on the device. If you do, please
[file a device report](HARDWARE.md#report-a-device), whatever happens.

In the admin: **Screens → Add a screen → A device you already own**. Choose
the device; the page says how it is added and what it cannot do before
anything is started, then hands over to the flow that already exists for it.

## How a device is added

There is no new way to pair. Each device uses one that exists:

| Way | Needs | Flow |
|---|---|---|
| The Homeframe tablet app, installed over ADB | **Android 9** (the app's `minSdk` is 28) and ADB over the network | [The tablet guide](TABLET-APP.md): Add a screen → Tablet |
| A browser or a kiosk app on the device | A WebView of **version 93 or later** for the boards; an older one shows the [basic view](BASIC-FACE.md) | Pairing by code (`/pair`), or [a kiosk app](ADOPT-KIOSKS.md) |
| A TRMNL client on an e-reader | A Kindle or Kobo that can run one | [E-ink](E-INK.md#a-kindle-or-kobo): Screens → E-ink → Add a Kindle or Kobo |

Which one a device gets follows from its Android version alone
(`backend/homeframe/panels/devices.py`; a test holds the app's minimum to the
build file).

## The devices

| Device | Android | Glass | Way | Level |
|---|---|---|---|---|
| Sonoff NSPanel Pro (86 type) | 8.1 | 480×480, 3.95" | Browser | Beta, not yet reported |
| Sonoff NSPanel Pro (120 type) | 8.1 | 750×1334, 4.7" | Browser | Beta, not yet reported |
| Sonoff NSPanel Pro Gen2 | not confirmed | 480×480, 3.95" | Browser (treated as the Pro) | Beta, not yet reported |
| Shelly Wall Display XL | 11 | 1280×752, 10.1" | Homeframe app over ADB | Beta, not yet reported |
| Shelly Wall Display X2i | 11 | 1440×720, 6.9" | Homeframe app over ADB | Beta, not yet reported |
| Shelly Wall Display (first model), X2 | 7 or 8.1 | | **Cannot be a screen** | |
| Frameo photo frame, Android 11 or later | 11+ | differs | Homeframe app over ADB, as a Frame | Beta, not yet reported |
| Frameo photo frame, Android 6 to 10 | 6 to 10 | differs | Browser; only worth it with root | Beta, not yet reported |
| Kindle, Kobo | | their own panels | TRMNL client, as an e-ink display | Beta, not yet reported |

### Sonoff NSPanel Pro

- It runs Android 8.1 (AOSP), so the Homeframe app (Android 9) cannot be
  installed. It is a browser screen: a kiosk browser installed with ADB
  (Fully Kiosk or WallPanel, which Homeframe can adopt) opens the screen's page.
- Its own WebView is version 61. That is enough for the basic view and too old
  for the boards. Owners replace it with version 105 or 108, which needs Xposed
  and AnyWebView first: a community method, at the owner's risk.
- ADB: tap the Device ID eight times in the eWeLink app, then
  `adb connect <address>:5555`. Firmware 1.3.2 made ADB need the panel paired
  in eWeLink, and from 1.4 developer mode needs a workaround at recovery.
- **The 86 and 120 types have no relays** (Sonoff's FAQ: "It doesn't have the
  relay") and no physical buttons. Their light and proximity sensors, and two
  switches for spare outputs, reach Home Assistant only through NSPanel Pro
  Tools, over MQTT without TLS. The **Gen2** has two relays, which SonoffLAN
  lists as a two-channel switch; which Android it runs is not confirmed.
- Drawn at the low tier (four Cortex-A35 cores).

Sources: [Sonoff: NSPanel Pro](https://help.sonoff.tech/docs/nspanel-pro/),
[Blakadder: sideloading](https://blakadder.com/nspanel-pro-sideload/),
[Blakadder: updating the WebView](https://blakadder.com/android-panel-webview),
[NSPanel Pro Tools](https://github.com/seaky/nspanel_pro_tools_apk),
[SonoffLAN's device list](https://github.com/AlexxIT/SonoffLAN/blob/master/DEVICES.md),
[CNX Software on the Gen2](https://www.cnx-software.com/2026/04/29/sonoff-nspanel-pro-gen2-a-86-type-smart-home-control-panel-two-relays-dual-band-wifi-zigbee-3-0-matter-support/).

### Shelly Wall Display

- **XL and X2i** run Android 11, the app's minimum. Shelly's own way to add an
  app is its app store (firmware 2.6.0 and later), and Homeframe is not in it.
  Installing over ADB uses developer options that owners reported on firmware
  2.5.5 (XL) and 2.5.8 (X2i); whether later firmware still has them is not
  known.
- **It must keep Shelly's own home screen.** Shelly's changelog: setting
  another home app "effectively bricks the device". The tablet guide normally
  makes Homeframe the home app, so its first step asks which device this is:
  for a Shelly Wall Display that step only grants the app's permissions, the
  device-owner step is skipped, and the server refuses both
  (`panels/android.py`, `keep_home` in the catalog) even if asked directly.
  After a restart the display opens Shelly's own screen, and its firmware
  starts the app that was running again.
- Shelly does not repair a display that was modified.
- **The first Wall Display and the X2 cannot be Homeframe screens.** The app
  store is only on the newer models, and their built-in page opens Home
  Assistant, not another address. Owners who opened the first model to
  install software got its WebView no newer than version 93. Their relay and
  sensors are still in Home Assistant, and a room's board can show them like
  any entity.
- In Home Assistant's Shelly integration the relay is a `switch` (a `climate`
  entity instead when the display runs its thermostat), each button in button
  mode is an `event` entity (the XL's four send a single press), a
  switch-mode input is a `binary_sensor`, and the sensors are sensors.

Sources: [Shelly's Wall Display changelog](https://github.com/ShellyGroup/Wall-Display-Changelog),
Shelly's pages for the [XL](https://kb.shelly.cloud/knowledge-base/shelly-wall-display-xl),
the [X2i](https://kb.shelly.cloud/knowledge-base/shelly-wall-display-x2i), the
[X2](https://kb.shelly.cloud/knowledge-base/shelly-wall-display-x2) and the
[first model](https://kb.shelly.cloud/knowledge-base/shelly-wall-display),
[Home Assistant: Shelly](https://www.home-assistant.io/integrations/shelly/),
[developer options on an XL (Homey community)](https://community.homey.app/t/homey-dashboard-on-shelly-wall-display-xl/148816),
[apps on the first model (Home Assistant community)](https://community.home-assistant.io/t/installing-3rd-party-apps-firmware-on-shelly-wall-display/657440).

### Frameo photo frames

- Frames are sold under many names with Android 6.0.1, 8, 10, 11 and 13.
  Android 11 and later take the Homeframe app, as a [Frame](help/frames.md);
  so should Android 10 (the app needs Android 9), not yet tried on a frame.
- ADB is Frameo's own setting: Settings → About → join the Beta program, then
  **ADB access**, over a USB cable. Frameo says it is at the owner's risk, can
  make the frame unusable, and is not supported. (Frameo's article refused
  our reader; this is from its search excerpt and the two guides below.)
- ADB over Wi-Fi (`adb tcpip 5555` over USB first) turns off when the frame
  restarts, so Homeframe cannot update its app by itself afterwards.
- The tablet guide makes Homeframe the frame's home app in place of Frameo
  (`cmd package set-home-activity`, which is what owners do by hand), so the
  frame starts in Homeframe. The way back is choosing Frameo as the home app
  again in Android's settings.
- One owner's Android 11 frame refused `adb install`.
- **Android 6 to 8:** too old for the app, and the WebView on the frames
  reported (version 61) is too old to show a Frame's photos; owners replaced
  it only with root. Without root such a frame shows the basic view, with no
  photos. Worth doing only on a frame its owner is ready to root.
- Typical resolutions were not confirmed from any source, so none is given.

Sources: [Frameo: How to enable ADB](https://support.frameo.com/hc/en-us/articles/6126183308434--How-to-Enable-ADB-on-Your-Frame),
[Immich Kiosk: Frameo](https://immich-kiosk-docs.pages.dev/misc/frameo),
[ImmichFrame discussion 406](https://github.com/immichFrame/ImmichFrame/discussions/406),
[a Frameo as a wall dashboard (Home Assistant community)](https://community.home-assistant.io/t/frameo-as-hass-wall-mounted-dashboard/1026111).

### Kindle and Kobo

See [E-INK.md](E-INK.md#a-kindle-or-kobo).

## A screen's own relays and buttons

Homeframe has no driver for any relay. A wall panel's relay, buttons and
sensors are the entities its own Home Assistant integration makes, and the
admin links them to the screen: the screen's page → **Device** → **Its own
controls**, picked from Home Assistant's entities with the admin's entity
picker, never typed (`Panel.own_entities`: switch, light, cover, fan, climate,
button, event, sensor, binary sensor; twelve at most). A house without Home
Assistant has none to pick, and the field says so.

- The room's board then offers its relays and readings as tiles (**Rooms →
  the room → Window**; `core/window_plan.py`, keys `own:<entity>`). They are
  never picked for anybody: a relay may switch the ceiling light or nothing.
  One the room already has (a relay in the room's light group) is not offered
  twice.
- A button's presses (`event` entities) make no tile: they are for Home
  Assistant's automations.

**Device** on the same page says which device the screen is
(`Panel.device_model`). A screen left on the automatic tier is then drawn at
the device's tier (`panels/tiering.py`), and its limits stay listed there.

## Not possible, as the makers document it

- The Homeframe app on an NSPanel Pro (Android 8.1) or a Frameo frame older
  than Android 9.
- Any page or app on the first Shelly Wall Display and the X2.
- Homeframe as the home app or the device owner on a Shelly Wall Display
  (refused by the server).
- The NSPanel Pro 86 and 120 "relays": they have none.
- Finding a FreeKiosk on the network by itself
  ([ADOPT-KIOSKS.md](ADOPT-KIOSKS.md#not-done)).

## Not yet checked on a real device

Each line is one thing only the device can show. A report is welcome.

- **NSPanel Pro:** `/pair` in a sideloaded kiosk browser ends on the basic
  view with the stock WebView and on the board with an updated one; the
  480×480 board fits with nothing cut off; NSPanel Pro Tools' switches and
  sensors, linked as its own controls, show as tiles.
- **Shelly Wall Display XL or X2i:** developer options and ADB on its current
  firmware; the tablet guide installs and pairs the app; the app is back by
  itself after a restart; the relay and the four buttons appear in Home
  Assistant as written above; Shelly's home screen is still the home app
  after setup.
- **Frameo, Android 11 or later:** the ADB toggle, `adb tcpip 5555`, the
  install, the Frame's photos; the frame starts in Homeframe after a restart,
  and Frameo can be chosen as the home app again.
- **Kindle, Kobo:** in [E-INK.md](E-INK.md#a-kindle-or-kobo).
