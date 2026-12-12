# Architecture

One page on how Homeframe fits together. The deeper design documents are listed at
the end.

```
                 Home Assistant   Frigate/go2rtc   Immich   MQTT broker   Music Assistant, Plex/Overseerr, Mealie
                        ▲               ▲             ▲          ▲                  ▲
                        └───────────────┴──── server-side only ──┴──────────────────┘
                                                │
   ┌────────────────────────── Homeframe server (one container) ──────────────────────────┐
   │  :8080  admin (/admin) · screen runtime · API · WebSockets      :8520  TV listener   │
   │  /data  (one volume: the whole state)                                                │
   └──────────────────────────────────────────────────────────────────────────────────────┘
        ▲                ▲                     ▲                       ▲              ▲
   Pi: kiosk +      Fully tablet          browser / phone          admin in a       Android TV:
   screen agent     (server drives it)    (signed-in person)       browser          Homeframe for TV
        │
   announce (host network) says "the server is here" over mDNS
```

## The pieces

**Server** (`backend/`, Python, FastAPI). Without Home Assistant, its own
sources (`standalone/`: calendar links, Open-Meteo weather, lists) answer the
same calendar, weather and list reads Home Assistant would, so the rest of the
server does not tell the two apart ([STANDALONE.md](STANDALONE.md)). The only thing that talks to Home
Assistant: it holds one WebSocket connection and the token, keeps the house's
areas, people and entities in step, and forwards the screens' button presses as
service calls. It also proxies cameras from Frigate's go2rtc, photos from Immich,
and runs the alerts and rules engine (which board a screen shows, when, for
whom). Storage is JSON files plus an encrypted secret store; no database server.

**Screen runtime** (`frontend/src`, `frontend/runtime`, plain JavaScript). What
a wall, tablet or phone loads: a small, framework-free page built to stay light
on a Raspberry Pi 3. It renders a **board** — a room's tiles, its resting face
and screensaver — and stays connected to the server over a WebSocket. A bundle
size budget (`frontend/scripts/check-bundle-budget.mjs`) keeps it small.

**Admin** (`frontend/admin`, React + TypeScript). The setup and management web
app at `/admin`, in seven sections: Home, Screens, Boards, Pictures, Rooms &
people, Automation, Setup. It never ships to a screen.

**Screen agent** (`agent/`, Python standard library plus `websocket-client`,
which it carries in `hadash_agent/_vendor` so an over-the-air update keeps it). Runs on each Raspberry Pi beside a kiosk Chromium. It does what a web
page cannot: turns the backlight really off, wakes on touch without the tap
reaching the page, watches for a frozen browser and recovers it, and keeps
Wi-Fi awake. It talks only to the server (HTTP plus a WebSocket), with the
screen's own key. The server installs it over SSH (`agent/install.sh`).

**TV app** (Homeframe for TV, an Android app in `tv-app/`).
Replaces an Android TV's home screen. It connects to the server's TV listener
on port 8520, and the server installs and updates it over ADB.

