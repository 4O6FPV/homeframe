# Android TV and Google TV

The Homeframe TV app is a home screen for your TV: your apps, the weather, alerts, cameras, photos, music and the room's buttons, with a sleep timer and "continue in another room".

## Which TVs

| Device | Status |
|---|---|
| Google TV Streamer | Tested. Plays about two camera streams at once. |
| NVIDIA Shield | Tested. Turn on HDMI-CEC so it follows the TV. |
| Chromecast with Google TV, other Android TV or Google TV boxes | Should work (Android 11 or later) |
| TVs with Google TV built in | Should work |
| Amazon Fire TV | Not supported (Fire OS limits replacing the home screen) |

## What to install, and where

1. On the TV box, turn on developer mode and debugging. See [Developer mode](android-debugging.md).
2. In Homeframe: Screens → Add a screen → **TV**. Homeframe finds the box, installs its app and sets it as the home screen. You can switch back to the stock home screen from the TV's page.
3. Turn on [HDMI-CEC](hdmi-cec.md) so turning the box off turns the TV off.

## How Homeframe finds it

The TV app connects to Homeframe and reports its address. Homeframe uses the debugging connection to install updates, turn the TV off and run the TV remote on tablets.

## Common problems

- **"The TV did not answer"**: debugging is off, or the TV's address changed and the box has not reported yet.
- **The authorization expires after a week**: turn on Keep it connected on the TV's page.
