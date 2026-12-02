# FreeKiosk

[FreeKiosk](https://github.com/RushB-fr/freekiosk) is a free kiosk browser for Android tablets. A tablet that already runs it can join Homeframe as it is: Homeframe sends FreeKiosk the screen's page and runs its screen on the same schedule as every other screen.

## Do you need it?

Only if a tablet already runs FreeKiosk and you want to keep it. A new tablet does more with the [Homeframe tablet app](android-tablet.md).

## What Homeframe can do through it

- Show a Homeframe board, and keep it there after FreeKiosk restarts.
- Turn the screen off and on: at night, when the room is empty, and when someone comes in. A true screen off needs FreeKiosk's device owner, device admin or accessibility permission; without one, FreeKiosk dims the screen to black instead.
- Brightness, dimming at night, and reloading the page.
- Battery and charging, shown on the screen's page and in Home Assistant.

## What to set up, and where

1. Homeframe and FreeKiosk must use the same MQTT broker. In Homeframe: Settings → Connections → MQTT broker ([MQTT broker](mqtt.md)).
2. In FreeKiosk: tap the secret button five times, enter the PIN, open the MQTT settings, turn MQTT on with your broker's host, port, username and password, and give the tablet a **Device Name** such as `hall`. Leave the base topic as `freekiosk` unless you changed it.
3. In Homeframe: Screens → Add a screen → Another screen app. The tablet is listed under what was found; press **Adopt**, then **Test**, choose its room or board, and **Add screen**.

A tablet with a different base topic is added by hand: choose FreeKiosk and type its topic, for example `mytopic/hall`.

## Switching to the Homeframe app later

Install the Homeframe app on the tablet, open it, and pair it onto this screen with **Replace a screen** under Screens → Add a screen → Enter the code. The screen keeps its room, board and schedule.

## Common problems

- **"No word from FreeKiosk on MQTT yet"**: MQTT is off in FreeKiosk, it uses another broker, or the topic is different. FreeKiosk's topics start with `freekiosk/` and the device name.
- **The screen goes black but stays lit at night**: FreeKiosk has none of the permissions a true screen off needs. See FreeKiosk's own installation guide for device owner or device admin.
- **The board does not appear**: FreeKiosk was off when it was added. Homeframe sends the page again when it next hears from it.
