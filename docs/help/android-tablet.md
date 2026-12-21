# Android tablets

The Homeframe tablet app turns an Android tablet into a screen that really turns off, wakes when you walk up or look at it, keeps its battery healthy, and can be an intercom, a voice speaker, a music speaker or a camera.

## What you need

- An Android tablet with **Android 9 or later**, kept plugged in. Homeframe installs the app itself on Android 11 or later; on Android 9 or 10, install it by hand and pair it with its code. Larger tablets (10 inches and up) suit walls. Samsung Galaxy Tab A and S series are tested.
- **Wireless debugging** turned on (Android 11 or later), so Homeframe can install its app. See [Developer mode](android-debugging.md).

iPads and older Android tablets can open Homeframe in a browser, without screen-off, wake or the extras.

## What to install, and where

Screens → Add a screen → **Android tablet**, and follow the steps: turn on Wireless debugging, pair with the code the tablet shows, and Homeframe installs and starts its app. Updates are installed when nobody is using the tablet.

## Google Play or your server?

The same app comes two ways, and both pair with your server and show the same boards.

- **Let your server install it** (Screens → Add a screen) for a room's tablet or a TV box that Homeframe looks after. It installs over Wireless debugging, keeps debugging on, sets the app as the home screen and installs updates when nobody is using the screen. A TV's remote volume and sleep keys also work over other apps.
- **Install it from Google Play**, where it is listed, for someone's own phone or tablet, an Android 9 or 10 tablet, or when you'd rather not turn on Developer options. Play installs and updates it; the app finds your server and shows a code to pair. Homeframe never installs over it, and **Update all** says it is updated by Google Play. Debugging isn't kept on, and on a TV the remote's volume and sleep keys work only while Homeframe is in front.

To move a screen to Play, install the app from Play over the one your server installed: nothing to reset. To move it back, uninstall the Play app and add the screen again.

## The extras, each off until you turn it on

- **Wake on a face**: the front camera notices a face (on the tablet; nothing is sent or kept).
- **Battery care**: see [A smart plug for the charger](smart-plug.md).
- **Intercom**: live calls with other tablets and phones.
- **Voice assistant**: see [ESPHome](esphome.md).
- **Speaker**: music from Music Assistant in sync with your other speakers, and announcements from Home Assistant. See [A tablet as a speaker](tablet-speaker.md).
- **Security camera**: the front camera into Frigate, see [go2rtc](go2rtc.md).
- **People and pets count**: published to Home Assistant over [MQTT](mqtt.md).

## The tablet in Home Assistant

The tablet's battery, whether it is plugged in and charging, the room's light level (if the tablet has a light sensor) motion in front of it (if its camera is in use for face wake, the security camera or the motion sensor setting) and whether something is close to it (if it has a proximity sensor) appear as sensors on the tablet's device in Home Assistant. They come over [MQTT](mqtt.md) when a broker is set up, otherwise through the Homeframe integration. Nothing needs turning on.

## Brightness from a Home Assistant sensor

By default the tablet dims by its own light sensor. To use a better-placed one, open Screens → the tablet → **Night and resting** → **Brightness follows** and pick a light level sensor, a number from 0 to 100, or a light. Set the dimmest and brightest it may go. At night the tablet keeps its night brightness.

## Accessibility

- **Animations off.** With **Remove animations** turned on in Android's accessibility settings, the board inside the app gets the browser's "reduce motion" signal from Android itself (the app changes nothing about it), and the app's own sheets (Quick add, Share, Send a message, the inbox) appear without sliding.
- **Text size.** The app's own screens follow Android's font size: buttons that no longer fit side by side stack, the alarm screen scrolls, and the big clock and the pairing code stop growing at 1.3 times so they stay on one line. The board follows it too, on top of the screen's own Larger text setting.
- **Screen reader.** With TalkBack on, titles are headings, the pairing code is read digit by digit when it arrives, and status lines such as "Reconnecting" and pairing errors are announced as they change.
- **Arabic.** The app's own words are translated, and its screens mirror right to left.

## Common problems

- **The installer cannot reach the tablet**: Wireless debugging turns itself off after a restart on some tablets. Turn it on again.
- **The tablet still shows its own lock screen**: full lockdown needs a tablet with no Google account signed in. Otherwise Homeframe runs as the home app.
