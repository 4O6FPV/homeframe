# Kiosk Satellite

[Kiosk Satellite](https://github.com/jxlarrea/kiosk-satellite) is an Android kiosk app for Home Assistant, with its own voice assistant, speaker and screensavers. A tablet that already runs it can join Homeframe as it is: Homeframe shows the screen's board on it and runs the screen on the same schedule as every other screen. Kiosk Satellite keeps doing its own voice and music.

## What Homeframe can do through it

Homeframe reaches the tablet through the entities Kiosk Satellite adds to Home Assistant (it is an ESPHome device there):

- Turn the screen off and on: at night, when the room is empty, and when someone comes in (the **Screen** light).
- Brightness and dimming at night (the same light).
- Reload the page (the **Reload page** button).
- Whether the tablet is online, its Kiosk Satellite version, battery and charging, and whether it is showing its board (the **Current page** sensor).

And through Kiosk Satellite's remote admin, when you give Homeframe its admin password:

- Show a Homeframe board. Homeframe logs in once and keeps the token the remote admin gives it, encrypted; the password itself is not kept. A page sent this way lasts until Kiosk Satellite restarts. When the **Current page** sensor shows it is back on its own dashboard, Homeframe sends the board again.

What Homeframe leaves to Kiosk Satellite: its voice assistant (wake word, Assist) and its speaker (music, announcements, DLNA). The screen's page in Homeframe lists them as handled by Kiosk Satellite. Change them in Kiosk Satellite or in Home Assistant, as before.

## What to set up, and where

1. Homeframe connected to Home Assistant ([Connecting Home Assistant](home-assistant.md)).
2. In Kiosk Satellite: **Settings → ESPHome**, turn on **Enable ESPHome**, and keep **Expose kiosk entities** on (it is on by default). Make sure **Screen**, **Reload page** and **Current page** are not in **Excluded entities**.
3. In Home Assistant: **Settings → Devices & services**. The kiosk shows up as a discovered ESPHome device named like `ks-kitchen-tablet`. Press **Configure** and paste the encryption key that Kiosk Satellite shows on its ESPHome page.
4. To let Homeframe show a board without you setting it by hand: in Kiosk Satellite, **Settings → Device → Remote Administration**, turn it on and set an admin password. It listens on port 2324.
5. In Homeframe: **Screens → Add a screen → Another screen app**. The kiosk is listed under what was found; press **Adopt**. Type the **Remote admin password** (optional). Leave **Remote admin address** empty unless Home Assistant does not report it. Then **Test**, choose its room or board, and **Add screen**.

**Screens → Add a screen** also lists a Kiosk Satellite tablet it finds on the network (its remote admin answers on port 2324). **Adopt it as it is** opens the same form. The kiosk still has to be in Home Assistant, because Homeframe drives the screen through it.

### Without the remote admin password

The screen is still added and runs on its schedule, but Homeframe cannot send the tablet its page. Set it once by hand:

1. When the screen is added, Homeframe shows the screen's address. Copy it. It contains the screen's key, so treat it like a password.
2. In Kiosk Satellite: **Settings → Home Assistant → Custom Pages → Add page**. Give it a name (`Homeframe`) and paste the address as its URL, then **Save & Validate**.
3. Pick that page as the kiosk's **Default dashboard**. You can do this in Kiosk Satellite's settings, or from Home Assistant with the kiosk's **Default dashboard** select.

If you later rotate the screen's key in Homeframe, the address changes, and you need to update the custom page. To skip these steps, give the password later on the screen's **Device** tab with **Connect remote admin**.

## Switching to the Homeframe app

Install the Homeframe app on the tablet (Android 11 or later), open it, and pair it onto this screen with **Replace a screen** under **Screens → Add a screen → Enter the code**. The screen keeps its room, board and schedule. Homeframe forgets the remote admin token it held.

## What Homeframe does not use, and why

Homeframe uses only what Kiosk Satellite documents: its ESPHome entities (kiosksatellite.com/docs/esphome) and its Remote API (kiosksatellite.com/docs/remote-api: the login, the `loadUrl` command and the health check on port 2324). It does not change Kiosk Satellite's settings, so the page sent through the remote admin is not saved as the start page. The setting key for the start page is not documented, and Homeframe does not guess it. That is why the board is sent again after a restart rather than stored. Kiosk Satellite's MQTT pages are not used, because its Home Assistant link is ESPHome.

## Common problems

- **"Home Assistant has no Kiosk Satellite screen for this device"**: ESPHome is off in Kiosk Satellite, **Expose kiosk entities** is off, or the kiosk has not been added in Home Assistant yet.
- **"Home Assistant says the kiosk is unavailable"**: the tablet is off, off the network, or Kiosk Satellite is not running.
- **"Kiosk Satellite's remote admin did not answer"**: Remote Administration is off or has no password, it uses another port, or the tablet is on a network Homeframe cannot reach. Type its address, such as `ks-kitchen-tablet.local:2324` or its IP address with `:2324`, in **Remote admin address**.
- **"refused that password"**: the admin password is wrong. After a few wrong tries, Kiosk Satellite holds off logins for a while.
- **"no longer takes Homeframe's token"**: Kiosk Satellite no longer accepts the token Homeframe holds. Give the password again on the screen's **Device** tab.
- **The board shows, then the Home Assistant dashboard comes back**: Kiosk Satellite restarted. Homeframe sends the board again within a minute or two. To keep it across restarts without waiting, also set it as the default dashboard (above).
