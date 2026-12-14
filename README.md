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

**The family's screens for your home: wall panels, tablets, TVs, phones and
e-ink, run from Home Assistant or on their own. Self-hosted, free and open
source.**

Homeframe turns Raspberry Pi touchscreens, old tablets, phones, Android TVs
and e-ink displays into calm screens for your house. Each one shows the room
it is in (lights, blinds, music, cameras), the family's day (calendar, chores,
meals), photos when nobody is using it, and a really dark screen at night. One
small server drives them all, and you set everything up from a web page. No
subscription, no account, no YAML.

<a href="https://homeframe.github.io/homeframe/media/homeframe-promo.mp4"><img src="docs/media/homeframe-promo-play.png" alt="Play the 70-second video with narration: a day in the house, from the morning to the doorbell to bedtime" width="100%"></a>

<p align="center"><sub>A day in the house, in 70 seconds, with sound.</sub></p>

![Five screens of one made-up house: the living room TV in music mode, the kitchen wall with the morning's weather and calendar, the bedside clock, a phone, and the hall's e-ink board](docs/media/hero.png)

<p align="center">
  <a href="https://homeframe.github.io/homeframe/demo/"><img src="docs/media/try-the-live-demo.svg" alt="Try the live demo" height="56"></a>
</p>

<p align="center"><sub>The live demo runs in your browser: the real wall, tablet, phone and TV screens and the admin, on a made-up family's house. Nothing to install.<br>
Or go straight to a moment:
<a href="https://homeframe.github.io/homeframe/demo/?device=wall&amp;room=kitchen&amp;time=day&amp;event=doorbell">ring the doorbell</a> ·
<a href="https://homeframe.github.io/homeframe/demo/?device=tablet&amp;room=kitchen&amp;time=day&amp;event=music">music in every room</a> ·
<a href="https://homeframe.github.io/homeframe/demo/?device=bedside&amp;room=bedroom&amp;time=night">the bedside at night</a> ·
<a href="https://homeframe.github.io/homeframe/demo/?device=tv&amp;time=evening">the TV</a> ·
<a href="https://homeframe.github.io/homeframe/demo/?device=setup&amp;setup=pair">add a screen</a></sub></p>

## If you run Home Assistant

Home Assistant stays in charge of your house. Homeframe shows it, lets the
family use it, and looks after the screens.

A dashboard is a page. Homeframe knows every screen, which room it is in, who
lives in the house and where they are. So some things happen with **no
automation to write**:

| | |
| --- | --- |
| <img src="docs/media/moment-doorbell.webp" alt="The doorbell rings: the front door's camera on the kitchen's screen"> | **The doorbell rings.** The door's camera comes up on every screen that is awake, picture-in-picture on the TVs, and on the phones of whoever is out. A sleeping room stays quiet. |
| <img src="docs/media/moment-dinner.webp" alt="Dinner's ready: one tap, and the screen says who heard"> | **Dinner's ready.** One tap on any screen reaches each person at home where they are, and clears everywhere once they have seen it. |
| <img src="docs/media/day-night.webp" alt="Day, evening and night on a wall screen"> | **Night.** Each screen follows the sun, its room and its own night: calm by day, really dark at night, awake when you walk up. |

More of these, and the few settings that shape them:
[docs/MOMENTS.md](docs/MOMENTS.md).

## No Home Assistant? A family calendar screen you host

Looking for a family calendar or hub screen for the kitchen, and you have never
heard of Home Assistant? Homeframe runs without it, as a free, self-hosted
family calendar and photo display: your Google, iCloud or Outlook calendars
with a color per person, the weather for your town, photos (uploads, iCloud
shared albums, Immich), a shopping list and to-dos, chores, notes, countdowns
and a morning brief. It runs on a tablet, TV or screen you already own, with a
small always-on computer at home (a Raspberry Pi, a mini PC, a NAS) as the
server. No subscription, no account, nothing sent to a cloud.

