# Tested hardware

What Homeframe runs on every day, what others have reported, and what has
limits. If you run it on something not listed here, please [file a device
report](#report-a-device).

Every device has one of three levels:

- **Tested:** it runs this way daily in the maintainer's own house, and the
  settings that matter are in the notes.
- **Community-reported:** someone else says it works. The row links their
  report. There are none yet.
- **Limited:** it works, with known limits that the notes list. A device run
  daily can be Limited.

A device nobody has reported on yet is **Not yet reported**. That is not a
level: nothing known stops it, but nobody has tried it. **Beta** is a mark on
top of a level: Homeframe's side is built and tested, but it has not yet run
on a real device (see [What beta means](FEATURES.md#what-beta-means)).

## The server

| Hardware | Status | Notes |
|---|---|---|
| x86-64 PC running Docker (4-core Intel, 16 GB) | Tested | Shares the machine with Frigate, Immich and Plex; the server itself uses a few hundred MB. |
| ARM64 (Raspberry Pi 4/5 with 4 GB+, ARM NAS) | Not yet reported | The release image is built for ARM64, but this has not been run day to day. |
| Home Assistant add-on (Home Assistant OS / Supervised) | Beta, not yet reported | Written and unit-tested, and marked experimental in the add-on store; it gets its first real install once the first release image is published. |

## Wall screens (Raspberry Pi)

| Pi | Screen | Status | Notes |
|---|---|---|---|
| Pi 5 (4 GB+) | 15.6-inch 1920×1080 USB-C portable touch monitor (ILITEK touch) | Tested (2) | Runs under labwc, so the screen can really turn off and touch wakes it. One USB-C cable carries the picture and the touch. |
| Pi 3 Model B | PeakDo PK-U3SE 7-inch 1280×720 USB monitor with touch | Limited | Runs under cage, with lighter visuals (no blur, no motion, one camera at a time as an MJPEG picture stream). The monitor is powered from the Pi's USB, so **Restart screen** can power-cycle it if it hangs. |
| Pi 4 | Any HDMI screen or touchscreen | Not yet reported | Same installer as the Pi 5. |
| Pi 3 Model B | 7-inch 800×480 DSI touch panel (a clone of the official one: backlight at `10-0045`, `ft5x06` touch) | Limited | Lights up with Raspberry Pi OS's own display detection, no overlay line needed. Runs under labwc on Trixie; the screen turns off and on from Homeframe, and touch works. Lighter visuals, like every Pi 3. |
| Pi 4 or Pi 3 | A DSI clone panel whose touch controller sends touches by itself | Works as a display | Reported on one panel: about 20 touches a second at one off-screen point, on every Raspberry Pi OS and kernel tried and with no Homeframe installed. Homeframe notices, stops listening to that touchscreen so the board stays usable, and says so on the screen's Device page. Touch needs another panel; a mouse works. |
| Official Raspberry Pi Touch Display (DSI) | — | Not yet reported | Not tried yet. Some DSI panels do not answer a backlight write; Homeframe then leaves the backlight lit and says so on the screen's Device page. |

The installer needs Raspberry Pi OS Lite (64-bit), Bookworm or Trixie.

## Wall screens (mini PC)

| Mini PC | Screen | Level | Notes |
|---|---|---|---|
| x86-64 mini PC with AMD graphics, installed from the setup stick ([Use a mini PC as a screen](help/mini-pc.md)) | Any HDMI screen | Tested | Earns the top tier by itself once its graphics driver, 4 or more processor threads, 8 GB of memory and hardware video decoding are measured. It plays Plex and YouTube on its own glass, shows up to 12 live cameras and plays a camera's full-quality stream when enlarged ([Watch on a wall screen](help/watch-on-a-wall-screen.md)). Using its camera as a security camera is beta. |
| Intel graphics, or a mini PC with less memory | Any HDMI screen | Not yet reported | The same installer. Graphics that are not working give no live camera video and simpler motion; NVIDIA graphics are not tested. |

## Tablets

| Tablet | Status | Notes |
|---|---|---|
| Samsung Galaxy Tab A11, with the Homeframe tablet app | Tested | Screen-off, wake on touch, the camera stream (always, or only when nobody is home) and the voice assistant run daily. Face wake, the burn-in shift, auto brightness, the camera's motion sensor, and people and pets are **beta**: running on a real tablet, still being measured. |
| Samsung Galaxy Tab A9+ (SM-X210), Android 16, Fully Kiosk Browser 1.61 | Tested | Kiosk mode, motion wake through the front camera, kept plugged in. |
| Other Android tablets with Fully Kiosk Browser (Plus license) | Not yet reported | Fully's remote admin must be on, with a password. |
| Amazon Fire tablets on Fire OS 7 or 8 (Fire 7 2019 and 2022, Fire HD 8 2018 to 2024, Fire HD 10 2019 to 2023, Fire Max 11), with the Homeframe tablet app | Not yet reported: testers wanted | Sideloaded. Fire OS keeps its own home screen, so the panel is an app you open, not locked down. [Fire tablets](TABLET-APP.md#fire-tablets). Older Fire tablets: a browser screen. |
| iPad or other tablets, as a plain browser screen | Limited | No screen-off or wake control. |
| iPad Air (1st generation), iPad mini 2 and 3, and any iPad on iOS 12 to 15.3 | Basic view, not yet reported | The time, the weather and the room's lights ([the basic view](BASIC-FACE.md)). Checked in tests, not yet on a real iPad. |

### Wall panels and photo frames people already own

Added from **Screens → Add a screen → A device you already own**, which says
each one's limits before anything is started ([ADOPT-DEVICES.md](ADOPT-DEVICES.md)
has the sources, read on 2026-12-12). **None of these has been run by us or
reported by anyone yet**: each was built from its maker's pages and its
owners' guides. A device report is especially welcome.

| Device | Runs | Level | Notes |
|---|---|---|---|
| Sonoff NSPanel Pro, 86 type (480×480) and 120 type (750×1334) | A kiosk browser installed over ADB | Beta, not yet reported | Android 8.1, so not the Homeframe app. Its own WebView (version 61) shows the basic view; the boards need a WebView replaced by a community method. It has no relays. |
| Sonoff NSPanel Pro Gen2 | A kiosk browser installed over ADB | Beta, not yet reported | Treated as the Pro: its Android version is not confirmed. Two relays, as switches through SonoffLAN. |
| Shelly Wall Display XL (1280×752) and X2i (1440×720) | The Homeframe tablet app over ADB | Beta, not yet reported | Android 11. ADB through developer options that owners reported on firmware 2.5. Shelly's home screen is kept (another one bricks it). Relay and buttons from Home Assistant's Shelly integration. |
| Shelly Wall Display (first model) and X2 | | Cannot be a screen | No documented way to put a page or an app on them. Their relay and sensors still work through Home Assistant. |
| Frameo photo frame, Android 11 or later | The Homeframe tablet app over ADB, as a Frame | Beta, not yet reported | ADB from Frameo's Beta program, at the owner's risk. Some frames refuse the install. |
| Frameo photo frame, Android 6 to 10 | A kiosk browser | Beta, not yet reported | Below Android 9 too old for the app (on Android 9 or 10, the app as on Android 11; untried), and its WebView is too old for photos without root: the basic view only. |

### Older tablets

The full boards need **Safari 15.4 or later** (iOS or iPadOS 15.4) or **Chrome 93 or
later**. An older browser that is paired as a screen shows the
[basic view](BASIC-FACE.md) instead: the time and date, the weather, the next events,
and the board's lights, fans and switches. It is told so at pairing (`/pair`). An older
browser that is not a screen (someone signed in on an old phone) is told what to do,
instead of showing a blank page.

- **iPad Air 2, iPad mini 4, iPad (5th generation) and newer** can update to iPadOS 15.8
  or later (Settings → General → Software Update) and run the screens. On iPadOS 15
  (and Chrome before 111) the board gets a stylesheet without `color-mix()`: tints are
  plainer, everything stays visible and works. Checked in WebKit 15.4 and Chromium
  97 and 106 builds, not yet on a real iPad: a device report is welcome.
- **iPad Air (1st generation), iPad mini 2 and 3** stop at iOS 12 and can't run the
  boards. Paired as a screen, they show the basic view. Not yet checked on a real
  iPad: a device report is welcome. A Home Screen icon made from the basic view
  opens it again after a restart without pairing twice
  ([how](BASIC-FACE.md#the-home-screen-icon)); that too waits for a real iPad.
- **Android:** Chrome and Android System WebView update from the Play Store; Android 7
  and later get a recent enough Chrome.

## Phones

Any recent phone browser (Safari on iOS, Chrome on Android) opens a phone view: sign
in at the server's address. Tested daily on iPhone.

## TVs (the Homeframe TV app)

| Device | Android | Status | Notes |
|---|---|---|---|
| Google TV Streamer | 14 | Limited | A limit: it plays only about two camera streams at once, so the camera grid shows snapshots and plays the one you pick. |
| NVIDIA SHIELD Android TV | 11 | Tested (2) | The Shield sleeps when the TV turns off. Turn on HDMI-CEC so it follows the TV. |
| Chromecast with Google TV, other Android TV / Google TV boxes | 11 or later | Not yet reported | Needs **Wireless debugging** (or network debugging) for the setup guide. |
| Amazon Fire TV on Fire OS 7 or later (Stick 3rd gen and Lite, Stick HD 2024, Stick 4K Max, Stick 4K 2nd gen, Stick 4K Plus, Cube 2nd and 3rd gen, 2020 and later sets) | 9 or later | Not yet reported: testers wanted | Sideloaded, as an app you open: Fire OS does not let it be the home screen, and the doorbell over other apps needs one ADB command. [Fire TV](ADD-A-TV.md#fire-tv). |
| Amazon Fire TV on Fire OS 6 or older (Stick 4K 1st gen, Cube 1st gen, sticks before 2020), and Vega OS sticks (Stick 4K Select, Stick HD 2026) | 7.1 or older, or not Android | Not supported | Below Android 9; Vega OS runs no Android apps. |

## Limits and performance

Homeframe gives each screen a performance tier, from the Raspberry Pi model or,
for a mini PC, from what its agent measured (an admin can pin a tier on the
screen's page). A screen that is slower looks plainer on purpose, not broken.

| Tier | Which screens | Live cameras | Look |
|---|---|---|---|
| Top | A mini PC that measured everything above | Up to 12, full quality when enlarged | Every effect; plays video on its own screen |
| High | Pi 5, other capable mini PCs | Up to 6 | Blur and motion |
| Standard | Pi 4, unknown hardware | 2 | No blur |
| Low | Pi 3, Zero 2 W | 1, as a picture stream | Solid and still: no blur, no motion |

- **Video on the screen itself** (a film or YouTube) is only for a top-tier
  mini PC, and off until someone turns it on. A Pi, a tablet and a phone hand
  films to a TV with Watch on TV instead.
- **Camera streams:** a Google TV Streamer plays about two at once, so the TV's
  camera grid shows snapshots and plays the one you pick.
- **Older browsers:** an iPad on iPadOS 15 gets a plainer stylesheet; see
  [Older tablets](#older-tablets).

More: [Hardware guide](help/hardware-guide.md) and
[what the top tier could enable next](WALL-TOP-TIER.md).

## E-ink

Supported, in beta: Homeframe draws the picture and the display only wakes,
downloads it and sleeps ([E-INK.md](E-INK.md), and
[the help article](help/eink-displays.md)). Add one under **Screens → Add a
screen → E-ink**.

| Device | Connects with | Status | Notes |
|---|---|---|---|
| Seeed reTerminal E1001 (7.5" ePaper, 800×480, ESP32-S3) | ESPHome | Tested | One display, in daily use since the end of October 2026: it wakes, draws the face and sleeps; the battery-aware refresh slows down at low battery and at night, and follows the house's sleep state. |
| TRMNL (7.5", 800×480) | TRMNL firmware, bring-your-own-server | Beta, not yet reported | Black and white; 4 grays work but refresh slower. |
| TRMNL X (10.3", 1872×1404) | TRMNL firmware | Beta, not yet reported | 16 grays. |
| Waveshare 7.5" V2 on the ESP32 driver board | ESPHome | Beta, not yet reported | |
| Other TRMNL-firmware displays | TRMNL firmware | Not yet reported | Drawn at the size the display reports. |
| Kindle (Paperwhite 7th to 11th generation, Voyage, Oasis, Kindle 7th to 10th generation) | TRMNL for Kindle (jailbreak and KUAL), or KOReader with TRMNL's plugin | Beta, not yet reported | 16 grays. Built from the client's source ([E-INK.md](E-INK.md#a-kindle-or-kobo)); no Kindle has run it. The Scribe's panel is larger than the renderer draws. |
| Kobo (Clara HD and 2E, Libra 2 and Libra Colour, Aura ONE, Sage, Forma, Touch, Mini) | TRMNL for Kobo (NickelMenu), or KOReader with TRMNL's plugin | Beta, not yet reported | 16 grays; a Libra Colour is drawn in grays. Built from the client's source; no Kobo has run it. |

"Beta" means the server side is built and tested against the protocol, but no
real display of that kind has run it yet. The ESPHome way of connecting is
proved on the reTerminal E1001; TRMNL's bring-your-own-server way has not yet
run on a real display. The feature as a whole stays beta until more displays
have run it.

## Small ESP32 touchscreens

New, in beta: Homeframe writes an ESPHome configuration that makes a cheap
ESP32 touch panel a room remote ([ESP32-SCREENS.md](ESP32-SCREENS.md)). Add
one under **Screens → Add a screen → Small touchscreen**.

| Board | Connects with | Status | Notes |
|---|---|---|---|
| Guition ESP32-S3-4848S040 (4", 480×480) | ESPHome (LVGL) | Beta, reported working (1) | Installed by an owner on 2026-12-20 with ESPHome 2026.12.1: the picture and the layout are right. Touch and the backlight at night not reported yet. |
| Sunton ESP32-8048S043C (4.3", 800×480, capacitive) | ESPHome (LVGL) | Beta, not yet reported | The config passes ESPHome 2026.12.2's checker and compiles. Not yet run on a real board. |
| ESP32-2432S028R "cheap yellow display" (2.8", 320×240, resistive): ILI9341, ST7789 and ILI9342 versions | ESPHome (LVGL) | Beta, not yet reported | The config passes ESPHome 2026.12.2's checker and compiles, with a compact layout. Not yet run on a real board; the resistive touch may need calibrating. |
| LCDwiki ES3C28P (2.8", 320×240, ESP32-S3, capacitive) | ESPHome (LVGL) | Beta, not yet reported | The config passes ESPHome 2026.12.2's checker, with the compact layout. Its display, touch and backlight were checked on a real board on 2026-12-22 (picture, colors, orientation and touch right); a full room not yet. Needs ESPHome 2026.12.0 or later for its display model. |
| M5Stack Tab5, first revision (5", 720×1280, ESP32-P4) | ESPHome (LVGL) | Beta, not yet reported | The config passes ESPHome 2026.12.2's checker and compiles. Not yet run on a real board. Later Tab5s (ST7123 or ST7121 display) are not supported yet. |
| Other ESP32-P4 panels, other in-wall panels | — | Not supported yet | Their wiring could not be confirmed from a primary source. |

Here "beta" means what it means for e-ink: Homeframe's side is built and
tested, and no real board has run it. If you have one, a device report is the
most useful thing you can send.

## Report a device

[File a device report](https://github.com/homeframe/homeframe/issues/new?template=device.yml)
(the device report form): what it is, how it runs Homeframe, how well it works,
and what you had to change. Say what you saw, not what you hoped.

**A device report that checks out gets its row here when it is closed.** A
report from someone else becomes **Community-reported** with a link to it; one
that shows limits becomes **Limited**, with the limits in the notes. A device
becomes **Tested** only when it runs daily in the maintainer's house.
