# Android TV and Google TV

The Homeframe TV app is a home screen for your TV: your apps, the weather, alerts, cameras, photos, music and the room's buttons, with a sleep timer and "continue in another room".

![The Homeframe TV app's home screen in the demo house: apps, weather, music and the room's buttons](../store/graphics/screenshots/tv-home.png)

## Which TVs

| Device | Status |
|---|---|
| Google TV Streamer | Tested. Plays about two camera streams at once. |
| NVIDIA Shield | Tested. Turn on HDMI-CEC so it follows the TV. |
| Chromecast with Google TV, other Android TV or Google TV boxes | Should work (Android 9 or later) |
| TVs with Google TV built in | Should work |
| Amazon Fire TV, Fire OS 7 or later | Runs the app, installed by hand, as an app you open; not yet tested by us on real Fire hardware. No doorbell over other apps without one ADB command: [Fire TV](../ADD-A-TV.md#fire-tv) |
| Amazon Fire TV on Fire OS 6 or older, and Vega OS sticks | Not supported |

## What to install, and where

1. On the TV box, turn on developer mode and debugging. See [Developer mode](android-debugging.md).
2. In Homeframe: Screens → Add a screen → **TV**. Homeframe finds the box, installs its app and sets it as the home screen. You can switch back to the stock home screen from the TV's page.
3. Turn on [HDMI-CEC](hdmi-cec.md) so turning the box off turns the TV off.

The app can also come from Google Play: see [Google Play or your server?](android-tablet.md#google-play-or-your-server) for which to use.

## How Homeframe finds it

The TV app connects to Homeframe and reports its address. Homeframe uses the debugging connection to install updates, turn the TV off and run the TV remote on tablets.

## Accessibility

- **Animations off.** With **Remove animations** turned on in the TV's accessibility settings (Android's animator duration scale at 0), nothing slides, lifts or grows: screens and alerts just appear, the weather icons hold still, the morning screen shows a still sky instead of its looping clip, and loading placeholders stop shimmering.
- **Text size.** The TV's own **Text size** (its Settings screen, or the TV's page in the admin) and the text size Android asks for (**Text scaling** in the accessibility settings of a Google TV) multiply, up to 1.75 times. The layout stays where it is; a line that no longer fits ends in an ellipsis.
- **Screen reader.** With TalkBack on, each highlighted control says its name, what it is and its state: the transport buttons drawn as symbols say "Previous track", "Play" and so on, a setting says its value, a volume or brightness says its level, and a camera tile says the camera's name.

## Common problems

- **"The TV did not answer"**: debugging is off, or the TV's address changed and the box has not reported yet.
- **The authorization expires after a week**: turn on Keep it connected on the TV's page.
