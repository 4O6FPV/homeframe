# Homeframe features and what they need

Every user-visible feature, the tier it is in, and exactly what it needs in a household's homelab. The machine-readable copy is [`backend/homeframe/features/registry.yaml`](../backend/homeframe/features/registry.yaml); the admin's Features area, Settings → Connections, the status endpoint and the feature gates read it. The per-feature sections below are generated from it. When the two disagree, the registry wins, and this file should be regenerated.

Help for each dependency is in [docs/help](help/index.md). Install recipes by goal are in [INSTALL-PATHS.md](INSTALL-PATHS.md).

## The rule

Homeframe needs **one screen**. With **Home Assistant** it is the whole product; without it, it is a family wall calendar and photo frame (calendars by link or by signing in, weather by town, photos, lists, chores, notes, countdowns), and each feature below says how much of it works without Home Assistant ([Without Home Assistant](STANDALONE.md)). Everything else is optional, off until someone turns it on, and says what it needs when they do.

- **Core**: always on. Needs only Home Assistant (and what a stock Home Assistant has: areas, people, a weather service, helpers).
- **Recommended**: offered under Home → Finish setting up, because most households want it and most already have what it needs.
- **Optional**: needs something extra (a camera recorder, a music server, a photo library, sensors). Off until turned on.

Each dependency is in one of four states (missing; found, not set up; set up, not working; working), and each feature is ready, limited (something it *wants* is missing, and the badge says what is lost) or unavailable (something it *needs* is missing). See [Choosing your features](help/choosing-your-features.md).

## What beta means

A feature marked **Beta** is built and covered by tests, but has not yet run on a real device in a real home. It works in the tests; nobody has lived with it yet. In the admin, its row under Features has a **Beta** badge: press it to read what is new, what to expect and how to tell us how it went. Report anything odd as an issue on the project's GitHub page, with the device's model. A feature stops being beta once it has run on real hardware for a while.

When only part of a feature is new, the whole feature carries the badge and the note names the part. The Homeframe tablet app, for example, runs every day, but its face wake, burn-in shift, auto brightness and motion sensor have not yet run on a real tablet.

Beta now: the tablet app's face wake, burn-in shift, auto brightness and motion sensor (`tablet_app`), people and pets seen by a tablet (`tablet_presence`), e-ink displays, both TRMNL and ESPHome (`eink_displays`), small ESP32 touchscreens (`esp_touchscreens`), which have not yet run on a real board, countdowns (`countdowns`), trash day (`trash_day`), which has not yet run for weeks on a real screen, pets under People and the Pets fed tile (`pets_fed`), which has not yet run on a real wall screen, a tablet as a speaker (`tablet_speaker`), which has played in sync on one real tablet but not yet for weeks, a wall screen's camera as a security camera (`wall_camera`), which has streamed from one real mini PC but not yet for weeks, the OK-to-wake clock for a child's room (`ok_to_wake`), which has not yet run night after night on a real screen, the household report (`household_report`), which has not yet run for weeks in a real house, YouTube on wall screens (`youtube_wall`), which has been tested with a stand-in for YouTube's player and not yet watched on a real wall screen, music that follows you (`music_follow`), which has not yet followed a real person around a real house, a screen's sound in other rooms (`screen_sound`), which has been measured in a lab but has not yet played on a real speaker, kids' drawings among the photos (`kids_drawings`), which no real wall, Frame or TV has shown for weeks yet, inbox approvals on wall screens (`inbox_wall`), which have not yet been used on a real wall screen, and custom tiles (`custom_tiles`), whose sandbox is tested in a browser but which have not yet run for weeks on real wall screens. Installing Homeframe as a Home Assistant add-on is also new: it is marked experimental in Home Assistant's add-on store until it has had real installs (see [HARDWARE.md](HARDWARE.md)). So is the Homeframe integration from HACS: it is tested under Home Assistant's own test harness, but has not yet been installed from a published release.

## Features by tier

- **Core** (10): `boards` Boards on screens · `rooms` Rooms · `phone_view` Homeframe on phones · `alerts` Alerts · `photos` Photos and resting screens · `send_photo` Send a photo to a screen · `notes` Family notes and messages · `night_mode` Screens at night · `security_pin` PIN for locks, garage and alarm · `backup` Backup and restore
- **Recommended** (12): `wall_screens` Raspberry Pi wall screens · `tablet_app` Homeframe tablet app (beta) · `tv_app` Homeframe on TVs · `screens_in_home_assistant` Screens in Home Assistant · `weather` Weather · `calendar` Calendar · `todo_lists` Shopping and to-do lists · `morning_brief` Morning brief · `countdowns` Countdowns (beta) · `rules` Rules · `alarms` Wake-up alarms and sleep sounds · `network_discovery` Found on the network
- **Optional** (57): `battery_care` Tablet battery care · `fully_kiosk_tablets` Fully Kiosk tablets (older) · `tv_buttons` TV one-press buttons · `tv_remote` TV remote on tablets and phones · `eink_displays` E-ink displays (beta) · `esp_touchscreens` Small ESP32 touchscreens (beta) · `frames` Frames (photo-only screens) (beta) · `kids_drawings` Kids' drawings among the photos (beta) · `calendar_editing` Add and edit events on a screen · `calendar_feed` Calendar on your phone · `trips` Trip countdown · `trash_day` Trash day (beta) · `commute` Commute and leave-by · `car` Car on the screens · `blinds` Blinds and garage · `thermostat` Heating and cooling · `vacuum` Robot vacuum · `energy` Energy use · `guest_board` Guest board · `room_presence` Where is everyone · `sleep_detection` Sleep and occupancy · `tablet_presence` People and pets seen by a tablet (beta) · `cameras` Cameras on screens · `camera_popups` Camera popups · `doorbell_from_automations` Show a camera from an automation · `greeting_by_name` Greeting by name · `tablet_camera` Tablet as a security camera · `wall_camera` Wall screen as a security camera (beta) · `intercom` Intercom · `announcements` Announcements from automations · `music` Music on screens · `music_mode` Whole-home music · `music_follow` Music that follows you (beta) · `screen_sound` A screen's sound in other rooms (beta) · `tv_music` Music on the TV and "move it here" · `seasons` Seasonal rows on TVs · `plex_rows` Plex rows on TVs · `requests` Requests and Coming soon · `watch_on_tv` Watch on TV · `media_center` Media center tile · `chores` Chores and rewards · `pets_fed` Pets and Pets fed (beta) · `kids` Kids' profiles · `ok_to_wake` OK-to-wake clock (beta) · `inbox_wall` Inbox approvals on wall screens (beta) · `meal_plan` Meal plan · `recipes` Recipes and cook mode · `voice_search` Search by voice · `tablet_voice` Tablet as a voice assistant · `tablet_speaker` Tablet as a speaker (beta) · `your_own_scripts` Your own scripts · `ai_assistants` AI assistants (beta) · `household_report` Household report (beta) · `youtube_wall` YouTube on wall screens (beta) · `remote_access` Use Homeframe away from home · `community_gallery` Community gallery · `custom_tiles` Custom tiles (beta)

## The external systems

Everything Homeframe can use, where it lives, and how Homeframe reaches it.

| System | Reached through | Used for | Minimum |
|---|---|---|---|
| Home Assistant | Homeframe's own WebSocket (long-lived token, or the add-on's supervisor token) | Everything | 2024.4 for the server (service responses for calendars, weather, to-do); 2025.2 for the HACS integration. Token from an administrator. |
| Homeframe integration (HACS) | Home Assistant → Homeframe's `/api/integration/v1`, with an `hfm_` token | Automations put alerts, cameras, notes, announcements and TV commands on screens; screens as devices | Home Assistant 2025.2 |
| Home Assistant app (`mobile_app`) | Home Assistant `notify.*` actions | Phone alerts, home/away | — |
| MQTT broker (Mosquitto) | Homeframe connects directly (paho) | Screens in Home Assistant (discovery), Frigate events, presence/sleep/alarm/chore sensors, TV screen state, intercom voice commands | MQTT 3.1.1 |
| Frigate | HTTP API directly; events over MQTT | Cameras, popups, faces | Face recognition: Frigate 0.16 |
| go2rtc (in Frigate) | Through Frigate's API (WebRTC, MSE); RTSP on port 8554 for TVs | Live video, tablet camera publish | — |
| Frigate face recognition | Frigate config, faces API, MQTT `tracked_object_update` | Greeting by name, skip known faces, presence lane | Frigate 0.16 |
| Frigate+ | Frigate's labels | Better detection, packages | — |
| LLM Vision | Home Assistant `llmvision.image_analyzer` | AI check in camera rules | — |
| Music Assistant | Its WebSocket directly, with a token | Music, whole-home music | 2.9 (token required) |
| Music Assistant in Home Assistant | Home Assistant entities and `music_assistant.*` actions | Speaker rooms, TV music card, move-here | — |
| Sonos | Home Assistant `media_player.join` / `unjoin` | Native grouping fallback, soundbar detection | — |
| Other speakers (Cast, AirPlay) | Home Assistant `media_player` | Alarms on speakers, resume/pause | — |
| Harmony, Sofabaton and other hubs | Home Assistant `remote.*` | TV power with an activity | — |
| Plex | HTTP directly, with a token (Connections → Plex) | TV Plex rows, Seasons, artwork, Watch on TV | — |
| Plex in Home Assistant | Home Assistant `media_player` and browse | Media center tile, Watch on TV for other TVs | — |
| A Plex rows publisher | Pushes to Homeframe with an integration token | TV Plex rows (optional: Homeframe builds them) | Not shipped, not needed |
| Seerr / Overseerr / Jellyseerr | HTTP directly, with an API key | Requests, Coming soon | — |
| Immich | HTTP directly, with an API key | Photos, memories | Immich 1.x and later; asset listing via metadata search |
| Mealie | HTTP directly, with a token | Recipes, meal plan, shopping | Mealie 1 or 2 |
| Calendars (Google, CalDAV, Local, iCal) | Home Assistant `calendar.*` | Calendar, brief, trips, editing | — |
| Weather (Met.no and others) | Home Assistant `weather.get_forecasts` | Weather everywhere | — |
| To-do lists | Home Assistant `todo.*` | Shopping list, meal plan | — |
| Waze or Google travel time | A Home Assistant sensor | Leave-by, commute | — |
| A car integration (Tesla Fleet, Teslemetry, Kia/Hyundai, BMW, …) | Home Assistant entities | Car tile; keeps car climate and locks out of rooms | — |
| Thermostats (Ecobee, Nest, …) | Home Assistant `climate` | Climate tile | One set point, or heat/cool's two (heat to, cool to) |
| Blinds and garage | Home Assistant `cover` | Blinds tile, garage alert, wake routine | — |
| Robot vacuums | Home Assistant `vacuum` | Vacuum tile | — |
| Energy dashboard | Home Assistant energy preferences | Energy tile | — |
| Bermuda | Home Assistant area sensors | Room presence | — |
| Bluetooth proxies (ESPHome, Shelly, a Homeframe tablet) | Through Bermuda | Room presence | The tablet: passive only, not yet seen on a real tablet |
| mmWave presence (Everything Presence, FP2, LD2410/2450) | Home Assistant binary sensors | Occupancy, sleep, presence rules | — |
| Bed sensors, sleep-duration sensors | Home Assistant sensors | Sleep, night mode, brief | — |
| Voice speakers (`assist_satellite`) | Home Assistant `assist_satellite.ask_question` / `announce` | Voice search, intercom messages | — |
| Wyoming (Whisper, Piper, Kokoro) | Home Assistant's pipeline; optionally a direct `search-listen` signal | Voice; quicker end of a voice search | — |
| ESPHome | Home Assistant's ESPHome integration | Tablet as a voice speaker, e-ink boards | ESPHome 2026.10 for generated e-ink configs |
| Your own scripts (hooks) | Home Assistant `script.*` | Replace built-ins one hook at a time | — |
| Reverse proxy, tunnel or Tailscale | In front of Homeframe | Remote access | — |
| A domain and HTTPS | The proxy, or the bundled Caddy | Remote access, phone microphone | — |
| Authelia, Authentik, oauth2-proxy | A trusted header from the proxy | Single sign-on | — |
| Raspberry Pi | Homeframe's agent, installed over SSH | Wall screens | Pi OS Lite 64-bit, Bookworm or later; Pi 3 and up |
| Android tablets | The Homeframe tablet app, installed over adb | Tablets | Android 9 |
| Android TV / Google TV | The Homeframe TV app, installed over adb | TVs | Android 9. Fire TV on Fire OS 7 or later too, installed by hand, untested by us; not Fire OS 6 and older or Vega OS |
| adb (wireless or network debugging) | Bundled in the server image | Installing and updating apps, TV power, TV remote | — |
| HDMI-CEC | The TV box, over HDMI | TV follows the box; TV on/off state | — |
| Fully Kiosk Browser (legacy) | Its REST API on port 2323 | Older tablets | Plus license |
| A smart plug | Home Assistant `switch` | Tablet battery care on non-Samsung tablets | — |
| E-ink (TRMNL firmware, ESPHome boards) | TRMNL's BYOS protocol, or an image URL | E-ink displays | TRMNL firmware 1.8.18 |
| mDNS / host networking | The server's announcer | Discovery by Home Assistant, screens and TVs | — |
| Open-Meteo, NWS, MET Norway, DWD (Bright Sky), OpenWeatherMap | The server, over HTTPS (OpenWeatherMap with your own key) | Weather without Home Assistant; with NWS, its official alerts (United States) | — |
| Google Calendar, Microsoft 365 (Outlook) | The server, signed in with your own OAuth client (device code), read-only unless the admin allows changes | Calendars without Home Assistant | — |

