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

There are two ways in. Use MQTT if you already run a broker; use the REST API if you do not.

### With MQTT

1. Homeframe and FreeKiosk must use the same MQTT broker. In Homeframe: Settings → Connections → MQTT broker ([MQTT broker](mqtt.md)).
2. In FreeKiosk: tap the secret button five times, enter the PIN, open the MQTT settings, turn MQTT on with your broker's host, port, username and password, and give the tablet a **Device Name** such as `hall`. Leave the base topic as `freekiosk` unless you changed it.
3. In Homeframe: Screens → Add a screen → Another screen app. The tablet is listed under what was found; press **Adopt**, then **Test**, choose its room or board, and **Add screen**.

A tablet with a different base topic is added by hand: choose FreeKiosk and type its topic, for example `mytopic/hall`.

### With the REST API (no broker)

1. In FreeKiosk: tap the secret button five times, enter the PIN, open the **Advanced** tab, turn on **Enable REST API**, and set an API key. Note the port (8080 unless you changed it).
2. In Homeframe: Screens → Add a screen → Another screen app. Choose FreeKiosk, then **REST API (address + API key)**. Type the tablet's address on your network (shown in FreeKiosk's own settings, or by your router), or press **Look for FreeKiosk on this network** and **Use this one** beside your tablet. Then type the key, press **Test**, choose its room or board, and **Add screen**.

Give the tablet a fixed address on your router, because Homeframe looks for it at the address you typed. The key is kept encrypted and is never shown again. A tablet added this way is asked how it is every half minute or so; FreeKiosk does not announce itself on the network, so it does not appear under what was found. **Look for FreeKiosk on this network** asks port 8080 on each address of the network Homeframe's server is on, only when you press it; it sends no key, and a tablet with a key set shows as "FreeKiosk with an API key" until you type it. A tablet on another port or another network is typed.

Everything above works the same way through the REST API. To change the address or key later, open the screen's page under Screens: give the new address, the new API key, or both, and press **Test and save**. Homeframe checks that FreeKiosk answers before it saves, and the screen keeps its room, board and schedule.

## Switching to the Homeframe app later

Install the Homeframe app on the tablet, open it, and pair it onto this screen with **Replace a screen** under Screens → Add a screen → Enter the code. The screen keeps its room, board and schedule.

## Common problems

- **"No word from FreeKiosk on MQTT yet"**: MQTT is off in FreeKiosk, it uses another broker, or the topic is different. FreeKiosk's topics start with `freekiosk/` and the device name.
- **The screen goes black but stays lit at night**: FreeKiosk has none of the permissions a true screen off needs. See FreeKiosk's own installation guide for device owner or device admin.
- **"FreeKiosk's REST API did not answer"**: the address is wrong, the tablet is asleep or off the network, or **Enable REST API** is off in FreeKiosk.
- **"This FreeKiosk asks for an API key"**: the tablet has a key set and none was typed. It is under Settings → Advanced → REST API in FreeKiosk.
- **"FreeKiosk refused the API key"**: the key differs from the one in FreeKiosk. Give the right one on the screen's page (**Test and save**).
- **Dimming or night brightness does nothing (REST API)**: **App Brightness Control** is off in FreeKiosk's settings. While it is off FreeKiosk ignores the brightness it is sent and reports no error, and its REST API does not say whether the setting is on, so Homeframe shows a standing note on the screen's page instead of a warning. Turn it on in FreeKiosk.
- **"refuses control commands"**: FreeKiosk's REST API allows reading but not commands. Allow them in its REST API settings.
- **The board does not appear**: FreeKiosk was off when it was added. Homeframe sends the page again when it next hears from it.
