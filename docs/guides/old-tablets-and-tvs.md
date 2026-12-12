# Turn old tablets and TVs into smart displays

Open a browser on the old device, go to your Homeframe server's `/pair` page, and type the code it shows into the admin. That is the quickest way to put a screen on any tablet, phone or laptop. A newer Android tablet or an Android TV box can then run the Homeframe app for more, such as real screen-off, wake and updates from the server. An old TV needs an Android TV or Google TV box, or can show photos in a browser.

![A tablet on a bedside table in the demo house, showing a dim clock, the next events and the room's controls](../media/bedside.webp)

## Tablets

| Your tablet | What to do |
| --- | --- |
| Android 9 or newer | Install the Homeframe app. On Android 11 or newer Homeframe installs it for you over Wireless debugging; on 9 or 10, install it by hand. It gives you screen-off, wake, battery care and updates. See [Android tablets](../help/android-tablet.md). |
| Older Android, or an iPad | Open Homeframe in the browser. It works, without screen-off or wake. |
| Amazon Fire tablet | On Fire OS 7 or 8 (2018 and later tablets) the app runs, installed by hand, as an app you open; not yet tested by us on real Fire hardware: [Fire tablets](../TABLET-APP.md#fire-tablets). On an older one use the browser. See [Hardware guide](../help/hardware-guide.md). |

Keep a tablet plugged in. A smart plug can protect its battery: see [A smart plug for the charger](../help/smart-plug.md). The tablet app can also be an intercom, a voice speaker and a music speaker, each off until you turn it on.

## TVs

- **Android TV or Google TV box:** Google TV Streamer and NVIDIA Shield are tested. Chromecast with Google TV and TVs with Google TV built in should work, on Android 9 or later. Homeframe for TV becomes the home screen, with the room's buttons, cameras and photos. The usual home screen stays installed. See [Android TV and Google TV](../help/android-tv.md) and [Add a TV](../ADD-A-TV.md).
- **Amazon Fire TV:** Fire OS 7 or later (Fire TV Stick 3rd generation, Lite, HD, 4K Max, 4K Plus, Cube 2nd and 3rd generation) runs Homeframe for TV, installed by hand, as an app you open, not as the home screen; not yet tested by us on real Fire hardware: [Fire TV](../ADD-A-TV.md#fire-tv). Fire OS 6 and older and Vega OS sticks are not supported.
- **A display with a web browser and no box, such as an old monitor:** a **Frame** shows your photos full screen with an optional corner for the time, weather and next event, and nothing to press. Open `/pair` in the display's browser. A Frame is in beta. See [Frames](../help/frames.md).
- **A Raspberry Pi or a mini PC behind any HDMI screen:** see [Raspberry Pi wall screens](../help/raspberry-pi.md) and [Use a mini PC as a screen](../help/mini-pc.md).

## Where something else is the better choice

- **You want an Echo Show or Fire experience.** Fire OS 7 and 8 devices run the apps, installed by hand and not yet tested by us, but Fire OS never lets Homeframe be the home screen.
- **You only need a browser page on one tablet.** Fully Kiosk Browser and similar kiosk apps do that. Homeframe can adopt a tablet that already runs one: see [Screens that already run a kiosk app](../ADOPT-KIOSKS.md).

## Your first working screen

You need Homeframe running ([Install the server](../INSTALL.md)) and one old device on the same network.

1. On the device, open `http://<server>:8080/pair` in the browser. It shows a code like `ACD-3FG`, good for ten minutes.
2. In the admin, go to Screens, then Add a screen. Type the code and press **Find the screen**.
3. Choose **A new screen**, give it a name and a room, and press **Pair**. The screen shows its board.
4. For a tablet that runs Android 11 or later, use Screens, then Add a screen, then **Android tablet** to install the app. The steps are in [Add a screen](../ADD-A-SCREEN.md).

See the whole thing first in the [live demo](https://homeframe.github.io/homeframe/demo/).

If you installed the add-on, use port 8095 (or the one the admin's home page shows) instead of 8080 in the addresses above.