- **See it:** [that board in the live demo](https://homeframe.github.io/homeframe/demo/?device=wall&time=day&ha=0).
- **What you give up without Home Assistant:** lights, locks, sensors, alerts
  and presence. Connect it later and everything you set up stays.
- **What to know first:** you set it up yourself. If you would rather buy a
  finished display and plug it in, see [Is it for you?](#is-it-for-you)
- **Start here:** [A self-hosted alternative to a family calendar display](docs/guides/skylight-hearth-alternative.md)
  and [Without Home Assistant](docs/STANDALONE.md). In the guided setup,
  answer **No, not yet** to "Do you use Home Assistant?"

## Why Homeframe

**Why not just a Home Assistant dashboard?** Home Assistant's dashboards are
good, and its default one builds itself. Putting them on the screens around a
house is still a job of its own: a kiosk app on each tablet, a browser in
kiosk mode on a Pi, something else again for the TV, and each device set up
and looked after separately. Homeframe is that missing part: room boards built
from your Home Assistant areas, and every screen paired, configured, dimmed,
woken and updated from one place.

- **One system for every screen.** Walls, tablets, phones, TVs and e-ink share
  the same rooms, people, themes and alerts. Add a screen by typing the code it
  shows; never edit a file on it.
- **Your TV joins the house.** Android TV and Google TV get a home screen with
  the room's lights, cameras that pop up when someone is at the door, and
  whole-home music on the remote. The server installs and updates the app for
  you.
- **A family hub with no subscription.** Calendar, chores and rewards, meals,
  photos, notes and a morning brief, on hardware you already own, next to your
  smart home.
- **It knows who is where.** Camera alerts, the morning brief and music reach
  the room people are in, and stay quiet at night.
- **Screens that behave like appliances.** Dark at night and awake when you walk
  up. They keep the time and ring their alarms when the server or the Wi-Fi is
  away, update when nobody is looking, and go back by themselves if an update
  goes wrong ([docs/OFFLINE.md](docs/OFFLINE.md)).
- **Safe to hand to anyone.** Kid, Guest and Simple screens do only what you
  allow, checked on the server. A guest's access ends on its last day. Locks,
  the garage and the alarm can ask for a PIN
  ([docs/PERMISSIONS.md](docs/PERMISSIONS.md)).
- **Start with what you have.** A tablet already running Fully Kiosk Browser,
  WallPanel, FreeKiosk, TouchKio, Kiosk Satellite or Panel Assistant is
  adopted as it is ([docs/ADOPT-KIOSKS.md](docs/ADOPT-KIOSKS.md) says what
  Homeframe can and cannot do through each).

Everything beyond one screen is **optional**: each feature says what it needs,
and the admin tells you what is missing and links to help
([docs/FEATURES.md](docs/FEATURES.md)).

## See it

| | |
| --- | --- |
| ![Jamie's chores checked off on the kitchen wall: the points and the goal count up](docs/media/chores.webp) | ![The family calendar on the kitchen wall: the coming days as a list, then the month](docs/media/calendar.webp) |
| **Chores** — checked off on the wall the kids walk past, with points toward a goal | **The family calendar** — your own calendars, with dinner and trash day beside them |
| ![The TV app: music mode, the weather and the playlists](docs/media/tv.webp) | ![The living room's wall screen: the lights' sheet opens and a light goes off](docs/media/wall.webp) |
| **On the TV** — music mode, the weather and the playlists, from across the room | **On the wall** — the room's lights, blinds, heating and music, a tap away |
| ![Music mode on a kitchen tablet: every room, one queue](docs/media/music.webp) | ![Beside the bed: a deep red clock that stays dark](docs/media/bedside.webp) |
| **Music mode** — one queue in any set of rooms | **Beside the bed** — the next alarm, the lights, and deep red at night |
| ![Closing the blinds from a phone](docs/media/phone.webp) | ![The hall's board on an e-ink panel](docs/media/eink.webp) |
| **On a phone** — the same house in your pocket | **E-ink** — the day at a glance, drawn by the server for the panel |
| ![The same wall in five of the eleven themes](docs/media/themes.webp) | ![Adding a screen: it shows a code, you type it in the admin](docs/media/setup.webp) |
| **Eleven themes** — for the house, a room or one screen | **Adding a screen is a code** — the screen shows it, you type it |
| ![Every screen in the house, and how each is doing](docs/images/device-health.png) | ![The living room's wall screen: the doorbell, a timer and a note arrive](docs/media/living.webp) |
| **Every screen's health on one page** — and what to do when one looks wrong | **The house speaks up** — a timer, a note, the doorbell |

There is also [a silent one-minute tour](https://homeframe.github.io/homeframe/media/homeframe-tour.mp4) of the demo.

Everything here shows the demo house. The loops are filmed by a script
(`tools/media/record.py`), never by hand; the TV pictures are the TV app's
store screenshots.

## What it does

| Area | Highlights |
| --- | --- |
| **Rooms and boards** | Each screen shows its room's lights, blinds, climate, music and cameras; templates to start from; arrange, size, pin or hide tiles; themes for the whole house, a room or one screen; three text sizes |
| **Family** | Shared calendar (add events on the wall), chores and rewards, kids' profiles, an OK-to-wake clock (beta), meal plan and recipes with cook mode (with Mealie), notes, photos sent from a phone, countdowns (beta) |
| **Morning brief** | Per person: weather, calendar, commute and leave-by time, on the screen in the room they are in |
| **Cameras and alerts** | Frigate cameras on any screen; doorbell and visitor popups in the occupied rooms, checked by AI first if you like; locks, garage, leaks and smoke alerts |
| **Music** | Music Assistant on every screen; whole-home music mode; music that follows you from room to room (beta, opt-in); "move it here" from the TV |
| **TVs** | A full home screen: house controls, camera popups, Plex rows, seasonal rows, requests and "coming soon" |
| **Night and screen care** | Truly dark screens at night, wake on approach or touch, wake-up alarms and sleep sounds, burn-in care, tablet battery care |
| **Presence** | Where is everyone: room presence from Bermuda, mmWave sensors, cameras and phones |
| **Tablets that do more** | A wall tablet can also be an intercom between rooms, a voice assistant, a speaker (beta) and a camera for Frigate (each one opt-in) |
| **People and permissions** | Kid, Guest and Simple profiles; a guest board with the Wi-Fi as a code to join; a PIN for locks, garage and alarm |
| **Phones** | The board in any phone's browser; an Android app with notifications, a widget and Quick add; flyers and emails turned into proposed events that a person approves (with an AI service you provide) |
| **Running it** | Pairing by code, network discovery, adoption of screens already running a kiosk app, signed over-the-air updates that go to one screen first and go back by themselves, backups, an activity log, every screen's health on one page |
| **For tinkerers** | The Homeframe integration (every screen is a device in Home Assistant), your own scripts, a connector for AI assistants (MCP, beta), a community gallery of boards and themes |

The full list, with what each feature needs: [docs/FEATURES.md](docs/FEATURES.md).
Install recipes by goal ("cameras on my TV", "a proper wall screen"):
[docs/INSTALL-PATHS.md](docs/INSTALL-PATHS.md).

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

### Or run the demo house yourself

No Home Assistant needed, one minute:

```bash
docker run --rm -p 8080:8080 ghcr.io/homeframe/homeframe-demo
```

Then open <http://localhost:8080> and pick a screen, a phone or the admin (`demo` / `homeframe-demo`).
It is the real server with a made-up family in a five-room house, played by a
mock Home Assistant; nothing leaves your machine. Sign in as `sam` and open
`/panel` to see a board. Cameras, your photos, music and the TV app need the
real thing ([docs/DEMO.md](docs/DEMO.md)).

## Supported devices

| Screen | How | Status |
| --- | --- | --- |
| Raspberry Pi 5 / 4 / 3 with an HDMI, USB or DSI touchscreen | Homeframe screen agent (installed from the admin) | Pi 5 and Pi 3 tested daily; Pi 4 should work |
| x86 mini PC | The Homeframe mini PC image (a USB stick that sets the PC up), or the screen agent on Debian 13 | Beta: installs in virtual PCs (UEFI, Secure Boot, BIOS) and on its first mini PC |
| Android tablets, Android 9+ | Homeframe tablet app (installed from the admin on Android 11+, by hand on 9 and 10), or the kiosk app already on it | Samsung Galaxy Tab tested daily |
| iPad, phones, any computer | A browser | Phones tested daily. An iPad works: boards, photos, cameras and alerts. Homeframe cannot turn an iPad's screen off from the browser, so its night is a black picture |
| Android TV / Google TV, Android 9+ | Homeframe TV app (installed from the admin) | Google TV Streamer and NVIDIA SHIELD tested daily |
| E-ink: TRMNL, TRMNL X, ESPHome displays (reTerminal E1001, Waveshare 7.5") | Server-drawn images | Beta |
| Small ESP32 touchscreens: Guition ESP32-S3-4848S040, Sunton ESP32-8048S043C, ESP32-2432S028R ("cheap yellow display"), M5Stack Tab5 (first revision) | An ESPHome (LVGL) config Homeframe writes: [a room remote](docs/ESP32-SCREENS.md) | Beta: checked by ESPHome, not yet run on a real board |
| Amazon Fire tablets and Fire TV (Fire OS 7 or later) | The tablet app and the TV app, installed by hand, as apps you open; no doorbell over other apps on a Fire TV without one ADB command ([Fire tablets](docs/TABLET-APP.md#fire-tablets), [Fire TV](docs/ADD-A-TV.md#fire-tv)) | Not yet tested by us on real Fire hardware, testers wanted: [tell us how it went](https://github.com/homeframe/homeframe/issues/91). Older Fire devices and Vega OS sticks cannot run the apps |
| Apple TV | — | Not supported yet: an app is in development |

The server runs on x86-64 or ARM64 with Docker, or as a Home Assistant add-on.
What to buy, and what is tested: [docs/help/hardware-guide.md](docs/help/hardware-guide.md)
and [docs/HARDWARE.md](docs/HARDWARE.md).

## Is it for you?

**A good fit** if you run Home Assistant and have, or want, more than one
screen: a wall, a kitchen tablet, the TV, phones. It also fits a family that
wants a calendar and chore screen on hardware it owns, and does not mind
running a small server at home.

**Something else may fit better** if what you want is:

- **A dashboard in a kiosk browser.** One tablet, showing dashboards you built
  and like, with your own cards arranged your way: keep it. Home Assistant's
  dashboards are the tool for that, and Homeframe is not a dashboard builder.
  (It can adopt that tablet later, kiosk app and all.)
- **A finished family calendar display.** You buy it, plug it in, there is a
  company to ask for help and an iPhone app. Many are sold with a membership
  for some features. Homeframe is set up by you, supported by its community,
  and has an Android app; on an iPhone it runs in the browser.
- **A smart display with a voice assistant built in.** Nothing to host.
  Homeframe is for when you want the screen to be yours: local, no ads, your
  own photos and cameras; its voice goes through Home Assistant.
- **A photo frame.** If photos are all you want, a frame is less to run.
- **A notification on the TV now and then.** A notification overlay is less
  to install than a TV home screen.

**Where it stands.** Homeframe runs every day on the walls, tablets, phones and
TVs of the household it was built in, and is now open for everyone. It is at
**0.x**: expect rough edges outside that setup, and please report them.
Features still marked **beta** in the admin have not yet run for weeks on real
devices. One developer maintains it. It is open source and everything is
local: Home Assistant stays the source of truth, so your house keeps working
without Homeframe, and a backup exports all of its settings.

The longer, sourced version, with what each alternative does better:
[How Homeframe is different](docs/COMPARE.md).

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
- Everything runs in your home: no cloud, no account with us, no telemetry.
  The server talks only to the services you configure, plus (unless you turn
  it off) one request a day to GitHub for the newest release, which carries
  nothing about your home.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/PRIVACY.md](docs/PRIVACY.md) and [SECURITY.md](SECURITY.md).

## FAQ

**Home Assistant's own dashboards are free and getting better. Why this?**
They are, and Homeframe uses Home Assistant for everything. Home Assistant's
dashboards and Companion apps put a dashboard on a device; the app has a kiosk
mode on iPhone and iPad and can be the home screen of an Android tablet.
Homeframe adds what sits around that: it looks after a house full of screens
(backlight, wake, updates, health), gives the TV a home screen, draws for
e-ink, and brings the family's calendar, chores and meals. It is a screens
layer on top of Home Assistant, not a replacement.

**Another server to run?**
One Docker container or one add-on. It can stand in for a kiosk app on each
tablet, popup integrations, a notification overlay on the TV and an e-ink
server, or work beside them: screens already running a kiosk app are adopted
as they are.

**My partner won't use a wall tablet.**
Homeframe shows the room's few controls, the calendar and photos, and goes
dark at night. Cameras and alerts come to you, so nobody has to go looking.

**Is sideloading onto my TV risky?**
The guide checks every step, your usual Google TV home screen stays installed,
and **Restore Google home** undoes it in one click. The app comes from your own
server, signed with the project's release key, not from an unknown store.

**Is it in my language?**
US and British English (Design → Look → Language and units); the screens also
speak Arabic. Every word lives in a catalog, so a new language needs no code:
see [docs/TRANSLATING.md](docs/TRANSLATING.md) and
[#25](https://github.com/homeframe/homeframe/issues/25). Translations
are one of the best ways to contribute.

## Documentation

The documentation site is at **https://homeframe.github.io/homeframe/**,
built from [docs/](docs/):

| I want to… | Read |
| --- | --- |
| Try it without installing | [docs/DEMO.md](docs/DEMO.md) |
| See how it differs from what I have | [docs/COMPARE.md](docs/COMPARE.md) |
| Install the server | [docs/INSTALL.md](docs/INSTALL.md) |
| Choose what to set up | [docs/INSTALL-PATHS.md](docs/INSTALL-PATHS.md) |
| Add a wall screen, tablet or browser | [docs/ADD-A-SCREEN.md](docs/ADD-A-SCREEN.md) |
| Keep the kiosk app a tablet already runs | [docs/ADOPT-KIOSKS.md](docs/ADOPT-KIOSKS.md) |
| Add an Android TV | [docs/ADD-A-TV.md](docs/ADD-A-TV.md) |
| Add an e-ink display | [docs/E-INK.md](docs/E-INK.md) |
| Use it with Home Assistant (add-on, integration) | [docs/HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md) |
| Use it without Home Assistant (calendar links, weather, photos) | [docs/STANDALONE.md](docs/STANDALONE.md) |
| Back up, or move to a new server | [docs/BACKUP-AND-RESTORE.md](docs/BACKUP-AND-RESTORE.md) |
| Upgrade, or go back a version | [docs/UPGRADE.md](docs/UPGRADE.md) |
| Get help with a dependency (Frigate, MQTT, Music Assistant…) | [docs/help/](docs/help/index.md) |

## Contributing

Bug reports, device reports, fixes, themes and translations are all welcome:
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to run it locally and which
checks to run. Please read the [code of conduct](CODE_OF_CONDUCT.md), and report
security problems privately ([SECURITY.md](SECURITY.md)). Versions follow
[semantic versioning](docs/VERSIONING.md); what changed is in
[CHANGELOG.md](CHANGELOG.md).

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
