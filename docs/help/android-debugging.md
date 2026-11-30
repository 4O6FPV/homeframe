# Developer mode and wireless debugging

Android's developer options let Homeframe install and update its app on a TV or tablet over your network, and send it keys (turn off, wake, the TV remote).

## Do you need it?

Yes, for the Homeframe TV and tablet apps.

## How to turn it on

1. Settings → About (on TVs: Settings → System → About) → press **Build number** seven times. "You are now a developer."
2. Settings → System → **Developer options**:
   - **Google TV and tablets (Android 11 and later)**: turn on **Wireless debugging**. Homeframe shows where to find the pairing code; type it in Homeframe.
   - **NVIDIA Shield and older Android TV**: turn on **USB debugging** and **Network debugging**. Accept the prompt on the TV when Homeframe connects.

[Android's guide](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi).

## Is it safe?

Only devices that have been allowed (the prompt, or the pairing code) can connect. Homeframe's key is kept on the server.

## Common problems

- **The prompt never appears**: the box is asleep. Wake it with its remote and try again.
- **It worked, then stopped**: some devices turn wireless debugging off after a restart or after a week. Turn it back on, or use Keep it connected on the TV's page.
