<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/lockup-dark.svg">
    <img src="docs/brand/lockup-light.svg" alt="Homeframe" height="56">
  </picture>
</h1>

[![Latest release](https://img.shields.io/github/v/release/homeframe/homeframe?label=release)](https://github.com/homeframe/homeframe/releases/latest)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Works with Home Assistant](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fhomeframe%2Fhomeframe%2Fha-compat-badge%2Fha-compat.json)](https://github.com/homeframe/homeframe/actions/workflows/ha-nightly.yml)
[![Support on Ko-fi](https://img.shields.io/badge/Ko--fi-support%20the%20project-ff5e5b?logo=ko-fi&logoColor=white)](https://ko-fi.com/homeframe)

**Every screen in your home, one calm system.**

**Version 0.1.0 is out:** install it as a Home Assistant add-on, with Docker, or on a Raspberry Pi or mini PC from the [latest release](https://github.com/homeframe/homeframe/releases/latest). See [Quick start](#quick-start).

Walls, tablets, phones, TVs and e-ink, run by your own Home Assistant. No
subscription, no YAML.

https://github.com/user-attachments/assets/644c55d0-af59-49b2-ac7a-6e26c31483d5

<p align="center">
  <a href="https://homeframe.github.io/homeframe/demo/"><img src="docs/media/try-the-live-demo.svg" alt="Try the live demo" height="56"></a>
</p>

<p align="center"><sub>The live demo runs in your browser: the real wall, tablet, phone and TV screens and the admin, on a made-up family's house. Nothing to install.</sub></p>

Homeframe turns Raspberry Pi touchscreens, old tablets, phones,
Android TVs and e-ink displays into screens for your house: the lights, blinds,
music and cameras of the room the screen is in, the family calendar, chores and
meals, photos when nobody is using it, and a really dark screen at night. One
small server drives all of them, and you set everything up from a web page.

Home Assistant stays in charge of your house. Homeframe shows it, lets the
family use it, and looks after the screens.

**Try it in one minute, without Home Assistant:**

```bash
docker run --rm -p 8080:8080 ghcr.io/homeframe/homeframe-demo
```

Then open <http://localhost:8080/admin> and sign in as `demo` / `homeframe-demo`.
It is the real server with a made-up family in a five-room house, played by a
mock Home Assistant; nothing leaves your machine. Cameras, your photos, music
and the TV app need the real thing ([docs/DEMO.md](docs/DEMO.md)).

## Why Homeframe

**Why not just a Home Assistant dashboard?** A dashboard is one page. Putting
it on the screens around a house is still up to you: build a dashboard per room
in Lovelace (cards, YAML, custom cards), then set up every device on its own
(Fully Kiosk on a tablet, a kiosk-mode browser on a Pi, something else again
for a TV), and fix the custom pieces when an update breaks them. Homeframe is
the part that was missing: room boards built from your Home Assistant areas,
and every screen paired, configured, dimmed, woken and updated from one place.


- **One system for every screen.** Walls, tablets, phones, TVs and e-ink share
  the same rooms, people, themes and alerts. Add a screen by typing the code it
  shows; never edit a file on it.
- **Your TV joins the house.** Android TV and Google TV get a home screen with
  the room's lights, cameras that pop up when someone is at the door, and
  whole-home music on the remote. The server installs and updates the app for
  you.
- **A family hub with no subscription.** Calendar, chores and rewards, meals,
  photos, notes and a morning brief: the things wall calendars charge monthly
  for, on hardware you already own, next to your smart home.
- **It knows who is where.** Camera alerts, the morning brief and music reach
  the room people are in, checked first and quiet at night.
- **Screens that behave like appliances.** Dark at night and awake when you walk
  up. They heal themselves, update when nobody is looking, and roll back by
  themselves if an update goes wrong.

Everything beyond Home Assistant and one screen is **optional**: each feature
says what it needs, and the admin tells you what is missing and links to help
([docs/FEATURES.md](docs/FEATURES.md)).

## Without Home Assistant

No Home Assistant yet? Homeframe still runs, as a free, self-hosted family wall
calendar and photo frame: your Google, iCloud or Outlook calendars by their
link, the weather for your town (Open-Meteo, no key), photos (uploads, iCloud
shared albums, Immich), a shopping list and to-dos, chores, notes, countdowns
and a morning brief, on walls, tablets, TVs, phones and e-ink. No accounts and
no telemetry: the server only calls the sources you add, plus Open-Meteo.

Answer **No, not yet** to "Do you use Home Assistant?" in the guided setup. The admin
then hides what needs Home Assistant (lights, locks, sensors, alerts, presence)
and lists it once, under **More with Home Assistant**. Connect it later
and everything you set up stays
([docs/STANDALONE.md](docs/STANDALONE.md)).

## See it move

| | |
| --- | --- |
| ![Day, evening and night on a wall screen](docs/media/day-night.webp) | ![The same wall in five of the eleven themes](docs/media/themes.webp) |
| **Calm by day, really dark at night** — each screen follows the sun, its room and its own night | **Eleven themes** — for the house, a room or one screen |
| ![Music mode on a kitchen tablet: every room, one queue](docs/media/music.webp) | ![Closing the blinds from a phone](docs/media/phone.webp) |
| **Music mode** — one queue in any set of rooms | **On a phone** — the same house in your pocket |
| ![The admin: adding a screen, the themes, the features](docs/media/admin.webp) | ![A Homeframe wall screen in the kitchen, from the demo house](docs/images/hero-wall.png) |
| **The admin** — one web page sets up every screen | **On the wall** — the room, the day and the family at a glance |

All of these are filmed by a script on the demo house (`tools/media/record.py`), never by hand.

## Screenshots

| | |
| --- | --- |
| ![The admin's home page](docs/images/admin-home.png) | ![Every screen in the house, and how each is doing](docs/images/admin-screens.png) |
| **The admin** — what needs attention, at a glance | **Screens** — walls, tablets, TVs and phones in one list |
| ![Features, each with what it needs](docs/images/admin-features.png) | ![Homeframe on a phone](docs/images/phone.png) |
| **Features** — opt in to what your house has | **On a phone** — the same rooms in your pocket |

All screenshots are from the demo house.

## Quick start

You need **one screen**, and **Home Assistant** (2024.4 or later) for the full
product ([or none at all](docs/STANDALONE.md)). Pick one way to run the server.

### As a Home Assistant add-on (Home Assistant OS)

[![Add the Homeframe add-on repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fhomeframe%2Fhomeframe)

1. Click the button above, or in Home Assistant go to **Settings → Apps →
   Install app → ⋮ → Repositories → Add** and add
   `https://github.com/homeframe/homeframe`. (Home Assistant before
   2026 calls apps *add-ons*: **Settings → Add-ons → Add-on store**.)
2. Search the store for **Homeframe**, open it, **Install**, then **Start**.
3. **Open Web UI**. The admin opens inside Home Assistant, already signed in and
   connected to it, and the guided setup does the rest. (**Show in sidebar**
   puts Homeframe in Home Assistant's sidebar.)

### With Docker, on any always-on machine

```bash
mkdir homeframe && cd homeframe
curl -fsSL -o compose.yml https://raw.githubusercontent.com/homeframe/homeframe/main/deploy/compose.release.yml
docker compose up -d
```

This runs the published, signed image (x86-64 or ARM, the TV and tablet apps
inside). Open **http://&lt;your-server&gt;:8080/admin**, create the admin
account, and connect Home Assistant (its address and a long-lived token) in the
guided setup. To build from source instead, or to pin a version, see
[docs/INSTALL.md](docs/INSTALL.md).

### Then add a screen

**Screens → Add a screen**, and pick what you have:

- a **browser** on any tablet, phone or computer: open the address it shows and
  type the code into the admin;
- a **Raspberry Pi** wall screen;
- an **Android tablet** (the Homeframe tablet app);
- an **Android TV / Google TV**;
- an **e-ink display** (TRMNL, ESPHome).

Each one has a guide in the admin and in [the docs](docs/ADD-A-SCREEN.md).

### Connect Home Assistant automations (optional)

The **Homeframe integration** lets automations put alerts, cameras, notes,
announcements and TV commands on screens, and shows every screen as a device in
Home Assistant. In Home Assistant go to **Settings → Marketplace → Add from
link**, paste `https://github.com/homeframe/homeframe` (it asks you to
connect GitHub the first time), download **Homeframe** and restart Home
Assistant. With an older Home Assistant, use HACS: **HACS → ⋮ → Custom
repositories**, type **Integration**. Then **Settings → Devices & services**
shows Homeframe as discovered: press **Add**. With the add-on that is all;
with Docker, paste a token from Homeframe's admin
([docs/HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md)).

## What it does

| Area | Highlights |
| --- | --- |
| **Rooms and boards** | Each screen shows its room's lights, blinds, climate, music and cameras; templates to start from; themes for the whole house, a room or one screen |
| **Family** | Shared calendar (add events on the wall), chores and rewards, kids' profiles, an OK-to-wake clock, meal plan and recipes, notes, photos sent from a phone, trip countdowns |
| **Morning brief** | Per person: weather, calendar, commute and leave-by time, on the screen in the room they are in |
| **Cameras and alerts** | Frigate cameras on any screen; doorbell and visitor popups in the occupied rooms, checked by AI first if you like; locks, garage, leaks and smoke alerts |
| **Music** | Music Assistant on every screen; whole-home music mode; music that follows you from room to room (beta, opt-in); "move it here" from the TV |
| **TVs** | A full home screen: house controls, camera popups, Plex rows, seasonal rows, requests and "coming soon" |
| **Night and screen care** | Truly dark screens at night, wake on approach or touch, burn-in care, tablet battery care |
| **Presence** | Where is everyone: room presence from Bermuda, mmWave sensors, cameras and phones |
| **Running it** | Pairing by code, network discovery, signed over-the-air updates with automatic rollback, backups, an activity log, every screen's health on one page |

**On its own, with no automation to write:** the doorbell puts the door's
camera on the screens of the rooms people are awake in and picture-in-picture
on the TVs, and on the phones of whoever is out, while a sleeping room stays
quiet; **Dinner's ready**, one tap on any screen, reaches each person where they
are and clears once seen; a guest's screen has the Wi-Fi as a code to join; and
in the morning your bedroom's screen wakes with your day while the kitchen shows
everyone's ([docs/MOMENTS.md](docs/MOMENTS.md)).

<img src="docs/media/moment-doorbell.webp" alt="The doorbell rings: the front door's camera on the kitchen's screen" width="49%"> <img src="docs/media/moment-dinner.webp" alt="Dinner's ready: one tap, and the screen says who heard" width="49%">

The full list, with what each feature needs: [docs/FEATURES.md](docs/FEATURES.md).
Install recipes by goal ("cameras on my TV", "a proper wall screen"):
[docs/INSTALL-PATHS.md](docs/INSTALL-PATHS.md).

## Supported devices

| Screen | How | Status |
| --- | --- | --- |
| Raspberry Pi 5 / 4 / 3 with an HDMI, USB or DSI touchscreen | Homeframe screen agent (installed from the admin) | Pi 5 and Pi 3 tested daily; Pi 4 should work |
| x86 mini PC | The Homeframe mini PC image (a USB stick that sets the PC up), or the screen agent on Debian 13 | Beta: installs in virtual PCs (UEFI, Secure Boot, BIOS) and on its first mini PC |
| Android tablets, Android 11+ | Homeframe tablet app (installed from the admin), or Fully Kiosk Browser | Samsung Galaxy Tab tested daily |
| iPad, phones, any computer | A browser | Phones tested daily; iPad works without screen-off control |
| Android TV / Google TV, Android 11+ | Homeframe TV app (installed from the admin) | Google TV Streamer and NVIDIA SHIELD tested daily |
| E-ink: TRMNL, TRMNL X, ESPHome displays (reTerminal E1001, Waveshare 7.5") | Server-drawn images | Beta |
| Amazon Fire TV, Apple TV | — | Not supported: they do not allow a third-party home screen |

The server runs on x86-64 or ARM64 with Docker, or as a Home Assistant add-on.
What to buy, and what is tested: [docs/help/hardware-guide.md](docs/help/hardware-guide.md)
and [docs/HARDWARE.md](docs/HARDWARE.md).

## How it fits together

```
  Home Assistant ◄──── one connection ────┐
  Frigate, Music Assistant, Immich, … ◄───┤  (all optional)
                                          │
                                   Homeframe server  (Docker or HA add-on)
                                          │
     ┌────────────┬──────────────┬────────┴─────┬────────────┬─────────┐
  Raspberry Pi  tablet app    phone / any     Android TV    e-ink    /admin
                              browser         (TV app)
```

- Only the server talks to Home Assistant. Its token is stored encrypted on the
  server and never reaches a screen or a browser.
- Each screen has its own key, which you can revoke from the admin.
- Screen software is signed by your server and checked before it installs.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [SECURITY.md](SECURITY.md).

## FAQ

**Home Assistant's own dashboards are free and getting better. Why this?**
They are, and Homeframe uses Home Assistant for everything. But Home Assistant
has no Android kiosk, no TV home screen and no e-ink, no family features, and no
way to look after the screens themselves (backlight, wake, updates, health).
Homeframe is the screens layer on top of Home Assistant, not a replacement.

**Another server to run?**
One Docker container or one add-on, a few hundred MB of memory. It replaces
kiosk-browser licenses, Browser Mod, notification overlays on the TV, a TRMNL
server, and the YAML that ties them together.

**My partner won't use a wall tablet.**
That is exactly the problem with entity grids. Homeframe shows the room's few
controls, the calendar and photos, and goes dark at night. Cameras and alerts
come to you, so nobody has to go looking.

**Is sideloading onto my TV risky?**
The guide checks every step, your usual Google TV home screen stays installed,
and **Restore Google home** undoes it in one click. The app comes from your own
server, signed with the project's release key, not from an unknown store.

**Privacy?**
Everything runs in your home. The server talks only to the services you
configure, plus (unless you turn it off) one request a day to GitHub for the
newest release, which carries nothing about your home; there is no cloud, no
account with us, and no telemetry. A problem report is built on your server,
redacted, and shared only by you. Face
detection on tablets runs on the device and stores nothing; the tablet camera is
off by default.

**One developer: what if it stops?**
It is open source and everything is local. Home Assistant stays the source of
truth, so your house keeps working without Homeframe, and a backup exports all
of its settings. Contributions are very welcome ([CONTRIBUTING.md](CONTRIBUTING.md)).

**Is it in my language?**
US and British English (Design → Look → Language and units). The screens
also speak some Arabic, without a right-to-left layout yet ([#54](https://github.com/homeframe/homeframe/issues/54)). Every word
lives in a catalog, so a new language needs no code: see
[docs/TRANSLATING.md](docs/TRANSLATING.md) and [#25](https://github.com/homeframe/homeframe/issues/25). Translations are one of
the best ways to contribute.

**Can I use an iPad?**
Yes, as a browser screen: open the screen's address in Safari and pair it with
the code it shows. Boards, photos, cameras and alerts all work. What an iPad
cannot do is let another app turn its screen off or wake it, so night means a
black picture rather than a dark screen. iOS Guided Access keeps it on
Homeframe. For real screen-off, use an Android tablet with the Homeframe
tablet app, or a Raspberry Pi.

**What about Amazon Fire tablets?**
Untested. Recent Fire tablets run Fire OS 8, which is built on Android 11, so
the tablet app may install the usual way. If it does not, a Fire tablet works
as a browser screen, like an iPad. If you try one, please tell us how it went
([#27](https://github.com/homeframe/homeframe/issues/27)). Fire TV sticks cannot run Homeframe: they do not allow another home
screen.

## How it compares

| If you use… | Homeframe adds |
| --- | --- |
| Home Assistant dashboards + Fully Kiosk + Browser Mod | One place to set up every screen; screens that manage themselves; family features; TVs and e-ink |
| A tablet kiosk app | Walls, TVs, phones and e-ink from the same rooms, people and themes; an open-source license |
| A TV notification overlay | A full TV home screen: house controls, camera popups, music, Plex rows |
| A subscription wall calendar | The same family features on hardware you own, plus your smart home, with no subscription |
| Echo Show / Nest Hub | Local, no ads, your own photos and cameras, no voice cloud required |

Homeframe is the better fit for a Home Assistant household with several
screens. If you want the deepest single-tablet setup, or you have no Home
Assistant, something else may suit you better.

## Documentation

The documentation site is at **https://homeframe.github.io/homeframe/**,
built from [docs/](docs/):

| I want to… | Read |
| --- | --- |
| Try it without installing | [docs/DEMO.md](docs/DEMO.md) |
| Install the server | [docs/INSTALL.md](docs/INSTALL.md) |
| Choose what to set up | [docs/INSTALL-PATHS.md](docs/INSTALL-PATHS.md) |
| Add a wall screen, tablet or browser | [docs/ADD-A-SCREEN.md](docs/ADD-A-SCREEN.md) |
| Add an Android TV | [docs/ADD-A-TV.md](docs/ADD-A-TV.md) |
| Add an e-ink display | [docs/E-INK.md](docs/E-INK.md) |
| Use it with Home Assistant (add-on, integration) | [docs/HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md) |
| Use it without Home Assistant (calendar links, weather, photos) | [docs/STANDALONE.md](docs/STANDALONE.md) |
| Back up, or move to a new server | [docs/BACKUP-AND-RESTORE.md](docs/BACKUP-AND-RESTORE.md) |
| Upgrade, or go back a version | [docs/UPGRADE.md](docs/UPGRADE.md) |
| Get help with a dependency (Frigate, MQTT, Music Assistant…) | [docs/help/](docs/help/index.md) |

## Status

Homeframe runs every day on the walls, tablets, phones and TVs of the household
it was built in, and is now open for everyone. It is at **0.x**: expect rough
edges outside that setup, and please report them. Features still marked
**beta** in the admin have not yet run for weeks on real devices. Versions
follow [semantic versioning](docs/VERSIONING.md); what changed is in
[CHANGELOG.md](CHANGELOG.md).

## Contributing

Bug reports, device reports, fixes, themes and translations are all welcome:
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to run it locally and which
checks to run. Please read the [code of conduct](CODE_OF_CONDUCT.md), and report
security problems privately ([SECURITY.md](SECURITY.md)).

## Verifying downloads

Raspberry Pi and mini PC images are signed. The image-signing key's
fingerprint is `62655b598fe7d5081fd2b8a7658ce0e500a9bac885ae892ea2755c246ce55ba7`; see
[Checking a download](docs/help/images.md).

## Support the project

Homeframe is free and open source. If it makes your home nicer, you can
[buy the project a coffee on Ko-fi](https://ko-fi.com/homeframe). Thank you!

## License

Open source under the Apache License 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)).
For the projects Homeframe builds on and their licenses, see
[docs/LICENSING.md](docs/LICENSING.md).
