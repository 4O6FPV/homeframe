# Manage several Home Assistant wall panels

Use Homeframe as the one place that sets up, shows, watches and updates every screen. It makes a board for each room from your Home Assistant areas, pairs each screen by a code, and keeps a health page for all of them. Home Assistant stays in charge of your house. Homeframe draws its own screens and does not use Home Assistant's dashboard frontend, so you do not keep one dashboard per panel by hand.

![The Screens page in the demo house: two wall screens, a tablet, a desk browser and one screen never opened](../images/admin-screens.png)

## The problem

With plain Home Assistant, each panel needs a dashboard, a kiosk app or browser setup, and its own settings for brightness and sleep. Two panels are fine. Six means six places to fix after an update.

## What Homeframe does about it

- **One board per room, from your areas.** Homeframe makes a room for each Home Assistant area and a starter board from the room's lights, blinds, thermostat, speaker and cameras. See [Getting started](../help/getting-started.md) and [Rooms and areas](../help/rooms-and-areas.md).
- **Pair by a code.** A screen shows a code, you type it in the admin, and it shows its board. Homeframe also lists the screens it finds on your network. See [Add a screen](../ADD-A-SCREEN.md).
- **One health page.** Screens, then Device health, lists every screen with when it last checked in, whether it is drawing, its app or agent version, Wi-Fi, battery, temperature and storage. Diagnose says what is wrong in plain words. See [Device health](../help/device-health.md).
- **Updates, one screen first.** On Raspberry Pi and mini PC screens, Update all screens updates one screen first and the others follow once it keeps the new version. A screen that does not start on the new version switches back by itself. See [Screen updates](../help/screen-updates.md).
- **Different looks for different rooms.** A theme for the house, a room or one screen, and a text size for each screen.
- **Screens inside Home Assistant.** With an MQTT broker or the Homeframe integration, each screen appears in Home Assistant, so automations can turn it off, change its brightness or wake it. See [The Homeframe integration](../help/homeframe-integration.md).

## Keep the panels you already have

If a tablet or Pi already runs Fully Kiosk Browser, FreeKiosk, Kiosk Satellite, Panel Assistant, TouchKio or WallPanel, you do not have to reinstall it. Screens, then Add a screen, then Another screen app adopts it. Each app can do a different set of things, and the admin says what the app cannot do before you add it. See [Screens that already run a kiosk app](../ADOPT-KIOSKS.md).

## Where something else is the better choice

- **You want your existing dashboards exactly as they are.** Homeframe does not show your Home Assistant dashboards. Keep the dashboards and use a kiosk app. [Competitors](../COMPETITORS.md) describes the options.
- **You want panel management inside Home Assistant's own settings.** Projects such as Panel Assistant do that. Homeframe has its own admin page.
- **You have one panel.** A kiosk app and a dashboard may be all you need.
- **You need a screen type Homeframe does not support.** See [Tested hardware](../HARDWARE.md). Amazon Fire TV and Fire tablets on Fire OS 8 or later run the Android apps, installed by hand and not yet tested by us on real Fire hardware; older Fire devices and Vega OS sticks are not supported.

## Your first working screen

1. **Install Homeframe.** With Home Assistant OS, add the Homeframe repository under Settings, then Apps, and install it. Otherwise use Docker. Both are in [Install the server](../INSTALL.md).
2. **Create your account and connect Home Assistant.** The add-on is connected already. See [Connecting Home Assistant](../help/home-assistant.md).
3. **Check your rooms.** Untick any you do not want.
4. **Add the first screen.** On a tablet, phone or laptop, open `http://<server>:8080/pair` in the browser and note the code. In the admin go to Screens, then Add a screen, type the code and press **Pair**. For a wall, a Raspberry Pi is recommended: see [Raspberry Pi wall screens](../help/raspberry-pi.md).
5. **Repeat for each panel**, then open Device health to see them all.

You can look at the admin first in the [live demo](https://homeframe.github.io/homeframe/demo/).

If you installed the add-on, use port 8095 (or the one the admin's home page shows) instead of 8080 in the addresses above.