**TV actions** (`backend/homeframe/tv/actions.py`, `tv/activity.py`). What a
TV asks for in the house — a one-press button, the music card's join and
move, its sleep timer — it sends over its socket, and the server does it on
its own Home Assistant connection from that TV's entities. A household that
wants its own behavior names a script for it (`ha/hooks.py`, Settings →
Connections), empty by default. Each TV's activity goes back the other way:
to Home Assistant as the `homeframe_tv_activity` event and to the other TVs.
Nothing in Home Assistant has to be written by hand for any of it
([HOME-ASSISTANT.md](HOME-ASSISTANT.md#what-homeframe-needs-in-home-assistant)).

**iPhone and iPad app** (`ios-app/`, in development, not yet released). The
tablet app's two uses (a room's screen, someone's personal app) on the same
protocol, less everything the server does to an Android tablet over ADB
([IPAD-APP.md](IPAD-APP.md)).

**Tablet app** (the Homeframe tablet app, `tv-app/tablet`). Replaces Fully
Kiosk on a wall tablet ([TABLET-APP.md](TABLET-APP.md)). It speaks the screen
agent's protocol, so the server sees an ordinary `agent` panel whose report
says `platform: "android"`; the server installs, provisions and updates it
over ADB through the TVs' ADB code (`panels/android.py` on `tv/adb.py`), and
keeps its battery in a band with a smart plug (`panels/battery.py`).

**Who's looking** (`backend/homeframe/rules/looking.py`). The server hears
Frigate's face recognition on its one MQTT connection (`MqttBridge.listen`,
topics under Frigate's prefix, parsed in `frigate/faces.py`). A screen whose
face camera recognized a household member wakes and gets a `greet`
directive; the person is the screen's viewer for ten minutes, so presence
rules naming them choose its board (`PresenceResolver.note_panel_viewer`), and
Home Assistant reads `sensor.<panel>_viewer`.

**Rules** (`backend/homeframe/rules/engine.py`, authored under Automation →
Rules). A rule reacts to an entity — landing on a value, or a number dropping
below a line — through conditions, cooldown, quiet hours and priority, and
acts on panels (a popup, a wake, a board) or on the house: a house alert, a
family note or the morning brief for the scope's rooms, on the walls and the
TVs alike (`rules/outputs.py`; alerts raised here go through the same path as
Home Assistant's `house_alert` event and the integration's `homeframe.alert`, `alerts/house.py`). Every decision is
kept with its reason (`rules/history.py`) and shown in the admin's Engine box
and under each rule.

**The camera rule** (`backend/homeframe/rules/camera.py`). Someone at an
outdoor camera, shown on the screens of the rooms people are in: it hears
Frigate's `events` on the same MQTT connection as who's-looking, and passes
each object through gates the admin sets — camera, label, Frigate's score,
in a zone and moving; once per object and a cooldown; a "pause while" entity;
rooms whose occupancy sensors say someone is there *and* whose TV is on or
wall is connected; an optional check (a stricter score, a paired camera, or
an AI vision yes/no through Home Assistant's LLM Vision); not a face Frigate
recognized as a household member. Then a camera alert in those rooms, and
the extras the admin picked (an announcement script, a phone push).

**Where is everyone** (`backend/homeframe/where/`). Which room each person
is in. The decision (`where/model.py`, pure, no I/O) gives each source one
job: home/away, bedtime and a recognized face settle it outright; the watch's
(else the phone's) Bluetooth area proposes a room, taken only once the room's
own occupancy sensors see someone and it has held for a dwell, and a move to
another floor wants somebody on the stairs, the room coming to life, or the
old room emptying. The service (`where/service.py`) feeds it from the state
stream, Frigate's faces on the same MQTT connection and a 10 s tick, and
publishes `sensor.homeframe_<person>_room`; the rules read it
(`person_in_room`), and the admin's "Where is everyone" tab shows each
source's last day (`where/timeline.py`). `scripts/where-replay.py` replays a
house's recorded history through the same model to tune it
([WHERE-IS-EVERYONE.md](WHERE-IS-EVERYONE.md)).

**The basic view** (`backend/homeframe/panels/basic_face.py`, `api/basic.py`,
`pages/basic.*`, [BASIC-FACE.md](BASIC-FACE.md)). A browser too old for the
screen runtime (iOS 12 to 15.3) that is paired as a screen gets a small ES5
page instead: the time, the weather, the next events and the board's plain
tiles. The server makes its model from the same board, states and permissions
the runtime uses, with the words already said, and the page polls for it; a
tap names a tile, never an entity.

**E-ink displays** (`backend/homeframe/eink/`, [E-INK.md](E-INK.md)). Battery
e-paper screens that wake, download one picture and sleep. The server draws
the picture (Pillow) from the display's room's board, at the panel's size and
grays, and says how long to sleep (longer at night, shorter when someone is in
the room). TRMNL-firmware displays use TRMNL's device API (`/api/setup`,
`/api/display`, `/api/log`); ESPHome boards run a config the admin writes.
They keep their own records (`store/eink_displays`), not the panels'.

**announce** (`backend/homeframe/announce.py`). A tiny second service on the host's
network that advertises `_homeframe._tcp` (and the legacy `_hadash._tcp`, see
[Legacy names](#legacy-names)) over mDNS, so a Pi or TV whose server moved to
a new address finds it again.

## Connections

| To | Used for | Required |
| --- | --- | --- |
| Home Assistant | Everything: states, controls, areas, people, calendars | No, but without it Homeframe is a calendar, weather and photo frame ([STANDALONE.md](STANDALONE.md)) |
| Calendar links (ICS, CalDAV) and Open-Meteo | Calendars and weather without Home Assistant (`standalone/`, answered as `calendar.homeframe_*` and `weather.homeframe`) | No |
| Frigate (go2rtc) | Live camera views | No |
| Frigate over MQTT | Who's looking: face recognition at a screen greets the person and follows their view (`rules/looking.py`); the camera rule: someone at a camera shown where people are (`rules/camera.py`) | No |
| Immich | Photo albums on screens and TVs | No |
| MQTT broker | Each screen appears in Home Assistant as a device (screen on/off, brightness, touch); each person's room (`sensor.homeframe_<person>_room`) | No |
| Music Assistant | Now playing and controls | No |
| Plex (through HA) / Overseerr, Seerr or Jellyseerr | Recently added, search, requests; on the TVs, the seasonal rows' request tiles and Coming soon | No |
| Plex (its own token, Screens → Seasons) | The TVs' seasonal movie rows | No |
| Mealie | Recipes | No |
| E-ink displays (TRMNL firmware, ESPHome) | Call in for their picture; nothing is sent to them | No |

All are set under **Settings → Connections**. Their passwords and keys go into the
encrypted secret store and are never sent back to a browser.

## The data directory (`/data`)

| Path | What |
| --- | --- |
| `secret.key` | The key that decrypts `secrets.enc`. Lose it and the stored credentials must be re-entered. |
| `secrets.enc` | Credentials: Home Assistant token, connection passwords, the server's SSH key. |
| `store/` | JSON records: boards and their versions, screens, rooms, profiles, users, rules, alerts, settings. Each carries a schema version and is upgraded on read. |
| `people/` | People's pictures. |
| `tv/` | The TV side: `hub.db` (SQLite), `images/` (the picture library), `apk/` (uploaded TV app builds), `cache/`. |
| `tablet/` | The Homeframe tablet app: `apk/` (its builds, never mixed with the TV's) and `update-queue.json` (tablets waiting to update when idle). |
| `events/`, `audit.jsonl` | Screen events and the audit trail of sensitive changes. |
| `plugins/` | Optional extra tile types dropped in by hand. |
| `ssh_host_keys.json` | The Pis' SSH host keys, pinned at first sign-in. |
| `cache/` | Re-fetchable artwork. |

## Configuration

Deployment settings (port, time zone, logging) are `HOMEFRAME_*` environment
variables (`.env`, read by `backend/homeframe/core/settings.py`; the old
`HADASH_*` names still work, and the new one wins when both are set). Network and sign-in
settings start from the environment and are then managed in **Settings → Network & sign-in**
(`backend/homeframe/storage/network.py`). Everything else is set in the admin.

## Legacy names

The project was called **hadash** until it became Homeframe. Everything a
person reads says Homeframe now, but some names stay on purpose, because
screens, phones and Home Assistant installed before the rename depend on them.
Changing any of these is a migration of its own, with a plan for the devices
already out there — not a find-and-replace. Please do not "fix" them.

| Name | Where | Why it stays |
| --- | --- | --- |
| `HADASH_*` environment variables | server settings, `homeframe-backup.sh` | Read as a fallback for `HOMEFRAME_*` (`core/env.py`, `Settings.settings_customise_sources`), so existing compose files keep working. The new name wins. |
| `_hadash._tcp` (mDNS) | `announce.py`, `deploy/avahi/homeframe.service` | Announced next to `_homeframe._tcp`. Installed Pi agents browse it as a fallback; the TV app still browses only it. The discovery HMAC proof is unchanged. |
| `hadash-agent`, `hadash-kiosk*`, `hadash-screen-cycle*`, `hadash-wifi-keeper`, other `hadash-*` / `90-hadash-*` units and drop-ins | Pi (`agent/systemd`, `agent/install.sh`) | systemd unit names on every installed Pi; the server restarts them by name. |
| `/opt/hadash-agent`, `/etc/hadash-agent.toml`, `/etc/hadash-kiosk.env`, `/run/hadash/*`, `/var/lib/hadash-kiosk`, `/var/backups/hadash`, `/tmp/hadash-*`, `/etc/sudoers.d/010-hadash-*`, `hadash-none` cursor theme | Pi | Paths on installed Pis, read by the agent, the kiosk and provisioning. |
| `hadash` (the Pi's kiosk user), `HADASH_KIOSK_FLAGS`, `HADASH_PANEL_URL`, `HADASH_DEVICE_TOKEN`, `HADASH_DISCOVERY_SECRET`, `HADASH_COMPOSITOR` | Pi | The kiosk unit's user and environment, and the installer's inputs. |
| `hadash_agent` (Python package) | `agent/` | Installed on every Pi under that name (`/opt/hadash-agent/venv/…/hadash_agent`); the server reads the agent's version from it and provisioning checks for it there. |
| `hadash-server` SSH key comment | `provision/serverkey.py` | In every provisioned Pi's `authorized_keys`. |
| `hadash_session`, `hadash_csrf`, `hadash_panel` cookies; session salt `hadash.session.v1` | server, admin, runtime | Renaming signs every person and every screen out. |
| `hadash.cache.*`, `hadash.boot.attempt`, `hadash:panel:*`, `__hadash_probe__` (browser storage); `hadash:signed-out` (DOM event) | runtime, admin | Stored in every screen's browser; a rename drops the offline cache. |
| `hd-`, `hda-` CSS class prefixes | frontend | Internal; no user sees them. |
| MQTT topic prefix `hadash/…`, client id `hadash-server` | `mqtt/` | Home Assistant automations and the broker's ACLs use them. The prefix is a setting (Settings → Connections → MQTT). |
| Home Assistant ids: `hadash_<panel>_*` / `hadash_tv_<room>_*` unique ids and device identifiers, `hadash_<rule>_<entity>` notification ids, `homeassistant/…/hadash_tv_*` discovery topics | `mqtt/`, `alerts/` | Changing an id makes Home Assistant create new entities and orphan the old ones, breaking dashboards and automations. |
| `hadash-seeded` markers and everything else in `/data` | `storage/` | Stored data formats and the data directory layout are unchanged. |
| The TV app's earlier application id, on installs that ran a build from before `app.homeframe.tv` | the `tv_legacy_package` setting (`HOMEFRAME_TV_LEGACY_PACKAGE`), read by `tv/migrate.py`; empty by default | The old id named one household, so it is never in the code: such an install sets it, and each TV's next update moves it to the new id and removes the old app ([tv-app/README.md](../tv-app/README.md#the-application-id)). |
| image `hadash/backend`, container `screens`, `HADASH_*` env names in a deployment's own compose file | existing deployments | Live installs keep them; only the module path (`python -m homeframe.announce`) changed. The server still reads `HADASH_*` as fallbacks. |

## Deeper reading

- [REQUIREMENTS.md](REQUIREMENTS.md) — numbered requirements
  (the `FR-…`/`NFR-…` ids cited in code comments).
- [north-star/v2-prototype.html](north-star/v2-prototype.html) — the signed-off
  board prototype the panel runtime is measured against.
- [../DESIGN-LANGUAGE.md](../DESIGN-LANGUAGE.md) — the visual design language.
- [../ENDPOINT-CONTRACT.md](../ENDPOINT-CONTRACT.md) — what configuration may
  live on a screen versus the server.
- [../agent/README.md](../agent/README.md) — the screen agent in depth.

These are historical and specification documents; where they disagree with
the code, the code is right.
