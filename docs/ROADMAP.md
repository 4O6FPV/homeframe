# Homeframe roadmap

Homeframe turns every screen in a Home Assistant home — walls, tablets,
phones, TVs and e-ink displays — into one calm, photo-first family display,
run and repaired from one place. Local, open source (Apache-2.0), no subscription.

The bar: **as good as the best single-purpose tool in each slice, and easier
than all of them.** The competitive review behind this (October 2026) found no
product that covers walls, tablets, phones and TVs from one server; each rival
does one slice, and the family hubs (Skylight, Hearth) win families on ease and
calendars but lock features behind subscriptions and have no Home Assistant.
What the community asks for, ask by ask, and where Homeframe stands on each:
[the parity checklist](ROADMAP-PARITY.md).

## Principles

- **Nothing about a particular home is in the code.** Names, rooms, entities,
  addresses, calendars and photos are settings, set in the admin or read from
  Home Assistant. A home can be pre-filled from a backup or a private seed
  file, never from the repository. CI scans for secrets on every change.
- **No YAML, no SSH, no app store.** Every device is added from the admin with
  a guide that checks each step; the server installs and updates its own apps.
- **Screens look after themselves.** Real screen-off, wake when someone comes,
  recover from crashes, update when nobody is looking, warn before failing.
- **One rule per question.** Which board a screen shows, what an alert reaches,
  when it is night — each decided in one place, explained in the admin.

## 1. Ship it

- [x] Open-source docs, CI, Apache-2.0 license, secret scan.
- [x] A clean `docker compose up` works: host networking, starter boards per
  room, time zone from Home Assistant, no house defaults.
- [x] Rename to Homeframe (server, admin, docs; on-device legacy names kept).
- [x] TV app in this repository; CI builds and signs it; every release image
  carries the APK, so a server installs TVs without any store (release.yml,
  runs on the first tag once the signing secrets are set).
- [x] Release images for x86-64 and ARM (GHCR), tagged; upgrade = pull.
- [x] Home Assistant add-on (install from Home Assistant itself): written and
  unit-tested (repository.yaml, addon/); first real install with the first
  published release image.
