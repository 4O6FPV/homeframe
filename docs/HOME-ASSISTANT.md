# Home Assistant and Homeframe

Homeframe and Home Assistant meet in two places, and this repository provides
both. They are different things, installed in different places:

| | The **add-on** | The **integration** |
| --- | --- | --- |
| What it does | **Runs** the Homeframe server inside Home Assistant OS | **Connects** Home Assistant to a Homeframe server, wherever it runs |
| Who needs it | Households with Home Assistant OS or Supervised that want no separate server | Everyone who wants Home Assistant automations to put things on the screens |
| Installed from | Settings → Apps → Install app → ⋮ → **Repositories** (older versions: Settings → Add-ons → Add-on store) | Settings → Marketplace, search for **Homeframe** (older versions: search for it in HACS) |
| Lives in | `repository.yaml`, `addon/` | `custom_components/homeframe/`, `hacs.json` |

You can have either or both. With the add-on, Homeframe already reads Home
Assistant (nothing to paste); the integration is what goes the other way, so
that a Home Assistant automation can raise an alert or show a camera on the
screens. With Homeframe in Docker on another machine, the integration works
the same.

Without Home Assistant, or beside it, the same actions are open to scripts,
webhooks and AI assistants through API keys: see
[Automation API, webhooks and AI assistants](AUTOMATION-API.md).

## What Homeframe needs in Home Assistant

