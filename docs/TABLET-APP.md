# The Homeframe tablet app

An Android app that turns a tablet into a Homeframe wall screen, so a home
needs neither Fully Kiosk Browser nor its license. The server installs and
updates it (no app store), and drives it exactly as it drives a Raspberry Pi
wall screen: the tablet speaks the Pi agent's protocol.

This is the design. ROADMAP.md section 4 tracks what has landed.

## What it replaces

Everything Homeframe uses Fully for today (`backend/homeframe/fully/`,
`frontend/src/core/fully-wake.js`):

| Fully feature | In the tablet app |
|---|---|
| Kiosk browser on a start URL | Full-screen WebView on the server's `/panel`, with the panel's device token |
| Kiosk mode (no status bar, no leaving) | Lockdown (below) |
| Start on boot, come back to the front | Home app + boot receiver + watchdog |
| Screen on/off, brightness | `screen_power` / `brightness` directives |
| Screensaver start/stop | `screensaver` directive (the page rests itself; the app only wakes it) |
| Load URL, restart app | `navigate` / `reload` directives; the watchdog restarts a dead WebView |
| Screenshot | `screenshot` directive → `POST /api/agent/screenshot` |
| Device info: battery, plugged, version, foreground | The agent report |
| Motion (faces only) / movement / proximity wake | On-device sensing, sent to the page as a wake event |
| Brightness from the light sensor, screensaver pixel movement | Display care: auto brightness under the server's level, a burn-in pixel shift |
| Remote admin password on :2323 | Nothing listens on the tablet: it dials out, like a Pi |

## How it talks to the server

The Pi agent's protocol, unchanged, with the panel's device token in the
`X-Panel-Token` header, exactly as the Pi agent sends it (not a bearer token):

- `GET /api/agent/config`: panel, kiosk path, screen policy, tuning, heartbeat,
  and, when the server sets one, the hidden exit's PIN (`exit_pin`, or
  `tablet.exit_pin`). An android panel also gets `camera`, the security-camera
  stream (below), the only place its URL leaves the server, `display`,
  its display care (below), and `volume`, its sound levels (below). The app reads the
  config at start, every five minutes, and when the server sends
  `agent_config`.
- `POST /api/agent/report`: every `heartbeat_seconds`. The Pi fields it can
  fill (`screen_state`, `brightness`, `agent_version`, `memory_mb`, `touched`,
  `page_painting`, `power_ok`), plus Android fields: `platform: "android"`,
  `battery` (percent), `plugged`, `charging` (charging or full),
  `battery_temp_c`, `battery_health`,
  `lockdown` (`device_owner` | `home_app` | `none`) and `app_foreground`;
  with a camera configured, `camera_streaming` and `camera_error` (a short
  reason, never the URL); and display care's `face_wake` (its state, below),
  `light_lux` and `glass_brightness` (while the kiosk is in front); and the
  motion sensor's `motion` and `motion_source` (below); and `media_volume` and
  `call_volume`, its media and call streams (0..100); and presence's
  `presence` or `presence_paused` (below); and for the admin's Device health
  page (#123, [help](help/device-health.md)), `wifi_rssi_dbm` (dBm, left out
  without Wi-Fi), `network` (`wifi` | `ethernet`), `disk_free_mb` (the app's
  storage) and `uptime_s` (seconds since the tablet started). The reply carries
  `camera_presence` to a camera in `away`.

  The rest of the report, so a heartbeat can be read field by field:

  | Field | Meaning | Where the server keeps or shows it |
  |---|---|---|
  | `restarts` | The app's own restarts since it was installed, as running totals by kind (`app`, `renderer`, `hang`, `frozen`, `kiosk`, `reboot`, `agent`, `wifi`); kinds at zero are left out | Device health: **Restarts**. A total that grew is logged once, in the screen's Activity |
  | `last_restart` | The latest one: `{kind, reason, at}` (`at` in epoch milliseconds, `reason` cut to 200 characters) | Device health: **Restarts**, "last restarted" |
  | `crashes`, `last_crash` | Crashes since install, and the last stack trace (cut to 4,000 characters) | Kept on the server (`crashes.jsonl`), a new one said once in Activity |
  | `intercom` | The app can hold an intercom call | Kept with the screen's Android health |
  | `intercom_camera` | The app can show the front camera in a call, and the tablet has one (0.24.0 and later) | Kept with the screen's Android health; a call shows the camera only when this is said and the tablet's switch is on |
  | `distribution` | `direct` or `play`: how the app was installed. A Play install updates itself, and the server never installs over it | The server does not install over a `play` app (`panels/android.py`) |
  | `voice`, `speaker` | The voice satellite's and speaker's own state (below) | The screen's page in the admin |
  | `presence`, `presence_paused` | Person and dog counts, or why counting rests (`dark`) | Presence, below |

  A value the server cannot use (out of range, an unknown kind or word) is
  dropped; the heartbeat is never refused for it. Fields the app does not
  send are read as "not said", never as broken.
- `POST /api/agent/motion`: the motion sensor changed, sent at once.
  `screen_state` is the Pi's `on` / `off` / `screensaver`; `page_painting`
  asks the page for one animation frame (no running counter, which would keep
  a resting page drawing); `power_ok` is true only as device owner.
- `WS /api/agent/ws`: the directives `screen_power`, `screensaver`,
  `brightness`, `volume` (sound levels, below), `navigate`, `reload`, `screenshot`, `remote_tap`,
  `agent_config` (fetch the config again; to the agent only), `speaker_duck`
  (the page is chiming for a message: the speaker's music dips for `seconds`; to
  the agent only), and
  `camera_presence` (whether the house is empty, for a camera in `away`); the app
  ignores Pi-only ones (`kiosk_type`, `screen_cycle`, `leave_safe_mode`).
  The screenshot is a JPEG (the server takes nothing else); a remote tap is
  in CSS pixels of the page, scaled by the WebView's scale. Liveness is the
  Pi's: answer the server's `ping`, send our own every 20 s, reconnect after
  a minute without an application frame, back off 2 s to 60 s.
- The page: the WebView loads `<server><kiosk_path>?token=<token>`, the URL a
  Pi's agent homes its kiosk to. Neither the token nor that URL is logged.
- Server discovery: `_homeframe._tcp`, then the legacy `_hadash._tcp`, over
  NSD, with the identity proof (`GET /api/agent/identity`) signed over the
  Host header the tablet sent, the same as the Pi agent. Only after five
  failed requests in a row; an adopted address that rejects the token sends
  the tablet back to the provisioned one.

The tablet is a panel with `kind: "agent"` whose report says
`platform: "android"`. The admin hides Pi-only controls (SSH install, the USB
screen port) for it, and shows battery and lockdown instead.

## Lockdown

Two levels; the setup guide says which one a tablet has and why.

1. **Device owner** (strongest; needs a tablet with no accounts on it, or a
   reset one). Set once over ADB with
   `dpm set-device-owner app.homeframe.tablet/.AdminReceiver`. The app then
   uses lock task mode: no status bar, no recents, no home, no keyguard, and
   it is pinned as the home app. Screen-off is a real `lockNow`. Silent
   self-updates through `PackageInstaller` are not built yet (a seam,
   `Lockdown.selfUpdate`); until then a room's tablet is updated over ADB
   like a TV. (Someone's personal app updates itself with the person's
   confirmation: "Updates without ADB" below.)
2. **Home app** (works on any tablet). The app is the default home screen,
   immersive full-screen, and brings itself back if anything else comes to
   the front. The status bar can still be pulled down. Screen-off dims to
   zero behind a black window, and the screen times out as normal. Bringing
   itself back from the background needs "display over other apps"
   (`appops set app.homeframe.tablet SYSTEM_ALERT_WINDOW allow`).

With neither (the app is not the home app), the watchdog never brings it
back: the tablet belongs to whoever is using it.

A hidden exit (five taps in the top-left corner within 3 seconds, then the
PIN) offers two things. **Android settings** leaves lockdown for maintenance:
lock task and the watchdog stand down for 15 minutes and the system Settings
open. **Use as my personal app** makes the device someone's own (below). The
PIN is the served `exit_pin`, else one given at provisioning; with neither the
exit is disabled. Over ADB, `am start -n app.homeframe.tablet/.ProvisionActivity
--ez maintenance true` opens the same maintenance window.

## Phone mode: a room's screen or my personal app (#90)

One app, two uses. The first screen asks **How will you use this device?**

- **As a screen for a room**: everything else on this page. Always on, the
  room's board, kiosk lock, night mode, alarms, wake word. Right for a wall
  tablet, or an old phone on a wall or a nightstand.
- **As my personal app**: the person's own board, opened on demand. No kiosk
  lock, no keep-awake, no foreground service, no wake word, no camera, no
  microphone, no alarms. None of them is started, and the microphone is never
  asked for. The camera is asked for only if **Scan a code** is tapped on the
  setup screen (the admin's QR code, docs/ADD-A-SCREEN.md), used only while
  scanning, and never once the app is set up.

The answer offered first follows the device: a phone (smallest width under
600 dp) is someone's own, a tablet a room's. A tablet set up before the choice
existed stays a room's screen after the update and is never asked.

**Pairing.** The same code as a wall's: the app says it was chosen as someone's
own (`use: "personal"` on `POST /api/pair/start`), and the admin's **Enter the
code on the screen** offers **What is it for?** with **Whose app is it?** (an
account under Rooms & people → Accounts). A personal app is a panel record
like any other (`use: "personal"`, `user_id`), with its own revocable key, no
room and no board of its own. The pairing hands the app its `use`; the admin's
choice wins over the app's.

**Its board** is its person's, by the rule a signed-in phone follows
(`rules/presence.py`, `choose_for_user`): their home board, their away board
while their person in Home Assistant is away. It reads as theirs everywhere
the server asks: their language and text size, their morning brief, their
chores (an adult's approves a spend without a PIN), and it stays where they
left it (no **Go back home**). Its person's permissions profile applies to it (docs/PERMISSIONS.md): a
Kid's personal app is a Kid's, and a profile given to the device itself under
Permissions applies as well. On a phone-sized board the phone face adds
**Today** (their next events from their own calendars) and **Your chores**
(theirs still to do, with **Done**) under the status, each shown only while it
has something to say (`pages/window-phone.js`).

**Switching** never pairs again; the key is kept:

- in the app: the room's PIN menu (**Use as my personal app**), or the personal
  app's **Settings** (the board's ⋮ menu → **App settings**, the launcher
  icon's long press, or the tile's long press) → **Use as a screen for a room
  instead**. `POST /api/agent/use`;
  becoming someone's own needs an account chosen in the admin first (409 says so);
- in the admin: the screen's **Used as** (a room's screen, or a person's own
  app), or **Make it a room screen** on the person's row under Accounts. The
  app hears it at once (a `use` directive, and `use` in its config) and opens
  the other way. A personal app the admin made a room's screen learns it at its
  next poll or open.

