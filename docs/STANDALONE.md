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
     sets the server's time zone. Open-Meteo forecasts it unless you choose
     the US National Weather Service, MET Norway, Germany's DWD (Bright Sky) or
     OpenWeatherMap with your own key ([Weather services](help/weather-providers.md)).
   - **Calendars**: paste each calendar's link, Google, iCloud or Outlook, with
     step-by-step help for each ([Calendar links](help/calendar-links.md)), or
     sign in to Google or Microsoft 365 and pick calendars from the account
     ([Calendars by signing in](help/calendar-sign-in.md)). An Apple iCloud,
     Nextcloud or other CalDAV account is connected with an app password, and
     its calendars take events added on a screen or a phone
     ([Apple iCloud calendars](help/icloud-calendar.md),
     [Nextcloud](help/nextcloud.md), [CalDAV accounts](help/caldav.md)).
   - **Lists**: a shopping list and a to-do list are there already. Either can
     also be kept in [Todoist](help/todoist.md),
     [Microsoft To Do](help/microsoft-to-do.md) or Nextcloud Tasks, both ways.
   - **Documents**: what the family shares to the household inbox can be
     stored in [Paperless-ngx](help/paperless.md) or a Nextcloud folder.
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
| Calendars by link (ICS, CalDAV) or by signing in (Google, Microsoft 365), each with a color and an owner | Lights, blinds, locks, climate, media players on boards |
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
you set up: each linked or signed-in calendar is `calendar.homeframe_<name>`,
the weather is `weather.homeframe` (from whichever service was chosen), and each list is `todo.homeframe_<name>`. Boards, the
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
| `api.weather.gov` (US NWS) | instead of Open-Meteo, if chosen: every 30 minutes; the town's grid once a day | the town's coordinates (4 decimal places); a User-Agent with the project's address |
| `api.met.no` (MET Norway) | if chosen: every 30 minutes, never before its `Expires`, with `If-Modified-Since` | the town's coordinates (4 decimal places); a User-Agent with the project's address |
| `api.brightsky.dev` (DWD) | if chosen: every 30 minutes | the town's coordinates (4 decimal places), its time zone |
| `api.openweathermap.org` | if chosen: every 15 minutes or more | the town's coordinates (4 decimal places) and your key |
| `oauth2.googleapis.com`, `accounts.google.com` | when you sign in to Google, and to renew the sign-in (about hourly while calendars are read) | your client ID and secret, the sign-in code; the refresh token |
| `www.googleapis.com/calendar/v3` | on each signed-in Google calendar's refresh interval | the access token, the calendar's id, the dates shown |
| `login.microsoftonline.com` | when you sign in to Microsoft, and to renew the sign-in | your client ID, the sign-in code; the refresh token |
| `graph.microsoft.com/v1.0` | on each signed-in Microsoft calendar's refresh interval | the access token, the calendar's id, the dates shown |
| Each calendar link you paste (Google, iCloud, Outlook, …) | on its refresh interval (5 minutes to 12 hours) | a plain GET of that link |
| Each CalDAV server you add | on its refresh interval | your user name and app password, a REPORT for the dates shown |
| `pNN-sharedstreams.icloud.com` (Apple) | every 30 minutes, for each iCloud shared album you add | the album's token from its public link |
| `*.icloud-content.com` (Apple) | once per new photo in such an album | a plain GET of the photo |
| Each picture link you paste | once per picture | a plain GET of that link |
| Immich, Plex, Mealie, Music Assistant | only if you connect them | as for any install ([ARCHITECTURE.md](ARCHITECTURE.md#connections)) |

Calendar links, CalDAV passwords, an OpenWeatherMap key, a Google client
secret and each account's refresh token are stored encrypted in the server's
secret store and never shown again in the admin (only the link's website, or
the account's name). An account's access token is kept only in memory.
Signing in asks only to read calendars (Google `calendar.readonly`, Microsoft
`Calendars.Read`) unless the admin allows changes (Google `calendar.events` as
well, Microsoft `Calendars.ReadWrite` instead; an account signed in already
signs in again for it), with the household's own OAuth client
([Calendars by signing in](help/calendar-sign-in.md)): Homeframe cannot ship
a shared client secret. Google refuses sign-ins sent back to a home address,
so both providers use the device code flow: the admin shows a code, the person
signs in on a phone, and the server polls the provider until it is done.

Every request to Google and Microsoft goes through the same bounds as a
calendar link (below), and none follows a redirect off its host.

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

- Linked calendars are read-only on the screens, and so are signed-in ones
  until the admin allows changes (Google and Microsoft: one occurrence of a
  repeating event at a time, or the whole series deleted; "this and
  following" stays in the calendar's own app). Otherwise add and change
  events in the calendar's own app; they appear at the next read.
- Notices from the forecast are not official weather warnings: Open-Meteo and
  the other services Homeframe reads do not carry national warning services.
- A weather service that fails is replaced by Open-Meteo until it answers; the
  admin says so under Weather.
- Rooms are made by hand under Household → Rooms; without Home Assistant they
  only decide which board a screen shows.