Nothing you have to write. A stock Home Assistant, Homeframe's connection to it
(the guided setup) and, for automations, the integration below are the whole
list. Homeframe never relies on a script, helper, template sensor or webhook
that you would have to add to your YAML: everything it does in your house it
does itself, through its own connection, with your entities (the room's lights,
its speakers, the timers and locks you pick in the admin). A few things are
each household's own business — what "Goodnight" does, which voice assistant
listens for a TV search — and for those you *may* name a script of your own
([Your own scripts](#your-own-scripts-optional)); without one, Homeframe does
its built-in, or leaves that button out.

| What | How Homeframe does it | Needs |
| --- | --- | --- |
| Lights, covers, locks, speakers, climate on any screen | Service calls on its own connection | The entities |
| A TV's one-press buttons (room lights, 10-minute timer, pets fed, lock up, close the garage, laundry seen, Goodnight and lights-off countdowns, a scene, a script, turn this TV off) | The server, from the TV's own entities (Screens → TVs → the TV's buttons and *House entities*) | Those entities; nothing for "turn this TV off" (ADB) |
| A TV's music card: join, leave, move the music here | `media_player.join` / `unjoin`, Music Assistant's `transfer_queue` | Music Assistant |
| A TV's sleep timer | Kept by the server, which turns the TV off when it runs out | Nothing |
| "Continue … in the bedroom?" on a TV | The server passes each TV's activity to the others | Nothing |
| A TV's activity in Home Assistant | The `homeframe_tv_activity` event and the integration's **Activity** sensor | The integration (or an automation on the event) |
| Alerts, cameras, messages, announcements, notes, TV commands from automations | The integration's services | The integration |
| An alert dismissed on a screen leaving the phones too | The `homeframe_alert_dismissed` event; the integration clears what its `homeframe.alert` sent | The integration |
| The camera rule's AI check | LLM Vision's `image_analyzer` | The LLM Vision integration, only if you pick that check |
| The camera rule's spoken announcement | A script you pick in the rule | Your script, only if you turn that on |
| A TV's "Ask the speaker" in search | Your listen script (hook `tv_listen`) | Your script and a voice assistant in the room |
| A TV's Plex rows, Plex search results, watched / hide on a poster | An external publisher that sends them to Homeframe with an integration token (see [Plex on the TVs](#plex-on-the-tvs)), and its scripts (hooks `tv_plex_search`, `tv_plex_action`) | Off by default |

## The add-on (runs Homeframe)

1. Settings → Apps → Install app → ⋮ → Repositories → Add (older versions:
   Settings → Add-ons → Add-on store → ⋮ → Repositories), add this repository's
   URL, and install **Homeframe**.
2. Start it, then **Open web UI** for the guided setup.

See [addon/DOCS.md](../addon/DOCS.md).

## The integration (connects Home Assistant to Homeframe)

### Install it

1. Settings → **Marketplace**, search for **Homeframe** and download it. With
   a Home Assistant older than the Marketplace, install
   [HACS](https://hacs.xyz/docs/use/) and search for Homeframe there. To try
   a version before it reaches the list, **Add from link** (or HACS → ⋮ →
   **Custom repositories**, type **Integration**) with this repository's
   GitHub URL still works.
2. Restart Home Assistant.

### Make an API token in Homeframe

1. Open Homeframe's admin → **Setup** → **Connections** →
   **Home Assistant integration**.
2. Give the token a name (it starts as "Home Assistant") and press
   **New token**.
3. Copy the token (it starts with `hfm_`). It is shown **once**: Homeframe keeps
   only a fingerprint of it, so it cannot be shown again. Lost it? Revoke it and
   make another.

A token opens the integration's API only: raising and clearing alerts, putting
something on the screens, announcements, notes, and the list of screens. It
cannot open the admin, change a setting or read anything else. Making one,
revoking one and every refused token are in the audit trail (Settings → Activity). Revoking it takes effect at once; Home Assistant then asks for a
new one (a "Reconfigure" notice on the integration).

### Add the integration

**With the add-on**, there is no token to make: the add-on offers the
integration to Home Assistant itself. After installing the integration and
restarting, Settings → Devices & services shows **Homeframe — discovered**
("The Homeframe add-on is running at …"); press **Add**, then **Submit**. The
token it uses is listed in Homeframe's admin as *Home Assistant (add-on)*; if
it is revoked, the add-on makes a new one on its next start and Home
Assistant takes it.

**With Docker**, Homeframe announces itself on the network, so Home Assistant usually finds it:
Settings → Devices & services shows **Homeframe — discovered**. Press
**Add**, paste the token, done.

If it is not found (Homeframe on another network, or a container without host
networking): Settings → Devices & services → **Add integration** →
**Homeframe**, and type Homeframe's address — where its admin opens, without
`/admin`, for example `http://homeframe.local:8080` — and the token.

### What it adds

- **A device per screen** (walls, tablets, TVs), in its room's area, under a
  device for the Homeframe server. These are what the services' screen picker
  lists.
- **Entities only where Homeframe does not already publish them.** With an MQTT
  broker set up in Homeframe (Settings → Connections → MQTT broker), every wall
  screen and tablet is already a device in Home Assistant over MQTT discovery,
  with its screen, brightness, screensaver, status and battery entities, and
  for a tablet running the Homeframe app its charging, illuminance (the room's
  light, from the tablet's light sensor), motion (a sensor, and an event each
  time it starts) and proximity. The integration does not
  repeat them. It adds:
  - **Online** (connectivity) for every TV — whether its Homeframe app is
    connected; MQTT only says whether the TV set is on — and for wall screens
    and tablets when MQTT is not set up;
  - **Screen** (on / off / screensaver...) for wall screens and tablets when
    MQTT is not set up;
  - **A tablet's own sensors** when MQTT is not set up, for a tablet running
    the Homeframe app: **Battery** (%), **Plugged in**, **Charging**,
    **Battery temperature** (diagnostic), **Illuminance** (lx, a tablet with a
    light sensor), **Motion** (a tablet whose camera ever looks) and
    **Proximity** (a tablet with a proximity sensor). Each
    appears once the tablet has reported it and follows the 30-second poll;
    over MQTT, motion arrives at once ([TABLET-APP.md](TABLET-APP.md),
    "Sensors in Home Assistant");
  - **Motion detected** (an event, `event.<tablet>_motion_detected`) when
    MQTT is not set up, with a tablet's **Motion**: one event each time
    motion starts, for an automation that should run once per arrival. It
    fires at the next poll, within 30 seconds; over MQTT it is at once;
  - **Activity** for every TV (`sensor.<room>_tv_activity`): `home`,
    `screensaver`, `playing`, `paused` or `idle`, with the app, the title and
    whether the box is awake as attributes. It changes the moment the TV
    reports (Homeframe fires `homeframe_tv_activity`), so "lights down when a
    film starts in the living room" is an ordinary state trigger.
  - **Frame controls** for every Frame (a display-only photo frame), MQTT or
    not, since MQTT discovery has none (see *Frames* below).
  - **Weather warnings**, on the server's device, for the official warnings
    Homeframe reads itself (the National Weather Service, and DWD and
    MeteoAlarm read directly): `sensor.homeframe_weather_warnings` counts
    those in effect, with each one's event, headline, severity, urgency,
    certainty, onset, until, area and sender in its `warnings` attribute
    (most severe first) and the most severe one's severity in `highest`; and
    one binary sensor per severity, **Extreme**, **Severe**, **Moderate**
    and **Minor weather warning** (safety class), on while a warning of
    that severity is in effect. The full text stays on the screens. Warnings
    Homeframe takes from Home Assistant's own alert integrations are not
    sent back.
- **Services** (actions), usable from the automation editor with pickers for
  rooms (areas), screens (devices) and cameras:

| Service | What it does | Replaces |
| --- | --- | --- |
| `homeframe.alert` | Raise an alert by `key` on every screen in `rooms` (or all) — walls and TVs — optionally to phones too | `script.house_alert` |
| `homeframe.clear_alert` | Clear it by `key` | `script.house_alert` with `clear: true` |
| `homeframe.show_camera` | A camera over whatever is on, on screens in `rooms` / `screens` / all | `script.display` with `what: camera` |
| `homeframe.display` | A camera, a message or a page, or take it down | `script.display` |
| `homeframe.announce` | An announcement on every screen, with a chime on the TVs | the TV hub's announce |
| `homeframe.note` | A family note shown quietly until it expires | the TV hub's notes |
| `homeframe.notify_person` | A message for a `person` or a `room`, not a device: the screens in the room the person is in, else their phone, else it waits until they are home; quiet at night unless `urgent`; gone from every screen once seen; `screens` picks the screens instead ([Messages for people](MESSAGES.md)) | a notify group per person |
| `homeframe.tv_command` | Tell the TVs to go home, show the weather, the morning or night screen, the cameras or one camera, start the slideshow, change the background, open an app, search, or play from Plex | `script.homeframe_command` |

Rooms are Home Assistant's areas: Homeframe's rooms are your areas, by the same
id. A camera is a camera entity; its object id (`camera.front_door` →
`front_door`) is the camera's name in Homeframe, as Frigate's integration names
them. Every service also takes `config_entry_id`, needed only with more than
one Homeframe server, and returns Homeframe's answer when called with a
response variable.

#### Household actions by voice

Things a household asks for aloud are standard Home Assistant intents, so
they work with whatever voice setup the house has (#131, #241, #239):

| Say | Intent | What happens |
| --- | --- | --- |
| "Show the front door camera on the kitchen screen", "... on the TV" | `HomeframeShowCamera` (`camera`, `screen`) | The camera's live picture for a minute, as `homeframe.show_camera` shows it |
| "Put the calendar on the living room screen", "put the photos on the TV", "show the morning brief on the bedroom TV" | `HomeframeShowOnScreen` (`what`: `calendar`, `photos`, `brief`, `weather` or `cameras`; `screen`) | A wall screen or tablet opens its calendar or its weather, or goes to its photos; a TV shows its morning screen or its slideshow |
| "Put the calendar on the TV", "put the weather on the TV", "show the cameras on the living room TV", "show the shopping list on the TV" | `HomeframeShowOnScreen`, as above | The TV opens its calendar page, its weather page, its camera wall or its lists page ([the calendar and lists pages](ADD-A-TV.md#the-calendar-and-lists-pages)) |
| "Show the weather", "show the shopping list", "show the calendar" | `HomeframeShowOnScreen` (`what` also `shopping`), no `screen` | The screen in the room you are in opens it; when there is nothing to show, the answer says why |
| "Take it off the TV", "clear the living room TV", "close that" | `HomeframeClearScreen` (`screen`) | A TV goes back to its home screen; a wall screen or tablet drops the camera or message over its board and closes the sheet that is open on it (the calendar you asked for, a menu left open). "Close that" said to a tablet closes that tablet's sheet; said to another satellite, the sheets on the screens of its room. With nothing open, nothing happens |
| "Add milk to the shopping list" | `HomeframeAddToList` (`item`, `list`) | Added, when the list is one of Homeframe's own |
| "What's on today?", "what does Sam have today?" | `HomeframeWhatsOn` (`who`) | Today's events, said aloud, from the calendars Homeframe shows |
| "Let Sam use the TV for an hour", "let Mia use the lights for 30 minutes", "give Sam the TV for an hour" | `HomeframeGrantAccess` (`who`, `access`, `duration`) | A grown-up the house's voice ID recognizes gives a kid or a guest one non-sensitive thing for a while, as a temporary grant ([Grants by voice](PERMISSIONS.md#grants-by-voice)); never a lock, the alarm, the garage, a door or the cameras |

How each setup reaches them:

- **Assist and voice satellites** (no AI): copy
  `custom_components/homeframe/sentences/en/homeframe_actions.yaml` into Home
  Assistant's `/config/custom_sentences/en/` folder (make the folder if it is
  not there), then restart Home Assistant. With HACS the file is at
  `/config/custom_components/homeframe/sentences/en/`. The top of the file
  lists what can be said; the sentences are yours to change.
- **An AI conversation agent** (OpenAI, Anthropic, Google, Ollama...): nothing
  to copy. Every intent the integration registers is a tool for the agent
  through Home Assistant's LLM API, with a description of what it does and
  takes. Choose **Assist** under the agent's *Control Home Assistant* option.
  With "Prefer handling commands locally" on, the sentence file (if copied)
  answers first.
- **A custom agent or a script**: fire the intent by name with its slots.

The sentence files are English, plus Arabic for a camera on a screen and
taking it down again (`sentences/ar/homeframe_actions.yaml`, into
`/config/custom_sentences/ar/`: "اعرض كاميرا الباب الأمامي على شاشة المطبخ",
"أرني كاميرا المرآب على التلفاز", "أزل ذلك"). Homeframe's own replies ("Okay, the
front door camera is on the kitchen screen") are English. Through an AI
conversation agent the intents work in whatever language you speak to it:
the agent passes the camera and the screen on by name and says the answer in
your language. Sentence files for Assist in other languages will come with
replies in those languages; until then, a file you translate yourself into
`/config/custom_sentences/<language>/` reaches the same intents, with English
answers.

What the words mean:

- **A camera** is found by its name or an alias in Home Assistant, else by its
  area ("the garage camera" is the one camera in the garage; with two, it asks
  which), else by the name Homeframe has for it (Frigate's, or what you call it
  under Settings → Connections → **Camera names**).
- **A screen** is a screen's name, a room ("the kitchen screen", "the living
  room TV"; a room alone is every screen in it), "the TV" (the one in the room
  you are in, else the house's only one) or "everywhere". With no screen said,
  it is the screens of the room the satellite is in, or only the room's
  **main screen for voice** when you picked one (#241: Household → Rooms →
  the room's **Sensors**, offered for a room with two or more screens; a
  main screen that is a TV still leaves a camera to the room's wall). A
  room said by name is still every screen in it. A satellite in no room
  (a phone, a typed Assist): the room Homeframe places the speaker in, when
  Home Assistant knows who spoke, else the house's main screen, which is its
  only wall screen or tablet (else its only TV); with several, it asks which.
  A camera said with no screen pops on the room's wall screen or tablet and
  leaves the room's TV alone; "on the TV" still puts it there.
- **Nothing to show** is said, not a quiet "Done" (#241): "There's no screen
  in the hall", "The living room TV is off" (a set Homeframe knows is off is
  not sent anything), "The kitchen screen isn't connected right now", "The
  shopping list is empty" (nothing is opened), "The weather isn't set up on
  the kitchen screen" (its board has no weather and Home Assistant has no
  weather entity; the calendar alike), "The shopping list is turned off on
  the kitchen screen" (its board leaves it out of the menu). A room whose wall
  screen has no weather but whose TV can show it gets it on the TV.
- **On the TV**: one camera is `HomeframeShowCamera` ("show the driveway
  camera on the TV"); "the cameras" is the TV's camera wall. "The calendar" on
  a TV is its calendar page, a week at a time (a TV app older than that page:
  its morning screen, where it lists today's events), and "the shopping list"
  its lists page, open on that list; said for a room with a wall screen too,
  the wall opens its own and the TV is left alone. A TV is not switched on or woken any differently than by
  `homeframe.tv_command`, and while something is playing in another app the
  TV holds the weather, the morning screen, the slideshow and "take it off"
  until it stops, as it does for every screen change. A Kid or Guest screen's
  voice reaches only its own room's screens, and the camera wall only where
  that profile's voice may show cameras.
- **A list**: Homeframe adds to its own lists. Any other list is handed to Home
  Assistant's own to-do intent (`HassListAddItem`), exactly as if Homeframe's
  sentence were not there; if all your lists are Home Assistant's, delete the
  `HomeframeAddToList` block from the file. The integration learns which lists
  are Homeframe's with its regular poll of the screens, so an item for a Home
  Assistant list goes straight to Home Assistant without asking Homeframe
  first. Homeframe is still asked every time while any screen is a Kid or
  Guest screen (or holds unknown voices to a profile), because only Homeframe
  knows which voice may add to lists; with a Homeframe server older than this,
  it is asked every time too.
- **What's on today** is for the room it was asked in, a room, or a person. A
  person's own calendar is said where the screens would show it: asked by
  them, in the room they are in, or anywhere when **Their brief on every
  screen** is ticked for them (Rooms & people). Otherwise the answer is "Sam's
  calendar is private."

Not every screen shows everything yet: the weather page and the camera wall
are a TV's, and a wall screen shows the morning brief by itself in the morning
but not on request. The answer says so ("The kitchen screen can't show the
weather.").

**Permissions.** Homeframe checks every one of these when it runs, whichever
way it was heard. From a Kid or Guest screen's room (its tablet, or a satellite
in a room with such a screen), a camera, the calendar, the photos and the brief
go only on that room's own screens, a camera only where the profile may see
cameras (a Guest may not), today's calendar is that room's, and lists follow
the profile's **Shopping lists and notes** box ([Voice](PERMISSIONS.md#voice)).
A refusal is said calmly and written in Settings → Activity.

#### Frames

A Frame's device (model *Frame*) has four controls:

- **Next photo** and **Previous photo** (buttons) step the slideshow.
- **Paused** (switch): on holds the current photo, off resumes the slideshow.
- **Album** (select): the album the Frame shows. The options are
  *Screensaver photos* (option `screensaver`: the screen's own screensaver
  photos), *Built-in*, and each album in the picture library by name. Two
  albums with the same name are told apart as "Trips" and "Trips (2)", in
  the order they were made. When the Frame shows several albums (chosen in
  the admin), the select has no current option until one is picked.

### From the old scripts to the services

The YAML scripts (`script.house_alert`, `script.display` and a notify wrapper)
fired events Homeframe listened for. The services reach the same code in
Homeframe — an alert raised either way is the same alert — so you can move one
automation at a time. Homeframe keeps listening for the old events.

An alert that was:

```yaml
action: script.house_alert
data:
  key: washer_done
  title: The washer is done
  message: Move it to the dryer
  severity: info
  kind: laundry
  rooms: kitchen
  seconds: 1800
```

is now:

```yaml
action: homeframe.alert
data:
  key: washer_done
  title: The washer is done
  message: Move it to the dryer
  severity: info          # info, warn, alert or critical
  kind: laundry
  rooms: [kitchen]        # area ids; leave out for every screen
  seconds: 1800           # 0 or left out: until cleared
  notify:                 # optional: phones too, tagged with the key
    - notify.mobile_app_phone
```

and its clear:

```yaml
action: homeframe.clear_alert
data:
  key: washer_done
  notify: [notify.mobile_app_phone]   # removes the phone notification too
```

An alert can carry a camera and buttons for the TVs' alert chip:

```yaml
action: homeframe.alert
data:
  key: doorbell
  title: Someone is at the door
  severity: alert
  kind: door
  camera: camera.front_door
  seconds: 120
  actions:
    - label: Turn on the porch light
      service: light.turn_on
      data: {entity_id: light.porch}
```

A button runs its service over the Homeframe server's own Home Assistant
connection, so only an administrator can add buttons. An automation or a
script started by a state change can add them; a user who isn't an
administrator gets "Unauthorized" when calling `homeframe.alert` with
`actions`, and can still raise the same alert without buttons. Locks, covers,
alarm panels and a few other services are never run from a button.

A camera that was:

```yaml
action: script.display
data:
  what: camera
  camera: front_door
  rooms: living_room,kitchen
  seconds: 60
```

is now:

```yaml
action: homeframe.show_camera
data:
  camera: camera.front_door
  rooms: [living_room, kitchen]
  seconds: 60
```

or on chosen screens (in the editor, a device picker; in YAML, device ids or
Homeframe's screen ids):

```yaml
action: homeframe.show_camera
data:
  camera: camera.front_door
  screens: [kitchen-wall]
```

A message, a page, and taking it down:

```yaml
action: homeframe.display
data:
  what: message
  title: Heads up
  message: Bins go out tonight
  seconds: 300
---
action: homeframe.display
data:
  what: page          # a page id of the screen's board; on TVs: home,
  page: cameras       # weather, morning, night or cameras
  rooms: [kitchen]
---
action: homeframe.display
data:
  what: clear
```

Announcements and notes:

```yaml
action: homeframe.announce
data:
  message: Dinner is ready
  rooms: [kitchen, living_room]
---
action: homeframe.note
data:
  text: Pick up milk
  hours: 12
---
action: homeframe.notify_person
data:
  person: person.sam        # or room: kitchen
  message: The package is here
```

A TV command (what `script.homeframe_command` sent):

```yaml
action: homeframe.tv_command
data:
  command: show_night       # go_home, show_weather, show_morning, show_night,
  data: {minutes: 30}       # show_calendar, show_lists, show_cameras, show_camera,
  rooms: [bedroom]          # start_screensaver, next_wallpaper, open_app, search,
                            # play_plex
```

Once nothing calls the old scripts, they can be deleted. Dismissing an alert on
a screen clears it on every screen and TV, and Home Assistant hears
`homeframe_alert_dismissed`: the integration then takes the phone notification
its `homeframe.alert` sent (`notify`) off the phones. A house that raises its
alerts with a script of its own can have that script called with `clear` too
(the `alert_dismissed` hook below).

## Events Homeframe fires

Over its own connection, on Home Assistant's bus. Usable as automation
triggers whether or not the integration is installed.

| Event | Data | When |
| --- | --- | --- |
| `homeframe_tv_activity` | `tv`, `room`, `name`, `state` (`home`, `screensaver`, `playing`, `paused`, `idle`), `app`, `app_name`, `title`, `subtitle`, `media_state`, `display` (`on`/`off`: the TV set, from HDMI), `home_visible`, `awake`, `server` | A TV's activity changed |
| `homeframe_alert_dismissed` | `key`, `by` | Somebody dismissed an alert on a screen |
| `homeframe_message_seen` | `id`, `to` (the `person.*` or room id), `screen` | A message for a person or a room was seen (Got it) on a screen |
| `homeframe_chore_completed`, `homeframe_routine_completed`, `homeframe_reward_redeemed`, `homeframe_goal_reached`, `homeframe_chore_created`, `homeframe_chores_unlocked`, `homeframe_pet_fed` | see [Chores the house knows about](help/chores.md#in-home-assistant) | Chores and rewards |

Homeframe also still *listens* for the events the old YAML scripts fired —
`house_alert`, `display_request` and `homeframe_command` — so automations that
fire them keep working.

## Your own scripts (optional)

Settings → Connections → **Your own Home Assistant scripts**. Each is empty on a
new install, and empty means Homeframe's own behavior. Name a script only
where you want yours instead; it is then called with these fields, and for a
TV, Homeframe passes the TV's room.

| Hook | Called with | Without it |
| --- | --- | --- |
| TV one-press buttons and turning a TV off (`tv_action`) | `room`, `action` (the button's id, `tv_off`, or any name you typed as "Your script's action") | The built-in buttons; turning off puts the TV box to sleep over ADB (HDMI-CEC takes the set with it) |
| TV music card: add or remove a speaker (`tv_music_group`) | `action` (`join`/`unjoin`), `leader`, `speaker` | `media_player.join` / `unjoin` |
| TV music card: move the music here (`tv_music_here`) | `source`, `target` | Music Assistant's `transfer_queue`, then the old speakers stop |
| TV sleep timer (`tv_sleep`) | `room`, `minutes` (`0` cancels) | The server turns the TV off when it runs out (with your script, your script does; the TV's countdown comes from the server either way) |
| TV search: ask this room's voice assistant (`tv_listen`) | `room` | No "Ask the speaker" button |
| TV search: Plex results (`tv_plex_search`) | `query`, `id` | No Plex results in a TV's search |
| TV Plex posters: watched, unwatched, hide (`tv_plex_action`) | `rating_key`, `action` | No such items on a poster's menu |
| An alert dismissed on a screen (`alert_dismissed`) | `key`, `clear: true` | The event only |
| A recipe's cooking timer finished, to announce it (`cook_timer_done`) | `recipe`, `step` (from 1), `label` (`25–30 min`), `timer_id`, `message` (a sentence to say: "The 25–30 min timer for Chili, step 3, is done") | The screens' alert and chime only |

With the one-press hook set, **every** button goes to your script — it owns
the buttons — a scene or a script picked as a button included, as
`scene:<id>` / `script:<id>`.

The Goodnight button needs a timer of yours (the TV's *Goodnight countdown*):
pressing it starts the timer, and what happens when it finishes is your
automation on `timer.finished`. On a TV whose Goodnight "happens at once" the
timer is started and finished straight away.

### Plex on the TVs

The TVs' Plex rows (New, Continue, This week, Watchlist, Leaving soon,
Downloading), the Plex part of their search, and the watched / hide menu come
from the Plex server set in Connections → Plex. Homeframe builds the rows
itself (every 10 minutes, New every 15) and keeps the last good ones while Plex
is away. Turn the row on per TV (the TV editor's *Plex row*).

- **New in Plex** is read from a Home Assistant entity, as before: Homeframe
  writes `sensor.homeframe_plex_new` into Home Assistant (again after each
  reconnect; its token must be an administrator's, which an add-on's is). A TV
  whose *New in Plex* entity is not set is sent that one; a TV that names
  another entity keeps it.
- **Watchlist** is the Plex account's watchlist on plex.tv (the token's
  account), matched to the library. **Downloading** is what Overseerr says is
  downloading, when Overseerr is connected.
- **Search and Mark watched / Hide** are answered by Homeframe when no
  `tv_plex_search` / `tv_plex_action` script is set (Hide is kept in
  Homeframe's data folder). A script of yours still wins.

A publisher of your own is optional. Connections → Plex → *Plex rows from*:

| Setting | Who fills the rows |
| --- | --- |
| Automatic (the default) | Homeframe, unless a publisher sent its rows in the last hour: then the publisher's are kept and Homeframe builds nothing |
| Homeframe | Homeframe; a publisher's `rows` and `new` are accepted and not kept |
| Publisher | Only a publisher; Homeframe builds nothing (search and watched / hide then need your scripts) |

A house moving from its publisher to Homeframe: set *Homeframe* (or stop the
publisher; an hour later Automatic switches), and set each TV's *New in Plex*
entity to `sensor.homeframe_plex_new` (or clear it).

The publisher sends each feed as a JSON object with an integration token
([an API token](#make-an-api-token-in-homeframe) of its own):

| Feed | `PUT /api/integration/v1/plex/feed/…` | The TVs read |
| --- | --- | --- |
| The rows besides New (`continue`, `watchlist`, `this_week`, `leaving`, `downloads`) | `rows` | `GET /api/tv/plex/feed/rows` |
| The New row's previews, keyed by rating key (the sensor's `details` names `/api/tv/plex/feed/new`) | `new` | `GET /api/tv/plex/feed/new` |
| One search's results (`results`), the id the TV gave `tv_plex_search` | `search-<id>` | `GET /api/tv/plex/feed/search-<id>` |

Artwork is named by the title's Plex rating key, `/plex/image/<rating key>/poster`
or `/plex/image/<rating key>/art`: Homeframe fetches it from Plex (the address
and token in Screens → Seasons) the first time a TV asks and keeps a copy, so a
TV never holds the Plex token.

Before this, the publisher wrote the same JSON and small copies of the
artwork into Home Assistant's `www/homeframe/` folder. Home Assistant serves
`www/` at `/local/` to anyone, without a login (Spook raises a repair for
it). The TVs still read `/local/homeframe/plex_rows.json` and
`/local/homeframe/search/<id>.json` when Homeframe has no copy of a feed, and
any picture path that is not Homeframe's is loaded from Home Assistant, so a
publisher can move over before or after the TVs update.

### Upgrading from the old Homeframe YAML

Before this, the TV app called scripts by fixed names. On its first connection
to Home Assistant after the upgrade, Homeframe looks for them and, where your
Home Assistant has one, sets it as the matching hook — once, so a hook you
clear later stays cleared:

| Old script | Becomes the hook |
| --- | --- |
| `script.homeframe_action` | `tv_action` |
| `script.homeframe_music_group` | `tv_music_group` |
| `script.homeframe_music_here` | `tv_music_here` |
| `script.homeframe_sleep` | `tv_sleep` |
| `script.homeframe_listen` | `tv_listen` |
| `script.homeframe_search` | `tv_plex_search` |
| `script.homeframe_plex` | `tv_plex_action` |
| `script.house_alert` | `alert_dismissed` |

So nothing in your Home Assistant has to change. When you want to drop the old
YAML: clear each hook whose built-in suits you, then delete the script.

- The per-room activity sensors fed by a webhook (`sensor.homeframe_<room>_tv`)
  keep working while a webhook is set in Settings → Network & sign-in → TVs; the
  integration's `sensor.<room>_tv_activity` carries the same state and
  attributes, so automations can move to it and the webhook package can go.
- `script.homeframe_command` keeps working (Homeframe hears its
  `homeframe_command` event); `homeframe.tv_command` replaces it.
- A TV's *Command sensor* (`sensor.homeframe_last_command`) is no longer a
  default: Homeframe forwards HA's commands to the TVs itself. A TV that has it
  set keeps watching it.
- The *Rooms with a TV* field is gone: the TVs hear each other's activity from
  the server.

## The integration API

For anyone writing their own client: the integration speaks
`/api/integration/v1/` on Homeframe's admin port, with
`Authorization: Bearer <token>`.

| Method and path | Body / answer |
| --- | --- |
| `GET /info` | `name`, `version`, `api` (1), `unique_id` (a random id kept by the server), `mqtt_entities` |
| `GET /screens` | `screens`: `id`, `name`, `kind` (`wall`, `tablet`, `tv`, `frame`), `room`, `room_name`, `online`, `screen`, `mqtt`, for a TV `activity` (the event's fields), `sensors` (a tablet running the app: any of `battery`, `plugged`, `charging`, `battery_temperature`, `illuminance`, `motion`, `motion_started` (when motion last began, an ISO time), `proximity`; null on every other screen), and `frame` (`paused`, `album`, `albums`, `transition`; null except on a Frame); `rooms`: `id`, `name`; `albums`: `id`, `name` (the picture library's, `bundled` first) |
| `POST /alert` | `key`, `title`, `message`, `severity`, `kind`, `rooms`, `camera`, `seconds`, `actions` (≤ 4 of `label`, `service`, `data`), `clear` |
| `POST /display` | `what` (`camera`, `message`, `page`, `clear`), `camera`, `title`, `message`, `page`, `seconds`, `rooms`, `screens` |
| `POST /announce` | `message`, `title`, `seconds`, `rooms`, `chime` |
| `POST /note` | `text`, `rooms`, `hours` |
| `POST /notify_person` | `person` (a `person.*`, its object id or name) or `room` (an id or name), `message`, `urgent`, `hours`, `deliver`, `silent`, `screens` (screen and TV ids instead of the room rule, [Messages](MESSAGES.md#choosing-the-screens)); answers `id`, `status` (`showing`, `waiting`), `reason` |
| `POST /tv_command` | `command` (one of the TV commands above), `data`, `rooms`, `screens` |
| `POST /frame` | `screen` (a Frame's id), `action` (`next`, `previous`, `pause`, `resume`, `album`), `album` (an album id, or null for the screensaver photos); 404 for a screen that is not a Frame, 422 for an unknown album |

`rooms` and `screens` are lists; with neither, every screen. A wrong token is
401; too many wrong tokens from one address in a minute, 429.

## For maintainers: one repository, two Home Assistant roles

The repository is both an add-on repository and a HACS integration repository,
and the two do not get in each other's way:

- HACS needs exactly one integration under `custom_components/<domain>/`, a
  `hacs.json` at the root, and a `manifest.json` with `domain`,
  `documentation`, `issue_tracker`, `codeowners`, `name` and `version`. The
  brand icon is shipped in `custom_components/homeframe/brand/` (Home Assistant
  2026.3 and later show it; older releases show a placeholder). HACS downloads
  only `custom_components/homeframe/`.
- The add-on store reads `repository.yaml` and treats every `config.json`,
  `config.yaml` or `config.yml` anywhere in the repository as an add-on. Only
  `addon/config.yaml` may have that name; a backend test
  (`test_ha_integration_manifest.py`) checks it.
- Both follow the release: set `addon/config.yaml`'s and
  `custom_components/homeframe/manifest.json`'s `version` to the release
  version (docs/RELEASING.md).

Translations: the integration ships English (`strings.json`, copied to
`translations/en.json`). Translations into other languages are welcome — see
the Translations section of [CONTRIBUTING.md](../CONTRIBUTING.md).

Getting into the Marketplace's **default** list (found by searching, without
Add from link) is a pull request to [hacs/default](https://github.com/hacs/default)
adding `homeframe/homeframe` to its `integration` file, in case-insensitive
alphabetical order. It needs, and the catalog's checks verify:

- a full GitHub release (a bare tag is not enough), with `manifest.json`'s
  `version` matching it;
- the repository's description, topics and issues, and not archived;
- `hacs.json` with a `name`, and the manifest's `domain`, `documentation`,
  `issue_tracker`, `codeowners`, `name` and `version`;
- the brand: `custom_components/homeframe/brand/` with at least `icon.png`
  (no home-assistant/brands pull request since Home Assistant 2026.3; the
  brands site serves the Marketplace's images from the latest release);
- passing CI jobs **hassfest** and **HACS validation** (no `ignore`), linked in
  the pull request;
- opened from the personal account of the owner or a major contributor, with
  "Allow edits by maintainers" on.

Review takes weeks to months. `categories` in the manifest are optional, but
the HACS action warns without them and fails on an unknown one
(https://contributors.home-assistant.io/core/integrations/categories/).

The integration's tests run under Home Assistant's own harness:
`scripts/test-ha-integration.sh` (Docker), and in CI.
