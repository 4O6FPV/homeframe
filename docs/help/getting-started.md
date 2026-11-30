# Getting started

Homeframe puts your home on screens: wall screens, tablets, TVs, phones and e-ink displays. It shows and controls what Home Assistant already knows, and nothing else is required.

## What you need

- **Home Assistant**, running, with your devices in it and sorted into areas. See [Connecting Home Assistant](home-assistant.md).
- **A machine for Homeframe.** Either the Home Assistant add-on (if you run Home Assistant OS), or Docker on any always-on computer on your home network.
- **One screen.** Any tablet, phone, spare monitor with a Raspberry Pi, or Android TV. See the [Hardware guide](hardware-guide.md).

That is the whole minimal install. Everything else (cameras, music, photos, presence, voice) is a feature you turn on later, and each one tells you what it needs. See [Choosing your features](choosing-your-features.md).

## The steps

1. **Install Homeframe.** In Home Assistant: Settings → Apps → Install app → ⋮ → Repositories, add the Homeframe repository (older versions: Settings → Add-ons → Add-on store), install **Homeframe** and open its web UI. With Docker: `docker compose up -d` in the Homeframe folder, then open `http://<server>:8080/admin`.
2. **Create your account.** The first account is the admin.
3. **Connect Home Assistant.** The add-on is connected already. Otherwise give its address and a long-lived token (see [Connecting Home Assistant](home-assistant.md)).
4. **Check your rooms.** Homeframe makes a room for each Home Assistant area. Untick any you do not want.
5. **Add a screen.** Screens → Add a screen, and pick what it is. A board for its room is made when the screen goes into a room.

## What is on from the start

Boards for each room, alerts (doors left unlocked, the garage open, leaks, smoke, a screen gone offline), photos on resting screens (sample photos until you connect your own), notes, night mode, the PIN for locks and backups. These need only Home Assistant.

## Common problems

- **No rooms appear.** Your devices are not in areas yet. Add areas in Home Assistant (Settings → Areas, labels & zones), then press Refresh in Homeframe.
- **Rooms are there but boards are empty.** The room's devices are in Home Assistant but not assigned to that area.
- **"Home Assistant: not connected".** See [Connecting Home Assistant](home-assistant.md#common-problems).
