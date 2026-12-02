# Tested hardware

What Homeframe runs on every day, and what should work but has not been tried
yet. If you run it on something not listed here, please report how it went.

**Tested** means it runs this way daily. **Should work** means nothing known
stops it, but nobody has tried it yet. **Beta** means Homeframe's side is built
and tested, but it has not yet run on a real device (see
[What beta means](FEATURES.md#what-beta-means)).

## The server

| Hardware | Status | Notes |
|---|---|---|
| x86-64 PC running Docker (4-core Intel, 16 GB) | Tested | Shares the machine with Frigate, Immich and Plex; the server itself uses a few hundred MB. |
| ARM64 (Raspberry Pi 4/5 with 4 GB+, ARM NAS) | Should work | The release image is built for ARM64, but this has not been run day to day. |
| Home Assistant add-on (Home Assistant OS / Supervised) | Beta | Written and unit-tested, and marked experimental in the add-on store; it gets its first real install once the first release image is published. |

## Wall screens (Raspberry Pi)

| Pi | Screen | Status | Notes |
|---|---|---|---|
| Pi 5 (4 GB+) | 15.6-inch 1920×1080 USB-C portable touch monitor (ILITEK touch) | Tested (2) | Runs under labwc, so the screen can really turn off and touch wakes it. One USB-C cable carries the picture and the touch. |
| Pi 3 Model B | PeakDo PK-U3SE 7-inch 1280×720 USB monitor with touch | Tested | Runs under cage, with lighter visuals (no blur, MJPEG cameras). The monitor is powered from the Pi's USB, so **Restart screen** can power-cycle it if it hangs. |
| Pi 4 | Any HDMI screen or touchscreen | Should work | Same installer as the Pi 5. |
| Official Raspberry Pi Touch Display (DSI) | — | Should work | Not tried yet. |

The installer needs Raspberry Pi OS Lite (64-bit), Bookworm or Trixie.

## Tablets

| Tablet | Status | Notes |
|---|---|---|
| Samsung Galaxy Tab A11, with the Homeframe tablet app | Tested | Screen-off, wake on touch, the camera stream (always, or only when nobody is home) and the voice assistant run daily. Face wake, the burn-in shift, auto brightness, the camera's motion sensor, and people and pets are **beta**: running on a real tablet, still being measured. |
| Samsung Galaxy Tab A9+ (SM-X210), Android 16, Fully Kiosk Browser 1.61 | Tested | Kiosk mode, motion wake through the front camera, kept plugged in. |
| Other Android tablets with Fully Kiosk Browser (Plus license) | Should work | Fully's remote admin must be on, with a password. |
| iPad or other tablets, as a plain browser screen | Should work | No screen-off or wake control. |

### Older tablets

A browser screen needs **Safari 15.4 or later** (iOS or iPadOS 15.4) or **Chrome 93 or
later**. A browser older than that is told so at pairing (`/pair`) and on its board,
with what to do, instead of showing a blank page.

- **iPad Air 2, iPad mini 4, iPad (5th generation) and newer** can update to iPadOS 15.8
  or later (Settings → General → Software Update) and run the screens. On iPadOS 15
  (and Chrome before 111) the board gets a stylesheet without `color-mix()`: tints are
  plainer, everything stays visible and works. Checked in WebKit 15.4 and Chromium
  97 and 106 builds, not yet on a real iPad: a device report is welcome.
- **iPad Air (1st generation), iPad mini 2 and 3** stop at iOS 12 and can't run them.
- **Android:** Chrome and Android System WebView update from the Play Store; Android 7
  and later get a recent enough Chrome.

## Phones

Any recent phone browser (Safari on iOS, Chrome on Android) opens a phone view: sign
in at the server's address. Tested daily on iPhone.

## TVs (the Homeframe TV app)

| Device | Android | Status | Notes |
|---|---|---|---|
| Google TV Streamer | 14 | Tested | Plays only about two camera streams at once, so the camera grid shows snapshots and plays the one you pick. |
| NVIDIA SHIELD Android TV | 11 | Tested (2) | The Shield sleeps when the TV turns off. Turn on HDMI-CEC so it follows the TV. |
| Chromecast with Google TV, other Android TV / Google TV boxes | 11 or later | Should work | Needs **Wireless debugging** (or network debugging) for the setup guide. |
| Amazon Fire TV | — | Not tried | Fire OS limits replacing the home screen. |

## E-ink

Supported, in beta: Homeframe draws the picture and the display only wakes,
downloads it and sleeps ([E-INK.md](E-INK.md), and
[the help article](help/eink-displays.md)). Add one under **Screens → Add a
screen → E-ink**.

| Device | Connects with | Status | Notes |
|---|---|---|---|
| Seeed reTerminal E1001 (7.5" ePaper, 800×480, ESP32-S3) | ESPHome | Tested | One display, in daily use since the end of October 2026: it wakes, draws the face and sleeps; the battery-aware refresh slows down at low battery and at night, and follows the house's sleep state. |
| TRMNL (7.5", 800×480) | TRMNL firmware, bring-your-own-server | Beta | Black and white; 4 grays work but refresh slower. |
| TRMNL X (10.3", 1872×1404) | TRMNL firmware | Beta | 16 grays. |
| Waveshare 7.5" V2 on the ESP32 driver board | ESPHome | Beta | |
| Other TRMNL-firmware displays | TRMNL firmware | Should work | Drawn at the size the display reports. |

"Beta" means the server side is built and tested against the protocol, but no
real display of that kind has run it yet. The ESPHome way of connecting is
proved on the reTerminal E1001; TRMNL's bring-your-own-server way has not yet
run on a real display. The feature as a whole stays beta until more displays
have run it.
