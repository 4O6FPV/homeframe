# Hardware guide

What to buy, or what to reuse, for each kind of screen and for the server.

## The server

Homeframe uses a few hundred MB of memory and little processor time.

| Where | Good for |
|---|---|
| The Home Assistant add-on (Home Assistant OS or Supervised, including Home Assistant Green and Yellow) | The simplest install. |
| Docker on an always-on PC, mini PC or NAS (x86-64) | Tested daily. Best when it also runs Frigate, Immich or Plex. |
| Docker on a Raspberry Pi 4 or 5 (4 GB or more) or an ARM NAS | Should work. |

## Wall screens

A Raspberry Pi behind a monitor ([Raspberry Pi wall screens](raspberry-pi.md)). Homeframe picks a performance tier from the Pi model:

| Tier | Pi | Cameras | Look |
|---|---|---|---|
| High | Pi 5 | Up to six live | Blur and motion effects |
| Standard | Pi 4 | Two live | No blur |
| Low | Pi 3, Zero 2 W | One, as a picture stream | Simple, no motion |

A mini PC works too: a Ryzen or Intel N100 mini PC gets the high tier. See [Use a mini PC as a screen](mini-pc.md).

Screens that work well:
- A **15.6-inch USB-C portable touch monitor** (1920×1080): one cable carries picture and touch, and the backlight really turns off. Tested.
- A **7-inch USB touch monitor** on a Pi 3. Tested.
- The official Raspberry Pi Touch Display, or any HDMI monitor. Some HDMI monitors keep their backlight on when "off".

## Tablets

An Android tablet with Android 9 or later, running the [Homeframe tablet app](android-tablet.md). Kept plugged in; add a smart plug if it is not a Samsung ([battery care](smart-plug.md)). Tested: Samsung Galaxy Tab A9+.

iPads and older tablets work as a browser screen, without screen-off or wake.

An iPad too old for the boards (iPad Air 1st generation, iPad mini 2 and 3, or any iPad on iOS 12 to 15.3) still works as a simple screen. Open `/pair` on it and add it like any screen: it shows the **basic view**, with the time, the weather, the next events and the room's lights, fans and switches. Cameras, music, the TV remote and timers are left out, and the screen's page in the admin says how many tiles that is. An iPad Air 2, iPad mini 4 or newer can update to iPadOS 15.8 (Settings → General → Software Update) and run the full boards.

Amazon Fire tablets on Fire OS 7 or 8 (Fire 7 2019 and later, Fire HD 8 2018 and later, Fire HD 10 2019 and later, Fire Max 11) run the tablet app, installed by hand, as an app you open; not yet tested by us on real Fire hardware ([Fire tablets](../TABLET-APP.md#fire-tablets)). An older Fire tablet works as a browser screen, with the basic view where the full boards do not load. A report helps others decide ([GitHub #27](https://github.com/homeframe/homeframe/issues/27)).

## TVs

An Android TV or Google TV box with Android 9 or later: Google TV Streamer, NVIDIA Shield (tested), Chromecast with Google TV. Amazon Fire TV on Fire OS 7 or later runs the app too, installed by hand, as an app you open; not yet tested by us on real Fire hardware ([Fire TV](../ADD-A-TV.md#fire-tv)). Fire OS 6 and older and Vega OS sticks are not supported. See [Android TV and Google TV](android-tv.md).

## Phones

Any recent phone browser. Use [HTTPS](https-and-domain.md) for the intercom microphone and for use away from home.

## E-ink

TRMNL-firmware displays, the Seeed reTerminal E1001, or a Waveshare 7.5-inch panel on its ESP32 board. See [E-ink displays](eink-displays.md).

## Around the house (optional)

- [Bluetooth proxies](bluetooth-proxies.md) (ESP32 boards) for room presence.
- [Presence sensors](occupancy-sensors.md) (mmWave) for rooms with a screen and bedrooms.
- [Voice speakers](voice-satellites.md) for voice search and intercom messages.
- Cameras that Frigate supports (RTSP), and a GPU or Coral for Frigate's detection. See [Frigate](frigate.md).