- [x] Tested hardware list (docs/HARDWARE.md).
- [x] Personal-data sweep before the first push: household names, addresses,
  entity ids and dated anecdotes in code comments and tests become neutral
  examples (CI's secret scan covers keys and tokens, not names).
- [x] Timed clean install from the README (2026-10-31): a fresh clone, an
  uncached build in 90 s, first-run setup in seconds of server time (13 rooms,
  13 starter boards), and a browser screen showing a working wall — well
  inside the 30-minute target; the rest is a person reading the guide.
- [x] TV app package name made project-neutral, with a supervised migration of
  installed TVs (reinstall under the new id, old app removed): `app.homeframe.tv`;
  each TV moves at its next update, rolled back if the new app does not connect.

## 2. Setup anyone can do

- [x] Pair a screen by code: a new screen shows a short code, typed into the
  admin (no IPs). Any browser at `/pair` (a Pi's kiosk, a tablet's browser,
  Fully); the server protocol for the Pi agent, tablet app and TV app is
  written and documented (docs/ADD-A-SCREEN.md), the apps' own first screens
  do not use it yet.
- [x] The admin lists screens, TVs and displays it finds on the network
  (Android TV, Cast with a screen, Wireless debugging, SSH computers named like
  a screen, ESPHome displays), known ones marked, each one click into its
  guide. Needs the server on the host's network; says so when it is not.
- [x] Board templates (kitchen, bedroom, hallway, kids' room, guest): starting
  points on a room's Window page and when pairing into a room with no board;
  the first-run starter boards use the one a room's name suggests.
- [x] Home Assistant connects to Homeframe in its own UI, not YAML: a HACS
  integration (`custom_components/homeframe`, found on the network) with
  services for alerts, cameras, messages, pages, announcements and notes in
  place of `script.house_alert` / `script.display`, a device per screen, and
  a scoped API token made and revoked in the admin (docs/HOME-ASSISTANT.md).
  Tested under Home Assistant's harness; not yet installed on a real Home
  Assistant from a published release.
- [x] Nothing hand-written in Home Assistant: the TVs' buttons, music card,
  sleep timer and activity are done by the server on its own connection (the
  scripts and webhook sensors they used to need are optional hooks, empty by
  default); TV activity, a TV command and a dismissed alert reach Home
  Assistant through the integration and its events.
- [x] Every remaining setting reachable in the admin; no file editing anywhere
  (the TVs' bridge token and activity webhook were the last; what stays in
  `.env` is how the server is run, listed in INSTALL.md).
- [x] Rule shapes in one click (Automation → Rules): someone at a camera shown
  on the screens of the rooms people are in (verified by Frigate, a paired
  camera or an AI check; not for faces the house knows), a delivered package
  or a finished appliance as a note, a door open after dark or a pet outside
  too long as an alert, the first one up getting the morning brief. Each
  decision is shown with its reason.
- [ ] Translations.

## 3. Family hub parity, without a subscription

- [x] Add and edit calendar events on the wall (through Home Assistant's
  calendars, two-way). Only what a calendar supports; walls per board (off
  until turned on), phones always; a repeating event one occurrence at a time.
- [x] Chores and routines: per-person and kid profiles, rewards (points
  approved by an adult's phone or PIN; points and chores due in Home Assistant).
- [x] Meal plan for the week (Mealie), linked to the shopping list: the week on
  walls and phones, planned there, its ingredients sent to the shopping list.
- [x] Send a photo from a phone to a screen, or to every screen.
- [x] Per-person morning brief (calendar, weather, leave-by, how you slept):
  one brief per person on the server (their calendars, the weather now with
  the high, low and chance of rain, when to leave for their first event with a
  place from their travel-time sensor, how they slept from a duration sensor,
  notes addressed to them; whatever is not set is left out). A wall or a TV
  shows the brief of everyone where is everyone puts in its room (in bed counts,
  so the bedroom greets both of you): one person's, or several people's together
  ("Good morning, Alex and Sam", each one's lines named, the weather and the
  house's events once, in no more lines than one brief takes). The face the
  tablet recognized narrows it to that person; a phone shows its own person's.
  Elsewhere, the house's brief, with only the people who share theirs on every
  screen (People → their brief).

## 4. The Homeframe tablet app (replacing Fully Kiosk)

Built from the TV app; installed by the server, no store.

- [x] Real screen-off and brightness; remote screenshot and tap; self-healing;
  update when idle.
- [x] Wake on a face (on-device detection; nothing streamed or stored). Built,
  not yet run on a real tablet: Android's own face detector on the front
  camera while the screen rests (not at night), taking its frames from the
  security-camera stream's session when that runs; per tablet, on by default.
- [x] Who's looking: Frigate's face recognition at a screen's face camera
  wakes and greets a household member ("Hello Alex", their next event or a
  note for them), and the screen follows that person's view for ten minutes
  (presence rules, `sensor.<screen>_viewer` in Home Assistant).
- [x] Battery care: keep charge between about 40–80% with the tablet's smart
  plug or its built-in limit; alert on heat, failure to charge or poor health.
- [x] Burn-in care (slight pixel shift), brightness from the light sensor.
  Built, not yet run on a real tablet: a one-pixel shift every few minutes
  while lit and untouched, and brightness that follows the room under the
  server's day and night levels; per tablet, on by default.
- [x] The tablet's camera as a Frigate camera: per tablet, off by default, the
  front camera pushed as H.264 over RTSP to go2rtc (the URL kept as a
  secret), only while plugged in unless told otherwise, stopping at 42 °C;
  the console shows whether it streams. Running on a wall tablet, where
  Frigate recognizes faces from it.
- [x] The tablet's camera only when the house is empty, and a motion sensor
  from it. Built, not yet run on a real tablet: a per-tablet mode (off,
  always, only when nobody is home) where the server decides "nobody home"
  from the household's people and tells the tablet; unknown keeps the camera
  off. Motion read off frames the camera already takes (face wake, the
  stream), or its own with a per-tablet setting, as
  `binary_sensor.<tablet>_motion`.

## 5. E-ink displays

- [x] Server-drawn board images sized and dithered for each display: the
  room's board (weather, calendar, who is home, doors, the room's tiles,
  alerts, the note) drawn at 800x480, 1872x1404, 296x128 or portrait, in 2, 4
  or 16 grays, fills dithered and text never (docs/E-INK.md).
- [x] TRMNL "bring your own server" protocol (firmware v1.8.18): any
  TRMNL-firmware display joins by typing the server's address in its Wi-Fi
  setup, then the code it shows in the admin. Not yet run against a real
  TRMNL.
- [x] ESPHome displays: the admin generates the device config (fetch the image,
  sleep, wake) for the Seeed reTerminal E1001 and a Waveshare 7.5" ESP32 board,
  to flash from Home Assistant's ESPHome add-on. Verified on a reTerminal
  E1001 in daily use since the end of October 2026; the Waveshare board not
  yet.
- [x] Battery-aware refresh (slower at night and when nobody is home, faster
  when someone is in the room, halved on a low battery).

## 6. What only Homeframe does

- [x] Where is everyone: which room each person is in, from their watch's or
  phone's Bluetooth area confirmed by the room's own occupancy sensors, faces,
  bedtime and home/away, with floors and stairs — stable rather than bouncing,
  published to Home Assistant, readable by rules, and explained lane by lane in
  the admin ([WHERE-IS-EVERYONE.md](WHERE-IS-EVERYONE.md)).
- [x] Seasonal movie rows on the TVs ("For Halloween", "Christmas movies"):
  built-in seasons a household can re-date, turn off or add to, matched in the
  Plex library on collections and labels first, then genres and words; a tab
  in the Plex row only while a season is on and has the titles for it
  (Screens → Seasons; `backend/homeframe/seasons/`).
- [x] Request the classics from the sofa: each season suggests a few classics,
  and with Overseerr, Seerr or Jellyseerr connected the ones not in Plex end
  the row as tiles — OK asks "Request …?" and the server sends it, after which
  every TV's tile says Requested, then Coming soon. A Coming soon tab (per TV,
  off by default) lists what was requested and is on its way. Posters come
  through the server; a TV never reaches the internet or holds the key.
- [ ] Things follow you: your timer, music or doorbell call on the screen
  nearest you (built on where is everyone).
- [ ] Answer the doorbell from any screen or TV, with two-way talk.
- [ ] Room-to-room video calls between screens.
- [ ] A daily house story: deliveries, comings and goings, chores done, pets
  out — a glanceable timeline and an evening summary.
- [ ] Context that comes to you: leave-by with traffic, "take an umbrella",
  "the garage has been open 20 minutes", in the room you are in.
- [ ] Modes with real permissions: big text, kids, guests.
- [ ] Voice answers shown on the nearest screen.