### Systems Homeframe does not talk to

These are common in homelabs but Homeframe has no code for them. They reach Homeframe only as ordinary Home Assistant entities, if at all.

- **UniFi**: no integration. Screens and TVs are found by mDNS and their own reports, not through the controller.
- **Ecobee, Tesla and other brands**: no brand code. They work through their Home Assistant integrations, as generic thermostats and car entities.
- **Workday sensor**: not read. A brief that knows workdays is planned (admin plan §16.1).
- **Web push**: Homeframe sends no push notifications itself; phones get alerts through the Home Assistant app. There is no web app manifest.
- **A conversation agent (LLM) and the house's own "voice brain"**: not used by the server today. The spoken morning brief and voice commands live in each house's Home Assistant configuration.
- **Frigate custom classification models, license plates and descriptions**: ignored; only person, face and object labels are read.
- **Home Assistant floors**: not read; Homeframe keeps its own floor per room.

## House-specific today, should be generic

Behavior that was tuned to the household Homeframe grew up in, and where it stands. An existing install keeps what it had: a TV's guessed roles were stored on it once (tv/roles.py), and settings that were already saved keep their values.

- **TV buttons**: done. Pets fed, laundry seen and the bedroom lights-off countdown are presets; each built-in button says which roles it needs (`GET /api/tv-hub/tvs/{id}/buttons`), and a new TV's info panel no longer starts with laundry and dogs.
- **Entity-name guesses**: done for the TVs. A TV is sent only what needs no guess (the house's people, its one lock, a cover whose device class is garage, its one car from ha/vehicles.py; with several cars the editor offers `GET /api/tv-hub/vehicles` as a picker); the lock with "front" in it, the kitchen's timer, a cover with "garage" in its id and the helpers found by substrings are suggestions (`GET /api/tv-hub/suggested-entities`). The 10-minute timer is the TV's `quick_timer` role. The TV app still refuses to open a cover with "garage" in its id, as a safety net.
- **Fixed entity defaults**: done for weather (`weather.forecast_home` when the house has it, else its first weather entity) and the shopping list (`todo.shopping_list`, else the house's only to-do list, else a clear 409). Calendars still prefer `calendar.family*` for a new window board: that is Google Calendar's shared family calendar, not one house's; the lead may want people's own calendars first.
- **Night and wake states**: done. Design → Look carries `asleep_states` and `drowsy_states` (defaults `asleep` and `drowsy`), used by the windows, e-ink and TVs.
- **The voice-alarm bridge**: its room default is no longer "bedroom": empty means the one room it maps when there is only one.
- **Intercom by voice** depends on a Home Assistant package that lives only in one house's configuration (unchanged; a status says when MQTT is missing).
- **Legacy names**: a new MQTT broker connection uses the `homeframe` topic prefix (one with `hadash` keeps it); Home Assistant events `homeframe_alert` and `homeframe_display` are heard beside the old `house_alert` and `display_request`. MQTT unique ids (`hadash_*`) and the old hook scripts stay as they are: renaming an id would make Home Assistant create every entity again.
- **Seasons**: done. Thanksgiving and Independence Day are offered only in the US, by the seasons' `region` (`PUT /api/tv-hub/seasons/region`, else Home Assistant's country).
- **Plex libraries**: done. A room that names none uses Plex's first movie and show library.
- **Battery care's built-in limit** is still Samsung-only; any other tablet now reads "Not supported" with the smart-plug alternative (status `feature.battery_care`).
- **Camera entity names** are assumed to be `camera.<Frigate camera name>` (LLM Vision, phone pictures).
- **go2rtc's RTSP port**: done, `rtsp_port` on the Frigate connection.
- **The default alert set** leaves doors and windows out "for a house like this one".
- **The "family" photo album** is found by a name substring.
- **Comments and docs** across tv/, music/, sleep/ and MUSIC-MODE.md name one house's rooms, TVs and incidents. Harmless, but worth a pass before publishing.

## Registry schema

The schema (`homeframe-features/v1`) is described at the top of the registry and checked by `backend/tests/unit/test_feature_registry.py`. In short:

- A **dependency** has an `id`, `name`, `kind`, `core`, `what_it_is`, `why_you_might_want_it`, `setup_link` (official docs, or `help:<article>` for Homeframe's own pieces), `help_article`, and `detect` with up to three stages, `found`, `configured` and `working`. Each stage is one check (`method` plus parameters); a stage left out passes when the one before passes. The four dependency states fall out of which stage fails first.
- A **feature** has an `id`, `name`, `tier`, `maturity` (`stable` or `beta`; a beta feature also has a `maturity_note`), `summary`, `devices`, `enable` (where it is switched on), `help_article`, optional `builds_on`, and `depends_on`: each entry an `id` (or `any_of` a list), `required` (needs or wants), `adds` (for wants), `user_explanation` (the badge sentence), `when_missing`, and optionally a more specific `help_article` or a feature-specific `detect`.
- **Detect methods**: `ha_connected`, `ha_version`, `ha_integration`, `ha_entity_domain`, `ha_device_class`, `ha_entity_pattern`, `ha_service`, `ha_event_seen`, `service_record`, `setting_set`, `hook_set`, `url_reachable`, `screen_kind`, `screen_reports`, `role_assigned`, `frigate_config`, `frigate_api`, `request_header`, `proxy_seen` (a trusted proxy forwarded a request recently; never a failure), `server_check` (a named check of the server itself), `manual` (ask the user), `any_of`, `all_of`. The `server_check` names used are the detector runtime's to implement; each is named for what it checks (for example `mqtt_connected`, `immich_albums`, `allowed_hosts_has_ipv4`).

The tests check that every feature references known dependencies, every dependency has a help article and a detect method, every optional dependency says what it adds, core features need only core dependencies, every feature declares its maturity (and every beta one a note), this file lists every feature and marks the beta ones, and no help article or the registry contains an IP address or email.

## The features

### Boards on screens (`boards`)

Each screen shows a board of its room's lights, blinds, speakers, scenes and sensors, which you can tap to control.

- **Tier:** Core · **Shows on:** wall, tablet, phone, tv
- **Without Home Assistant:** Works, with less. Boards have the clock, calendar, weather, photos, lists, chores and notes, but no devices to control.
- **Turn it on:** Boards; a screen's board comes from its room
- **Better with:**
  - Home Assistant (`home_assistant`): The lights, blinds, speakers, scenes and sensors on each board, to tap and control. Missing: Boards show the clock, calendar, weather, photos, lists, chores and notes. If Home Assistant disconnects later, screens keep the last board and show "Home Assistant not connected".
  - Rooms (Home Assistant areas) (`ha_areas`): Rooms made for you from Home Assistant's areas. Missing: With no areas, every device is in "No room" and starter boards are empty.

### Rooms (`rooms`)

Rooms come from Home Assistant's areas. A screen in a room shows that room's board and gets that room's alerts.

- **Tier:** Core · **Shows on:** admin
- **Without Home Assistant:** Works, with less. Rooms are made in Homeframe by hand; there are no devices in them to control.
- **Turn it on:** Household → Rooms
- **Better with:**
  - Rooms (Home Assistant areas) (`ha_areas`): Rooms made for you from Home Assistant's areas, with their devices. Missing: Rooms list is empty; screens can still show a board you pick.

### Homeframe on phones (`phone_view`)

Each person signs in on their phone and gets their own home and away boards.

- **Tier:** Core · **Shows on:** phone
- **Without Home Assistant:** Works, with less. Each person gets one board; it does not switch when they leave home.
- **Turn it on:** People → invite a person
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - People (Home Assistant persons) (`ha_people`): Switches between the home and away board as the person comes and goes. Missing: The phone always shows the home board.
  - A reverse proxy for remote access (`reverse_proxy`): Use it away from home. Missing: Works on your home Wi-Fi only.
  - A domain name and HTTPS (`tls_domain`): HTTPS, which phones need for the intercom microphone and offline start-up. Missing: Over plain http the phone can listen to intercom calls but not talk.

### Alerts (`alerts`)

Screens show what needs attention, such as a door left unlocked, the garage open, a leak, smoke or a screen that went offline.

- **Tier:** Core · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Alerts (built-in rules are on from the start)
- **Needs:**
  - Home Assistant (`home_assistant`). Missing: No alerts are raised.
- **Better with:**
  - Home Assistant app on phones (`ha_companion_app`): The same alert on your phone, cleared when someone deals with it on a screen. Missing: Alerts appear on screens only. A phone target that does not exist fails without telling you; the build should check it.
  - Homeframe integration for Home Assistant (`homeframe_integration`): Your own automations can raise and clear alerts, with a camera and buttons. Missing: Only Homeframe's own alert rules run.
  - Blinds, shades and garage doors (`covers`): The "garage left open" alert, with a Close button. Missing: That built-in rule never fires.

### Photos and resting screens (`photos`)

When nobody is using a screen it shows photos, a clock or a calm picture, and TVs get a photo screensaver.

- **Tier:** Core · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Look → Resting screen; Pictures
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - Immich (`immich`): Your own albums and "on this day" memories. Missing: Screens show the bundled sample photos and anything uploaded in Pictures. If Immich is set up but down, TV config and the wall photo list fail today (see gaps).

### Send a photo to a screen (`send_photo`)

Send a photo from your phone to one screen or every screen.

- **Tier:** Core · **Shows on:** phone, wall, tablet, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** People (each person can send from their phone)
- **Needs:** nothing beyond Homeframe and Home Assistant

### Family notes and messages (`notes`)

A short note ("Pick up milk") shown quietly on screens and TVs until it expires.

- **Tier:** Core · **Shows on:** wall, tablet, tv, eink, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Household → Notes
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - Homeframe integration for Home Assistant (`homeframe_integration`): Automations and voice commands can leave notes. Missing: Notes are added in the admin only.

### Screens at night (`night_mode`)

Screens dim at night and bedroom screens go fully dark, waking on a touch.

- **Tier:** Core · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Works, with less. Screens dim and sleep on a clock schedule, not when the house goes to bed.
- **Turn it on:** Household → Bedtime; each screen's Night
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - A bed or sleep sensor (`bed_sensor`): Goes dark when the house is actually asleep, not at a fixed time. Missing: Night follows the clock.
  - A Raspberry Pi behind a screen (`raspberry_pi`): Real backlight off instead of a black picture. Missing: A plain browser screen shows black but stays lit.

### PIN for locks, garage and alarm (`security_pin`)

Unlocking, opening the garage or disarming from a screen asks for a PIN.

- **Tier:** Core · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** your account → PIN; the board's action → Ask for PIN
- **Needs:** nothing beyond Homeframe and Home Assistant

### Backup and restore (`backup`)

Export the whole setup to a file and restore it on a new server.

- **Tier:** Core · **Shows on:** admin
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Backup
- **Needs:** nothing beyond Homeframe and Home Assistant

### Community gallery (`community_gallery`)

Browse boards and themes other people shared, try them in the demo, and install one in a click. Reads one list from the Homeframe website.

- **Tier:** Optional · **Shows on:** admin
- **Without Home Assistant:** Works fully
- **Turn it on:** Design → Gallery
- **Needs:** nothing beyond Homeframe, and a connection to the internet when you open the gallery

### Custom tiles (`custom_tiles`)

Add tiles other people wrote to a board. Each one runs in a sandbox, sees only the things you choose for it and can do only what you approve. Locks, garage doors and alarms are never reachable.

- **Tier:** Optional · **Shows on:** admin, wall, tablet
- **Without Home Assistant:** Needs Home Assistant
- **Beta:** Built and tested in a browser, with the sandbox checked there; not yet run for weeks on real wall screens. If a tile is stopped, slows a screen or shows something it should not, remove it under Design → Custom tiles and tell us on GitHub which tile and which screen it was.
- **Turn it on:** Features → Custom tiles, then Design → Custom tiles. Never switched on by an upgrade or by the setup guide.
- **Needs:**
  - Home Assistant (`home_assistant`). Missing: Custom tiles have nothing to show.

### Raspberry Pi wall screens (`wall_screens`)

A Raspberry Pi behind a monitor or touchscreen becomes a wall screen that turns off, wakes on touch and is managed from the admin.

- **Tier:** Recommended · **Shows on:** wall
- **Without Home Assistant:** Works fully
- **Turn it on:** Screens → Add a screen → Raspberry Pi
- **Needs:**
  - A Raspberry Pi behind a screen (`raspberry_pi`). Missing: Any computer with a browser can still be a plain screen, without screen-off or remote restart.
- **Better with:**
  - MQTT broker (`mqtt_broker`): Each screen appears in Home Assistant with a screen switch, brightness and a touch sensor. Missing: Screens work; Home Assistant cannot see or switch them (the Homeframe integration adds a basic online sensor).
  - Discovery on your network (`host_networking`): Screens find the server again if its address changes. Missing: Screens use the address they were set up with.

### Homeframe tablet app (`tablet_app`)

An Android tablet becomes a screen that turns off, wakes when you walk up or look at it, and looks after its battery.

- **Tier:** Recommended · **Shows on:** tablet
- **Without Home Assistant:** Works fully
- **Beta:** The app itself runs every day on real tablets. Five newer parts are built and unit-tested but have not yet run on a real tablet: waking when it sees a face, the one-pixel shift that guards against burn-in, brightness that follows the room, the motion sensor read from the front camera, and the Bluetooth proxy for Home Assistant. If one of them misbehaves (the screen not waking, or waking when nobody is there), turn that part off on the tablet's page under Screens, and tell us on GitHub which tablet it was.
- **Turn it on:** Screens → Add a screen → Android tablet
- **Needs:**
  - An Android tablet (Android 9 or later) (`android_tablet`). Missing: Older tablets and iPads can open Homeframe in a browser, without screen-off or wake.
  - Developer mode (wireless debugging) (`adb_debugging`). Missing: The installer cannot reach the tablet and says so.
- **Better with:**
  - MQTT broker (`mqtt_broker`): The tablet's screen, battery and motion as Home Assistant entities. Missing: The tablet works; Home Assistant does not see it.

### Tablet battery care (`battery_care`)

Keeps an always-plugged-in tablet between about 40 and 80 percent and warns about heat or a failing battery.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Works, with less. Only on tablets that limit their own charge (Samsung); a smart plug needs Home Assistant.
- **Turn it on:** Screens → the tablet → Battery care
- **Builds on:** `tablet_app`
- **Needs:**
  - The tablet's own charge limit (`builtin_charge_limit`) or a smart plug for the tablet's charger (`smart_plug`): either one keeps it off 100 percent. Missing: the tablet charges to 100 percent, and Battery care says which of the two to set up.
- **House-specific today:** The built-in limit is Samsung-only; other tablets read "Not supported" (status `feature.battery_care`) with the smart-plug alternative.

### Fully Kiosk tablets (older) (`fully_kiosk_tablets`)

Run a tablet with Fully Kiosk Browser instead of the Homeframe app.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Screens → Add a screen → Fully Kiosk tablet
- **Needs:**
  - Fully Kiosk Browser (older tablets) (`fully_kiosk`). Missing: Test connection says Fully did not answer.

### Homeframe on TVs (`tv_app`)

A TV home screen with your apps, the weather, alerts, cameras, photos and the room's buttons, plus a sleep timer and "continue in another room".

- **Tier:** Recommended · **Shows on:** tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Screens → Add a screen → TV
- **Needs:**
  - An Android TV or Google TV box (`android_tv`). Missing: The TV cannot run Homeframe. A Fire TV needs Fire OS 7 or later (installed by hand, untested by us); Vega OS sticks are not supported.
  - Developer mode (wireless debugging) (`adb_debugging`). Missing: The installer says the TV did not answer.
- **Better with:**
  - HDMI-CEC on the TV (`hdmi_cec`): Turning the box off turns the TV off too, and Homeframe knows whether the TV is on. Missing: Only the box sleeps; the TV stays on.
  - Homeframe integration for Home Assistant (`homeframe_integration`): An activity sensor per TV ("playing", "paused"), so automations can dim the lights when a film starts. Missing: Automations can still listen for the homeframe_tv_activity event.

### TV one-press buttons (`tv_buttons`)

Buttons on the TV home screen for the room's lights, a 10-minute timer, lock up, close the garage, Goodnight and your own scenes.

- **Tier:** Optional · **Shows on:** tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Screens → the TV → Buttons
- **Builds on:** `tv_app`
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - Timers and helpers in Home Assistant (`ha_helpers`): The timer, "pets fed" and Goodnight countdown buttons. Missing: The button is hidden, or says "This TV has no timer set".
  - Your own Home Assistant scripts (`ha_hook_scripts`): Your own script runs every button instead of the built-ins. Missing: The built-in buttons run.

### TV remote on tablets and phones (`tv_remote`)

Control the room's TV from a tablet or phone, and open its apps.

- **Tier:** Optional · **Shows on:** tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** on by default for rooms with a Homeframe TV
- **Builds on:** `tv_app`
- **Needs:**
  - Developer mode (wireless debugging) (`adb_debugging`). Missing: The remote says the TV's address is not known yet.

### E-ink displays (`eink_displays`)

A battery e-ink display shows the day (weather, calendar, who is home, open doors, the note) and refreshes a few times an hour.

- **Tier:** Optional · **Shows on:** eink
- **Without Home Assistant:** Works fully
- **Beta:** Homeframe draws the pictures and speaks both ways of connecting a display, TRMNL's bring-your-own-server and ESPHome. The ESPHome way is verified on a Seeed reTerminal E1001 over a month of daily use, battery-aware refresh included. TRMNL's bring-your-own-server way is tested against its protocol but has not yet run on a real display. If a display shows an error or a blank picture, tell us on GitHub which display and firmware it is.
- **Turn it on:** Screens → Add a screen → E-ink
- **Needs:**
  - An e-ink display (TRMNL or ESPHome) (`eink_device`). Missing: Nothing to set up.
- **Better with:**
  - ESPHome (`esphome`): Flash an ESPHome board with the configuration Homeframe writes for it. Missing: TRMNL displays need no ESPHome.

### Small ESP32 touchscreens (`esp_touchscreens`)

A cheap ESP32 touchscreen becomes a room remote (the time, the weather, the alert of the moment, and the room's lights, scenes, thermostat and play/pause) from an ESPHome configuration Homeframe writes.

- **Tier:** Optional · **Shows on:** touch
- **Without Home Assistant:** Works, with less. The screen shows the time, the date, the weather and the alert of the moment, with no buttons: an ESPHome device can only press things through Home Assistant.
- **Beta:** Homeframe writes the ESPHome configuration, and ESPHome's own checker and compiler accept it for both boards, but it has not yet run on a real board: the project does not own one. If you install it, tell us on GitHub which board it is and what the screen did.
- **Turn it on:** Screens → Add a screen → Small touchscreen
- **Needs:**
  - A small ESP32 touchscreen (`esp_touch_panel`). Missing: Nothing to set up.
- **Better with:**
  - ESPHome (`esphome`): Install the configuration Homeframe writes, and let the screen's buttons act in Home Assistant. Missing: The screen shows the time, the weather and alerts, with no buttons.

### Frames (photo-only screens) (`frames`)

A screen with nothing to touch (an old monitor, a TV, a lobby display) shows your photos full screen, with an optional clock, weather, next event and caption in one corner.

- **Tier:** Optional · **Shows on:** wall, tablet
- **Without Home Assistant:** Works fully
- **Beta:** A Frame is built on the same pairing, agent and photo library as every other screen and is tested in a browser, but has not yet run for weeks on a real monitor or TV. If a Frame stutters, shows bars or stays dark, tell us on GitHub which device and browser it is.
- **Turn it on:** Screens → Add a screen → A Frame; or a screen's page → Frame
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - Immich (`immich`): Your Immich albums, favorites or a person's photos, and captions with when and where each was taken. Missing: A Frame shows uploaded albums, a shared iCloud album and the built-in pictures, without captions.
  - A Raspberry Pi behind a screen (`raspberry_pi`): The display really powers down at night and when the room is empty. Missing: In a plain browser the Frame goes black at night and dims by drawing over the photos.

### Kids' drawings among the photos (`kids_drawings`)

An album of a child's drawings, photographed or scanned, comes up among the photos on the screens that show it, each one whole, with the child's name and the month ("Mia · March 2024").

- **Tier:** Optional · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Works fully
- **Beta:** Built and covered by tests, but not yet lived with: no real wall, Frame or TV has shown a child's drawings for weeks. If a drawing is cropped, comes up too often or too seldom, or its line reads wrong, tell us on GitHub which screen it was.
- **Turn it on:** Design → Pictures → an album → Drawings by; then check the album where photos are chosen
- **Needs:** nothing beyond Homeframe and Home Assistant
- **Better with:**
  - Immich (`immich`): An Immich album of drawings is followed as it grows, and each drawing says the month it was photographed. Missing: Upload the drawings to an album in Pictures; each says the month it was added.

### Screens in Home Assistant (`screens_in_home_assistant`)

Each screen appears in Home Assistant, so automations can turn it off, change brightness or wake it.

- **Tier:** Recommended · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Settings → Connections → MQTT broker, or the Homeframe integration
- **Needs:**
  - MQTT broker (`mqtt_broker`) or Homeframe integration for Home Assistant (`homeframe_integration`). Missing: Home Assistant does not see the screens.

### Weather (`weather`)

The weather now and the forecast on screens, TVs and e-ink.

- **Tier:** Recommended · **Shows on:** wall, tablet, tv, phone, eink
- **Without Home Assistant:** Works fully
- **Turn it on:** Look → Weather (picks your weather entity)
- **Needs:**
  - Open-Meteo weather (`open_meteo`), a national weather service or OpenWeatherMap (`weather_services`), or a weather service in Home Assistant (`ha_weather`). Missing: The weather tile and lines are left out. A forecast that fails keeps the last good one.

### Calendar (`calendar`)

Today's and the week's events from your calendars, on screens and phones.

- **Tier:** Recommended · **Shows on:** wall, tablet, phone, eink, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Boards → Calendar tile; People → each person's calendars
- **Needs:**
  - Calendars in Home Assistant (`ha_calendar`), calendar links (`calendar_links`), or calendars by signing in to Google or Microsoft 365 (`calendar_accounts`). Missing: The calendar tile says "No calendars selected".
- **House-specific today:** The window prefers calendars whose id starts with calendar.family.

### Add and edit events on a screen (`calendar_editing`)

Add, move or delete calendar events from a wall screen or phone.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → the board → Allow calendar edits
- **Builds on:** `calendar`
- **Needs:**
  - Calendars in Home Assistant (`ha_calendar`). Missing: Read-only calendars show events without the edit buttons.

### Calendar on your phone (`calendar_feed`)

The household's calendar in your phone's own calendar app, by a private read-only link: one for the whole household, or one for each person.

- **Tier:** Optional · **Shows on:** phone, admin
- **Without Home Assistant:** Works fully
- **Turn it on:** People → Calendar on your phone → Calendar links, then Make a link. Never switched on by an upgrade or by the setup guide.
- **Builds on:** `calendar`
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - Calendars in Home Assistant (`ha_calendar`), calendar links (`calendar_links`), or calendars by signing in to Google or Microsoft 365 (`calendar_accounts`): The events on your calendars. Missing: The link has only chores, shifts and planned dinners on it.
  - A domain name and HTTPS (`tls_domain`): Phones away from home, and Google Calendar, can read the link. Missing: The link works on your home network only.

### Shopping and to-do lists (`todo_lists`)

The shopping list on the kitchen screen, with check-off and add, grouped by aisle once a meal's ingredients go on it.

- **Tier:** Recommended · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Boards → To-do tile
- **Needs:**
  - Homeframe's own lists (`homeframe_lists`) or to-do and shopping lists in Home Assistant (`ha_todo`). Missing: The menu leaves Shopping list out.

### Morning brief (`morning_brief`)

Each person's morning on the screen in the room they are in, with the weather, their first events, when to leave and how they slept.

- **Tier:** Recommended · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Works, with less. The weather, events, countdowns and notes, for the whole house; no leave-by or sleep.
- **Turn it on:** Household → Morning brief; People → each person's brief
- **Builds on:** `weather`, `calendar`
- **Better with:**
  - Home Assistant (`home_assistant`): Leave-by times, how people slept, and the brief of whoever is in the room. Missing: The brief has the weather, events, countdowns and notes, for the whole house.
  - Calendars in Home Assistant (`ha_calendar`): The person's first events. Missing: The events line is left out.
  - A weather service in Home Assistant (`ha_weather`): Weather now, high, low and rain. Missing: The weather line is left out.
  - A travel-time sensor (`travel_time`): "Leave by" for the first event with a place. Missing: No leave-by line.
  - A sleep-duration sensor (`sleep_duration_sensor`): How the person slept. Missing: No sleep line.
  - Bermuda (Bluetooth room presence) (`bermuda`): The brief of whoever is in the room, instead of the whole house's. Missing: Screens show the house's brief.
  - Frigate face recognition (`frigate_face_recognition`): A tablet that recognizes your face shows only your brief. Missing: The brief covers everyone in the room.
- **House-specific today:** Today a separate spoken brief and a "good morning" voice command live in the house's own Home Assistant YAML; the admin plan (§16.1) moves them into Homeframe.

### Trip countdown (`trips`)

"Lisbon in 4 days" on screens and in the brief, from a travel calendar.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, phone, eink
- **Without Home Assistant:** Works fully
- **Turn it on:** Look → Trips (pick travel calendars)
- **Needs:**
  - Calendars in Home Assistant (`ha_calendar`), calendar links (`calendar_links`), or calendars by signing in (`calendar_accounts`). Missing: No trip line.

### Countdowns (`countdowns`)

Birthdays, holidays and big days you type in, counted down on the screens ("Mia's birthday in 4 days").

- **Tier:** Recommended · **Shows on:** wall, tablet, phone, tv
- **Without Home Assistant:** Works fully
- **Beta:** Built and unit-tested; not yet run on a real screen. Birthdays, trips and other dates you type in, counted down on the screens' glance and in the morning brief. Report anything odd on GitHub.
- **Turn it on:** Household → Countdowns
- **Needs:** nothing beyond Homeframe

### Trash day (`trash_day`)

Pick the weekday the trash goes out, with recycling every week or every other week; the screens say so the evening before and on the day. Off until you pick a day.

- **Tier:** Optional · **Shows on:** wall, tablet
- **Without Home Assistant:** Works fully
- **Beta:** Built and unit-tested; not yet run on a real screen for weeks. The screens say when the trash goes out, from the evening before and on the day, with recycling every week or every other week. A holiday that moves the pickup is not known yet. Report anything odd on GitHub.
- **Turn it on:** Household → Countdowns → Trash day
- **Needs:** nothing beyond Homeframe

### Commute and leave-by (`commute`)

How long the drive takes now, on a tile and in the brief.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → Commute tile
- **Needs:**
  - A travel-time sensor (`travel_time`). Missing: The tile says "Add a travel-time sensor in Home Assistant".

### Car on the screens (`car`)

The car's battery, range, charging and lock on screens and the TV.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → Car tile; Screens → the TV → Car
- **Needs:**
  - A car integration (`car_integration`). Missing: No car tile.

### Blinds and garage (`blinds`)

Open and close blinds, shades and the garage door from a screen, with safe limits for each.

- **Tier:** Optional · **Shows on:** wall, tablet, phone, tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** on when the room has blinds; limits under Household → Blinds
- **Needs:**
  - Blinds, shades and garage doors (`covers`). Missing: No blinds tile.
- **House-specific today:** A cover with "garage" in its id is only a suggestion for the TV's garage role now; the TV still never opens one, as a safety net.

### Heating and cooling (`thermostat`)

See and set the temperature from a screen.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → Climate tile
- **Needs:**
  - A thermostat (`climate`). Missing: No climate tile.
- **Heat/cool:** a thermostat holding a range (heat/cool, Ecobee's Auto) shows both ends; the tile's caption picks which end −/+ and the ring move, the sheets have a step for each, and TVs move both together. One `climate.set_temperature` carries `target_temp_low` and `target_temp_high`.

### Robot vacuum (`vacuum`)

Start, pause and send the vacuum home from a screen.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → add the vacuum
- **Needs:**
  - A robot vacuum (`vacuum_integration`). Missing: No vacuum tile.

### Energy use (`energy`)

Today's electricity use and cost on a screen.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → Energy tile
- **Needs:**
  - Energy in Home Assistant (`ha_energy`). Missing: The tile says "Energy data unavailable".

### Rules (`rules`)

Make screens react, for example wake the screen when someone walks in or switch the board when someone is home.

- **Tier:** Recommended · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Rules
- **Needs:**
  - Home Assistant (`home_assistant`). Missing: Rules do not run.
- **Better with:**
  - Room presence sensors (mmWave) (`mmwave`): "When someone is in the room" rules that work while people sit still. Missing: Rules use motion sensors and home/away only.

### Guest board (`guest_board`)

Anyone on your home Wi-Fi can open a simple board without an account.

- **Tier:** Optional · **Shows on:** phone, tablet
- **Without Home Assistant:** Works, with less. The guest board shows the clock, weather and photos, with no controls.
- **Turn it on:** Household → Guests
- **Needs:**
  - Your home network (`trusted_network`). Missing: Nobody gets in without an account.

### Where is everyone (`room_presence`)

Homeframe works out which room each person is in, so screens greet the right person and alerts reach you where you are.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, phone, admin
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Household → Where is everyone; People → each person's watch or phone
- **Needs:**
  - Bermuda (Bluetooth room presence) (`bermuda`) or A bed or sleep sensor (`bed_sensor`). Missing: A person with nothing set is left out without a word; the build should say why.
- **Better with:**
  - Bluetooth proxies (`ble_proxies`): Bermuda can tell rooms apart. Missing: Bermuda places everyone near the one receiver it has.
  - Room presence sensors (mmWave) (`mmwave`): Confirms a person really is in the room, so the room does not bounce. Missing: Placement rests on Bluetooth alone and changes more often.
  - Frigate face recognition (`frigate_face_recognition`): A recognized face puts a person in that camera's room. Missing: No face lane.
  - MQTT broker (`mqtt_broker`): Each person's room as a Home Assistant sensor, for your automations. Missing: Rooms are used inside Homeframe only. The admin says "MQTT is not connected".

### Sleep and occupancy (`sleep_detection`)

Knows when a room is occupied and when the people in it are asleep, so screens go dark, calls wait and the brief knows how you slept.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, admin
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Household → Rooms → the room → Sleep
- **Needs:**
  - A bed or sleep sensor (`bed_sensor`) or Room presence sensors (mmWave) (`mmwave`). Missing: The room has no sleep state.
- **Better with:**
  - Frigate (`frigate`): Notices someone leaving the room on a camera. Missing: Uses the room's sensors only.
  - MQTT broker (`mqtt_broker`): Occupancy and sleep as Home Assistant sensors, for your automations. Missing: Homeframe uses the state itself (screens, intercom, where is everyone), but no Home Assistant sensors appear, and nothing says why.

### People and pets seen by a tablet (`tablet_presence`)

A Homeframe tablet counts people and dogs in front of it, on the tablet itself, and tells Home Assistant.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Needs Home Assistant
- **Beta:** Counting people and dogs on the tablet is built and unit-tested, but has not yet run on a real tablet. Expect the counts to be rough at first, especially in a dim room. Tell us on GitHub how close they are, with the tablet's model.
- **Turn it on:** Screens → the tablet → Presence
- **Builds on:** `tablet_app`
- **Needs:**
  - MQTT broker (`mqtt_broker`). Missing: Counts are used by Homeframe only.

### Cameras on screens (`cameras`)

Live cameras on screens, tablets, phones and TVs.

- **Tier:** Optional · **Shows on:** wall, tablet, phone, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Connections → Frigate
- **Needs:**
  - Frigate (`frigate`). Missing: The camera tile says "Camera not found" today; it should say Frigate is not connected (see gaps).
- **Better with:**
  - go2rtc (live camera streams) (`go2rtc`): Smooth live video instead of still pictures. Missing: Screens show snapshots or a slow picture.

### Camera popups (`camera_popups`)

When a person or a package is at a camera, it pops up on the screens and TVs in rooms where someone is.

- **Tier:** Optional · **Shows on:** wall, tablet, tv, phone
- **Without Home Assistant:** Works, with less. Popups from Frigate work; the room checks that use occupancy sensors do not.
- **Turn it on:** Rules → "Person at a camera"
- **Builds on:** `cameras`
- **Needs:**
  - Frigate (`frigate`). Missing: The rule cannot be created.
  - Frigate events over MQTT (`frigate_events_mqtt`). Missing: The rule saves and its Test works, but it never fires. Nothing says MQTT is missing (see gaps).
  - MQTT broker (`mqtt_broker`). Missing: The rule never fires.
- **Better with:**
  - Room presence sensors (mmWave) (`mmwave`): Shows the popup only in rooms where someone is. Missing: Uses screens that are on and people who are home.
  - LLM Vision (`llm_vision`): An AI check that someone is really there before interrupting anyone. Missing: Falls back to Frigate's stricter score; the reason shows in the rule's history.
  - Frigate face recognition (`frigate_face_recognition`): Skips people who live here. Missing: Every person triggers the popup.
  - Frigate+ models (`frigate_plus`): Packages and fewer false alarms. Missing: Package rules need a model that reports packages.
  - Home Assistant app on phones (`ha_companion_app`): A phone notification with the picture. Missing: Screens only. A wrong phone target fails quietly.
  - Your own Home Assistant scripts (`ha_hook_scripts`): A spoken announcement from your own script. Missing: No announcement.

### Show a camera from an automation (`doorbell_from_automations`)

Your doorbell or any automation can put a camera on chosen screens and TVs.

- **Tier:** Optional · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Install the Homeframe integration in Home Assistant
- **Builds on:** `cameras`
- **Needs:**
  - Homeframe integration for Home Assistant (`homeframe_integration`). Missing: The action is not available in Home Assistant.
  - Frigate (`frigate`). Missing: The popup cannot show a picture.

### Greeting by name (`greeting_by_name`)

A screen with a camera facing it says "Hello" to the person looking, with their next event, and shows their view for ten minutes.

- **Tier:** Optional · **Shows on:** tablet, wall
- **Without Home Assistant:** Works, with less. The greeting works; showing that person's own brief needs Home Assistant.
- **Turn it on:** Screens → the screen → Who's looking; People → face name
- **Needs:**
  - Frigate face recognition (`frigate_face_recognition`). Missing: Nothing happens and nothing says why (see gaps).
  - Frigate events over MQTT (`frigate_events_mqtt`). Missing: Nothing happens.
- **Better with:**
  - go2rtc (live camera streams) (`go2rtc`): A Homeframe tablet's own front camera can be the face camera. Missing: Needs another camera facing the screen.

### Tablet as a security camera (`tablet_camera`)

A Homeframe tablet's front camera streams to Frigate, always or only when nobody is home.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Works fully
- **Evidence (stable since 2026-11-30):** streaming runs every day on a real tablet (Samsung Tab A11). "Only when nobody is home" was checked against Home Assistant's person history and the tablet's own camera events through seven away windows over four days: on within 8–32 s of the house emptying, off within 3–16 s of someone coming home, and never on while anyone was home. When the tablet stops hearing the server it stops streaming within 3 minutes: unknown is never empty.
- **Turn it on:** Screens → the tablet → Camera
- **Builds on:** `tablet_app`
- **Needs:**
  - go2rtc (live camera streams) (`go2rtc`). Missing: The camera stays off and the tablet shows the reason.
  - Frigate (`frigate`). Missing: The stream exists but nothing records it.
- **Better with:**
  - People (Home Assistant persons) (`ha_people`): "Only when nobody is home" mode. Missing: Unknown presence keeps the camera off.

### Wall screen as a security camera (`wall_camera`)

A Raspberry Pi or mini PC screen's USB camera streams to Frigate, always or only when nobody is home, with a green dot on the screen while it does.

- **Tier:** Optional · **Shows on:** wall
- **Without Home Assistant:** Works fully
- **Beta:** The stream ran on one real mini PC with a USB camera and showed up in Frigate, but has not yet run for weeks, or on a Raspberry Pi. If the stream stops, stutters or slows the screen down, tell us on GitHub which screen and camera it is.
- **Turn it on:** Screens → the screen → Security camera
- **Builds on:** `wall_screens`
- **Needs:**
  - go2rtc (live camera streams) (`go2rtc`). Missing: The camera stays off and the screen's page says why.
  - Frigate (`frigate`). Missing: The stream exists but nothing records it.
- **Better with:**
  - People (Home Assistant persons) (`ha_people`): "Only when nobody is home" mode. Missing: Unknown presence keeps the camera off.

### Intercom (`intercom`)

Call another room from a tablet or phone; on a voice speaker the message plays and you can reply.

- **Tier:** Optional · **Shows on:** tablet, phone, speaker
- **Without Home Assistant:** Works fully
- **Turn it on:** Screens → the tablet → Intercom
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - An Android tablet (Android 9 or later) (`android_tablet`): Live two-way calls between tablets. Missing: Only phones can call. Pi wall screens and TVs cannot take part.
  - A domain name and HTTPS (`tls_domain`): Talking from a phone. Missing: A phone can listen but not talk.
  - Voice assistant speakers (`assist_satellite`): Messages on voice speakers, walkie-talkie style. Missing: Speakers are not listed.
  - An address speakers can reach (`speaker_address`): Speakers can fetch the recorded message. Missing: Calling a speaker fails with "No address a speaker can fetch from".
  - A bed or sleep sensor (`bed_sensor`): Calls wait while a room is asleep, unless urgent. Missing: Every call rings.
- **House-specific today:** Starting a call by voice depends on a Home Assistant package that lives in one house's configuration, not in this repository.

### Wake-up alarms and sleep sounds (`alarms`)

Alarm clocks that ring on the bedroom screen, fade the lights up and open the blinds, plus sleep sounds at night.

- **Tier:** Recommended · **Shows on:** tablet, wall, phone, speaker
- **Without Home Assistant:** Works, with less. Alarms ring on the screens; they cannot turn on lights or speakers.
- **Turn it on:** Household → Alarms
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - Speakers in Home Assistant (`media_players`): The alarm rings on a speaker too. Missing: Rings on screens only.
  - An address speakers can reach (`speaker_address`): Speakers can fetch the alarm sound. Missing: Speakers are skipped without a word today (see gaps).
  - Blinds, shades and garage doors (`covers`): Opens the blinds as you wake. Missing: Blinds stay put.
  - People (Home Assistant persons) (`ha_people`): Skips the alarm when its person is away. Missing: The alarm rings whether or not anyone is home.
  - MQTT broker (`mqtt_broker`): Next alarm and sleep-sound controls as Home Assistant entities. Missing: Alarms work inside Homeframe only.
- **House-specific today:** The voice-alarm bridge mirrors one household's helper names.

### Announcements from automations (`announcements`)

An automation puts a big message on every screen, with a chime on the TVs ("Dinner is ready").

- **Tier:** Optional · **Shows on:** wall, tablet, tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Install the Homeframe integration in Home Assistant
- **Needs:**
  - Homeframe integration for Home Assistant (`homeframe_integration`). Missing: The action is not available in Home Assistant.

### Music on screens (`music`)

Search your music, play it on a room's speaker and see what is playing.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Connections → Music Assistant
- **Needs:**
  - Music Assistant (`music_assistant`). Missing: The music search is hidden.

### Whole-home music (`music_mode`)

One queue playing in any set of rooms, with each room's volume, and TVs that play along where there is no speaker.

- **Tier:** Optional · **Shows on:** wall, tablet, phone, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Household → Music (rooms, speakers, volumes)
- **Builds on:** `music`
- **Needs:**
  - Music Assistant (`music_assistant`). Missing: Music mode is unavailable.
- **Better with:**
  - Music Assistant in Home Assistant (`ha_music_assistant`): Finds each speaker's room for you. Missing: Pick each room's speaker by hand.
  - Sonos (`sonos`): Reliable grouping of Sonos speakers. Missing: Grouping goes through Music Assistant only.
  - A universal remote hub (Harmony or similar) (`universal_remote`): Turns a room's whole TV setup on for TV audio. Missing: The TV box is woken over the network instead.

### Music that follows you (`music_follow`)

Music that moves with one person from room to room: the speaker in the room they walk into joins, the one they left fades out. Off until you turn it on here, and then only for a session where somebody taps Follow.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Beta:** The moves, the waits and the rooms it stays out of are unit-tested against made-up presence and speakers, but it has not yet followed a real person around a real house. Expect it to be slow to notice a move (it waits for "Where is everyone" to be sure) and tell us on GitHub if the music moved when it should not have, was too loud in a room, or did not come along.
- **Turn it on:** Household → Music → Follow me (rooms it stays out of, volume caps, night hours); then on a screen: Music mode → Follow. Never switched on by an upgrade or by the setup guide.
- **Builds on:** `music_mode`, `room_presence`
- **Needs:**
  - Music Assistant (`music_assistant`). Missing: There is no music to follow anyone.
  - Bermuda (Bluetooth room presence) (`bermuda`). Missing: Nobody can be followed, and music mode says so.
- **Better with:**
  - A bed or sleep sensor (`bed_sensor`): Stays out of a room where somebody is in bed or asleep. Missing: Bedrooms are only kept out of by the night hours.

### A screen's sound in other rooms (`screen_sound`)

Whatever a wall screen is playing out loud (a film, a video, a live show) also plays on the speakers of the rooms you pick, while the picture stays on the screen. The rooms play in step with each other, a second or two behind the picture. Off until you turn it on here, and then only while somebody has started it.

- **Tier:** Optional · **Shows on:** wall
- **Without Home Assistant:** Needs Home Assistant
- **Beta:** The stream was measured in a lab with no speakers, and the rooms, the rules and the stopping are unit-tested against made-up speakers, but it has not yet played on a real speaker in a real house. Expect the other rooms to run a second or two behind the picture, and tell us on GitHub if rooms drift apart from each other, the sound drops out, or the screen stays silent after you stop.
- **Turn it on:** Screens → the screen → Sound in other rooms (which speakers play in the screen's own room); then on the screen: while something plays, Play this sound in rooms. Never switched on by an upgrade or by the setup guide.
- **Builds on:** `music_mode`, `wall_screens`
- **Needs:**
  - Music Assistant (`music_assistant`). Missing: There are no rooms to play the screen's sound in.
- **Better with:**
  - Sonos (`sonos`): Reliable grouping of Sonos speakers, so the rooms stay in step. Missing: Grouping goes through Music Assistant only.

### Music on the TV and "move it here" (`tv_music`)

The TV's music card shows what is playing, adds or removes this room's speaker, and moves the music to this room.

- **Tier:** Optional · **Shows on:** tv
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Screens → the TV → Speakers on the music card
- **Builds on:** `tv_app`
- **Needs:**
  - Music Assistant in Home Assistant (`ha_music_assistant`). Missing: The TV's music library is left out; the card shows only what a speaker is playing.
  - Speakers in Home Assistant (`media_players`). Missing: The card says "This TV has no speaker set".
- **House-specific today:** Music that follows you between rooms by itself is planned, not built; "move it here" is a button.

### Seasonal rows on TVs (`seasons`)

"For Halloween" and "Christmas films" rows on the TVs, from your Plex library, while the season is on.

- **Tier:** Optional · **Shows on:** tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Screens → Seasons (Plex address and token)
- **Builds on:** `tv_app`
- **Needs:**
  - Plex Media Server (`plex`). Missing: No seasonal rows. A failed scan keeps the last good list.
- **Better with:**
  - Seerr / Overseerr / Jellyseerr (`overseerr`): Classics you do not have appear as tiles you can request. Missing: The row shows only what is in Plex.
- **House-specific today:** Thanksgiving and Independence Day are offered only in the US (the seasons' region, else Home Assistant's country); the other built-ins' dates are defaults to move.

### Plex rows on TVs (`plex_rows`)

New, Continue watching, This week, Watchlist and Leaving soon from Plex on the TV home screen.

- **Tier:** Optional · **Shows on:** tv
- **Without Home Assistant:** Works fully
- **Turn it on:** Screens → the TV → Plex row (Plex itself: Connections → Plex)
- **Builds on:** `tv_app`
- **Needs:**
  - Plex Media Server (`plex`). Missing: The rows stay empty. Off by default.
- **Better with:**
  - Seerr / Overseerr / Jellyseerr (`overseerr`): A Downloading tab with what Overseerr is fetching. Missing: No Downloading tab.
  - A Plex rows publisher (`plex_publisher`): Your own publisher's lists instead of Homeframe's. Missing: Homeframe builds the rows.
  - Your own Home Assistant scripts (`ha_hook_scripts`): Your own Plex search and Plex action scripts instead of Homeframe's. Missing: Homeframe answers the TV's Plex search and Mark watched / Hide itself.

### Requests and Coming soon (`requests`)

Request a film from the TV or a screen, and see what is on its way.

- **Tier:** Optional · **Shows on:** tv, wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Connections → Overseerr; the TV → Coming soon
- **Needs:**
  - Seerr / Overseerr / Jellyseerr (`overseerr`). Missing: No request tiles and no Coming soon tab.

### Watch on TV (`watch_on_tv`)

Pick a film on a tablet and it starts on the room's TV, turning the TV on first.

- **Tier:** Optional · **Shows on:** tablet, wall, phone, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** on for rooms with a Homeframe TV; other TVs under Advanced
- **Needs:**
  - Plex Media Server (`plex`). Missing: The first step says "Plex is not set up on this server".
- **Better with:**
  - Developer mode (wireless debugging) (`adb_debugging`): Wakes a Homeframe TV. Missing: The TV must already be on.
  - A universal remote hub (Harmony or similar) (`universal_remote`): Turns the whole TV setup on. Missing: Only the box is woken.
  - Plex in Home Assistant (`ha_plex`): TVs without the Homeframe app. Missing: Only Homeframe TVs.
- **House-specific today:** Other TVs than Homeframe's cannot yet be set up in the admin; library names come from Plex when a room names none.

### Media center tile (`media_center`)

Recently added films and shows, with search and requests, on a screen.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Boards → Media center tile
- **Needs:**
  - Plex in Home Assistant (`ha_plex`). Missing: The tile has nothing to show.
- **Better with:**
  - Seerr / Overseerr / Jellyseerr (`overseerr`): Search and request. Missing: Search is hidden.

### Chores and rewards (`chores`)

Chores and routines for each person, with points that an adult approves, a goal to save for, streaks, chores that take turns, chores for anyone to claim, and optional allowance wallets that points can be traded into, at a wall with a grown-up's PIN.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Household → Chores
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - People (Home Assistant persons) (`ha_people`): Grown-ups come from Home Assistant's people. Missing: Add people in Homeframe.
  - MQTT broker (`mqtt_broker`): Points and chores due as Home Assistant sensors. Missing: Chores work inside Homeframe only.

### Pets and Pets fed (`pets_fed`)

Pets are kept with the household's people, with their meal times; a Pets fed tile on a board says whether they have eaten, when and by whom, and a tap marks them fed. Off until you add a pet.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Beta:** Built and unit-tested; not yet run on a real wall screen. Pets kept under People with their meal times, and a Pets fed tile for a room's board: tap it when you feed them, and it says when and by whom until the next meal. Report anything odd on GitHub.
- **Turn it on:** People → Pets
- **Needs:** nothing beyond Homeframe

### Kids' profiles (`kids`)

Children get their own chores and points without a Home Assistant account; they tap their photo, and an adult approves with a PIN.

- **Tier:** Optional · **Shows on:** wall, tablet
- **Without Home Assistant:** Works fully
- **Turn it on:** Household → Chores → Add a child
- **Builds on:** `chores`
- **Needs:** nothing beyond Homeframe

### OK-to-wake clock (`ok_to_wake`)

A screen in a child's room shows a moon until the wake time, then a sun, so a child who cannot read a clock knows when it is OK to get up.

- **Tier:** Optional · **Shows on:** wall, tablet
- **Without Home Assistant:** Works, with less. The clock shows on the screen by its times. No light follows it, and it cannot start early from a sleep signal.
- **Beta:** The clock's stages, its settings and its pictures are unit-tested and drawn in a browser, but it has not yet run night after night on a real screen in a child's room. If the picture turns at the wrong time, is too bright, or a light does not follow, tell us on GitHub which screen it is.
- **Turn it on:** a screen's page → Night and resting → OK-to-wake clock; or People → a child → OK-to-wake clock
- **Builds on:** `night_mode`
- **Needs:** nothing beyond Homeframe
- **Better with:**
  - Home Assistant (`home_assistant`): A light that changes color with the pictures. Missing: The clock shows on the screen only.
  - A bed or sleep sensor (`bed_sensor`): The moon as soon as the room is asleep, before its set time. Missing: The moon comes up at its set time.


### Inbox approvals on wall screens (`inbox_wall`)

A wall screen's menu lists what the household inbox proposed and nobody has decided yet; an adult taps the ones they mean, edits one first if need be, and approves or declines them with their PIN. Off until you check it under Inbox settings.

- **Tier:** Optional · **Shows on:** wall, tablet
- **Without Home Assistant:** Works fully
- **Beta:** Built and covered by tests, but not yet used on a real wall screen in a real house. If the list is hard to read from where you stand, the keypad misses a press, or something was added that you did not choose, tell us on GitHub which screen it was.
- **Turn it on:** Household → Inbox → Inbox settings → Approve on wall screens
- **Needs:** nothing beyond Homeframe

### Meal plan (`meal_plan`)

The week's meals on the screens and phones, tonight's dinner on the glance, and the ingredients reviewed and sent to your shopping list by aisle.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Connections → Mealie
- **Needs:**
  - Mealie (`mealie`). Missing: Meals says "Connect Mealie in the admin".
- **Better with:**
  - To-do and shopping lists in Home Assistant (`ha_todo`): Send the week's ingredients to your Home Assistant shopping list. Missing: A missing list returns Home Assistant's own error today (see gaps).

### Recipes and cook mode (`recipes`)

Look up a recipe on the kitchen screen, cook step by step with timers, and add its ingredients to the shopping list.

- **Tier:** Optional · **Shows on:** wall, tablet, phone
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Connections → Mealie
- **Needs:**
  - Mealie (`mealie`). Missing: Recipes says "Mealie is not configured".
- **Better with:**
  - Your own Home Assistant scripts (`ha_hook_scripts`): Announce a finished timer on your speakers. Missing: The screen chimes and shows an alert.

### Search by voice (`voice_search`)

Press the microphone on a TV or screen and the room's voice speaker listens for what to search.

- **Tier:** Optional · **Shows on:** tv, wall, tablet, phone
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** on when the room has a voice speaker
- **Needs:**
  - Voice assistant speakers (`assist_satellite`). Missing: The microphone button is hidden.
- **Better with:**
  - Speech recognition and voice (Wyoming) (`voice_pipeline`): Stops listening as soon as you finish speaking. Missing: The speaker decides when you have finished.
  - An address speakers can reach (`speaker_address`): Homeframe's own chime before listening. Missing: Uses Home Assistant's chime.

### Tablet as a voice assistant (`tablet_voice`)

A Homeframe tablet listens for a wake word and works as a Home Assistant voice speaker in its room.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Needs Home Assistant
- **Evidence (stable since 2026-11-30):** a bedside Samsung Tab A11, found by Home Assistant through ESPHome, heard its wake word thirteen times over four nights; ten of those went through Assist to a spoken reply, three ended without a request. How far away it hears you still depends on the tablet's microphone: if it misses you, try the other wake word, and tell us on GitHub with the tablet's model.
- **Turn it on:** Screens → the tablet → Voice
- **Builds on:** `tablet_app`
- **Needs:**
  - ESPHome (`esphome`). Missing: Home Assistant does not find the tablet.
  - Speech recognition and voice (Wyoming) (`voice_pipeline`). Missing: The wake word works but nothing understands the request.

### Tablet as a speaker (`tablet_speaker`)

A Homeframe tablet plays Music Assistant's music in sync with the house's other speakers, and dips it under chimes and messages.

- **Tier:** Optional · **Shows on:** tablet
- **Without Home Assistant:** Works fully
- **Beta:** Music played in sync on one real tablet against Music Assistant, but it has not yet run for weeks in a home, or on other tablets. If the music drops out, drifts from the other speakers or does not come back after a chime, turn the speaker off on the tablet's page under Screens, and tell us on GitHub which tablet it is.
- **Turn it on:** Screens → the tablet → Speaker
- **Builds on:** `tablet_app`
- **Needs:**
  - Music Assistant (`music_assistant`). Missing: The tablet keeps looking for Music Assistant and plays nothing.
- **Better with:**
  - ESPHome (`esphome`): A media player in Home Assistant, for announcements and chimes on the tablet. Missing: Music still plays; Home Assistant has no media player for the tablet.

### Your own scripts (`your_own_scripts`)

Swap Homeframe's built-in behavior for your own Home Assistant scripts, one hook at a time.

- **Tier:** Optional · **Shows on:** admin
- **Without Home Assistant:** Needs Home Assistant
- **Turn it on:** Settings → Connections → Home Assistant → Your own scripts
- **Needs:**
  - Your own Home Assistant scripts (`ha_hook_scripts`). Missing: Homeframe uses its built-in behavior.

### AI assistants (`ai_assistants`)

Let an AI assistant that speaks MCP show messages, switch boards and keep the lists, with its own key, the scopes you give it and every change in the audit trail. Locks, garage doors and alarms are never reachable.

- **Tier:** Optional · **Shows on:** admin, wall, tablet, tv
- **Without Home Assistant:** Works fully
- **Beta:** Built and tested with an MCP client library; not yet run with a real assistant (Claude, ChatGPT and others) on a real house. If an assistant cannot connect or does something you did not ask, revoke its key under Settings → API and assistants and tell us on GitHub which assistant it was.
- **Turn it on:** Features → AI assistants, then a key under Settings → API and assistants. Never switched on by an upgrade or by the setup guide.
- **Needs:** nothing beyond Homeframe

### YouTube on wall screens (`youtube_wall`)

Play a YouTube video on a wall screen that can play video itself: paste a link on the Watch page, send one from a phone, or search with your own YouTube API key. It plays in YouTube's own embedded player, with YouTube's ads. Off until you turn it on.

- **Tier:** Optional · **Shows on:** wall, phone, admin
- **Without Home Assistant:** Works fully
- **Beta:** Built and unit-tested with a stand-in for YouTube's player; not yet watched for weeks on a real wall screen. If a video that plays on youtube.com does not play here, or the screen's controls and YouTube's disagree, tell us on GitHub.
- **Turn it on:** Features → YouTube on wall screens, then Allow YouTube videos on each screen's Device page. Never switched on by an upgrade or by the setup guide.
- **Needs:** nothing beyond Homeframe

### Household report (`household_report`)

A private report for you, kept on this server and never sent anywhere: which screens were on over the last 7 and 30 days, how often each one recovered by itself, whether updates worked, and which features the house uses. Off until you turn it on.

- **Tier:** Optional · **Shows on:** admin
- **Without Home Assistant:** Works fully
- **Beta:** Built and unit-tested; not yet run for weeks in a real house. If a number looks wrong (a screen you know was on all day shown as off, a feature you use shown as never used), tell us on GitHub. Turning it off and deleting what it kept is always one click under Settings → System → Household report.
- **Turn it on:** Settings → System → Household report. Never switched on by an upgrade or by the setup guide.
- **Needs:** nothing beyond Homeframe

### Use Homeframe away from home (`remote_access`)

Open your boards and the admin from anywhere, over HTTPS.

- **Tier:** Optional · **Shows on:** phone, admin
- **Without Home Assistant:** Works fully
- **Turn it on:** Settings → Network
- **Needs:**
  - A reverse proxy for remote access (`reverse_proxy`). Missing: Homeframe works on your home network only.
  - A domain name and HTTPS (`tls_domain`). Missing: Do not open Homeframe to the internet without HTTPS.
- **Better with:**
  - Single sign-on (Authelia, Authentik) (`forward_auth`): One sign-in for all your home apps, with two-factor. Missing: People sign in with their Homeframe password.

### Found on the network (`network_discovery`)

Home Assistant, screens and TVs find Homeframe by itself, and keep finding it after its address changes.

- **Tier:** Recommended · **Shows on:** admin, wall, tv
- **Without Home Assistant:** Works fully
- **Turn it on:** on with host networking or the add-on
- **Needs:**
  - Discovery on your network (`host_networking`). Missing: Type Homeframe's address where it is asked for.

## Dependencies

| Dependency | Kind | What it is | Used by | Help |
|---|---|---|---|---|
| Home Assistant (`home_assistant`) | homeassistant · core | The home automation system Homeframe shows and controls. Homeframe reads your rooms, devices and people from it. | `alerts`, `boards`, `morning_brief`, `rules` | [home-assistant](help/home-assistant.md) |
| Rooms (Home Assistant areas) (`ha_areas`) | homeassistant · core | The areas you set up in Home Assistant. Each one becomes a room in Homeframe. | `boards`, `rooms` | [rooms-and-areas](help/rooms-and-areas.md) |
| People (Home Assistant persons) (`ha_people`) | homeassistant · core | The people in Home Assistant, each tracked home or away, usually by the Home Assistant app on their phone. | `alarms`, `chores`, `phone_view`, `tablet_camera`, `wall_camera` | [people](help/people.md) |
| A weather service in Home Assistant (`ha_weather`) | ha_integration · core | A weather entity in Home Assistant. New installs get one from Met.no, and others such as OpenWeatherMap work the same way. | `morning_brief`, `weather` | [weather](help/weather.md) |
| Calendars in Home Assistant (`ha_calendar`) | ha_integration · core | Any calendar Home Assistant can read, such as Google Calendar, CalDAV (iCloud, Nextcloud, Fastmail) or a local calendar. | `calendar`, `calendar_editing`, `calendar_feed`, `morning_brief`, `trips` | [calendars](help/calendars.md) |
| To-do and shopping lists in Home Assistant (`ha_todo`) | ha_integration · core | A to-do list in Home Assistant, such as its built-in Shopping list, Local To-do, or a synced list from Google Tasks or Todoist. | `meal_plan`, `todo_lists` | [todo-lists](help/todo-lists.md) |
| Home Assistant app on phones (`ha_companion_app`) | ha_integration | The official Home Assistant app for iPhone and Android. It tracks whether you are home and receives notifications. | `alerts`, `camera_popups` | [phone-notifications](help/phone-notifications.md) |
| Homeframe integration for Home Assistant (`homeframe_integration`) | ha_integration | Homeframe's own Home Assistant integration, installed from HACS. It gives your automations actions such as "show a camera on the screens". | `alerts`, `announcements`, `doorbell_from_automations`, `notes`, `screens_in_home_assistant`, `tv_app` | [homeframe-integration](help/homeframe-integration.md) |
| Your own Home Assistant scripts (`ha_hook_scripts`) | hook | Scripts you have written in Home Assistant that Homeframe calls instead of its built-in behavior, for example what "Goodnight" does. | `camera_popups`, `plex_rows`, `recipes`, `tv_buttons`, `your_own_scripts` | [your-own-scripts](help/your-own-scripts.md) |
| Timers and helpers in Home Assistant (`ha_helpers`) | homeassistant · core | Small building blocks you create in Home Assistant, such as a timer, a date or an on/off switch. | `tv_buttons` | [home-assistant-helpers](help/home-assistant-helpers.md) |
| Energy in Home Assistant (`ha_energy`) | homeassistant | Home Assistant's energy set-up, with your electricity meter and, if you have them, solar and gas. | `energy` | [energy](help/energy.md) |
| Blinds, shades and garage doors (`covers`) | ha_integration | Motorized blinds, shades, curtains or a garage door that Home Assistant controls. | `alarms`, `alerts`, `blinds` | [blinds-and-covers](help/blinds-and-covers.md) |
| A thermostat (`climate`) | ha_integration | A thermostat or air conditioner in Home Assistant, such as Ecobee, Nest, Honeywell or a smart AC. | `thermostat` | [thermostat](help/thermostat.md) |
| A robot vacuum (`vacuum_integration`) | ha_integration | A robot vacuum Home Assistant controls, such as Roomba, Roborock or Ecovacs. | `vacuum` | [vacuum](help/vacuum.md) |
| Speakers in Home Assistant (`media_players`) | ha_integration | Speakers Home Assistant can play to, such as Sonos, Google Cast or Music Assistant players. | `alarms`, `tv_music` | [speakers](help/speakers.md) |
| Sonos (`sonos`) | ha_integration | Sonos speakers, added to Home Assistant with its Sonos integration. | `music_mode` | [sonos](help/sonos.md) |
| A universal remote hub (Harmony or similar) (`universal_remote`) | ha_integration | A hub such as Logitech Harmony or Sofabaton that turns the TV, receiver and box on together, seen in Home Assistant as a remote. | `music_mode`, `watch_on_tv` | [universal-remotes](help/universal-remotes.md) |
| A car integration (`car_integration`) | ha_integration | Your car's Home Assistant integration, such as Tesla Fleet, Teslemetry, Kia/Hyundai, BMW or Volvo. | `car` | [car](help/car.md) |
| A travel-time sensor (`travel_time`) | ha_integration | A sensor in Home Assistant that knows how long a drive takes, from Waze Travel Time or Google Maps Travel Time. | `commute`, `morning_brief` | [travel-time](help/travel-time.md) |
| Bermuda (Bluetooth room presence) (`bermuda`) | ha_integration | A Home Assistant integration that works out which room a phone or watch is in from its Bluetooth signal. | `morning_brief`, `room_presence` | [bermuda](help/bermuda.md) |
| Bluetooth proxies (`ble_proxies`) | hardware | Small ESPHome boards (or Shelly devices, or a Homeframe tablet) placed around the house that listen for Bluetooth and pass it to Home Assistant. | `room_presence` | [bluetooth-proxies](help/bluetooth-proxies.md) |
| Room presence sensors (mmWave) (`mmwave`) | sensor_role | A radar sensor that notices people even when they sit still, such as Everything Presence One or Lite, Aqara FP2 or an LD2410 board. | `camera_popups`, `room_presence`, `rules`, `sleep_detection` | [occupancy-sensors](help/occupancy-sensors.md) |
| A bed or sleep sensor (`bed_sensor`) | sensor_role | A sensor that knows when someone is in bed, such as a bed pressure strip, a sleep tracker's in-bed sensor, or a radar above the bed. | `intercom`, `night_mode`, `room_presence`, `sleep_detection` | [sleep-sensors](help/sleep-sensors.md) |
| A sleep-duration sensor (`sleep_duration_sensor`) | sensor_role | A sensor that reports how long someone slept, for example from a phone or watch app through Home Assistant. | `morning_brief` | [sleep-sensors](help/sleep-sensors.md) |
| MQTT broker (`mqtt_broker`) | service | A small message server, usually the Mosquitto add-on, that Home Assistant and other systems such as Frigate use to talk to each other. | `alarms`, `camera_popups`, `chores`, `room_presence`, `screens_in_home_assistant`, `sleep_detection`, `tablet_app`, `tablet_presence`, `wall_screens` | [mqtt](help/mqtt.md) |
| Frigate (`frigate`) | service | A self-hosted video recorder that watches your cameras and recognizes people, cars, animals and packages. | `camera_popups`, `cameras`, `doorbell_from_automations`, `sleep_detection`, `tablet_camera`, `wall_camera` | [frigate](help/frigate.md) |
| Frigate events over MQTT (`frigate_events_mqtt`) | service | Frigate sending what it sees (a person at the door, a face it knows) to your MQTT broker, which Homeframe listens to. | `camera_popups`, `greeting_by_name` | [frigate](help/frigate.md) |
| go2rtc (live camera streams) (`go2rtc`) | service | The streaming server built into Frigate (it can also run on its own) that turns camera feeds into smooth live video for browsers and TVs. | `cameras`, `greeting_by_name`, `tablet_camera`, `wall_camera` | [go2rtc](help/go2rtc.md) |
| Frigate face recognition (`frigate_face_recognition`) | service | Frigate's face recognition, which learns the faces of people you add and labels them by name. | `camera_popups`, `greeting_by_name`, `morning_brief`, `room_presence` | [face-recognition](help/face-recognition.md) |
| Frigate+ models (`frigate_plus`) | service | A paid Frigate service that trains a detection model on your own cameras, and recognizes extra things such as packages and delivery vans. | `camera_popups` | [frigate-plus](help/frigate-plus.md) |
| LLM Vision (`llm_vision`) | ha_integration | A Home Assistant integration that sends a camera picture to an AI model you choose (local or cloud) and returns what it sees. | `camera_popups` | [llm-vision](help/llm-vision.md) |
| Music Assistant (`music_assistant`) | service | A self-hosted music server that plays your Spotify, local files, radio and more on almost any speaker, and groups them. | `music`, `music_mode`, `tablet_speaker` | [music-assistant](help/music-assistant.md) |
| Music Assistant in Home Assistant (`ha_music_assistant`) | ha_integration | The Music Assistant integration in Home Assistant, which makes each Music Assistant player a Home Assistant speaker. | `music_mode`, `tv_music` | [music-assistant](help/music-assistant.md) |
| Plex Media Server (`plex`) | service | A media server for your own films and TV shows. | `plex_rows`, `seasons`, `watch_on_tv` | [plex](help/plex.md) |
| Plex in Home Assistant (`ha_plex`) | ha_integration | Home Assistant's Plex integration, which shows your Plex players and lets automations play titles. | `media_center`, `watch_on_tv` | [plex](help/plex.md) |
| A Plex rows publisher (`plex_publisher`) | service | A small program of your own that sends Plex's New, Continue watching, Watchlist and Leaving soon lists to Homeframe. Optional - Homeframe builds the same rows from your Plex server. | `plex_rows` | [plex-rows-publisher](help/plex-rows-publisher.md) |
| Seerr / Overseerr / Jellyseerr (`overseerr`) | service | A request app for Plex or Jellyfin, where people ask for films and shows to be added. | `media_center`, `requests`, `seasons` | [overseerr](help/overseerr.md) |
| Immich (`immich`) | service | A self-hosted photo library, like Google Photos on your own server. | `photos`, `frames`, `kids_drawings` | [immich](help/immich.md) |
| Mealie (`mealie`) | service | A self-hosted recipe manager and meal planner. | `meal_plan`, `recipes` | [mealie](help/mealie.md) |
| Voice assistant speakers (`assist_satellite`) | ha_integration | Home Assistant voice speakers in your rooms, such as the Home Assistant Voice Preview Edition or an ESPHome satellite. | `intercom`, `voice_search` | [voice-satellites](help/voice-satellites.md) |
| Speech recognition and voice (Wyoming) (`voice_pipeline`) | service | The parts that turn speech into text and text into speech for Home Assistant's voice assistant, such as Whisper, Piper or Kokoro, connected over Wyoming. | `tablet_voice`, `voice_search` | [voice-pipeline](help/voice-pipeline.md) |
| ESPHome (`esphome`) | ha_integration | Home Assistant's integration for small home-made devices, which also lets a tablet act as a voice speaker and powers some e-ink displays. | `eink_displays`, `esp_touchscreens`, `tablet_speaker`, `tablet_voice` | [esphome](help/esphome.md) |
| Discovery on your network (`host_networking`) | network | Homeframe announcing itself on your home network (mDNS), so Home Assistant, screens and TVs find it by name. | `network_discovery`, `wall_screens` | [network-discovery](help/network-discovery.md) |
| An address speakers can reach (`speaker_address`) | network | The server's plain local address (for example its IP on your network) listed under Settings, so a speaker can fetch a sound from it. | `alarms`, `intercom`, `voice_search` | [speaker-address](help/speaker-address.md) |
| Your home network (`trusted_network`) | network | The address range of your home network, set in Homeframe, so it can tell someone at home from someone on the internet. | `guest_board` | [home-network](help/home-network.md) |
| A reverse proxy for remote access (`reverse_proxy`) | network | A web server in front of Homeframe, such as Caddy (included), Nginx Proxy Manager or Traefik, or a tunnel such as Cloudflare Tunnel or Tailscale. | `phone_view`, `remote_access` | [remote-access](help/remote-access.md) |
| A domain name and HTTPS (`tls_domain`) | network | A web address you own (or a free one from a tunnel service) with an HTTPS certificate. | `calendar_feed`, `intercom`, `phone_view`, `remote_access` | [https-and-domain](help/https-and-domain.md) |
| Single sign-on (Authelia, Authentik) (`forward_auth`) | network | A sign-in service that sits in your reverse proxy and signs people in once for all your home apps. | `remote_access` | [single-sign-on](help/single-sign-on.md) |
| A Raspberry Pi behind a screen (`raspberry_pi`) | hardware | A Raspberry Pi 5, 4 or 3 running Raspberry Pi OS Lite (64-bit), connected to a monitor or touchscreen. | `night_mode`, `wall_screens`, `frames` | [raspberry-pi](help/raspberry-pi.md) |
| An Android tablet (Android 9 or later) (`android_tablet`) | hardware | An Android tablet, kept plugged in, running the Homeframe tablet app. | `intercom`, `tablet_app` | [android-tablet](help/android-tablet.md) |
| An Android TV or Google TV box (`android_tv`) | hardware | An Android TV or Google TV device with Android 9 or later, such as a Google TV Streamer, Chromecast with Google TV or NVIDIA Shield. | `tv_app` | [android-tv](help/android-tv.md) |
| Developer mode (wireless debugging) (`adb_debugging`) | device_app | An Android setting that lets Homeframe install and update its app on a TV or tablet over your network. | `tablet_app`, `tv_app`, `tv_remote`, `watch_on_tv` | [android-debugging](help/android-debugging.md) |
| HDMI-CEC on the TV (`hdmi_cec`) | hardware | A TV setting (called Anynet+, Bravia Sync, SimpLink and other names) that lets the box turn the TV on and off. | `tv_app` | [hdmi-cec](help/hdmi-cec.md) |
| Fully Kiosk Browser (older tablets) (`fully_kiosk`) | device_app | A paid Android kiosk browser. Homeframe supported it before it had its own tablet app. | `fully_kiosk_tablets` | [fully-kiosk](help/fully-kiosk.md) |
| A smart plug for the tablet's charger (`smart_plug`) | hardware | A smart plug in Home Assistant that the tablet's charger is plugged into. | `battery_care` | [smart-plug](help/smart-plug.md) |
| The tablet's own charge limit (`builtin_charge_limit`) | device_app | The charge limit built into some tablets, such as Samsung's "Protect battery", which Homeframe switches on for you. | `battery_care` | [smart-plug](help/smart-plug.md) |
| An e-ink display (TRMNL or ESPHome) (`eink_device`) | hardware | A battery e-ink display running TRMNL firmware, or an ESPHome board such as the Seeed reTerminal E1001 or a Waveshare 7.5-inch panel. | `eink_displays` | [eink-displays](help/eink-displays.md) |
| A small ESP32 touchscreen (`esp_touch_panel`) | hardware | A cheap ESP32 touchscreen that ESPHome can drive, such as the Guition ESP32-S3-4848S040, the Sunton ESP32-8048S043C, the 2.8-inch ESP32-2432S028R or the M5Stack Tab5. | `esp_touchscreens` | [esp32-touchscreens](help/esp32-touchscreens.md) |
