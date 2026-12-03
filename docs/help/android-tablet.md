# Android tablets

The Homeframe tablet app turns an Android tablet into a screen that really turns off, wakes when you walk up or look at it, keeps its battery healthy, and can be an intercom, a voice speaker, a music speaker or a camera.

## What you need

- An Android tablet with **Android 11 or later**, kept plugged in. Larger tablets (10 inches and up) suit walls. Samsung Galaxy Tab A and S series are tested.
- **Wireless debugging** turned on, so Homeframe can install its app. See [Developer mode](android-debugging.md).

iPads and older Android tablets can open Homeframe in a browser, without screen-off, wake or the extras.

## What to install, and where

Screens → Add a screen → **Android tablet**, and follow the steps: turn on Wireless debugging, pair with the code the tablet shows, and Homeframe installs and starts its app. Updates are installed when nobody is using the tablet.

## The extras, each off until you turn it on

- **Wake on a face**: the front camera notices a face (on the tablet; nothing is sent or kept).
- **Battery care**: see [A smart plug for the charger](smart-plug.md).
- **Intercom**: live calls with other tablets and phones.
- **Voice assistant**: see [ESPHome](esphome.md).
- **Speaker**: music from Music Assistant in sync with your other speakers, and announcements from Home Assistant. See [A tablet as a speaker](tablet-speaker.md).
- **Security camera**: the front camera into Frigate, see [go2rtc](go2rtc.md).
- **People and pets count**: published to Home Assistant over [MQTT](mqtt.md).

## Common problems

- **The installer cannot reach the tablet**: Wireless debugging turns itself off after a restart on some tablets. Turn it on again.
- **The tablet still shows its own lock screen**: full lockdown needs a tablet with no Google account signed in. Otherwise Homeframe runs as the home app.