As someone's own, a device-owner tablet lets go: no package may lock its task,
the persistent home activity is cleared, the keyguard and status bar come
back (`Lockdown.release`); its alarms are canceled. As a room's screen again
the agent's device-owner policy puts it all back.

**Messages as notifications (#69)**, with no Google services: a message to
the person that the server routes to their phone (`messages/route.py`: not on
the screens of a room they are in) is listed by `GET /api/agent/personal`,
which the app asks on every open and, while closed, from Android's job
scheduler (`PersonalJob`, periodic, about every 15 minutes, any network). Each
new one is an Android notification once ("Messages for you" channel). While
the app is open the page's own socket shows messages at once. This is not
true push: a phone in deep doze may wait longer than 15 minutes. Instant
delivery with the app closed would need a push distributor such as
UnifiedPush/ntfy; that would be opt-in, and it is not built.

**The next-event widget**: their next event today, from their own
calendars, refreshed by the same poll. **The quick-settings tile**: runs one
scene or script the person chooses in Settings (for example Goodnight),
through `POST /api/agent/tile` and the same service funnel as any tap, so its
person's profile applies. The server refuses anything that is not a
scene or a script, a scene that sets a lock, an alarm panel or a garage
door, and a script whose name says it locks, opens the garage or arms the
alarm (`panels/personal.py`, `tile_refusal`).

### Quick add, Share to Homeframe, more widgets (#127)

All of it is someone's own app only; on a room's screen each refuses and the
Quick add shortcuts are turned off (`Quick.shortcuts`). Android: `Quick.kt`,
the pure parts in `QuickLogic.kt`. Server: `panels/quick.py`,
`panels/inbox.py`. The write routes take the app's key from the
`X-Panel-Token` header only (never its cookie or `?token=`), so no page a
browser opens can send them.

- **Quick add** (`QuickAddActivity`, a sheet over whatever is in front): the
  board's **+** and four launcher shortcuts (`res/xml/shortcuts.xml`: Add to
  list, Add event, Add task, Add meal), plus pinned ones (Settings → Home
  screen shortcuts, `Quick.pin`: the same four and Send a message, each
  `ShortcutManager.requestPinShortcut`, grayed out with the static ones when
  the app stops being someone's own). An event, a task, a list item or a
  meal, typed and added
  (the keyboard's Done, or **Add**). `GET /api/agent/personal/quick` says what
  this person may add and the defaults: their own calendar (the first of
  theirs that takes new events, `calendar_edit.supported`), the shopping list
  (the meal plan's list, else `todo.shopping_list`), dinner. An event starts
  at the next half hour at least 15 minutes away, an hour long, sent with the
  phone's offset (`QuickDefaults`). The kinds offered follow the profile: no
  calendars for a Kid (`may`), no meals for a Guest or without Mealie.
  A **task** is a to-do with a due date: `task_lists` are the to-do lists,
  those that keep a due date (`supported_features` has
  `SET_DUE_DATE_ON_ITEM`) first, the default the first of those that is not
  the shopping list (`task_list`); due today unless changed or cleared, and a
  list that keeps none gets the item without it.
- **One door per action.** `POST /api/agent/personal/do` with `kind`
  `event`, `task`, `todo`, `meal`, `chore` or `message`: an event is
  `calendar.create_event`, a task or list item `todo.add_item` (a task with
  `due_date`), both through the service funnel as
  `panel:<id>` (its person's profile and the device's own apply, as for the
  tile); a meal is Mealie's meal plan, as the wall's planner; a chore is the
  chart's `set_done` as its person (as `api/chores.py` does for this app); a
  message is below.
  403: the profile says no; 422: never as sent; 503: try again later.
- **Share to Homeframe** (`ShareActivity`, `ACTION_SEND` of `image/*`,
  `application/pdf` and `text/plain`): a file is copied into the app's own
  files first; text (with the subject above it when the app sent one,
  `ShareKind.words`) goes to the inbox only, as `text` in the same form
  (`to=inbox`, no file), kept as a `text` item.
  **Household inbox**: `POST /api/agent/personal/share` with `to=inbox` keeps
  it as a pending item (`panels/inbox.py`: the file under
  `<data>/inbox/`, checked by its first bytes to be a photo or a PDF, at most
  25 MB; a record in `household_inbox` with `status`, `kind`, `reading` and
  `proposals`). The admin sees the pending ones on **Home** and under
  Household → **Inbox** (`/api/inbox`, admin only; the file is served
  sandboxed, as the type it was checked to be).
- **Show a photo from the library** (#122, `PickPhotoActivity`, from Quick
  add's **Show a photo on a screen**): a photo the house already has, onto a
  chosen screen, without uploading anything. `GET /api/agent/personal/photos`
  lists the picture library's albums (and all of Immich for an admin's own
  app); `GET /api/agent/personal/photos/{album}` gives a page of its photos,
  newest first, thirty at a time (**Newer** / **Older**), each with a small
  picture fetched with the app's key. Then the same choice as Share's "Show
  on a screen now" (which screen, for a minute or until dismissed, an
  optional note) and `POST /api/agent/personal/show` with the photo's `ref`
  and its `album`: the server checks the photo is one of that album's and
  shows its own copy. A screen at night waits, as for a shared photo. With no
  connection it says so and nothing is queued: "now" cannot wait. Only one
  page of small pictures is held at a time (`LibraryPhotos.PAGE`).
- **Household inbox** (#52, `InboxReview.kt`, pure parts `InboxLogic.kt`):
  once the server has read a shared item (backend `inbox/`, docs/help/
  household-inbox.md), the poll's `inbox` says what waits for this person
  (`[{id, count, headline}]`, `api/inbox_phone.py` `waiting`). The app
  notifies once per item ("3 things from the school flyer"; again only when
  reading it again proposes more: `InboxNotifyPolicy`, remembered as
  `id=count`). The tap opens `InboxActivity`: `GET
  /api/agent/personal/inbox` lists each proposal with its `may` (the server
  decides: an adult whose profile may use the calendar sees the whole inbox;
  anyone else sees what they shared and approves only what their profile
  allows, so a Kid approves a list item, never an event), and
  `POST /api/agent/personal/inbox/{id}/proposals/{pid}` approves (with
  `edits`: a title, a day, a wall-clock start time; the event keeps its
  length) or rejects one. The edit is fuller since #136 (`InboxWords.
  fullEdits`): an event's place and calendar, whether it still repeats, a
  list item's list and a meal's slot, each sent only when it was changed. The
  calendars and lists offered are Quick add's (`Quick.choices()`).
  **Show on a screen now**: `to=show` with `target=screen:<id>` and
  `seconds` (60, or 600 for **Until dismissed**: the card also goes on a tap
  there) is `pictures/send.py`, as a signed-in phone's photo send, the sender
  being the app's person; someone's own app is never offered as a screen.
  Show needs a connection; offline the sheet offers the inbox instead.
- **Widgets.** **Your chores** (`ChoresWidget`, a collection widget): today's
  chores, done ones last, each row a tick (a fill-in on one mutable template
  broadcast, our own). Under them (#136) **Up for grabs** (`grabs`: a chore
  for anyone, or an away person's, `{id, name, points, from_name}`; a tap
  queues `kind: "claim"`, the chart's `claim` for the phone's person, who gets
  the points) and **Pets** (`pets`: `{id, name, fed: [{at, by_name}],
  meals?}`, nothing while Pets fed is off; a tap on a pet not fed for this
  meal queues `kind: "fed"`, the chart's `feed` by the phone's person; the
  meal reckoning is the board's `core/pets.js`, ported as `PetMeal`). Each
  heading shows only with something under it; claims and feedings still in
  the queue show at once. `fed` also takes `undo` and `again`; the widget
  sends neither (a second feeding or a take-back is the board's, which asks).
  Checked (#136) in the Android 14 emulator (Pixel Tablet, Google's launcher)
  paired as a person's own app with the demo server: the widget showed their
  chore, **Up for grabs** and **Pets**; a tap on a chore up for grabs made it
  theirs, ticked, with its points on the chart, and a tap on a pet marked it
  "Fed 7:31 PM · Sam" on the widget and the chart. Not checked on a real
  phone or another launcher. **Household** (`HouseholdWidget`): who's home (the
  `person.*` states), anything open (`binary_sensor` door, garage door,
  window or opening that is on, a garage, door or gate cover that is open;
  three named, then a count) and their next event. A Kid's or Guest's
  phone is not told what is open. The poll brings their data only for the
  widgets placed: `GET /api/agent/personal?widgets=chores,household`; the
  house's states are read at most once a minute for it.
  **Messages** (`MessagesWidget`, #241): their latest messages from the last
  week, newest first, wherever they went (a room's screens, this phone, both),
  seen or not: `widgets=messages` brings `recent_messages` (`{id, text, from,
  urgent, sent_at, live}`, five at most, `panels/personal.py`
  `recent_messages`; the words in full, as on their signed-in phone). Up to
  three rows, one at a large text size. One not seen yet is bold, and a tap
  on it opens the board and marks it seen everywhere, as its notification
  does; any other tap opens the app.
- **The Quick add tile** (`QuickAddTile`, #241): a second quick-settings tile
  beside the scene one. One tap opens Quick add over whatever is in front (an
  event, a task, a list item, a meal, or a message), as the board's **+**
  does; a locked phone is asked to unlock first. On a room's screen it is
  grayed out ("Personal app only").
- **What was checked (#241):** in the Android 14 emulator (Pixel Tablet,
  Google's launcher) paired as a person's own app with a demo server, the
  Messages widget was placed (3×2) and showed three messages, new ones bold;
  a tap on a new row opened the board, the server marked it seen and the row
  turned plain. The Quick add tile was added to quick settings and tapped:
  Quick add opened. Not checked on a real phone, a locked screen, or another
  launcher.
- **Messages from your phone** (`MessageActivity`, `Message.kt`; pure parts
  `MessageChoices` and `MessageDraft` in `QuickLogic.kt`): Quick add's
  **Message** chip and the pinned Send a message. To someone in the household
  or a room; for a person **Where they are**, **Their phone** or **Both**
  (`deliver`); **Screens** (`screens`, panel ids and TV ids) chooses the
  screens it appears on instead of the room rule (docs/MESSAGES.md,
  "Choosing the screens"); **Urgent**. `GET /api/agent/personal/quick`'s
  `message` says who and where (`people` with `phone` and `me`, `rooms`,
  `screens`) and what this phone may do: `send`, `to_rooms`,
  `choose_screens`. A Kid's phone messages people, never a room, and does
  not choose screens (as a Kid's voice: `voice/message.py`); a Guest's, or an
  ended guest, sends nothing. The server checks all of it again
  (`panels/quick.py` `_message`, then `messages/service.py` `send`, which
  refuses a screen the house does not have, someone's own app, a screen
  outside a room's message's room, and screens with "phone"). The sender is
  the app's person.
- **The offline queue** (`Outbox`, kept in the app's preferences, a shared
  file in `files/outbox/`): every add, share to the inbox, message and tick is queued
  first, with a `client_id` the phone makes up, then sent. Sent: gone.
  Refused (4xx but 401, 408, 429): gone, and a notification says why (unless
  the sheet that sent it is still open and says it). Anything else, or no
  answer: it waits, with the rest behind it in order, for a one-shot job that
  needs a network (`PersonalJob.whenOnline`, five minutes later when the
  network was there but the server was not), and for every poll and open.
  The server keeps each app's answers by `client_id` for two weeks
  (`personal_actions`), so a retry after a lost answer is answered again,
  not done again. A ticked chore shows ticked at once (`ChoresView.shown`
  applies the queued ticks) and the next answer or poll is the server's.

Signed out (unpaired, or the device a room's screen): every sheet says so
and closes, the shortcuts are grayed out, and the widgets say "Open
Homeframe to set up". Offline, the sheets offer what the server last said
(`Prefs.quickChoices`); before the first answer, Quick add offers every kind
and the message sheet asks to be opened once while connected.

Not a replacement for the Home Assistant Companion app: no location, no
sensors, no presence. The person's presence still comes from Home Assistant.

## Install and update

From the admin, like a TV: **Screens → Add a screen → Android tablet**.

1. Turn on Wireless debugging on the tablet; pair with the code it shows.
2. The server installs the app over ADB, makes it the home app, and grants
   its permissions (camera, microphone, notifications on Android 13 and later,
   battery-optimization exemption, write settings, draw over apps, usage access):
   a wall has nobody to tap Allow.
3. Optional: make it the device owner (the guide checks for accounts first).
4. The server hands the app its server address and the panel's token over
   ADB (never typed):

   ```
   am start -n app.homeframe.tablet/.ProvisionActivity --es server_url http://<server>:8080 \
     --es panel_token <token> --es discovery_secret <secret> --es panel_id <id> [--es exit_pin <pin>]
   ```

   The activity requires `android.permission.DUMP`, which the ADB shell holds
   and no ordinary app can, so another app on the tablet cannot repoint the
   panel (and its token) at a server of its choosing. After that the app
   follows the server by discovery if its address changes. `--es use
   personal` (or `room`) makes it someone's own app or a room's screen, as the
   first screen's choice does; `scripts/tiles-webview.sh` uses it to run the
   custom tiles' sandbox test in each.

**Custom tiles** do not run in the app: its board is in Android's WebView,
which opens a connection for a preconnect hint whatever the tile frame's
policy says (CUSTOM-TILES.md, "Not in Android's WebView"). The tile's card
says "Custom tiles don't run in this browser yet".

Updates use the TV update path with their own state: the tablet's APKs are a
store of their own (`<data>/tablet/apk`, newest by upload time, never mixed
with the TV's), and **update when idle** installs the newest when nobody has
touched the tablet for five minutes and its screen is resting. A device-owner
tablet will later be able to update itself silently.
`tv-app/scripts/build-tablet.sh` builds a signed release into that store.

### Fire tablets

**Untested: testers wanted.** The project has no Fire tablet. This is from
Amazon's developer documentation and the app's code (the audit is in
[store/AMAZON.md](store/AMAZON.md), with a
[real-device checklist](store/AMAZON.md#real-device-checklist) for issue #91).

Fire OS is a fork of Android and the app uses no Google service, so the same
app runs on a Fire tablet with **Fire OS 8** (Android 11): Fire 7 (2022), Fire
HD 8 (2022 and 2024), Fire HD 10 (2023), Fire Max 11 (2023), and with **Fire
OS 7** (Android 9): Fire 7 (2019), Fire HD 8 (2018 and 2020), Fire HD 10 (2019
and 2021). On Fire OS 7 it was tried only on an Android 9 emulator. Older
Fire tablets (Fire OS 6 and before, tablets to 2017) are below Android 9: use
the browser on those ([Tested hardware](HARDWARE.md)).

What Fire OS changes:

- **It cannot be the home screen.** Fire tablets keep Amazon's home screen,
  and setting a device owner is reported not to work there, so
  [lockdown](#lockdown) reports `none`: the panel runs full screen, comes
  back to the front when another app was left open (with "Display over other
  apps" allowed), and is opened from its icon after a restart. The access
  screen says so on a Fire tablet.
- **Installing it.** Amazon documents USB debugging only: **Settings → Device
  Options → About Fire Tablet**, tap the serial number seven times, then
  **Developer Options → USB debugging**, and accept "Allow USB debugging?"
  with the tablet on a computer's cable. From that computer,
  `adb install homeframe-tablet-<version>.apk` (the file from the release
  page) and pair by the code on the app's first screen. For the admin's guide
  above, which reaches the tablet over the network, use Wireless debugging if
  this Fire OS offers it, else run `adb tcpip 5555` over the cable first
  (until the tablet restarts). Opening the file on the tablet itself also
  works where Fire OS lets you allow installs from the app you open it with.
- **Updates.** From the server or the app itself, as above, when installed
  that way. Homeframe is not on Amazon's Appstore yet (a listing is
  prepared, not published); an install from there would be updated by the
  Appstore, and Amazon signs its copy with its own key,
  so the two cannot be mixed without uninstalling.
- **Battery.** Fire OS has its own battery optimization; an alarm on a
  resting Fire tablet is one of the things a tester is asked to check.

### Updates without ADB (#111)

A phone, or a tablet used as someone's personal app, is not reachable over
ADB, so the server cannot push to it. The app (the direct build only) asks
the server instead, with its own device key, and installs through Android's
package installer:

- **Asking.** `GET /api/agent/app-update` answers with the store's newest
  tablet build: `{"kind": "tablet", "build": {"package", "version_code",
  "version_name", "size", "sha256", "download"}}`, or `"build": null` when
  the store holds none. Only a build whose own manifest says
  `app.homeframe.tablet` is offered (a TV build in the wrong store never is);
  the version is read from the APK (`tv/apk_info.py`), and size and SHA-256
  once per file (`panels/app_update.py`). A device that is not the tablet app
  gets 404, an app from Google Play 409. Whether the build is newer than what
  is installed is the app's to say (its version code).
- **When.** As someone's personal app only: the closed app's poll
  (`PersonalJob`) asks at most every six hours, and a new version is said
  once, as a quiet notification ("App updates" channel, low importance, no
  sound) that opens Settings. Opening the app's **Settings** asks again
  (**App updates**: the version installed, then **Install update** when the
  server has a newer one). Nothing installs until the person taps it. A
  room's screen never asks and never shows it: the server updates it over
  ADB as before.
- **Installing.** The app downloads `GET /api/agent/app-update/apk` with its
  key (only from the server that answered: a download address on another
  host is refused), stops if it grows past the size it was told, checks the
  SHA-256, then reads the downloaded APK: it must be `app.homeframe.tablet`,
  the offered version, newer than the installed one, and signed with the
  same certificate as the installed app (or a rotated key whose lineage
  names it). Only then is it written to a `PackageInstaller` session.
  Android asks the person to confirm, and the first time asks them to allow
  installs from Homeframe ("Install unknown apps",
  `REQUEST_INSTALL_PACKAGES`): Settings says so first and opens Android's
  page for it, and the update carries on when they come back allowed.
- **The Play build** has none of this: no code (`src/play`'s `SelfUpdate` is
  empty) and no `REQUEST_INSTALL_PACKAGES` (the permission is declared in
  `src/direct/AndroidManifest.xml` only, and removed in the Play overlay).
  Play updates it.

**First install.** The admin's **Add a screen** has **Download the app**: a
link and a QR code to `/app/homeframe.apk`, the same build. It needs no
sign-in from the house's own network (the trusted networks under Settings →
Network, the rule pairing by code follows) and a signed-in account from
outside it.

As built on the server (`backend/homeframe/panels/android.py`, routes under
`/api/panels/{id}/android/…`):

- The server address handed to the app is the one the admin was opened on,
  as the Pi installer does — not the TVs' address, which is the TV listener
  and does not serve `/api/agent`. The provision call takes an explicit
  `server_url` to override it.
- The token is minted on provision and stored only once `am start` took it,
  so a failed hand-over leaves the old one working. It and the discovery
  secret never appear in a response or a log line.
- Wireless debugging moves to a new port whenever the tablet restarts, and
  some tablets switch it off then. The app switches it back on (it is granted
  `WRITE_SECURE_SETTINGS` at install), and when the remembered address no
  longer answers the server tries the tablet's open high ports with `adb
  connect`: only the debugging port of a tablet that trusts this server's key
  connects, and that address is remembered. An address typed in the guide is
  used as given.
- Reached over Wireless debugging, the server switches the tablet's adbd to
  classic network ADB on 5555 (`adb tcpip 5555`) and remembers that address:
  it keeps listening through a Wi-Fi reconnect, where Wireless debugging
  turns itself off (the living room tablet, 2026-11-28), until the tablet
  restarts. The order it tries is the remembered address, 5555, then the
  port scan (the kernel's whole ephemeral range, 30000-61000). A reporting
  tablet's link is looked at in the background half-hourly, five-minutely
  while lost; the finding is the panel's `android.adb_reachable` in the
  admin (with `adb_checked_at`).
- The first report with `platform: "android"` on a Fully panel turns it into
  an agent and the Fully bridge lets go of it. **Switch back to Fully** puts
  `kind` back, rotates the token (re-pointing Fully, cutting the app off) and
  watches it again.
- **WebView debugging** (Chrome DevTools on the board, which the frame probes
  such as `probe/realdrops.py` drive over `adb forward
  tcp:<port> localabstract:webview_devtools_remote_<pid>`) is off in release
  builds. A debug build has it on. On a release build it is turned on per
  tablet, over ADB only, by
  `PUT /api/panels/{id}/android/webview-debugging` `{"on": true}` (audited),
  which sends `am start -n app.homeframe.tablet/.ProvisionActivity --es
  webview_debug on`; `{"on": false}` (`--es webview_debug off`) turns it off
  again. ProvisionActivity takes intents only from the ADB shell
  (`android.permission.DUMP`), so no app on the tablet can turn it on. The
  app keeps the setting across restarts, so turn it off when the measuring
  is done.

## Senses (wake and who is looking)

- **Dock:** the page hears the charger straight from the app: `window.__hfPlugged`
  (true/false) when a page loads, and a `homeframe-power` event (`detail.plugged`)
  on every plug change. A window board's handheld tiles follow it at once; the
  board's `handheld.entity` is only the fallback for a tablet that cannot say.
- **Wake:** proximity, movement (accelerometer) and the front camera at a low
  frame rate while resting: a face makes a wake event. Detection runs on the
  tablet; no frame leaves it or is stored. Each wake reaches the page as
  `window.dispatchEvent(new CustomEvent('homeframe-sensed', {detail: {kind}}))`
  with `kind` one of `proximity`, `movement`, `touch` (the tap that woke a
  black screen, which the app keeps from reaching the page) and `motion` (a
  face). All run while the panel is in front; the page wakes from its rest on
  any of them (`core/fully-wake.js`) and tells the server it is in use. A
  device-owner tablet that is really off is woken by the server, not by these.
  Face wake is below, under display care.
- **Who is looking** (built, `backend/homeframe/rules/looking.py`; any screen,
  not only a tablet): the server listens to Frigate's face recognition on its
  MQTT connection (`frigate/tracked_object_update`, type `face`, and
  `frigate/events` with a `[name, score]` sub label; the shapes and their
  source are in `frigate/faces.py`). A screen's `looking.face_camera` names
  the Frigate camera whose faces count as at the screen: the tablet's own
  stream once it is a Frigate camera, or a room camera that sees the screen's
  viewer; a Pi or PC screen can use its own camera instead
  (`looking.own_camera`: single stills asked of Frigate's recognizer,
  [WALL-VOICE.md](WALL-VOICE.md)). A household person (by `Person.frigate_face`, default the entity's
  own name) at or above the screen's `min_score` (0.85) is greeted at most once
  per `cooldown_minutes` (10): the screen wakes as a touch wakes it and gets a
  `greet` directive, `{person_id, entity_id, name, photo_url?, lines, seconds}`,
  which the window shows as a gentle card for eight seconds (or until a tap),
  behind any open sheet. The lines are chosen on the server: the person's next
  event today or tomorrow (their own calendar, else the board's), notes that
  start with their name, else the weather. For ten minutes the person is the
  screen's viewer: board presence rules with `when.viewer` apply (a greeting
  whose board changes waits for the new page), Home Assistant reads
  `sensor.<panel>_viewer` (name or `none`; `person_id`, `score`, `at`), and the
  panel's history has a `viewer` line. At night (the screen scheduler's
  `is_night`) nothing wakes, no card is shown and no board is pushed; the
  viewer is only recorded. Unknown names, low scores and people outside the
  household are ignored.

## Security camera

Separate from the wake senses above, and off until the admin turns it on: the
tablet's front camera as one more Frigate camera. The app pushes it to a
go2rtc server; Frigate takes the stream from go2rtc for detection, recording
and face recognition. Nothing is recorded or stored on the tablet, and the
Homeframe server never touches the video.

A wall screen with a camera has the same feature, with the same setting and
the same editor: [WALL-VOICE.md](WALL-VOICE.md), The house camera.

As built:

- **The setting** (per panel, `camera_stream`): `mode` (`off`, the default;
  `always`; or `away`, only when nobody is home, below), `url`,
  `only_when_plugged` (default on), `resolution` (default 1280x720), `fps`
  (default 5), `bitrate_kbps` (default 1200) and `motion_sensor` (default off,
  under Motion sensor). Edited on the screen's console under **Security
  camera** (`PUT /api/panels/{id}/android/camera`; absent fields are kept,
  `url: null` clears it, and any mode but `off` needs a URL). `enabled` is
  kept beside `mode` for clients from before it: it reads "on in some mode",
  and setting it maps to `off`, or from `off` to `always` (a record saved
  before `mode` existed reads as `always` when it was on). Only a panel whose
  app reports `platform: "android"` has one.
- **Only when nobody is home** (`mode: "away"`). The server, not the tablet,
  decides whether the house is empty: every household person (the people kept
  under Household, by their `person.*` entity) known to be away, read exactly
  as the camera rule's "nobody is home" gate reads them (`rules/camera.py`
  `house_empty`; `panels/tablet_presence.py`). It is three-valued and privacy
  first: one person home is "not empty", and no people kept, or one person
  `unknown`/`unavailable` with nobody known home, is "unknown", which keeps the
  camera off. The answer reaches the tablet as a `camera_presence` directive
  (`{"house_empty": true|false|null}`) on its agent socket the moment it
  changes (debounced 0.3 s), as `house_empty` in its agent config `camera`,
  and as `camera_presence` in every heartbeat reply, so a socket that was
  down catches up within one heartbeat. The app forgets an answer it has not
  heard again for three minutes (`HousePresence`): cut off from the server, it
  cannot know somebody came home, so it stops. The server holds the
  household's person entities only while some tablet is in `away`, and looks
  again every minute and on every Home Assistant reconnect. The plugged-in,
  temperature and permission guards below apply on top. While it waits, the
  report's `camera_error` says `waiting: someone is home` or `waiting:
  presence unknown`, and the console shows the server's answer and its reason
  ("everyone is away", "someone is home", "a household member's presence is
  unknown", "no household people are set up") under the mode. An app from
  before modes reads only `enabled`, which the server sends as true in `away`
  only while the house is empty right now; such an app takes changes at its
  five-minutely config read, never streaming on a guess.
- **The URL** is an RTSP publish URL, `rtsp://<go2rtc host>:8554/<stream
  name>`, for example `rtsp://192.0.2.10:8554/hall_tablet`, and may carry a
  user and password. The whole URL is a secret: it lives in the encrypted
  secret store (`tablet.<id>.camera_url`, like the exit PIN), never in the
  panel record, a log line or the audit detail, and the admin only ever gets
  it masked (`rtsp://***@192.0.2.10:8554/hall_tablet`). A URL that fails the
  check (`rtsp://`, a host, a port in range, a stream name, no query) is
  refused with a reason that does not repeat it. It reaches the tablet in its
  own agent config as `camera`, and nowhere else; deleting the panel deletes
  it.
- **On the tablet** (`CameraStreamer.kt`, `Rtsp.kt`, `CameraPolicy.kt`): the
  agent service checks every ten seconds (and on a config change) whether to
  stream. It does when the setting is on with a URL, the tablet is plugged in
  (unless `only_when_plugged` is off) and the battery is under 42 °C; at 42 °C
  it stops and reports `too hot`, and starts again below 39 °C. The screen
  does not matter: it streams with the screen off, resting or locked. Camera2
  opens the front camera at the offered size nearest the setting (never
  bigger when a smaller one exists) and an exposure frame-rate range around
  `fps`, into the hardware H.264 encoder (MediaCodec, surface input, a key
  frame every 2 s, frames above `fps` dropped). The app's own minimal RTSP
  publisher (no library: RootEncoder, the obvious candidate, is published only
  on JitPack and needs a newer toolchain) sends OPTIONS, ANNOUNCE (an SDP with
  the stream's SPS/PPS), SETUP (`RTP/AVP/TCP;interleaved=0-1;mode=record`) and
  RECORD, Basic or Digest sign-in when the server asks, then RTP (RFC 6184:
  single NAL units and FU-A, parameter sets before each key frame)
  interleaved on the same TCP connection. A lost connection, a stalled camera
  or a refusal tears everything down and tries again after 2 s, doubling to a
  minute (reset after a session that ran 30 s). The report's `camera_error`
  says why it is not streaming: `unplugged`, `too hot (43.1 °C)`, `no camera
  permission`, `server unreachable`, `server refused the user and password`,
  `camera taken by another app`, `camera not allowed in the background`, and
  so on.
- **Android's rules:** the camera runs in the agent's foreground service,
  which takes the `camera` foreground-service type while streaming
  (`FOREGROUND_SERVICE_CAMERA` on Android 14+). Android grants that type only
  while the app may use the camera, normally while the kiosk is (or has just
  been) in front, which a home-app or device-owner tablet nearly always is;
  when Android refuses, the report says `camera not allowed in the
  background` and the service tries again. The `CAMERA` permission is
  granted over ADB at install (`pm grant`, the `camera` grant), as nobody is
  there to tap Allow.
- **The server** keeps `camera_streaming` and `camera_error` in the tablet's
  record (any URL-shaped text in an error is cut out), shows them in the
  console's facts, and records a `camera` panel event when streaming starts or
  stops or its reason changes. Recognizing *who* a face is stays Frigate's
  business, on the server side; that *a* face is at the glass, for waking,
  the tablet sees itself, from the same camera session (face wake, below).

### The camera in an intercom call (#242)

Since 0.24.0 a tablet can show its front camera to the other end of a live
intercom call ([INTERCOM.md](INTERCOM.md#a-tablets-camera-in-a-call)), when
the household turned that on for the tablet. It is off as it comes, and with
it off the app does nothing new.

The app does it, not the page: Android gives a WebView no camera unless the
app passes the permission through, and the page's camera would then fight the
app's own for it. So `CallCamera.kt` follows the call's `intercom` directive
as `Intercom.kt` does for the sound:

- **When** (`CallCameraPlan`): the view says `video.send` and `video.native`
  and not `video.off`, the call is live, the kiosk is in front and the tablet
  is not hot. Anything else closes the camera.
- **One owner of the camera** (`CameraHandover`, `CameraOwners`): a call
  first, then the security camera's stream, then the app's own small camera
  for face wake, the motion sensor and counting. Before the call opens the
  camera, face wake and the others close theirs and the stream ends
  (`camera_error` says "paused for a call"); when the call closes it they
  start again by themselves.
- **What is sent**: a JPEG about eight times a second, at most 640 wide,
  turned upright for the way the tablet is held (`CallFrame`), on
  `WS /api/intercom/video?call=<id>&send=1`. The camera opens when the server
  has taken that socket and closes when it ends. Every other picture is also
  handed to the page (`homeframe-call-camera`), which shows it mirrored beside
  "Your camera is on".
- **The permission**: asked by Android the first time a live call needs it,
  once a call. Refused, the page says the call is sound only. A tablet where
  the app is the device owner ([lockdown](#lockdown)) does not ask: the app
  grants itself the camera (`DevicePolicyManager.setPermissionGrantState`,
  `Lockdown.grantCamera`) at every start of its service and again when a call
  needs it, so a permission that was reset, or never given because the tablet
  was set up by hand, does not leave a room's screen without its camera. It
  is granted by policy, so Android's settings cannot switch it off while the
  tablet is a room's screen; **Use as my personal app** hands the choice back
  (still granted, the person's own to change). Checked in the Android 14
  emulator (Pixel Tablet) only: installed without the camera, set as device
  owner with `dpm set-device-owner`, the camera was granted by the app at its
  start (`dumpsys package`: granted, policy fixed); the same app started
  without being the device owner left it ungranted. Not checked on a real
  tablet.

Nothing is recorded or kept on the tablet.

## Motion sensor

`binary_sensor.<tablet>_motion` in Home Assistant: movement in front of the
tablet, read off the front camera's frames on the tablet (`Motion.kt`). No
frame leaves the tablet and none is kept; what is kept between frames is a
grid of averages, a few hundred numbers.

- **Whose frames.** Only frames the camera is already taking: the security
  camera's stream (its small face output) or face wake's own low-rate camera
  while the screen rests. The camera is never opened for motion alone unless
  the per-tablet **Motion sensor** setting is on (`camera_stream.motion_sensor`,
  default off); then, when neither the stream nor face wake has it, the app
  opens it the way face wake does (about 640×480, the lowest frame rate
  offered), under the stream's own guards: not at 42 °C and up (until under
  39 °C), not unplugged when the camera is set to run only plugged in, and with
  the `camera` foreground-service type so it keeps running with the screen
  off. The report's `motion_source` says which: `stream`, `face_wake` or
  `motion_sensor`; `motion` is absent while no frames are read.
- **How.** Two frames a second at most. The Y plane is averaged into a 16×12
  grid (every 4th pixel each way), the picture's overall mean is taken out (so
  auto exposure, or a lamp switched on, is not motion), and a frame moves when
  at least 3 cells changed by 14 levels or more against the last frame looked
  at. A frame more than 3 s after the last is a new baseline. Debounced: on
  after two moving frames in a row, off after 30 s with nothing moving, frames
  or not (the camera may have closed).
- **To Home Assistant.** Each change goes to the server at once
  (`POST /api/agent/motion`, `{"motion": bool, "source": ...}`, the panel
  token), which publishes it retained on `hadash/<panel>/motion/state`; the
  report carries the same value every heartbeat (`motion`, `motion_source`),
  which also corrects a lost post and is what the console's facts show. The
  entity is announced (MQTT discovery, on the panel's device, with its
  availability) only for a tablet whose camera ever looks: face wake on, the
  security camera in any mode, or the motion sensor setting on. Turn all
  three off and the entity is removed rather than left reading stale.
- **Where it does not see.** With the screen in use (face wake does not look)
  and no stream and the setting off, there are no frames, and the sensor goes
  off after its 30 s. That gap is the point of the setting.

### Battery and heat

The camera is the costliest thing the app runs. Measured costs vary by tablet;
these are the shapes to expect:

- **The motion signal itself is close to free.** Two looks a second at a few
  hundred grid cells, on frames already in memory: a fraction of a percent of
  one core. It never opens the camera by itself.
- **The security camera** is the camera sensor, the ISP and the hardware H.264
  encoder running all day: on a typical 10" tablet roughly 1–2 W, which on
  battery is a few hours, and several degrees of warmth on the back. That is
  why it runs only plugged in by default, and stops at 42 °C (battery
  temperature) until it is back under 39 °C. In `away` it runs only while the
  house is empty, which for most households is a third of the day or less.
- **The motion sensor setting** keeps the camera open at its lowest rate with
  no encoder: well under the stream's cost, still the camera's (roughly half a
  watt to a watt), and on a charger all day it adds warmth to a battery that
  already lives at its charge limit. It follows the stream's guards (no camera
  at 42 °C, none unplugged when the camera is plugged-in only). Leave it off
  unless the motion entity is needed while the screen is in use.
- **Face wake** opens the camera only while the screen rests and the kiosk is
  in front (see Display care); motion reads those frames at no extra cost.

## Sensors in Home Assistant

What the tablet knows about itself, as entities on its device in Home
Assistant (#85). The app already sends every one of these in its report, for
the console's facts and for battery care; nothing new runs on the tablet for
them, and no camera is opened for them.

| Entity | Device class, unit | From the report's | When it exists |
| --- | --- | --- | --- |
| **Battery** | `battery`, % | `battery` | always |
| **Plugged in** | `plug` | `plugged` | always |
| **Charging** | `battery_charging` | `charging` | an app that says so (plugged in and not charging is a tablet holding at its charge limit, or a failing charger) |
| **Battery temperature** | `temperature`, °C (diagnostic) | `battery_temp_c` | once reported |
| **Illuminance** | `illuminance`, lx | `light_lux` | a tablet with a light sensor, once it has reported a level |
| **Motion** | `motion` | `motion` | a tablet whose camera ever looks (see *Motion sensor* above) |
| **Motion detected** | an `event` entity, device class `motion`, one event type `motion` | each time `motion` goes from off to on | with **Motion** |
| **Proximity** | `occupancy` | `proximity` | a tablet with a proximity sensor, once the app (0.23.0 and later) has said what it reads |
| **Screen** | switch (MQTT), or on / off / screensaver (the integration) | `screen_state` | always |

- **Two ways in, never both.** With an MQTT broker set up they are published
  over MQTT discovery (`mqtt/discovery.py`; `hadash/<panel>/charging/state`
  and `.../illuminance/state` beside the battery and motion topics), each with
  the panel's availability. Without one, the Homeframe integration makes the
  same entities from `sensors` in `GET /api/integration/v1/screens`
  (`custom_components/homeframe/sensor.py`, `binary_sensor.py`). A screen whose
  entities MQTT publishes gets none from the integration.
- **How often.** The report is every 30 seconds, and the integration polls
  every 30 seconds, so a reading is at most about a minute old there. Over
  MQTT, motion is published the moment the app says it changed. The light
  level is smoothed on the tablet over about four seconds, and the server
  publishes it over MQTT only when it has moved by 15% of the last published
  level and by at least 2 lux (whole lux; a tenth under ten): a light sensor
  never reads the same twice, and every state is a row in Home Assistant's
  recorder.
- **The light level has gaps.** The app reads the light sensor only while its
  kiosk is in front; with another app in front the level is not reported, and
  the entity keeps its last value over MQTT (it reads unknown through the
  integration) until the kiosk is back. A tablet with no light sensor never
  has the entity.
- **Motion as an event** (#112). `event.<tablet>_motion_detected` fires once
  each time motion starts (`hadash/<panel>/motion/event`, not retained), for
  an automation that should run once per arrival rather than watch a state.
  Nothing fires when Home Assistant or Homeframe restarts with motion already
  on. Over MQTT it arrives at once. Without a broker the integration has the
  same entity (#247): it polls, and a poll cannot carry an event, so the
  server says when motion last began (`sensors.motion_started`, an ISO time,
  absent until motion has begun once since the server started) and the event
  fires when that time has changed, at the next poll: within 30 seconds, and
  once however often motion began in between.
- **Proximity** (#112). On when something is close to the tablet's proximity
  sensor (a hand, somebody leaning in), off when it has gone. The app tells
  the server each change (`POST /api/agent/proximity` `{near}`) once the
  reading has held for half a second (0.23.3 and later, `NearDebounce`; the
  first reading is said at once, and 0.23.0 said every change), so a sensor
  that flickers at its threshold is one change. The server puts up with
  chatter all the same (#247): a value it already has is not published
  again, and past six changes in a row from one tablet the rest are kept but
  not published, one more every two seconds; the tablet's next report
  publishes what was kept. The app
  repeats the reading in its report (`proximity`); over MQTT it is
  `hadash/<panel>/proximity/state`, through the integration `sensors.proximity`.
  The sensor is read only while the kiosk is in front: when another app comes
  to the front the app says "not near" and reports nothing until it is back.
  Many tablets have no proximity sensor, or one that only tells near from
  far at a few centimeters; a tablet without one never has the entity.
- **Not published.** The accelerometer wakes the screen (see *Senses*) and is
  not reported to the server, so it is not an entity.

## Presence (people and dogs)

Off until the admin turns it on (`presence: {enabled, fps}` in the agent config
and heartbeat reply; `fps` default 1, 0.1–5). While it is on and the kiosk is in
front (screen in use, resting or black, night included), the front camera's
frames are counted on the tablet: MediaPipe Tasks' object detector with
EfficientDet-Lite0 (int8, COCO, Apache-2.0; the 4.6 MB model is in the app's
assets, nothing is downloaded). COCO `person` and `dog` at a score of 0.5 or
more count. No frame, crop or embedding leaves the tablet or is stored: a frame
is shrunk to a 320-pixel picture in memory, looked at, and dropped.

- **One camera.** Presence reads the frames of face wake's own low-rate camera
  (`FaceSense`), which opens for it as it opens for the motion sensor: one
  camera session feeds face wake, motion and presence. The detector runs on its
  own thread, so face wake is never held up; a frame that arrives while the
  last is still being looked at is skipped.
- **Never while the security stream holds the camera.** The stream's frames
  are the stream's: presence does not look, and the report has no `presence`.
  Face wake keeps working from the stream as before.
- **Stops** when the kiosk goes behind (or the display really goes off), when
  the camera permission is missing, when the setting is off, and while the
  camera is too hot (the security camera's 42 °C / 39 °C). Stopping forgets the
  counts.
- **Rests in the dark** (app 0.12.0). It counts only while the room is lit or
  the screen is awake. With the screen asleep (a resting face, black or off)
  and the light sensor at 5 lux or less for a minute, presence pauses and lets
  the camera go (unless face wake or the motion sensor still need it; the
  security stream is separate and unaffected). At 15 lux or more, or when the
  screen wakes, it counts again at once; between the two it stays as it was. A
  tablet without a light sensor never pauses. In a dark bedroom the detector
  saw only noise (counts flapping 0 to 1) and cost about 15% of a core all night.
- **Paused is unknown, never 0.** While paused the report has
  `presence_paused: "dark"` instead of `presence`. The server drops the
  tablet's counts at once (the `_people` and `_dogs` sensors read `unknown`,
  as for a stale report) and bedroom presence forgets the tablet: it neither
  occupies nor clears the room. `GET /api/panels/{id}/android/presence` shows
  `paused: "dark"`.
- **The report** (`POST /api/agent/report`): `presence: {people, dogs, light,
  at, fps}`, the most people and dogs any frame in the last 10 s saw, the last
  frame's mean luma (0..1, a darkness hint), its time (epoch ms) and the frames
  actually looked at a second. Absent while presence is not looking (paused in
  the dark: `presence_paused` instead), or when no frame has been looked at for
  10 s. A change in the counts sends the next
  report at once rather than at the heartbeat, at most every 5 s.
- **Cost.** One small inference a second on the CPU, on top of the low-rate
  camera face wake already runs; Android's camera-in-use indicator stays lit
  while presence is on. The native library adds about 18 MB to the APK (ARM
  only: the app is built for `arm64-v8a` and `armeabi-v7a`).

## Display care

What the app does for its own glass, on the tablet. Per tablet, all on by
default, edited on the screen's console under **Display care**
(`PUT /api/panels/{id}/android/display`; absent fields are kept) and served
in the agent config as `display`: `face_wake`, `auto_brightness`,
`burn_in_shift`, `burn_in_minutes` (1–60, default 3) and `burn_in_px` (1–12,
default 4). A change sends `agent_config`, so the tablet takes it at once.
The kiosk runs all three on a half-second tick while it is in front
(`KioskActivity.care`; the pure rules are in `Care.kt`).

- **Wake on a face.** While the screen rests on a face the page wears, or is
  black with the display still awake (the black window before the tablet's
  own timeout), the front camera looks for a face; a face makes the
  `homeframe-sensed` wake with `kind: "motion"`, which the page treats like a
  proximity wake. It does not look while the screen is in use (nothing to
  wake), with the display really off, with another app in front, or on the
  night face (somebody passing a bedroom tablet at 2 a.m. must not light it;
  the proximity sensor still does). Detection is Android's own
  `android.media.FaceDetector` on a small gray copy of the frame (long side
  480 px, turned upright from the sensor's and the display's rotation): it is
  in every Android, needs no Play Services or downloaded model, and nothing
  in it phones home. ML Kit's bundled face detector was the other candidate;
  it adds several MB of native code and Google's usage logging, for a job
  where "is there a frontal face at arm's length" is enough. At most two
  frames a second are looked at, a face must be in two looked-at frames in a
  row (one odd frame is not a person), and after a wake it rests ten seconds.
  No frame is stored or sent: each is copied into memory, looked at, and
  dropped.
- **One camera, two users.** The security camera (above) holds the front
  camera whenever it is wanted, and Android hands a camera to its newest
  opener, so a second open would cut the stream. So face wake never opens it
  while the stream is wanted: the stream's capture session carries a second,
  small YUV output (about 640 px on the long side, the stream's shape) beside
  the encoder's, and face wake reads from that. Camera2 guarantees an
  encoder-sized private stream (up to 1080p) with a preview-sized YUV one on every hardware
  level, LEGACY included; a camera that refuses the pair anyway streams
  without it (and face wake reports `no frames from the camera stream`). The
  frames are drained always and looked at only while resting. The other
  route, leaving wake to Frigate's recognition (`rules/looking.py` greet), was
  not enough on its own: it wakes only for a recognized household member
  whose screen has a face camera, not at night, and a round trip through
  go2rtc, Frigate and MQTT later. With the stream off, face wake opens the
  front camera itself (the smallest YUV size near 640×480, the lowest frame
  rate offered) only while it is looking, and closes it the moment the
  screen is in use; the stream, when it starts, waits for it to close first.
  The report's `face_wake` says which: `off`, `idle` (not looking now),
  `watching` (its own camera), `watching_stream`, or why it cannot look
  (`no camera permission`, `camera taken by another app`, ...); the console
  shows it among the tablet's facts.
- **Brightness from the light sensor.** The server's `brightness` (the day
  level, or the night dim it sends) is the ceiling: a dark room takes the
  screen to a quarter of it, a lit room (about 300 lux and up) to all of it,
  on a log curve. The night face stays at the bottom of that range whatever
  the room. No flicker: the reading is smoothed over about four seconds, a
  new level is taken only when it is 8% of the range away from the one in
  use, and the glass walks to it three points per tick; a new ceiling from
  the server applies at once. Without a light sensor it is the server's level,
  as before. The report's `brightness` stays the server's level;
  `glass_brightness` is what is on the glass, and `light_lux` the room.
- **Brightness from Home Assistant instead.** A screen can take its daytime
  brightness from a Home Assistant entity rather than the tablet's own light
  sensor (Screens → the screen → Night and resting → **Brightness follows**;
  `screen.brightness_follows`, `brightness_min` default 10, `brightness_max`
  default 100, off by default). The server watches the entity and sends the
  level as the ordinary `brightness` directive (`rules/brightness.py`,
  `rules/screen.py`):
  - a light level sensor (device class `illuminance`, or a unit of lux): dark
    is the dimmest, about 300 lux and up the brightest, on a log curve;
  - a light: its own brightness as a percentage, kept inside the two limits
    (off is the dimmest);
  - anything else with a number for a state (`number`, `input_number`, a
    template sensor): read as 0 to 100, kept inside the two limits.

  While it is set, `display.auto_brightness` is served to the app as off (the
  saved setting is untouched), so the level is the level and not a ceiling the
  tablet dims under. Night wins: inside its night the screen wears its night
  brightness whatever the entity says, and gets the entity's level again in
  the morning. A level is sent when it has moved 3 points and at most every
  15 seconds, and repeated every 5 minutes. A new level is walked to, not
  jumped to (#112): the directive carries `ramp_ms` (3000) and the tablet app
  (0.23.0 and later, `BrightnessRamp`) moves the glass there a point at a
  time over those three seconds; the first level after a wake or a night, and
  a repeat of the same level, are at once. A Pi or mini PC walks there too
  (screen agent 0.7.17 and later, #247): a backlight device in steps of a
  tenth of a second or more, never writing the same raw value twice; a
  monitor dimmed over its cable (DDC/CI) in three writes at most, a second
  apart, because a write over the cable is slow. A newer level ends a walk
  on its way. A write that fails or is not answered ends it as well, with no
  step after it, and what follows is what follows any failed write (the
  level the walk was going to, after the usual wait); a backlight whose last
  write failed, or that is left alone, is not walked at all. An older agent
  and an older app ignore `ramp_ms` and jump, as before. An entity that is
  unavailable
  keeps the last level it gave (the screen's day level if it never gave one).
  The same setting works on a Pi wall screen with a backlight the agent can
  set; a Pi's own night dimming is unchanged. Screens driven by Fully Kiosk
  or an adopted kiosk app do not follow it.
- **Burn-in care.** Every `burn_in_minutes` the WebView moves one pixel, as a
  transform (`translationX/Y`, no reflow), along a snake through every point
  of the square `burn_in_px` around where it belongs and back, so no edge
  sits still and no step is a jump. It moves only while lit and nobody has
  touched it for a minute (a page moving under a finger is a missed tap). A
  wall board and its resting faces show the same tiles, clock and labels for
  hours, so anything lit and untouched counts as static. The black margin it
  leaves is at most a few pixels on one edge.

## Voice satellite

The tablet as a Home Assistant voice satellite, in place of a Voice PE: the wake
word is heard on the tablet, the speech after it goes to Home Assistant's Assist
pipeline, and the reply is spoken on the tablet. Off until the admin turns it on.
Built from Ava (github.com/brownard/Ava, Apache-2.0; `tv-app/third_party/ava`).

- **The setting** (per tablet, `tablet_voice`): `enabled` (default off),
  `wake_word` (default `okay_nabu`), `second_wake_word` (default `hey_jarvis`,
  null for none) and `name`, the ESPHome device name (default
  `homeframe-<panel id>`). Edited on the screen's console under **Voice
  satellite** (`PUT /api/panels/{id}/android/voice`; absent fields are kept,
  `second_wake_word: null` clears it, `name: ""` goes back to the default) and
  served in the agent config as `voice`, with the name resolved as
  `device_name`. A change sends `agent_config`.
- **Wake word sensitivity** (`sensitivity`: `less`, `more`, `most`, or null for
  each model's own cutoff; #275). The app applies the Pi agent's math
  (docs/WALL-VOICE.md): the threshold is `1 - (1 - probability_cutoff) * factor`
  with factors 0.5, 2 and 4, clamped to 0.05-0.995 (`WakeSensitivity` in
  `voice/WakeWords.kt`). The two wake words only, never the stop word. The
  detector reads the level on every window, so a change applies as soon as the
  config is read again, with no restart. Unlike a wall's satellite, no value from
  Home Assistant competes with it: the tablet has no sensitivity entity.
- **On the tablet** (`voice/`): an ESPHome native API device on TCP 6053, the
  protocol a Voice PE speaks, advertised over mDNS as `<device_name>._esphomelib._tcp`
  with ESPHome's TXT records (`mac`, `version`, `friendly_name`, `platform`,
  `board`, `network`). Plaintext only: no `api_encryption` record, so Home
  Assistant asks for no key (Noise encryption is not built). Its MAC is made up
  once and kept, and is Home Assistant's id for it. What it offers:
  - the voice assistant (wake word, Assist with streamed audio, replies, timers,
    announcements, follow-up questions);
  - wake word choice from Home Assistant: the device page's wake word select is the
    API's voice assistant configuration (`VoiceAssistantConfigurationRequest`,
    `...Response`, `...SetConfiguration`); at most two at once. The bundled models
    are Okay Nabu (the Voice PE's multilingual one), Hey Jarvis, Hey Mycroft and
    Alexa, plus the Voice PE's "stop" word, which stops a reply or a ringing
    timer. A choice made in Home Assistant holds until the server's own choice
    changes;
  - `media_player.<name>_media_player`: plays a URL or an announcement; its volume
    and mute are the tablet's media stream (`STREAM_MUSIC`), so what Home Assistant
    sets is what the volume keys show, and they move together;
  - `switch.<name>_mute_microphone` (the microphone is closed, nothing is heard,
    not even the wake word) and `switch.<name>_enable_wake_sound`.
- **Listening.** 16 kHz mono from `AudioRecord` (voice-recognition source) through
  microWakeWord (TensorFlow Lite Micro's front end in C, the models on LiteRT), on
  the tablet. Nothing leaves it until a wake word: then the chime, and the speech
  streams to Home Assistant until its pipeline says the speaker stopped. A timer
  rings with the Voice PE's sound until the wake word or "stop", at most fifteen
  minutes.
- **The screen and the page.** The wake word wakes the screen as a touch does and
  sends the page the usual wake (`homeframe-sensed`, `kind: "voice"`). The page
  hears the satellite as
  `window.dispatchEvent(new CustomEvent('homeframe-voice', {detail: {state, text?}}))`
  with `state` one of `listening`, `thinking`, `replying`, `error` and `idle`, and
  `text` the words heard (`thinking`) then the reply (`replying`); the last one is
  also in `window.__hfVoice`, and a page that loads mid-run is sent it again.
  Timers come as `homeframe-voice-timers`, `{timers: [{id, name, state
  (running | paused | ringing), seconds_left, total_seconds}]}`, soonest first,
  whenever they change. No overlay draws these yet.
- **Other sounds.** Replies play on the assistant usage (the media stream's
  volume), announcements too, media on the media usage, each at its own sound
  level (below). No audio focus is taken:
  an alarm (the alarm stream, the native ring or the page's) is never paused or
  ducked by a reply; the reply plays over it. The sleep sound is ducked to 15% of
  its level while the satellite listens, thinks or speaks, and comes back after.
- **Android's rules.** `RECORD_AUDIO` is granted over ADB at install (the
  `microphone` grant). The microphone runs in the agent's foreground service, which
  takes the `microphone` foreground-service type beside `camera` when the stream
  wants it (Android 14+ grants it only while the app may use the microphone,
  normally with the kiosk in front, as for the camera); refused, the service tries
  again every ten seconds and the microphone stays shut meanwhile. While the
  satellite is on it holds a partial wake lock and a Wi-Fi lock, so it hears the
  wake word and Home Assistant can reach it with the screen off.
- **On trial before the server knows voice.** A server from before this setting
  serves no `voice`; then, and only then, an ADB switch turns the satellite on:
  `am start -n app.homeframe.tablet/.ProvisionActivity --es voice_trial on` (or
  `off`). Once the server serves `voice` it decides and the switch is not heard.
- **The report** carries `voice: {state, connected, muted, media_volume, error?}`
  while the satellite is on (the server keeps nothing of it yet: a later step can
  show it and read the media volume).
- **Pairing with Home Assistant.** Turn it on, then in Home Assistant: Settings →
  Devices & services → the discovered ESPHome device `<device_name>` → Configure
  (or Add integration → ESPHome → host `<tablet ip>`, port 6053, no encryption
  key) → finish the voice assistant wizard (pick the pipeline, the wake word).

## The tablet as a speaker (#85)

The tablet joins the house's audio: Music Assistant plays on it in sync with the
other speakers, and Home Assistant can play announcements, chimes and links on it.
Off until the admin turns it on for that screen.

While it plays, the tablet's own board shows Now Playing for it (#128,
[MUSIC-MODE.md](MUSIC-MODE.md), Surfaces): the server's hello names the
tablet's players (`players.own`: the ESPHome media player below, and the Music
Assistant player that carries the screen's name) and the media players in its
room (`players.room`), and the card follows the tablet first.

- **The setting** (per tablet, `tablet_speaker`): `enabled` (default off) and
  `server_url`, Music Assistant's Sendspin server (default none: the Music
  Assistant connection's host on Sendspin's port, `ws://<host>:8927/sendspin`;
  without that connection the tablet looks for `_sendspin-server._tcp` on the
  network). Edited on the screen's console under **Speaker** ("Use as a
  speaker"; `PUT /api/panels/{id}/android/speaker`, absent fields kept,
  `server_url: ""` back to the default) and served in the agent config as
  `speaker`: `{enabled, server_url, player_name}`, `player_name` being the
  screen's name. A change sends `agent_config`.
- **Music Assistant: a Sendspin player** (`speaker/`). Sendspin
  (github.com/Sendspin/spec, 1.0) is Music Assistant's own protocol for
  synchronized playback, the one its web player, phones and ESPHome speakers
  speak. The app is a Sendspin client with the `player@v1` role, written from
  the spec:
  - it dials the server (client-initiated, so it works across subnets where
    Music Assistant cannot discover the tablet), and keeps dialing with a 2 s to
    60 s backoff;
  - the cleartext `client/init`, then the Noise `KKpsk2` handshake
    (`25519_AESGCM_SHA256`; X25519 from Tink, AES-GCM and SHA-256 from the
    platform), then everything encrypted. Its identity (a Curve25519 key, made
    once and kept) is its `client_id`, Music Assistant's id for the player;
  - **unpaired access is on**, so Music Assistant approves it as a guest and
    plays to it at once, with no pairing step. The pairing-PSK method is
    offered, as the spec requires of every client, and a pairing a server runs
    is kept (at most five records), with the in-band re-handshake to it. Its
    pairing token is not shown anywhere yet;
  - one format, PCM 48 kHz, 16-bit stereo (about 1.5 Mbit/s): Music Assistant
    resamples and decodes, the tablet decodes nothing. `buffer_capacity` is
    1.5 MB (about eight seconds), `required_lead_time_ms` 300, `min_buffer_ms`
    250;
  - the clock: bursts of eight `client/time` messages (every second until the
    filter has five measurements, then every five seconds), the best of each
    burst fed to the spec's Kalman time filter;
  - playback (`SyncAudio`, `PcmTimeline`): an `AudioTrack` on the media stream
    (`USAGE_MEDIA`) fed in 10 ms blocks. Each block is asked for at the server
    time it will be heard: the track's own `AudioTimestamp`s say when frame 0
    played (smoothed; nothing plays until two of them agree, so a stream starts
    in place), the time filter turns that into the server's clock. Errors under
    0.4 ms are left alone; above, one frame is dropped or repeated per block
    (two above 2 ms, at most 0.42% speed, under the spec's 0.5%); above 30 ms,
    or at a start or after an underrun, it jumps. Measured on a Galaxy Tab A9+
    (SM-X210) against Music Assistant 2.11: within ±0.5 ms of the filter's
    clock after two seconds, about two corrections a second (the tablet's audio
    clock runs about 40 ppm off the server's);
  - volume and mute are Music Assistant's (`server/command`), kept across
    restarts, applied as a gain (`(volume/100)^1.5`, ramped per block) under the
    tablet's media stream, which the tablet's own sound levels keep setting.
    `output_delay_ms` (0) can be set from the server;
  - not offered: metadata, artwork, controller and visualizer roles; other
    codecs.
- **Home Assistant: a media player.** The ESPHome device of the voice satellite
  (above) runs whenever the tablet is a speaker. With the voice satellite off it
  runs for its media player alone: no voice assistant feature flags (Home
  Assistant makes no satellite of it), no switches, never the microphone, the
  same name (`homeframe-<panel id>`) and MAC, so turning the voice on later is
  the same device. `media_player.<name>_media_player` plays a URL or an
  announcement (TTS, chimes, camera audio) on the media usage, at the
  announcements level; its volume is the tablet's media stream. Add it in Home
  Assistant as for the voice satellite (the discovered ESPHome device, or host
  `<tablet ip>`, port 6053, no key). Music Assistant can also see it through
  Home Assistant, without sync; the Sendspin player is the one to group.
- **Sharing the speaker.** No audio focus is taken or followed, so nothing
  stops anything else; the music keeps its place on the server's timeline (and
  in sync with the other speakers) and only its loudness here changes
  (`SpeakerFocus`):

  | While | The music |
  | --- | --- |
  | the voice satellite listens, thinks or replies | 20% |
  | Home Assistant plays on the media player (an announcement, a chime, a link) | 20% |
  | the page chimes for a new message (the server sends the app `speaker_duck`, three seconds, beside the page's `message_chime`) | 20% |
  | the page chimes for a kitchen timer that went off, or the doorbell (the server sends `speaker_duck` when it raises that alert, to the speaker tablets in the alert's rooms; `alerts/house.py`, #112) | 20% |
  | an intercom call or message | silent |
  | an alarm rings (the server's ring, or the app's own) | silent |

  The sleep sound and the wake sound play over it as they are. "Lower the
  music for chimes and messages" off (`duck: false`) stops the server's
  `speaker_duck` for every one of the page's chimes.
- **The report** carries `speaker: {state, server?, error?}` while it is on
  (`connecting`, `connected`, `playing`). The server keeps the last one in
  memory and serves it to the admin as `speaker_status` on the screen
  (`{state, server, error, at}`, null while the speaker is off or the app has
  not said yet; an address in `error` is taken out), and the Speaker section
  says it in words: looking for Music Assistant, connected and idle, or
  playing (#112). It is as fresh as the last report, 30 seconds at most.
- **On trial before the server knows `speaker`**, as for voice:
  `am start -n app.homeframe.tablet/.ProvisionActivity --es speaker_trial on`
  (look on the network), `--es speaker_trial ws://<host>:8927/sendspin`, or `off`.
  Once the server serves `speaker`, it decides.

### Why these protocols (the trade-off)

| Way | For | Against | Chosen |
| --- | --- | --- | --- |
| **Sendspin player** | Music Assistant's native sync: the tablet plays in time with the house's other Sendspin speakers and groups like them; volume, grouping and guest approval come with it | A new protocol (1.0 release candidates since 2026-09) with Noise encryption to implement; Music Assistant only | Yes, for music |
| **ESPHome media player** | The tablet already is an ESPHome device for Home Assistant (the voice satellite): the same entity, the same pairing, announcements and TTS through Home Assistant's own proxy, no new code on the wire | No synchronized playback; one Home Assistant connection at a time | Yes, for Home Assistant |
| DLNA renderer (UPnP AV) | Many controllers know it, Music Assistant included | SSDP and a SOAP server on the tablet, no sync, a second media player for the same tablet | No: the two above cover its uses |
| AirPlay receiver on the tablet | iPhones and Macs could play to the tablet directly | AirPlay 1 needs RTSP, RTP, ALAC and its own timing on the tablet; AirPlay 2 receivers exist only as native daemons (Shairport Sync), not for Android apps | Not on the tablet: Music Assistant's AirPlay Receiver plugin (alpha, built on Shairport Sync) takes AirPlay from an iPhone and plays it on any of its players, this tablet included, in sync |

## The tablet as a Bluetooth proxy (#241)

Home Assistant can take the tablet as one more Bluetooth adapter, the way it
takes an ESP32 flashed as an ESPHome Bluetooth proxy: what sensors, tags, plant
monitors and phones nearby advertise reaches Home Assistant, and Bermuda can
place them in the tablet's room ([help](help/bluetooth-proxies.md)). Passive
only: the tablet never connects to a device. Off until the admin turns it on.
**Not yet seen on a real tablet**: built and unit-tested, and checked against
aioesphomeapi (Home Assistant's own ESPHome client) with a fake scanner.

- **The setting** (per tablet, `tablet_bluetooth_proxy`): `enabled` (default
  off). Edited on the screen's console under **Bluetooth proxy** (`PUT
  /api/panels/{id}/android/bluetooth-proxy`) and served in the agent config as
  `bluetooth_proxy: {enabled}`. A change sends `agent_config`.
- **On the wire** (`voice/BluetoothProxy.kt`, `voice/EspHomeDevice.kt`): the
  ESPHome device the voice satellite is (port 6053) says
  `bluetooth_proxy_feature_flags` 33 in its `DeviceInfoResponse`: passive scan
  (1) and raw advertisements (32), with `bluetooth_mac_address` its own MAC. On
  its own, with voice and the speaker off, the device runs for the proxy alone,
  with no entities. Home Assistant answers with
  `SubscribeBluetoothLEAdvertisementsRequest` (flags 1, raw), and the tablet sends
  `BluetoothLERawAdvertisementsResponse` batches: up to 16 advertisements, at
  most 100 ms apart, each its address as a uint64, RSSI, address type (random
  where Android 15 and later says so, else public) and the advertising data
  without Android's zero padding (62 bytes at most). Parsed advertisements
  (flags 0, from very old clients) are not sent. No GATT connections, pairing or
  scanner modes (feature bits 2, 4, 8, 16 and 64 stay clear).
- **Scanning** (`voice/AndroidBleScanner.kt`) runs only while Home Assistant is
  connected and subscribed: unsubscribed, disconnected or off, the scan stops.
  `SCAN_MODE_LOW_POWER`, no filters, no report delay (the app batches). A scan
  that cannot start (no permission, Bluetooth off) or that Android stops is tried
  again every 30 s; a tablet without Bluetooth LE stops trying. While it is on,
  the report carries `bluetooth_proxy`: `waiting` (Home Assistant has not asked),
  `scanning`, `no_permission`, `bluetooth_off`, `unsupported` or `failed`, and the
  console says it in words (`bluetooth_proxy_status`).
- **Permissions**: Android 12 and later, `BLUETOOTH_SCAN` ("Nearby devices"),
  declared `neverForLocation`, so Android leaves some beacon advertisements out
  of the results. Android 9 to 11 (the app's minimum is 28) need
  `ACCESS_FINE_LOCATION` to scan instead, and Location turned on in the tablet's
  settings. The install grants the right one over ADB (`bluetooth` in the
  permissions step); the setup screen's "Nearby Bluetooth devices" asks for it
  on a tablet set up by hand or from Google Play.
- **Limits**: Android pauses scans without filters while the screen is off
  (since 8.1); Homeframe's "screen off" without device owner is a black window
  with the backlight on, which keeps scanning, but a tablet whose screen really
  turns off hears nothing until it wakes. Low power mode listens in short
  windows, so it hears fewer advertisements than an ESP32 does. On Android 10
  and 11, scanning on the location permission may only deliver results while
  the app is in front (the kiosk normally is): the app asks for no background
  location.

## Sound levels

Each tablet has a level, 0..100, for each kind of sound, saved on its panel
(`tablet_volume`, models/panel.py `TabletVolume`; null is not set yet):

| Level | What | How the app sets it |
| --- | --- | --- |
| `replies` | Assist's spoken replies, the wake, timer and error sounds | gain on the satellite's `tts` player |
| `announcements` | Home Assistant announcements and its media player (intercom clips), the spoken reply after an intercom message | gain on the `tts` player for an announcement, on the `media` player, and on the reply's text-to-speech |
| `calls` | a live intercom call | `STREAM_VOICE_CALL`, in steps of its max (never under its minimum), as the call starts |
| `alarms` | an alarm here with no volume of its own | below |

- **The media stream** (`STREAM_MUSIC`) goes to the louder of `replies` and
  `announcements` (the *master*); the quieter is turned down on its player by the
  difference of the two on Android's default speaker curve, so each sounds as the
  stream itself would at that level. Sleep sounds (their own level, in Sleep
  sounds) and the page's sounds play under the master. A ringing alarm still takes
  the whole stream and gives back the master after. The volume keys and Home
  Assistant's media player still move the stream; the next change of a level puts
  it back.
- **Set** from the screen's Volume sheet (four sliders, each sent when the finger
  lifts) or the console's Sound levels: `PUT /api/panels/{id}/android/volume` with
  some of `{replies, announcements, calls, alarms}` (a screen its own, a signed-in
  person any tablet's). The answer and the `volume` directive carry `percent` (the
  master) and `levels`; the app follows the directive at once and gets the same
  levels as `volume` in its config after a restart. The first change saves the
  others as they sounded (the tablet's reported streams), all but `alarms`.
- **Read**: `GET …/android/volume` is `{percent, levels}`: `percent` the media
  stream as last reported, `levels` what is saved, else the tablet's reported
  stream (`media_volume`, `call_volume`), else for `alarms` the house's default
  alarm volume.
- **Back-compat.** The single level of an older sheet, `{"percent": n}`, is
  `replies` and `announcements` together, so the master is `n` as before. An app
  from before levels follows the directive's `percent` alone (and ignores one
  without it, sent when neither level is known).
- **Alarms.** A new alarm set without a volume (a screen's alarm sheet sends none)
  takes the loudest `alarms` level of its screens (at least 10), over the house's
  default from Alarms > Defaults; an alarm's own volume always wins. On the tablet,
  a ring served without a volume ends at this level too (the native ring).

## Alarms

An alarm set for a tablet's screen rings on its board, and the app keeps its own
copy of the next 48 hours of rings (the `alarms` block of the config and every
heartbeat reply), so it rings with no server, no network, or no page.

- **Offline for longer than two days.** The block also carries each alarm's rule
  (`rules`: `time`, `days` with 0 = Monday, `enabled`, a one-time alarm's
  `once_at`, the occurrence "skip next" passes as `skip_at`, and the label,
  snooze, sound(s), rise and volume), the house's time zone (`zone`, an IANA
  name) and how far `upcoming` reaches (`covered_ms`). Up to `covered_ms` after
  the last reply the app rings exactly what `upcoming` lists; past that it works
  the rings out from the rules, in the house's zone, the same way the server
  does (a time the clock skips in spring rings an hour later, a time that comes
  twice in autumn rings the first time). It sets the next three rings of each
  repeating alarm and plans again whenever one goes off, after a boot or an
  update, and when the clock or the time zone is set, so it does not run out
  however long the server is away. On reconnect the server's block replaces the
  plan: rings from rules that changed are taken out, and an occurrence both
  sides name is one Android alarm, so nothing rings twice. "Skip when away" is
  the server's to decide; past `covered_ms` an offline tablet rings regardless.
  The keys are additive: an older app ignores them, and without `rules` (an
  older server, or a zone the tablet does not know) the app keeps to `upcoming`.

- **On the minute.** Each ring is an Android alarm clock (exact, through doze,
  the system's alarm icon). The direct build holds `USE_EXACT_ALARM`; the Play
  build needs **Alarms & reminders**, which Android 14 and later leave off. While
  it is off the access screen says so first, in amber, with a button to the
  setting, and the app rings anyway: it asks Android to wake it in the ten
  minutes before the ring and waits for the minute itself, with a second alarm at
  the ring in case the app was stopped meanwhile.
- **Page or app.** At the ring the app asks the page every second whether it is
  ringing it. With the server away (no heartbeat answered in the last two
  minutes, or no answer to a check at the ring within 2.5 s) the app rings at
  once, since the page only rings what the server says rings. With the server
  there the page gets 8 seconds, then the app rings. When the page rings, the app
  still turns the screen on and brings the board to the front, as it does for any
  alarm the server newly says rings on this screen.
- **Snooze and Dismiss with no server.** On the app's ring screen they work at
  once; a snooze rings again from the app. The presses are queued and sent with
  the time they were pressed once a heartbeat gets through, and the server runs a
  late snooze from the press, not from when it heard of it. On the board a press
  that cannot reach the server clears the ring there too and is sent again until
  it lands. A board snooze the server has not heard of is read by the app every
  heartbeat (`window.__homeframeAlarmSnoozed`) and set as its own alarm, so it
  rings with the screen asleep. The board keeps such a press in the page's
  offline store (localStorage), so a reload with the server still away keeps
  the snooze and still sends it, and the bedside face says "Snoozed until 6:39"
  while it runs. Presses on the app's ring screen still on their way are told
  to the page (`window.__homeframeAlarmAnswered` and a `homeframe-alarm-answered`
  event, on every press, after every send and on every page load), and the
  board does not ring those, so a dismiss taken offline does not ring the board
  for a second on reconnect before it lands (#97).
- **The ring screen** (the app's and the board's) shows the time now, not the
  minute the alarm first rang.

## Battery care

The report carries charge, whether it is plugged in and charging,
temperature and health. Each tablet has a **Battery care** setting
(`battery_care`, on the screen's console):

- **Built-in limit** (`builtin`, the default; recommended): the server turns
  on the tablet's own charge limit over ADB (`panels/charge_limit.py`), so it
  stops charging at about 80% with no plug to buy. It is applied at install
  and every update, at provisioning, and checked again about hourly from the
  tablet's report (in the background; turned back on if something turned it
  off). The brand comes from `ro.product.manufacturer`; the known limits are
  a small table: Samsung's "Protect battery"
  (`settings put global protect_battery 1`) for now. Any other brand is
  reported as not supported, and the console suggests a smart plug. What was
  found (`on`, `off`, `unsupported`, `error`) is on the tablet's record and
  shown as a sentence: "Holding at 80%", "Charging to 80%", and so on.
- **Smart plug** (`smart_plug`): with the charger on a Home Assistant switch,
  the server keeps the charge between about 40 and 80%: plug off at 80, on
  at 40 (the band is per panel, at least 10 points wide; a command is not
  repeated or reversed within five minutes). A panel that had a plug before
  the setting existed is in this mode.
- **Off**: nothing is switched, and the tablet's own setting is left as it is.

It raises the **Tablet battery** alert on heat (45 °C), on poor health — any
Android battery health but `good`, except `unknown`, which is a tablet that
cannot say — and on not charging for ten minutes: on a smart plug, the plug
on and the tablet unplugged; with the built-in limit, plugged in, not
charging and more than 10 points under the limit (near the limit it is
holding, which is the point). Off alerts on heat and health only.

## Trial

Install alongside Fully on one tablet. Fully stays installed but stops being
the home app; going back is **Switch back to Fully** on the screen's console
and choosing Fully as the home app again (docs/ADD-A-SCREEN.md).
