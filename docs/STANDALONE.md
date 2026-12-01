# Without Home Assistant

Homeframe is at its best with [Home Assistant](HOME-ASSISTANT.md): every light,
lock, camera and sensor on every screen. But you do not need it to start.
Without it, Homeframe is a free, self-hosted family wall calendar and photo
frame, in the same spirit as Skylight, DAKboard or an Echo Show's home screen:
your calendars, the weather, photos, lists, chores, notes and countdowns, on
walls, tablets, TVs, phones and e-ink. Nothing goes to a cloud account.

When you connect Home Assistant later, Homeframe becomes the whole product and
keeps everything you set up.

## Install

The same server, the same way ([Install the server](INSTALL.md)), minus Home
Assistant:

1. On any always-on machine with Docker: `docker compose up -d` in the
   repository (or the release compose file, see [INSTALL.md](INSTALL.md)).
2. Open `http://<server>:8080/admin` and make the admin account.
3. The guided setup asks **Do you use Home Assistant?** Answer **No, not
   yet**. It says what you give up (devices, sensors, alerts, presence), passes
   over the steps that need Home Assistant, and asks for your calendars and
   weather instead. (Already past the guide? Settings → **Calendars & weather**
   → **Use without Home Assistant** does the same.)
4. Set up the sources (the guide's **Calendars & weather** step, or that page
   later).
   - **Weather**: type your town and pick it. No key, no account
     ([Weather without Home Assistant](help/weather-open-meteo.md)). This also
     sets the server's time zone.
   - **Calendars**: paste each calendar's link, Google, iCloud or Outlook, with
     step-by-step help for each ([Calendar links](help/calendar-links.md)).
   - **Lists**: a shopping list and a to-do list are there already.
   - **Countdowns** (Household → Countdowns): birthdays (every year) and big days.
   - **People** (People → Add someone): each household member with a color and a photo. The color rings their face on the chore chart, and a calendar marked as theirs takes it.
   - **Photos** (Design → Pictures): upload them, or add an album from a link
     (below).
5. Add a screen ([Add a screen](ADD-A-SCREEN.md)): any tablet or phone in a
   browser, a Raspberry Pi, an Android TV, or an e-ink display.

There is no `TZ` to set: the weather town gives the time zone. Set `TZ` in
`.env` only if the server should use another one.

## What you get, and what you don't

| Works without Home Assistant | Needs Home Assistant |
| --- | --- |
| Calendars by link (ICS, CalDAV), each with a color and an owner | Lights, blinds, locks, climate, media players on boards |
| Weather: now, 48 hours, 7 days, rain soon, notices from the forecast | Alerts from doors, leaks, smoke and other sensors |
| Photos: uploads, the server's folder, Immich, iCloud shared albums, picture links | Who is home, which room people are in |
| Shopping and to-do lists kept by Homeframe | Rules, voice, announcements on speakers |
| Chores, rewards and kids' profiles | Screens following the house's bedtime |
| Notes to the screens, countdowns, timers (menu → Timers, and a recipe's) | Screens as Home Assistant devices (MQTT) |
| The morning brief: weather, events, countdowns, notes | Leave-by times, how people slept |
| Screens at night on a clock schedule | Camera rules that check room occupancy |
| Meal plan and recipes (Mealie), TV rows (Plex) | |

The admin's Features page shows how much of each feature works without Home
Assistant ([FEATURES.md](FEATURES.md): the **Without Home Assistant** line of
each feature). In a house that answered **No**, features that need Home
Assistant are hidden, and one card, **More with Home Assistant**, lists
what it would add.

## Photos

- **Upload** them under Design → Pictures, or put them in the server's picture
  folder (`/data/tv/bundled`, or `HOMEFRAME_TV_BUNDLED`): the built-in album shows
  that folder instead of the samples.
- **An iCloud shared album**: in Photos, turn on **Public Website** for the shared
  album and paste its link (Pictures → An album from a link). Homeframe reads it
  the way the album's public web page does. Apple does not document that way in,
  so it is best-effort: it has been stable for years, but if Apple changes it the
  screens keep the photos already downloaded and the admin says the link
  stopped working. Only albums with Public Website on can be read; Homeframe
  never signs in to Apple.
- **Picture links**: any pictures already on the web, one link per line.
- **Immich** ([Immich](help/immich.md)) works as it does with Home Assistant.

Each picture is downloaded once, kept at screen size, and cropped to each
screen around its busy part (faces, people, things), so a portrait photo on a
landscape wall keeps its faces. Every day starts on a different photo, the
same one on every screen: the photo of the day.

## How it works

Homeframe already reads calendars, weather and lists through one connection.
Without Home Assistant, Homeframe answers those reads itself, from the sources
you set up: each linked calendar is `calendar.homeframe_<name>`, the weather is
`weather.homeframe`, and each list is `todo.homeframe_<name>`. Boards, the
brief, e-ink, the TVs and the trip countdown read them exactly as they read
Home Assistant's, so everything that shows a calendar or the weather works
without changes (`backend/homeframe/standalone/`).

## Connecting Home Assistant later

Settings → Connections → **Home Assistant**, or the **More with Home Assistant** card. Once
it connects, Homeframe is in full mode: rooms can come from Home Assistant's
areas, boards get devices, and the hidden features come back. The linked
calendars, the Open-Meteo weather and Homeframe's lists stay, beside Home
Assistant's own: pick either on any board.

## Privacy: every call Homeframe makes without Home Assistant

No telemetry, no analytics, no account. Without Home Assistant the server
makes only these outgoing calls, and only for what you set up:

| To | When | What is sent |
| --- | --- | --- |
| `api.open-meteo.com/v1/forecast` | every 30 minutes, once a town is picked | the town's coordinates (4 decimal places), the units, the fields wanted |
| `geocoding-api.open-meteo.com/v1/search` | when you type a town in the admin | what you typed, the admin's language |
| Each calendar link you paste (Google, iCloud, Outlook, …) | on its refresh interval (5 minutes to 12 hours) | a plain GET of that link |
| Each CalDAV server you add | on its refresh interval | your user name and app password, a REPORT for the dates shown |
| `pNN-sharedstreams.icloud.com` (Apple) | every 30 minutes, for each iCloud shared album you add | the album's token from its public link |
| `*.icloud-content.com` (Apple) | once per new photo in such an album | a plain GET of the photo |
| Each picture link you paste | once per picture | a plain GET of that link |
| Immich, Plex, Mealie, Music Assistant | only if you connect them | as for any install ([ARCHITECTURE.md](ARCHITECTURE.md#connections)) |

Calendar links and CalDAV passwords are stored encrypted in the server's
secret store and never shown again in the admin (only the link's website).

Calendar links are fetched within bounds (`standalone/ics.py`,
`checked_calendar_target`): http or https only, no user name or password in
the link, every address the name resolves to checked and the request sent to
that address, redirects followed by hand (at most 5, each checked again; a
CalDAV request follows only on its own host), 20 s per read, 60 s per fetch,
8 MB. Never loopback, link-local or cloud metadata addresses,
carrier-grade NAT or reserved ranges. An ICS link must be on the internet; CalDAV
may also be on the home network (10/8, 172.16/12, 192.168/16, fc00::/7), for a
Nextcloud or Radicale at home.

## Limits

- Linked calendars are read-only on the screens. Add and change events in the
  calendar's own app; they appear at the next read.
- Notices from the forecast are not official weather warnings: Open-Meteo does
  not carry national warning services.
- Rooms are made by hand under Household → Rooms; without Home Assistant they
  only decide which board a screen shows.
