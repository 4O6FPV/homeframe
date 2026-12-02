# TouchKio

[TouchKio](https://github.com/leukipp/touchkio) is a kiosk app for a Raspberry Pi with a touch display. A Pi that already runs it can join Homeframe as it is: Homeframe sends TouchKio the screen's page and runs its display on the same schedule as every other screen.

## Do you need it?

Only if a Pi already runs TouchKio and you want to keep it. A new Pi does more with the [Homeframe image](raspberry-pi.md): screen health, restarts and updates from the admin.

## What Homeframe can do through it

- Show a Homeframe board. TouchKio goes back to its own start page when it restarts; Homeframe sees that and sends the board again.
- Turn the display off and on, at night, when the room is empty, and when someone comes in.
- Brightness and dimming, on a display whose backlight TouchKio can set.
- Reload the page, and the battery level on hardware that has one.

## What to set up, and where

1. Homeframe and TouchKio must use the same MQTT broker. In Homeframe: Settings → Connections → MQTT broker ([MQTT broker](mqtt.md)).
2. Start TouchKio with its MQTT settings (`--mqtt-url`, `--mqtt-user`, `--mqtt-password`), as its own guide describes.
3. In Homeframe: Screens → Add a screen → Another screen app. The Pi is listed under what was found, as `touchkio/rpi_` and a short id; press **Adopt**, then **Test**, choose its room or board, and **Add screen**.

To keep the board across restarts without waiting for Homeframe, copy the screen's address from the box shown when it is added and use it as TouchKio's `--web-url`.

## Common problems

- **"No word from TouchKio on MQTT yet"**: TouchKio was started without its MQTT settings, or with another broker.
- **Brightness does nothing**: the display has no backlight TouchKio can set (many HDMI monitors). Screen on and off still work.
- **The display wakes when a board is published**: TouchKio's refresh turns its display on. Homeframe only asks TouchKio to reload when the page itself is not connected.
