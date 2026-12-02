# WallPanel

[WallPanel](https://wallpanel.xyz/) is an Android browser for wall dashboards. A tablet that already runs it can join Homeframe as it is: Homeframe sends WallPanel the screen's page and runs the screen on the same schedule as every other screen.

WallPanel is no longer developed. It keeps working, but a tablet that can run the [Homeframe tablet app](android-tablet.md) is better off with it.

## What Homeframe can do through it

- Show a Homeframe board. WallPanel goes back to its launch page when it restarts; Homeframe sends the board again when WallPanel reconnects.
- Wake the screen when someone comes in, change the brightness, dim at night, and reload the page.
- Battery and charging, shown on the screen's page and in Home Assistant.

What it cannot do: turn the screen off. WallPanel has no command for that, so the screen sleeps after Android's own display timeout, and the board goes dark on its own schedule.

## What to set up, and where

1. Homeframe and WallPanel must use the same MQTT broker. In Homeframe: Settings → Connections → MQTT broker ([MQTT broker](mqtt.md)).
2. In WallPanel's settings: turn MQTT on with your broker's address, port, username and password, and give each tablet its own base topic, such as `wallpanel/hall/`.
3. In Homeframe: Screens → Add a screen → Another screen app. The tablet is listed under what was found; press **Adopt**, then **Test**, choose its room or board, and **Add screen**.

To keep the board across restarts without waiting for Homeframe, copy the screen's address from the box shown when it is added and set it as WallPanel's dashboard URL.

## Switching to the Homeframe app later

Install the Homeframe app on the tablet, open it, and pair it onto this screen with **Replace a screen** under Screens → Add a screen → Enter the code. The screen keeps its room, board and schedule.

## Common problems

- **"No word from WallPanel on MQTT yet"**: MQTT is off in WallPanel, it uses another broker, or its base topic does not start with `wallpanel/`. Add it by hand with its topic.
- **The screen never turns off**: expected. Shorten Android's display timeout in the tablet's settings.
