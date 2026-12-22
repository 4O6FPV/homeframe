# Changelog

Every release, newest first. The release workflow publishes the section whose
heading matches the tag (`## [0.1.0]` for `v0.1.0`) as the GitHub release's
notes, and refuses a tag without one (docs/RELEASING.md). Version numbers
follow semantic versioning (docs/VERSIONING.md).

## Unreleased

Changes on the main branch since the last release. Each pull request a user
would notice adds a line here; the release moves them under a new version.

- **E-ink wakes for the OK-to-wake clock (#136):** an ESPHome or TRMNL display
  in a child's room wakes just after each change of their clock (moon, sun
  coming up, sun, done) instead of sleeping through the night window, so the
  sun is never late. No extra wakes when nothing changes; night sleeps are
  counted right across a clock change.
- **Homework on the chore chart (#136):** Household → Chores → **Add homework**
  makes a routine for one child whose steps are the subjects, on the days it's
  due (school days, after school until 7 PM, unless you change it). With **A
  grown-up checks it before it counts** on, ticking the last subject leaves it
  waiting on the chart with a **Checked** button: a grown-up's own phone, or
  their PIN on a wall, marks it done and adds the points.
- **Inbox on Signal (#136):** opt-in, off by default. Point Homeframe at your
  own signal-cli-rest-api (the one Home Assistant's Signal Messenger
  integration uses) and the number registered in it, and linked people can
  send photos, PDFs, links and messages to that number. They land in the
  inbox waiting for approval, like the Telegram bot: one-time link codes from
  the admin or Account → Send on Signal, private chats only, `/stop` unlinks,
  20 MB per file. Works with the container's normal, native and json-rpc
  modes; nothing needs to be reachable from the internet.
- **Send the shopping list to a Kroger cart (#136):** opt-in, under Settings →
  Connections → **Kroger cart**, with a free Kroger developer app of your own.
  Sign in once and choose your store; **Match the shopping list** looks up
  each item still to buy, you confirm or skip each match (your picks are
  remembered), and the products go into your Kroger cart for pickup or
  delivery. You check out in Kroger's app. Built from Kroger's documented API
  and not yet tried against a real account. Instacart isn't offered: its API
  is for business partners only.
- **Link Signal or Telegram from the phone apps (#136):** the household inbox on
  the Android and Apple phone apps has Link Signal and Link Telegram buttons that
  give you a one-time code and open the app to send it to the house's bot, the
  same as the admin's Account page.
- **Connected assistants (#239):** a connected assistant's permissions change
  in place under Settings → API and assistants (no reconnecting), and what is
  taken away stops at once. An assistant that needs more can ask: the request
  waits under "Assistants are asking" (also in the inbox), and an adult gives
  it what was asked or less, for an hour, a day, a week or until taken back,
  or turns it down. A permission given for a while ends by itself, and can be
  taken back at once. Assistants can also propose a rule (only ones that show
  things), a copy of a board, a phone's, tablet's or TV's own layout of a
  board, and a tile shown twice; each waits for a person.
- Connected assistants: a tool the assistant's scopes don't cover is now refused the standard way (HTTP 403, `insufficient_scope`, with the scope to ask for), and signing in again for more shows the admin only what's new and adds it to the same assistant. `request_access` still works. Rule proposals can say who must be home or away, and the review shows it by name.
- **"Give Sam the TV for an hour" (#239):** the grant-by-voice sentences take
  "give ..." too ("give the lights to Mia for 30 minutes", "give Sam TV time
  for an hour"); they win over Home Assistant's own sentences.
- **Photos from Nextcloud (#239):** an album can be a folder in a Nextcloud
  already connected for calendars (Pictures → An album from a link → Nextcloud
  folder). Its pictures are read over WebDAV with the account's app password,
  kept screen-sized, and checked again every half hour.
- **Nextcloud albums can include subfolders (#239):** turn on "Include the
  folders inside it" and the album also reads folders up to 3 levels down (50
  folders, 500 pictures at most), sorted by path. Hidden folders are skipped
  and a folder on another server is never opened.
- **Larger Paperless-ngx documents (#239):** documents up to 25 MB (the
  household inbox's own limit, up from 8 MB) come in from Paperless-ngx, and
  both ways now stream to and from disk instead of holding the whole file in
  memory.
- **A task's due date, priority and sub-task from the TV (#239):** on the
  lists page of the Android TV app, and on the Apple TV app's new lists page
  (its home screen's Lists, or "show the shopping list on the TV"), move to a
  task's **Details** with the remote. Only what the list keeps is offered, as
  on the walls, and a task changed while its task manager is down says
  "Waiting to sync" until it is taken. Tablets and phones already had both on
  their boards.
- **Google Play or your server (#16):** the Android tablet guide says which
  install to use, and how to move a screen between them.
- **Motion-only bedrooms and chatty dimmers (#240):** a bedroom with only a
  motion sensor tells a bathroom trip from getting up: quiet, motion in
  another room, then back within 15 minutes (configurable under Moments)
  before the usual waking time takes the morning wake back. A dimmer that
  reports its turn in many small steps counts as one turn by hand, so the
  morning leaves that light on.
- **Voice ID by room:** a voice ID helper can write `name@epoch@score@room`. When it
  says the voice was heard in another room than the one asking, Homeframe treats
  the speaker as unknown, so a command in one room never borrows a person
  recognized a moment earlier in another. `name@epoch` works as before.
- **Direct weather warnings in Home Assistant (#240):** the warnings Homeframe
  reads itself (NWS, DWD, MeteoAlarm) reach Home Assistant through the
  integration: a Weather warnings sensor with the list as attributes, and an
  Extreme, Severe, Moderate and Minor weather warning binary sensor.
- **A camera on a screen by voice in Arabic (#241):** the integration ships
  Arabic Assist sentences for showing a camera on a screen or a TV and taking
  it down again ("اعرض كاميرا الباب الأمامي على شاشة المطبخ"). Replies are
  still English.
- **Realtime voice and fast conversation (#241):** Settings → API and
  assistants → Voice assistant says which AI does what by voice: OpenAI and
  Gemini are realtime (they hear you and talk back themselves), Claude and
  local models go through Home Assistant's pipeline. Realtime voice takes the
  household's own key, off by default, with a Test; locks, the garage and the
  alarm stay out of reach unless an adult allows it and a grown-up's voice is
  recognized. A wall screen chimes when it keeps listening for a follow-up,
  and the Kid and Guest assistant keeps listening after its own questions.
  `tools/voice-compare.py` times each provider on the same made-up requests.
- **Realtime voice on wall screens (#241):** pick the wall screens under
  Settings → API and assistants → Voice assistant and turn realtime voice on.
  The wake word is still heard on the screen; then the screen talks to OpenAI
  or Gemini through the Homeframe server (the key never leaves the server),
  plays the answer, and stops it when you talk over it, with the same
  "Listening…" edge light. With no key, or when the provider fails, the
  screen uses Home Assistant's voice pipeline for that request and the next
  ten minutes, and the admin says why. A screen's satellite switches over at
  its next software update. Tablets and phones keep Home Assistant's pipeline
  for now.
- **A tablet as a Bluetooth proxy (#241):** turn on **Bluetooth proxy** on an
  Android tablet's page under Screens and Home Assistant gets it as one more
  Bluetooth adapter through the ESPHome integration, as with an ESP32 proxy:
  sensors, tags and phones nearby, and Bermuda room presence in the tablet's
  room. Passive only (no connections), off by default, scanning in Android's
  low-power mode and only while Home Assistant listens. New, and not yet seen on
  a real tablet.
- **Voice works the same way in every mode on wall screens (#241):** talk over
  Home Assistant's answer and it stops and listens to you, as realtime voice
  already did. One follow-up setting for both, under Settings → API and
  assistants → Voice assistant: listen again only when the answer asks
  something back (the default), or after every answer. With OpenAI realtime,
  each picked screen keeps a connection ready while it is awake, so a short
  request no longer waits for the provider to connect.
- **Small touchscreens: Arabic-Indic digits and clean marks (#270):** an
  Arabic house that writes ٠١٢٣ gets them on the ESP32 screen's date,
  weather, alerts and clock, in the right order. Arabic vowel marks and
  Hebrew points are stripped before they reach the screen, letters kept.
  Thai and Indic scripts are still not supported.
- **Chinese (Simplified and Traditional) and Japanese for the screens (#270):**
  a house can now choose 中文, 繁體中文 or 日本語 in Language and units. The
  screens' words (every catalog but the admin's) are machine translations that
  no native speaker has read yet: the picker says "machine-translated" and
  corrections are welcome (docs/TRANSLATING.md). The admin stays English, and
  e-ink faces keep saying English for these languages. A Raspberry Pi kiosk
  installs `fonts-droid-fallback` for the glyphs.
- **Chinese and Japanese on the ESP32 screens (#270):** the words, dates
  (10月31日, 星期六 / 土曜日), weekdays and the 12-hour clock (下午2:05,
  午後2:05) for Simplified Chinese, Traditional Chinese (Taiwan, Hong Kong,
  Macau) and Japanese, and their characters in the screen's font. They are
  machine translations no native speaker has read yet: corrections are
  welcome (docs/TRANSLATING.md). E-ink faces keep saying English for these
  languages (their fonts have no Chinese or Japanese glyphs).
- **One more small ESP32 touchscreen (beta):** the LCDwiki ES3C28P, a 2.8"
  320×240 ESP32-S3 panel with capacitive touch, gets the compact layout under
  **Screens → Add a screen → Small touchscreen**. Its pins are LCDwiki's and its
  display is ESPHome's own `ES3C28P` model, so it needs ESPHome 2026.12.0 or
  later ([docs/ESP32-SCREENS.md](docs/ESP32-SCREENS.md)).
- **Small touchscreens mounted upside down (#286):** each screen has a Mounted
  choice, the usual way up or upside down. Upside down turns the picture
  around (LVGL's rotation) and flips the touch to match, so there is no YAML
  to edit by hand.
- **Whole sentences for translators (#74):** a few admin sentences said in
  pieces around a code, an address or a rule are one message now (a new
  `sentence()` helper puts elements where the translation's placeholders
  are), and the chores' "by 6:00 PM" and "after 3:00 PM" can be translated.
- **YouTube: playlists, search on the speakers, and sending from a phone:**
  a YouTube playlist link (or a video in one) now plays on a wall screen,
  every link form pastes (Shorts, `youtu.be`, YouTube Music, a link inside a
  share's words), and search has a Playlists filter. Music mode gets a
  **YouTube** filter and plays a pasted YouTube link on the speakers where
  Music Assistant has YouTube Music. New **Send to a screen** page (`/send`)
  for any phone's browser: paste or share a link, or search, then pick a
  screen or a room. Installed from Chrome on Android it shows up in the share
  sheet; on iPhone, paste the link or use a Shortcut. In the phone apps, a
  YouTube link shared to Homeframe opens the same choices (Android's Share to
  Homeframe, and a new share extension on iPhone, signed builds only).

## [0.3.7]

Task lists you can edit from any screen, each adult's own PIN on the walls,
calendar events written back to Google and Microsoft, the inbox on Telegram,
official European weather warnings, and fixes from the first owner reports:
small ESP32 touchscreens and Panel Assistant. One permission fix, below.

- **Inbox on Telegram (#136):** the household inbox can take photos, PDFs,
  links and messages sent to a Telegram bot the household makes itself. Off
  until turned on under Inbox settings; only people linked with a one-time
  code can send, and what they send waits for approval like everything else.
  No webhook and nothing reachable from the internet (long polling).
- **Photos by link (#136):** add a photo to the inbox by its link (an Immich
  photo, or a picture on the web) instead of uploading it. The link is kept,
  not a copy, and every fetch is checked: nothing on the private network but
  the Immich you connected.
- **Your own Telegram link code (#136):** Account → Send on Telegram gets a
  code for yourself, with how long it still works and a button that opens
  Telegram with it filled in. A single photo link shared from the phone app
  is kept as a photo link.
- **Pets and chores up for grabs on the phone's chores widget (#136):** under your own chores, **Up for grabs** lists chores for anyone and those of someone away: tap one to say you did it, and its points are yours. **Pets** shows when each pet was last fed and by whom; tap one that isn't fed yet to mark it fed by you. Android app and iPhone app.
- **The Pets fed tile shows your pets' photos and can undo:** a pet with a photo shows it on the tile in place of the bowl, and a second tap within 10 seconds of marking a pet fed takes it back.
- **Find an appliance:** with six or more appliances under Household → Records, a search box narrows the list by name, brand, model, serial number or notes.
- **Sort the shopping list by aisle, Mealie labels (#136):** Settings →
  Connections → Mealie → Groceries has **Sort by aisle** next to **Share
  list**. It puts what is already on the list in your store's aisle order,
  for every app that shows the list (Home Assistant's Shopping List, a Local
  To-do list, Homeframe's own lists and Mealie). With Mealie, its labels now
  decide the aisles: a label such as "Produce" or "Frozen Foods" puts its
  items in that aisle, one of your own ("Costco") is a heading of its own when
  the list is shared, and items Homeframe adds to a Mealie list get the
  label for their aisle.
- **ntfy, person by person (#239):** a person whose notifications arrive
  again still shows when one last failed and why, and a person whose are not
  arriving shows when one last got through.
- **Turns that know about away days and swaps (#136):** mark the days
  someone will be away (Household → Chores, Away days): every chore that
  takes turns passes them over to the next person on those days, their
  chores can be offered to whoever is home, and their streak does not break.
  Two people can swap a turn from a wall or a phone, approved by a grown-up
  as spending points is. The history says when a turn was swapped or the
  usual person was away, and a weekly turn stays its holder's week when
  somebody covers a day of it.
- **Sort by aisle on the screens (#136):** the grocery list's sheet on a
  screen now has Sort by aisle next to Share list, the same as the admin.
- **Trade points for money on a wall (#136):** a child whose wallet gives points a worth gets **Trade points for money** beside the rewards. Choose how many on the keypad, see what they're worth, then a grown-up approves with their PIN (on their own phone, a tap). It's recorded in the wallet's ledger and in Activity, and never takes the points below zero.
- **Currency picker:** the allowance wallets' currency is now picked from a list by name, with "Follow the house language" first, instead of typing a code.
- **Edit an inbox item on a wall:** with one item chosen, **Edit** changes its title, day and time, place, due date or meal slot, then **Approve with changes** takes the same adult PIN and permissions as approving it.
- **Add, change and delete events in Google and Microsoft calendars (#239):**
  a calendar read by signing in to Google or Microsoft 365 can now take
  changes from phones (and from wall screens whose board allows calendar
  edits), the way iCloud and CalDAV calendars already do. It stays off until
  you allow it: tick **Let Homeframe add, change and delete events** when
  signing in, or press **Allow changes** beside an account already signed in
  (you sign in to the same account again and its calendars stay), then turn
  changes on for each calendar. Only then is the wider permission asked for
  (Google's `calendar.events`, Microsoft's `Calendars.ReadWrite`). A repeating
  event is changed one occurrence at a time or deleted whole; the event
  sheet offers only what the calendar can do ("this and following" is left
  to the calendar's own app, as are new repeats on Microsoft and CalDAV). When Google or Microsoft
  cannot be reached, a change waits, shows on the screens at once marked
  "Waiting to sync", and is sent when the service is back, never twice.
- **Each adult's own PIN on the walls (#239):** a wall's PIN pad now takes any
  adult's own PIN, and Activity names whose PIN opened the lock, the garage or
  anything else a board guards. Two people can't choose the same PIN: the
  second is asked to pick another, without being told whose it is, and an
  account gets five such answers a day. A child's PIN, or one on an account
  linked to nobody, opens nothing at a wall. Wrong PINs and the pad's lockout
  count as before. A house whose only PIN is on another account keeps it on
  the walls as the household PIN (Activity says so) until the first adult
  sets their own; Your account asks for that.
- **The household report counts tablet and phone app updates and e-ink
  displays (#239):** the Homeframe app on a room's tablet or phone is counted
  under Updates when it checks in on a new version, from an app store or the
  admin's install (a person's own phone is still left out). E-ink displays are
  listed with the screens: online while they check in on time, a reconnect
  when a late one comes back, and a TRMNL's new firmware as an update.
- **Front-channel logout (#239):** a sign-in provider that signs people out
  through the browser can now end their Homeframe session too: register the
  new front-channel logout address shown under Settings → Network & sign-in.
  Only that one session ends, and the address can be framed by your provider
  alone.
- **A provider logout disconnects AI assistants (#239):** when your sign-in
  provider ends a session, or signs a person out, the AI assistants connected
  in that session (or by that person through the provider) are disconnected,
  and Activity says so.
- Signing out in both directions is now checked against real Keycloak and
  Authentik servers, and their setup pages say how to turn each on.
- **Grants by voice (#239):** a grown-up the house's voice ID recognizes can
  say "let Sam use the TV for an hour" or "let Mia use the lights for 30 minutes",
  and the kid or guest gets that one thing as a temporary grant, listed and
  audited like any other. Never a lock, the alarm, the garage, a door or the
  cameras by voice (it says why), never from a Kid or Guest screen's voice,
  never past an admin's "Never allowed", and at most a day. "Use the TV" goes
  to that TV itself. Needs the integration's updated `homeframe_actions.yaml`.
- **The TV shows how long a grant lasts (#239):** while a TV has been given
  something, it says what and how long is left, and the line goes when it ends.
- **Set a task's due date, priority and sub-task from a screen (#239):** open
  a list on a wall or a phone and tap the details button at a task's end. Only
  what the list keeps is offered (a Home Assistant list: a due date; Microsoft
  To Do: a due day and high or low; Homeframe's own lists, Todoist and
  Nextcloud: all three), and a change the service turns down is said in its
  words.
- **The household report in Arabic (#239):** every line of Settings → System
  → Household report, with Arabic's plural forms. The task details and due
  dates on the screens' lists are in Arabic too, and so are the report's
  feature names and the rest of a list's words on the screens (its count,
  add box and empty and error lines).
- **Task lists already in Home Assistant (#239):** connecting a Todoist or
  Microsoft To Do list that Home Assistant already has is now noticed, so
  the same list is not added twice.
- **Due dates, priorities and sub-tasks can be set from Homeframe (#239):**
  `todo.add_item` and `todo.update_item` on Homeframe's lists take Home
  Assistant's `due_date` / `due_datetime` and Homeframe's `priority` and
  `parent`. A list linked to Todoist, Microsoft To Do or a CalDAV task list
  (Nextcloud) sends them in that service's own fields; what a service cannot
  keep (To Do has no due times, no medium priority, no sub-tasks) is turned
  down in words. A list of Homeframe's own keeps them too.
- **A change waits when the task manager is down (#239):** instead of being
  refused, it is made on the screens at once, marked "Waiting to sync", kept
  through a restart, and sent in order once the service answers again (with a
  back-off), never twice. The admin's Lists say how many changes are waiting.
- **Todoist, Microsoft To Do, iCloud, Nextcloud, CalDAV accounts and
  Paperless-ngx are on the Integrations page (#239)**, with their state, what
  they power, and a Test that reads them now.
- **Animated styled subtitles on wall screens (#240):** ASS and SSA
  subtitles now fade in and out, move along their path and change color,
  transparency or size as the file says (`\fad`, `\fade`, `\move`, `\t`),
  in steps of a tenth of a second. Rotated or stretched letters, drawn
  shapes and fonts carried inside the film still are not drawn.
- **Doorbell replies on the TV, and in Arabic (#240):** with a speaker at the
  door, the quick replies are now along the bottom of the doorbell's
  picture-in-picture camera as well as on its chip: Down from the picture
  reaches them, and they go when the ring is over. The TV's alert chips say
  their own words (Watch live, Continue, the OK and Back hints, "didn't work")
  and the doorbell's "Someone is at …" in the TV's language. The admin's
  What Homeframe does on its own section is in Arabic (machine-written,
  waiting for a native speaker's review). Talking through a door camera that
  takes sound was already on screens and phones; the docs now say so, and why
  a TV cannot. Needs a TV app after 0.16.6 and this server version.
- **Official weather warnings in Europe, read directly (#240):** turn on Deutscher Wetterdienst (DWD) for a town in Germany, or MeteoAlarm in its member countries, under Settings → Calendars & weather → Weather → Official alerts. No key, no Home Assistant needed. The warnings show like the US alerts: on the weather line and tile, in full in the weather sheet, on the other screens and TVs, and on the attention card if you asked for it. A warning Home Assistant also gives shows once. With DWD, its heat and UV warnings come through too, and the weather sheet shows its UV index and heat stress for today and tomorrow. Sources: Deutscher Wetterdienst and MeteoAlarm (EUMETNET), CC BY 4.0.
- **Pick your MeteoAlarm region (#240):** when the region Homeframe found from
  your town is wrong, or it found none, pick yours by name under Calendars &
  weather → MeteoAlarm region. Its warnings are read again at once. Countries
  missing from the bundled map list the regions their feed has named.
- **The TV in its own language (#240):** "No camera connection" and "Cameras
  need Frigate" are in the TV's language (the Apple TV words them itself too), and the doorbell's chip names the
  door as the household named it when that name is in the TV's language;
  otherwise the English place keeps its order inside an Arabic line. Needs a
  TV app after 0.16.6 and this server version.
- A TV's photo screensaver now uses the transition chosen for it in the admin: Fade, or Slide (TV app 0.16.6). Nothing on a TV pans, so the old "Fade with a slow pan" is a fade.
- A child's drawing on a resting wall or tablet sits over a soft, blurred copy of itself instead of a dark ground, as on a Frame.
- The demo house rests on Jamie's drawings among its landscapes.
- Morning: an early trip to the bathroom and back to bed no longer uses up the morning; the screen wakes again when you get up for good, and only that time is learned.
- Morning: Where is everyone only guessing you are in the bedroom no longer stops the next screen you pass from waking.
- Morning lights: a light you turn down at a wall dimmer is yours and stays on, like one changed in the app.
- Doorbell: a doorbell with no camera, whose own automation shows a camera a little later, no longer rings twice.
- YouTube on wall screens: the captions choice from the CC button is now kept by your server for each screen, so clearing the screen's browser or setting it up again keeps it. A screen that remembered captions on keeps them on.
- When music that follows a person comes into a room whose TV is on, the TV says so with a short music note and the song, and its home screen music chip and card say who the music is following, like the wall screens.
- A room's main screen for voice now also answers "on the screen" or "on the TV" said in that room, when it is that kind of screen.
- The phone app has a Messages widget (your latest messages, a tap opens one) and a Quick add tile in quick settings, on Android and in the iPhone app (a Control Center control there).
- Home Assistant's `homeframe.notify_person` takes `screens`: pick the screens a message shows on, as `show_camera` and `display` already do.
- **Wall video and calls, the leftovers (#242):** styled subtitles (ASS and
  SSA) now keep their fonts, sizes, colors, outlines and boxes, sit exactly
  where the file puts them (a sign's translation on the sign), and color
  karaoke syllables as they are sung; animations, rotated letters and drawn
  shapes are still left out. A mini PC switches a film's audio tracks in its
  own browser, at once and without a Plex conversion, for every track it
  plays as it is (its kiosk browser restarts once to turn this on). A screen
  that cannot show a film's picture subtitles says so in the CC list instead
  of leaving them out. The phone's mini player sees a wall screen's video
  with any version of the Home Assistant integration. A tablet where the app
  is the device owner grants itself the camera instead of asking (tablet app
  0.24.1).
- **Wake word on iPhone and iPad (#267):** a room's iPhone or iPad now
  listens for the wake word itself, as the Android tablet does: the same
  four words (Okay Nabu, Hey Jarvis, Hey Mycroft, Alexa), chosen in the
  admin or in Home Assistant, at the tablet's wake word sensitivity, heard
  on the device. It listens only while the
  app is in front (iOS allows no app to listen in the background or on the
  lock screen) and waits while the app plays music or a sleep sound. Tested
  in the simulator on recorded speech; not yet tried on a real device.
- **Custom tiles in the community gallery, reviewed and signed (#269):**
  Design → Gallery now lists custom tiles. A maintainer reads each tile's
  code and signs it; Homeframe shows one only when that signature checks out,
  checks the downloaded file against it before you see what the tile asks
  for, and installs only the exact file you reviewed. Design → Custom tiles
  marks each tile **Reviewed** or **From a file**, and the gallery says when
  a newer reviewed version is out. A tile the gallery withdraws stops running
  on every screen the next time you open the gallery, and is marked with why.
- **Panel Assistant screen discovery (#283):** the Screen dropdown and Kiosk Satellite status now read the registry snapshot property instead of calling it, so pairing an existing Panel Assistant screen works again.
- **Small ESP32 touchscreens (#286, #285):** the first report from a real
  board is in: the Guition 4" works. Long names on its buttons are cut after
  two lines instead of running off the button, and a display's own backlight
  is no longer taken for one of the room's lights, so **Lights** doesn't turn
  the screen itself off. Download the config again and install it from
  ESPHome to get both. Configs are now written for ESPHome 2026.12.
- Homeframe is in the Home Assistant Marketplace's default list: search for **Homeframe** under Settings → Marketplace (or in HACS) instead of adding it by link.
- The wake word sensitivity (Less, More, Most sensitive) now works on tablets too: pick it under Voice satellite on the tablet's console, and the tablet uses it at once, with the same math as a wall screen.

### Security

- **"Never allowed" reaches inside scenes and scripts (#239):** a scene, script
  or automation that would use what a person may never use is refused for
  them, and says which thing ("Movie Night uses Living Room TV"); one Homeframe
  can't read is refused for that person too. Nobody else is affected.

## [0.3.6]

Home Assistant integration: buttons on an alert, media requests for someone
else and a voice message's sender are now administrators only. Also new: the
iPhone and iPad app gets camera in calls, sleep sounds and a Music Assistant
speaker; the TV shows full weather alerts and music that follows you; two
more ESP32 boards; household records and a shopping list shared by aisle.

- **Who did which chore, and when (#136):** a chore's **More** menu and a
  person's row under Household → Chores have **History**, and each person on
  the People page has **Chores done**: who ticked it, when, and whose turn it
  was if somebody stood in. Chores with no points have a history too.
- **Trash day moves for holidays (#136):** list the holidays your hauler takes
  off under Trash day. One on or before your pickup day in the same week moves
  that week's pickup a day later, and the screens say "moved for a holiday".
  Trash day now shows on e-ink displays and the basic view, and on a TV's info
  card when its editor ticks **Trash day**.
- **A child's own OK-to-wake clock (#136):** set it on the child under People,
  with the room they sleep in. Every screen in that room shows it, unless the
  screen has its own clock, and e-ink displays and the basic view there show a
  moon or a sun with the words.
- **Share the shopping list (#136):** "Share list" on a list's sheet on the
  screens, and under Settings → Connections → Mealie → Groceries in the admin,
  hands what is still to buy to a phone's share sheet (a computer copies it),
  as text grouped by aisle in the house's aisle order. It pastes into a
  message or any delivery app; no account with a delivery service is needed.
- **Household records (#136):** Household → Records keeps the house's
  appliances with their brand, model, serial number, purchase date, warranty
  end and manual (a link or an uploaded PDF). Only adults can see them. A set
  number of days before a warranty ends (30 unless changed), each adult's
  phone gets a message. The records are in the backup file; an uploaded
  manual is listed there and carried by the volume copy.
- **Trash day holidays looked up (#136):** tick **Look up holidays** under
  Trash day and pick the United States, Canada or the UK, and the days
  haulers there usually take off move the pickup with no typing. Each can be
  unticked; the days you add yourself still count. Off until you tick it.
- **Goal reached event (#136):** Home Assistant gets
  `homeframe_goal_reached` when a person's points reach the reward they're
  saving for, so an automation can celebrate it.
- **Main screen for voice (#241):** a room with several screens can have one
  picked as its main screen (Household → Rooms → Sensors). "Show the
  weather" said there without naming a screen goes to it; with none picked,
  every screen in the room, as before.
- **Devices you already own (#148, none run on a real device yet):** Screens
  → Add a screen → **A device you already own** is a guide for the Sonoff
  NSPanel Pro, the Shelly Wall Display XL and X2i, Frameo photo frames and
  e-readers. It says how each is added, what it cannot do and where that was
  read before anything is started. The first Shelly Wall Display and the X2
  cannot be screens. See `docs/ADOPT-DEVICES.md`.
  - A screen's page has **Device** and **Its own controls**: a wall panel's
    relay and sensors, as the Home Assistant entities its integration made,
    are offered as tiles on the room's board.
  - The tablet setup leaves the home screen alone on a Shelly Wall Display,
    and the server refuses to make Homeframe its home app or device owner.
- **Kindle and Kobo as e-ink displays (#148, not yet run on a real reader):**
  Screens → E-ink → **Add a Kindle or Kobo** shows the key and address for
  TRMNL's Kindle, Kobo and KOReader clients. The picture is drawn at the
  reader's own size in 16 grays and can be turned.
- **Basic view for old iPads (#148):** a Home Screen icon made from the basic
  view opens it again after a restart without pairing a second time (not yet
  checked on a real iPad).
- **FreeKiosk over REST (#148):** a tablet that has an API key when none was
  typed now says so, instead of "refused the API key". FreeKiosk announces
  nothing on the network, so its address is still typed.
- **Household report counts more (#239):** the report now says how often the
  doorbell was answered, announcements went out, cameras popped up and
  people's morning briefs were shown, over 7 and 30 days. Announcements,
  camera popups and the morning brief also count as uses of their features.
  Only counts are kept: never who, what was said or which camera.
- **ntfy, person by person (#239):** Settings → Integrations now lists everyone
  with ntfy notifications set up, by name, and says whether theirs are
  arriving, since when they stopped and why. One person's wrong token or
  address no longer hides behind the house's single ntfy row, which now says
  "Not arriving for 1 person". Topics and tokens are never shown.
- **Task due dates, priorities and sub-tasks (#239):** a list kept in Todoist,
  Microsoft To Do or Nextcloud Tasks now shows each task's due date ("Due
  tomorrow", "Overdue") and priority in a screen's list, with sub-tasks
  indented under their task (Todoist and Nextcloud; To Do has none). A list
  without them looks as before. The automation API's list answers carry the
  same fields; the TV app does not show them yet.
- **Weather alerts on a TV (#240):** the weather screen's alert line is now a
  button. Press OK to read the full alert in large type: who sent it, what it
  says and what to do. Up and Down scroll, Left and Right go to the next
  alert, Back closes it.
- **Photo captions on a TV in its language (#240):** "On this day", "This week
  in", birthdays, the dates of past years' photos and a drawing's month are
  written in the TV's own language and date style. An older TV app keeps the
  English line.
- **YouTube on wall screens (#240):** search result pictures now come through
  your Homeframe server, which fetches only YouTube's own pictures, so a screen
  contacts YouTube only when a video plays. With an API key set, the player
  hides its CC button for a video YouTube says has no captions.
- **Music that follows a person (#241):** the TV app's music mode has a
  Follow button: follow someone, stop, or resume from the remote, with where
  the music plays and why it stayed, in the TV's language. In a room with a
  presence sensor (mmWave radar, a camera's person occupancy; not plain
  motion) the music now follows in about 8 seconds instead of half a minute,
  when the sensor sees the person walk in; going straight back to the room
  just left still waits, so two rooms never trade the music. The 8 seconds
  is "Where is everyone"'s new presence-sensor timing.
- **A calendar page and a lists page on the TV (#241):** the TV app has a real
  calendar, a week at a time with Earlier and Later on the remote, and a
  lists page with the shopping list and the house's other lists, where an
  item is ticked off with OK when the TV's profile may change the list (a
  Guest TV, as it comes, sees none). "Show the calendar on the TV" and "show
  the shopping list on the TV" open them. The lists come through the server
  in either connection mode. An older TV app still gets its morning screen
  for the calendar.
  Both pages have a button on the home screen, beside the weather (no Lists on a
  Guest TV), and an event that spans days shows on each of its days.
- **"Show the weather" by voice, and answers that say why (#241):** "show the
  weather", "show the calendar" and "show the shopping list" with no screen
  named open it on the screen in the room you are in (said to a phone or a
  satellite in no room: the room you are in, else the house's only screen).
  "Show the front door camera" pops it on the room's wall screen and leaves
  its TV alone. When there is nothing to show, the answer says so instead of
  "Done": the TV is off, the shopping list is empty, the screen has no
  weather or calendar set up, or the list is turned off on that screen.
  Copy the updated `homeframe_actions.yaml` into Home Assistant again.
- **iPhone and iPad app (#267):** the household inbox's notification and the
  inbox itself (approve, change, reject), and quick add from a plus on the
  board, both as in the Android app. Quick adds and chore ticks made with no
  connection wait in the app and go once when the server answers. An alarm's
  notification plays the alarm's own sound, and a spoken reply starts while
  it downloads. Run in the iOS simulator only.
- **iPhone and iPad: mute and wake sound switches (#267):** a room's iPhone
  or iPad gives Home Assistant the tablet's Mute Microphone and Enable Wake
  Sound switches. A call whose camera was refused now names the iPhone's or
  iPad's Settings, not a tablet's.
- **Apple TV app: live camera video (#268, not released):** one camera full
  screen plays live video on an Apple TV, through the server as HLS (the
  camera's go2rtc stream repackaged by ffmpeg, video copied, no sound), with
  the refreshed still picture until it starts and whenever it stops. A TV
  gets only the cameras it shows, and a Guest TV none. The grid stays still
  pictures. The simulator fetched the stream but never moved the picture, so
  moving video is unproven until a real Apple TV.
- **TV cameras and Guest profiles (#268):** a TV whose profile has no cameras
  (Guest) is now sent no cameras and refused camera stills and events, as a
  Guest screen already was; a TV's events are only those of the cameras it
  shows, and a still only of a camera Frigate has. The Apple TV app now loads
  stills from a Frigate addressed by hostname, not only by IP.
- **Apple TV app: music search and the queue (#268, not released):** the music
  screen searches the Music Assistant library (Select on the box types or
  dictates) and plays a result into music mode's queue, or on the room's
  speaker when music mode is off. The queue lists what is coming; Select on a
  song plays it now, plays it next, moves it or removes it, and the queue can
  be cleared. A guest's TV sees the queue and adds songs one at a time. Run in
  the simulator against a stand-in for the server, not a real Music Assistant.
- **Custom tiles:** a tile that keeps its thread busy, computing or filling
  memory, is now stopped within about five seconds instead of running for as
  long as it is on a board, and a loop that never yields is ended within about
  three. The sandbox tests now run in Firefox as well as Chromium. Custom tiles
  don't run in Safari or on iPads and iPhones yet; the card says so.
- **Custom tiles in Arabic (#269):** the custom tiles pages of the admin are
  translated, and a tile's manifest can carry its name, description and
  labels in other languages (`translations`). Both example tiles speak Arabic.
  The demo house now leaves custom tiles off, as a new house has them.
- **Tablet app, the board's App settings (#269):** the app's bridge to its board
  is now only in the server's own pages, never in a custom tile's frames or any
  other site, and it only answers the board's page itself. Boards need this
  release's server to show the App settings entry in this release's app, and
  an Android System WebView from about 2020 on.
- **Custom tiles stay off in Android's WebView (#269):** the tiles' sandbox
  tests now run inside the tablet app's WebView on an emulator
  (`scripts/tiles-webview.sh`). Android System WebView opens a connection to
  any server a preconnect hint or a new-window link in the tile's frame names,
  whatever the frame's policy says, as Safari does, so custom tiles don't run
  in the tablet app or other Android apps' web views yet; the card says so.
  Chrome on Android, desktop browsers and the wall screens are unchanged.
- **Custom tiles in Safari (#269):** the reason they stay off in Safari and on
  iPads and iPhones is now known and written down: WebKit opens a connection
  to any server a page's preconnect hint names, whatever the page's security
  policy says, and nothing a page can set turns that off. A browser test
  watches for WebKit to change.
- **Small ESP32 touchscreens in the house's language (#270):** a house in
  Arabic gets the screen in Arabic, laid out right to left: the date, the
  weather, "Lights" and the 12-hour clock's marks. Lights, scenes and rooms
  named in Arabic, Hebrew, Chinese, Japanese or Korean keep their names
  instead of becoming "Light 1". The screen carries only the letters it can
  be asked to draw. Arabic-Indic digits show as Western digits, and vowel
  marks are left out: the screen's graphics library cannot do either.
- **Two more small ESP32 touchscreens (#270, beta):** the 2.8" ESP32-2432S028R
  "cheap yellow display" (its ILI9341, ST7789 and ILI9342 versions), with a
  compact layout for 320×240, and the M5Stack Tab5 (first revision), an
  ESP32-P4 board. Both configs pass ESPHome 2026.11.3's checker and compile;
  neither has run on a real board yet
  ([docs/ESP32-SCREENS.md](docs/ESP32-SCREENS.md)).
- **Old iPads and e-readers:** the pairing page and the "too old" page are in
  the house's language. A Kindle Scribe is drawn at its own 1860×2480 pixels
  (the e-ink limit is now 2560 a side). The basic view's Home Screen pass is
  read only from the page's own address, is never sent on as a referrer, and
  never reaches a log.
- **Find FreeKiosk on your network (#271):** adding a FreeKiosk tablet through
  its REST API now has **Look for FreeKiosk on this network**. Only when you
  press it, the server asks FreeKiosk's port (8080) on each address of the home
  network it is on, lists the tablets that answer with the name they report,
  and fills in the address of the one you pick. It sends no key; the API key is
  still typed. It never looks beyond the server's own private networks.
- **Old iPads' Home Screen icon (#271):** the icon now pairs itself the first
  time it is opened, with a key of its own, and the pass in its address is spent:
  a copy of it from Safari's history or a screenshot no longer opens anything.
  The screen's page in the admin shows the icon (when it was paired and last
  opened) and can sign it out, and a new token, a revoke or pairing the screen
  again ends it, as for every other screen. An icon whose cookies iOS emptied
  opens the pairing page.
- **An Amazon Appstore build, ready if asked for (#272):** both Android apps
  have a third build, `amazon`, without the home-screen intent and without
  "Display over other apps", for an Amazon reviewer who objects to either. Its
  screens say what it leaves out instead of offering a setting that is not
  there. Built and checked in CI; not uploaded.
- **Amazon Appstore builds in each release (#272):** the release now builds
  the `amazon` flavor bundles of both apps beside the Google Play ones, in the
  same `play-bundles` artifact, after the same store manifest checks.
- **Android 9 and Fire OS 7 (#272; tried on Android 9 emulators only):** the TV
  and tablet apps now run on Android 9 and later, not only Android 11, so Fire
  OS 7 devices can run them: the Fire TV Stick 3rd generation, Lite and HD
  (2024), the Fire TV Cubes, the 2020-2023 Fire TV sets and the Fire tablets
  from 2018 on. On Android 9 and 10 the admin cannot install the tablet app
  itself (that needs Wireless debugging): install it by hand and pair it with
  its code. Android 9 leaves out the reason for a restart in Device health.
- **Local CI, Android licenses (#281):** `scripts/ci.sh` now goes red when an
  Android dependency changes without `licensing/android-deps.json`,
  THIRD_PARTY_NOTICES.md and the apps' `licences.json` updated, as GitHub's
  licenses job does; the current files are in the run's logs.
- **Custom tiles, in beta and off until you switch them on (#42):** add a
  tile someone else wrote from a file (**Design → Custom tiles**), see
  everything it asks for, then place it on a board under **Arrange tiles**,
  choose the things it reads and tick what it may do. A tile's code runs in
  a sandbox with no page and no network: it describes its card (text, a few
  controls, built-in icons) and Homeframe draws it. It sees only the things
  you chose, cannot reach the internet, your network, the rest of the screen
  or the admin, cannot freeze the screen, and can never switch a lock, a
  garage door or the alarm through Homeframe. A tile that gets stuck, floods
  or misbehaves is stopped, replaced with a plain card and listed for the
  admin. Tiles are never updated by themselves: a board keeps the exact
  version you approved. Two examples and the developer guide, the design
  and the threat model (what is and is not covered) are in
  [docs/CUSTOM-TILES.md](docs/CUSTOM-TILES.md). They run on wall screens and
  tablets; slower screens, TVs, the phone view and e-ink show a plain card
  or leave them out.
- **Small ESP32 touchscreens as room remotes (#58, beta):** under **Screens →
  Add a screen → Small touchscreen**, pick the board and its room and Homeframe
  writes the ESPHome (LVGL) config: the time, the date, the weather, the alert
  of the moment, and the room's lights, brightness, scenes, thermostat and
  play/pause, in the room's theme, dimmed at night. Two boards to start: the
  Guition ESP32-S3-4848S040 (4") and the Sunton ESP32-8048S043C (4.3"). The
  screen is listed with the others under **Screens** with its health, and
  its room and language can be changed there afterwards. A house
  without Home Assistant gets the time, weather and alerts, without buttons.
  The configs are checked with ESPHome 2026.11.3's own checker and compile
  for both boards, but none has run on a real board yet: reports are welcome
  ([docs/ESP32-SCREENS.md](docs/ESP32-SCREENS.md)).
- **Amazon Fire TV and Fire tablets (#91; untested, testers wanted):** the TV and
  tablet apps now know when they run on Fire OS and say what it leaves out. A
  Fire TV shows the doorbell, cameras and messages while Homeframe is open, and
  Device health explains why they do not pop up over other apps; a Fire tablet's
  setup screen says it keeps Amazon's home screen. An Amazon Appstore listing is
  prepared, not yet published; an install from it will be shown as kept up to
  date by the Appstore and never installed over. Fire OS 7 or later only
  (#272); Vega OS sticks cannot run the apps. How to sideload, and what to
  report: docs/ADD-A-TV.md, docs/TABLET-APP.md.
- **The iPhone and iPad app, still in development (#92):** as a screen for a
  room it now rings its alarms when its board cannot (the server away, the
  page stuck), with its own Snooze and Dismiss, and can be called on the
  intercom like an Android tablet. On a device that is not kept in Guided
  Access an alarm is a notification that sounds once
  ([docs/IPAD-APP.md](docs/IPAD-APP.md)).
- **The iPhone and iPad app, still in development (#92):** a screen for a
  room can be a Home Assistant voice satellite like an Android tablet, by a
  tap on its microphone button (no wake word yet, and only while the app is
  in front), and an admin can look at it and tap it from **Screens**, with a
  notice on the device each time. Its alarms now ring with Homeframe's own
  sounds when the server is away, and an alarm's notification has **Snooze**
  and **Dismiss** ([docs/IPAD-APP.md](docs/IPAD-APP.md)).
- **The iPhone and iPad app as a personal app, still in development (#92):**
  messages for you show as notifications with a **Got it** button (the app
  asks your server when it is opened and when iOS lets it in the background);
  three widgets for the Home Screen and the Lock Screen (your next event,
  your chores, the household), with chores ticked on the widget on iOS 17 and
  later; and on iOS 18 and later a Control Center button that runs a scene or
  script you choose. Run in the iOS simulator only so far
  ([docs/IPAD-APP.md](docs/IPAD-APP.md)).
- **Push through Apple for that app, off by default and unproven (#92):** a
  server given an Apple Push Notifications key (`HOMEFRAME_APNS_KEY_FILE`,
  `HOMEFRAME_APNS_KEY_ID`, `HOMEFRAME_APNS_TEAM_ID`) sends a message to the
  app at once. No key, no change.
- **The iPhone and iPad app, still in development (#92):** it is now one app
  for both, built for old devices (iOS and iPadOS 15 and later), with the
  Android app's two uses: someone's personal app, or a screen for a room.
  The admin names the device an iPhone or an iPad, lets you switch its use
  under **Used as**, and shows whether Guided Access is on. Not released yet
  ([docs/IPAD-APP.md](docs/IPAD-APP.md)).
- **A phone used as a screen for a room** (the Homeframe app in kiosk mode on
  a phone) is now judged as the app it is in the admin's status, not as a
  Raspberry Pi.
- **Apple TV app, first version (#93, not released):** a native tvOS app in
  `ios-app/` pairs by code like an Android TV and shows the home screen, the
  room's lights, the cameras (still pictures, refreshed), music and the
  morning brief, with a Top Shelf row. It has only run in the simulator. An
  Apple TV app is connected only while it is open and cannot show the doorbell
  over another app; the server now knows an Apple TV from an Android TV, never
  tries ADB on one, and does not report it as offline while its app is closed.
  See `docs/APPLE-TV.md`.
- Home Assistant: `homeframe.alert` takes buttons (`actions`) only from an administrator, since a button runs over the Homeframe server's own connection. Automations keep working, and anyone can still raise an alert without buttons.
- Home Assistant: a user who isn't an administrator can only request a movie or show as their own person (so a Kid's account can't name a parent), and can't set who a voice message is from.
- **Arabic admin, shift rotation:** the people page's shift-rotation messages
  are translated into Arabic, the twenty-fifth admin group to be covered.
- **Arabic admin, a person's messages:** the person page's message routing and
  phone-notification messages are translated into Arabic. Contributed by
  hussamgalal999 (PR #273).
- **Arabic admin, a house without Home Assistant:** the iCloud, Nextcloud and
  CalDAV account pages, the task-manager and Paperless-ngx connections, and
  the connected-services card are translated into Arabic. Contributed by
  hussamgalal999 (PR #274).
- **The live demo works with a mouse:** the pointer no longer disappears over
  the demo's screens (they took the web page for a wall panel, which hides
  it), what can be pressed shows the hand and lifts under it, and Day without
  Home Assistant is a day screen whatever the visitor's hour.
- **A demo that makes the case:** the live demo opens at Day whatever the
  hour, its tour is now the pitch in a minute (the doorbell, Dinner's ready,
  the family's chores, the TV, the night), and Dinner's ready, Chores and
  Morning are under "Make something happen"; checking a chore off there counts
  its points. The Docker demo opens on a Start here page (a wall screen, a
  phone, the admin) and its house now has one of every kind of screen: a TV,
  an e-ink display, a tablet that keeps its kiosk app, a guest, and photos on
  resting screens. The README's clips are filmed tight, in US English and
  Fahrenheit, with new ones for chores and the calendar, and the tour video
  is 60 seconds with the doorbell first. The demo's e-ink board now
  reads Fahrenheit for visitors who do, like the other screens.
- **Demo:** the message that says what just happened no longer covers the
  "Make something happen" buttons or any other control.
- **iPhone and iPad app over plain HTTP by hostname:** the app and its widgets
  now reach a server or Frigate addressed by hostname over plain HTTP, not only
  by IP address, as the Apple TV app already did.
- **iPhone and iPad app, a screen for a room:** the front camera in intercom
  calls (turned on per device in the admin, as for a tablet), sleep sounds
  played by the app through the night (with the screen locked too), and a
  media player for Home Assistant on the voice satellite (play a link, pause,
  stop, volume and mute as the app's own level). Built and run in the iOS
  simulator only; not yet on a real iPhone or iPad.
- **iPhone and iPad app, a screen for a room:** it can be a Music Assistant
  speaker in sync with the house's other speakers (Sendspin), turned on under
  the screen's Audio → Speaker as for a tablet, with the same ducking under
  the app's other sounds. Built and run in the iOS simulator against Music
  Assistant's Sendspin library only; not yet on a real iPhone or iPad.
- **A clearer front door:** the README and the docs home now say first what
  Homeframe is and whom it is for, show the doorbell and Dinner's ready near
  the top, link straight to moments in the live demo, and have a short section
  for homes without Home Assistant. A new page, How Homeframe is different
  (`docs/COMPARE.md`), says what you get and when a dashboard in a kiosk
  browser, a finished family calendar display or a smart display is the
  better choice. The release now checks that every published
  image, the demo included, can be pulled while signed out.
- **Wall screens with two Wi-Fi radios:** a screen with a USB Wi-Fi adapter beside
  its onboard radio no longer drops off the network every five minutes. The
  Wi-Fi keeper reset every radio whenever one sat idle; it now leaves them
  alone while any one is connected.

## [0.3.5]

A large release. Wall screens can play YouTube and send their sound to other
rooms (both beta, off until you turn them on), music can follow a person from
room to room, and calls and films on a wall got a round of fixes. Family
features grew: the household inbox on a wall, meals to groceries, chore goals,
streaks, rotations and allowance wallets, pets and trash day. Very old iPads
get a basic view, FreeKiosk tablets can be added without MQTT, and there is
groundwork for an iPad app. The Home Assistant integration has one security
fix, below.

- **Household inbox: approve on a wall screen (#136), beta:** in a house that turns it on, each wall screen's menu gets an **Inbox** entry that lists what the inbox proposed and nobody has decided yet. An adult taps the ones they mean, presses **Approve** or **Decline**, and types their PIN once for the lot. Off until you check Household → Inbox → Inbox settings → **Approve on wall screens**.
  - **An adult's PIN, every time:** the same PIN that approves a reward on the chore chart, checked by the server. The decision is written down as that adult, with their permissions. A child has no adult's PIN, so a child cannot approve what they shared, and five wrong PINs pause the screen for a few minutes.
  - **What a wall shows:** the title of each proposal, when and where. Never the photo or the email, and nothing is edited on a wall.
- **Household inbox: fuller edits from the phone (#136):** **Edit** on a proposal in the Homeframe app now also changes an event's place and calendar, turns an event that repeats into a single one, moves a list item to another list, and changes a meal's slot, before you approve it. Until now the phone changed only the title, the day and the time.
- **Meals to groceries (#136):** a recipe has **Add ingredients to the list**, and the meal plan's button is now **Add this week's ingredients**. Both open a review sheet first: every ingredient is ticked, grouped by aisle, and nothing is added until you press Add. Untick what you already have, and pick the list if the house has more than one (the last one used is remembered).
  - The same ingredient from several recipes is one line with the amounts added up ("Onion (3)", "Stock (1 1/2 cups)"). Amounts are only added when that is exact (the same unit, US volumes with each other, ounces with pounds, metric with metric); otherwise they stand side by side ("Flour (2 cups + 200 g)").
  - What the house always has (salt, pepper, water and oil to start with) and what is already on the list are shown unticked. Edit the always-have list and your store's aisle order under Settings → Connections → Mealie → Groceries.
  - A list that has received ingredients shows aisle headings on walls, tablets and phones, and items added by hand or by voice get an aisle too. Move an item to another aisle and it is remembered. The list itself stays a plain list in aisle order, so Home Assistant and other apps see ordinary items, and a list that never receives ingredients looks exactly as before.
- **OK-to-wake clock for a child's room (#136), beta:** a screen by the bed shows a moon while it is still night, a sun coming up when it is almost time, and a whole sun when it is OK to get up. Each stage has its own picture and color, with no words and no sound, so a child who cannot read a clock (or tell the colors apart) can read it. Off for every screen until you turn it on: a screen's page → **Night and resting** → **OK-to-wake clock**.
  - **Times:** one wake time for school days (Mon to Fri) and one for weekends, how long before it the rising sun shows (or not at all), and how long the sun stays before the screen goes back to its day.
  - **Dim:** the moon's brightness is its own, and never brighter than the screen's night brightness. The screen stays lit for the clock even where its night is set to Off.
  - **Tied to sleep:** the moon comes up with the screen's night, or at a time of its own; a screen that follows a sleep signal shows it as soon as the room is asleep.
  - **A light that follows (optional):** pick a Home Assistant light and it turns deep amber at night, amber when it is almost time and green when it is OK to get up, at the brightness you set for each (0 is off). No light is touched unless you pick one.
  - The screen turns the picture by itself, so the sun comes up on time even if the server cannot be reached at that minute.
  - The demo has a sample: **OK to wake** under "Make something happen".
- **Routines in pictures, one step at a time (#136):** a routine's step can carry a picture, and the chart can walk a child through the routine one step at a time. Both are set per routine under Household → Chores, and a routine that uses neither looks as it always has.
  - **A picture for a step:** a built-in drawing (a toothbrush, clothes, a backpack, a book, a bath, a bed and others) or a photo from an album you already have under Pictures. Nothing is uploaded from the routine's form.
  - **One step at a time:** check **Show one step at a time** and the routine gets a **Start** button on the chart. It shows one step with its picture large, its words and one big **Done** button, moves on by itself, and picks up where it was left. **See every step** goes back to the list.
- **Chores: goals (#136):** a person can save for one reward at a time. Their
  chart shows a progress bar and how many points are left, and says so calmly
  when the goal is reached; a grown-up then approves it as before. A parent
  sets the goal under Household → Chores, or lets children pick their own on
  the chart. A chart with no goal set looks the same as before.
- **Chores: streaks (#136):** the chart shows how many days in a row a person
  finished everything due, from the second day. A day with nothing due counts
  neither way, a missed day starts it again quietly, and a parent can give a
  day off for illness or travel. Bonus points at a length of streak are
  optional and off by default. Streaks are off until a parent turns them on
  under Household → Chores.
- **Chores: rotations on a schedule (#136):** a chore that takes turns can
  now move on every day or every week as well as each time it is done. The
  chart says who is next, a parent can swap one turn (as a trade or not), and
  a person who is away can be passed over without losing their place. Chores
  that already take turns behave as before.
- **Chores: allowance wallets (#136):** optional and per child. A wallet
  records what a child is owed: points a parent trades for money at a set
  rate, a weekly or monthly allowance that is added by itself (optionally
  only when a share of the chores was done), adjustments with a note, and a
  "Paid out" action that sets the balance to zero with a record. Record
  keeping only: Homeframe moves no money and connects to no payment service.
  The currency follows the house language. A child sees only their own
  balance, and walls show none unless a parent allows it.
- **Overrides for one person (#150):** on Permissions → Who can do what, an admin can set one kind of thing (lights, heating, the cameras, the music and so on) to **Always allowed** or **Never allowed** for one person, over their profile.
  Never allowed wins over the profile, over Always allowed and over temporary access. An override is never a lock, the alarm, a garage door, a scene or a script.
  Nothing changes until you add one.
- **A TV shows what it was given for a while (#150):** a particular thing given to a TV under Temporary access joins that TV's quick controls until the grant ends, then leaves within seconds. The server refuses it from that moment either way.
  A lock grant stored for a TV or the visitors is no longer read at all, whatever the record says.
- **Who used a lock from a wall screen (#150):** when a lock, the alarm, a garage door or any PIN-guarded control is used from a screen, Settings → Activity now says who as far as Homeframe knows: the account whose PIN was typed, the owner of a personal app, or "someone at" that screen when no PIN was asked for. A wrong PIN is listed too.
  Nobody is named from who is home, and the PIN is never stored.
- **Chores for anyone (#157):** a chore can be for **Anyone (up for grabs)** instead of one person.
  It is on everybody's chart under Up for grabs, and whoever marks it done, on a wall or a phone, gets the points.
  Nothing changes until you make one: Household → Chores → Add a chore → For.
- **Pets under People, and a Pets fed tile (#157, beta):** pets are kept with the household's people now (People → Pets), each with optional meal times.
  A room's board can have a **Pets fed** tile: tap it when you feed them, and it says when and by whom until the next meal.
  Pets you already had under Chores moved by themselves and look the same; no board gets the tile unless you add it.
- **Trash day (#157, beta):** pick the weekday the trash goes out, with recycling every week or every other week, under Household → Countdowns → Trash day.
  The screens say so from the evening before and on the day. Off until you pick a day; a holiday that moves the pickup is not known yet.
- **Doorbell: quick replies at the door (#211):** when there is a speaker by the door, the doorbell's card gets one-tap replies.
  - New **Speaker at the door** setting for each doorbell (Settings, What Homeframe does on its own): a media player or voice satellite that Home Assistant can play to. A media player needs a text-to-speech set up in Home Assistant; a voice satellite speaks by itself.
  - With a speaker set, the ring shows "Be right there", "Leave it at the door" and "No thanks" on wall screens, tablets and phones. One tap says it at the door. The ring goes on, so you can still take the door or dismiss it, and the card says what was said on every screen.
  - The replies are yours to change, reorder, add or remove in the same place (up to 6).
  - Nothing changes for a doorbell with no speaker set. Talking to the visitor with your own voice is not there yet.
- **No white page before a board draws (#217):** a board's page is dark until its styles have arrived, on every screen. It was white on a browser that prefers light, which a Raspberry Pi's does: on slow Wi-Fi a Pi 3 went from its dark starting page to a light blank screen and then to the board. Once the board draws, every theme looks as it did, light ones included.
- **A Frame's "Dimmer from/until" now dims a Raspberry Pi's backlight and a tablet (#217):** the dimmer stretch of the day was only drawn over the photos on a screen with no backlight to set (an HDMI monitor). On a Raspberry Pi with a backlight Homeframe can set, and on a tablet running the Homeframe app, it did nothing. Now the backlight goes to **Dimmed brightness** inside the window and back to **Brightness by day** after it, never brighter than the day level. A Pi keeps the window with its other screen settings, so it holds while Homeframe cannot be reached (screen software 0.7.26); a tablet is sent the level as the window opens and closes. A Frame with no dimmer window, and every screen that is not a Frame, is as bright as before.
- **Raspberry Pi screens: the splash keeps its color when quiet boot is turned off and on again (#217):** on a Pi set up before screen software 0.7.25, `sudo hadash-quiet-boot off` and then `on` brought back the splash's older, lighter ground until the next update check. The copy that `on` installs is now brought up to date with the update (screen software 0.7.26), unless somebody changed it.
- **A Raspberry Pi screen keeps its page up while the next one from Homeframe loads (#217):** when the screen software sent the browser from one of Homeframe's pages to another (the board after pairing, the next pairing code, a reload), it opened a new tab, which can be a blank screen until the server has answered. Now the page that is up is sent to the new address where it stands, and stays on the glass until the new one has drawn. From the starting page or the offline page, and for a page that does not answer, it is still a new tab, and that tab now gets its whole address: one with more than one parameter was cut at the first `&` (screen software 0.7.28).
- **Household report (#239, beta):** a private report of how your house's Homeframe is doing, under Settings → System: which screens were on over the last 7 and 30 days, each screen's time online and how often it recovered by itself (restarted itself, watchdog, reconnected, with restarts you or an update asked for listed apart), whether updates worked, and which features the house uses and which are on but never used, each with a link to its page.
  - It is off until you turn it on, and an upgrade never turns it on. While it is off, nothing is counted and nothing is kept.
  - It stays on your server: nothing is ever sent, and there is no telemetry. It keeps one small record a day for 90 days, with no names, no people and no times of day.
  - **Delete the report data** removes everything it kept, at once. **Download as JSON** or **CSV** saves the same numbers as a file in which your screens are "screen-1", "screen-2", in case you want to attach it to a bug report.
- **Integrations page (#239):**
  - "Working since" and each service's last known version are kept across a restart of Homeframe.
  - Test on the MQTT broker now signs in to the broker itself, and Test on shared albums reads each album again. Before, both only showed the current state.
  - A new **ntfy notifications** row says when a phone notification last reached your ntfy server and when one last failed, and why.
  - The versions Homeframe is tested with are listed in `docs/TESTED-VERSIONS.md`.
- **Sign in with your own provider, signing out (#239):** two new settings under Settings → Network & sign-in → Sign in with your own provider.
  - *Sign out of your provider when signing out of Homeframe* sends the browser on to your provider's sign-out address (RP-initiated logout). It is off until you turn it on, because the return address has to be registered at your provider first.
  - *Let your provider sign people out of Homeframe* accepts back-channel logout: when someone signs out at your provider, or you end their session there, they are signed out here too. It does nothing until you give your provider the address shown on the page. A sign-in made with a Homeframe password is never ended by your provider.
  - Test now says whether your provider has a sign-out address and whether it sends back-channel logout. What differs between Authelia, Authentik and Keycloak is in `docs/OIDC-PROVIDERS.md`.
- **Arrange: tablets, the away face, and a wall board in a phone's browser (#240):**
  - **An arrangement for tablets.** Boards → a board → **Arrange tiles** → **Arrange for** now offers **Tablets** beside Phones and TVs. Tablets keep showing the arrangement for all screens until you press **Arrange tablets separately**. A tablet is the Homeframe app on a tablet, or a board whose screen size is a tablet's.
  - **Preview the away face.** The preview has **Phone, person's away face**: the sections a person's phone shows while they are out, without leaving the house.
  - **A wall board opened in a phone's browser** now shows the phones' arrangement, where the board has one. Before, it showed the arrangement for all screens in the phone layout.
- **Kids' drawings among the photos (#240, beta):** an album of a child's drawings, photographed or scanned, can be marked in **Design → Pictures** with **Drawings by** and the child's name. Every screen that shows that album then shows each drawing whole (never cropped to the glass), with the name and the month under it ("Mia · March 2024"), one after every few photos. The photo rules' filters and "Fit to this screen" leave drawings alone, and with No repeats they have a round of their own. Off until an album is marked; an album nobody marked is an album of photos as before. See docs/help/kids-drawings.md.
- **TVs follow the photo rules (#240):** a TV's slideshow now follows its screensaver's (or its room's) **Favor recent photos**, **On this day**, **Birthdays** and **No repeats**, as walls and Frames do; before, a TV took the filters only. Memories come from the TV's own albums and say so ("On this day · 2021"). No repeats needs TV app 0.16.5: the TV remembers what it showed, across restarts, until every photo has had its turn. A TV whose rules have none of these on is sent the same list as before.
- **Weather alerts: the full text on a phone, and the alert on TVs (#240):**
  - **On a phone, tap the alert's line** on the status card to read every official alert in effect in full, as the weather service wrote it.
  - **The alert on a TV**, off for every TV until you turn it on: open the TV in the admin → **Severe weather** → **Show official weather alerts on this TV**. The alert is then said in the home screen's "Weather and house alerts" line and on the TV's weather screen. Needs the TV app from this release.
  - **Wake a TV for severe weather**, off for every TV until you turn it on, in the same place: **Wake this TV for a Severe or Extreme alert**. The TV turns on when the alert's attention card is raised for its room, with no sound. In its quiet hours (its bedtime hours, 22:00 to 06:00 unless changed, its room asleep, or a wall screen in its room in its night) it stays off unless you also choose **Also in its quiet hours, for Extreme alerts only**.
- **Weather alerts: wake a screen, more screens, and alerts from Home Assistant (#240):**
  - **Wake a screen for severe weather**, off for every screen until you turn it on: in a screen's settings, **Severe weather** → **Wake this screen for a Severe or Extreme alert**. The screen turns on when the alert's attention card is raised for its room, with no sound, and rests again after its usual idle time. In its night, or while its room is asleep, it stays dark unless you also choose **Also at night or while the room is asleep, for Extreme alerts only**.
  - **Raised once, also across a restart:** Homeframe remembers which alerts it already raised. After the server restarts, an alert still in effect is not raised again; its card returns to the wall screens if nobody dismissed it.
  - **On more screens:** an official alert in effect is now said on a phone's status card, in a Frame's corner under its weather, on the resting wall screen, and in an e-ink display's alert band.
  - **Official alerts from Home Assistant:** pick the entities of NWS Alerts, MeteoAlarm or Deutscher Wetterdienst (DWD) weather warnings under Settings → Calendars & weather → Weather. Their alerts show on any weather tile, Home Assistant's weather included, and can be raised on the attention card. Nothing is read until you pick an entity.
  - The demo has a sample alert: **Weather alert** under "Make something happen".
- **Music that follows you survives a restart (#241):** a server update or
  restart mid-session no longer ends the following. It is picked up again
  with the same person and rooms if the music is still playing and the server
  was gone for under 10 minutes; otherwise it is simply off. A restart never
  starts music.
- **Music that follows you reacts sooner (#241):** the music now moves the
  moment "Where is everyone" is sure of the new room, instead of up to 24
  seconds later. The 30-second wait before going back to the room just left
  is unchanged.
- **Music that follows you (#241, beta):** a music mode session can follow one person from room to room. The speaker in the room they walk into joins quietly and fades up, and the room they left fades out a few seconds later.
  - Off until you turn on **Music that follows you** under Features, and then only in a session where somebody taps **Follow** on a screen. It ends with the session.
  - It needs a room signal for the person (a watch or phone tracked by room in Where is everyone). Music mode says so when nobody has one.
  - It waits about 10 seconds in the new room, never goes above a room's volume cap, and never drops a room that was added by hand.
  - It stays out of rooms with nobody's speaker, rooms where somebody is asleep, speakers playing something else, rooms a kid's or guest's profile may not use, and bedrooms at night unless you allow them. **Household → Music → Follow me** has the list of rooms it never follows into.
  - When the person leaves home the last room plays for 2 minutes, then the music pauses and the screens offer **Resume**.
- **Now Playing: the up-next list follows edits (#241):** on a wall screen playing a Music Assistant speaker outside music mode, the list of next songs used to refresh only when the track changed. A song you removed, moved, added or put next stayed on the list until the next track.
  - Homeframe now hears Music Assistant's queue changes and tells the screens that listed the queue to read it again. Adding or putting a song next from a Homeframe screen updates the list right away.
  - While the list is open, a screen also re-reads it every 30 seconds in case a change was missed. A closed list asks for nothing, and a queue nobody has looked at is never read or announced.
  - The list repaints only when the songs differ and keeps its scroll position.
  - The public demo's speakers now have a sample queue (invented songs) that follows Add to queue and Play next.
- **Voice: "put the calendar on the TV" (#241):** with the Home Assistant integration's sentences, a TV now takes more by voice: "put the calendar on the TV" (the TV's morning screen, with today's events), "put the weather on the TV", "show the cameras on the living room TV", and "take it off the TV" or "close that" to put it away. "The TV" is the one in the room you are in, else the house's only one; with several and none in the room, Homeframe asks which. A Kid or Guest screen's voice still reaches only its own room, and the cameras only where its profile allows.
  - To get the new phrases, copy `sentences/en/homeframe_actions.yaml` into Home Assistant's `custom_sentences/en/` again and restart Home Assistant. An AI conversation agent needs nothing copied.
  - "Add milk to the costco list" for a list that lives only in Home Assistant no longer asks Homeframe first: the integration already knows which lists are Homeframe's and hands the item straight to Home Assistant. Homeframe is still asked while any screen is a Kid or Guest screen.
- **Voice on wall screens: "close that" closes the open sheet (#241):** said
  to a wall screen or tablet, or in its room, it now closes whatever sheet is
  open there (the calendar you asked for, a menu somebody left open), as well
  as the camera or message over the board. With nothing open, nothing happens.
- **Voice on wall screens: the weather (#241):** "put the weather on the
  kitchen screen" opens the weather sheet on a wall screen or tablet, as the
  calendar does. A room's TV is left alone unless you name it.
- **A tablet's camera in a call (#242):** a tablet with the Homeframe app can now show its front camera to the other end of an intercom call, as a wall screen can.
  - It is off until you turn it on for the tablet: Admin → Screens → the tablet → Audio → Intercom → **Show this tablet's camera in calls**. Tablets you leave alone behave as before.
  - The camera is on only while a call is live, never while it rings and never on a call that answered itself. The tablet shows its own picture and "Your camera is on" for that long, and **Stop camera** closes it.
  - The picture is upright whether the tablet stands in portrait or landscape.
  - The tablet's security camera stream, face wake and people counting pause for the call and start again after it.
  - If Homeframe is not allowed to use the camera, the tablet asks the first time a call needs it. If you say no, the call is sound only and the tablet says why.
  - Needs tablet app 0.24.0.
- **Wall screens: open menu updates, stale Plex conversions ended, clearer sharpness hint (#242):**
  - A wall menu that is already open now gains or loses its **Intercom** entry when the screen's Intercom switch changes, without closing it.
  - After a film stops or switches audio track, Homeframe checks a few seconds later whether Plex still lists that conversion and ends it if so. Some films kept converting for a minute or two. Other apps' conversions are never touched.
  - The camera **Sharpness** hint now says the level is applied the next time the camera is free if the stream is busy, and that the camera maps it to its own range (a saved 7 may show as 5 of 7).
- **Wall screens: Intercom appears at once, clearer audio choices, top subtitles stay visible (#242):** small fixes for video and the intercom on a Pi or mini PC wall screen.
  - Turning a screen's **Intercom calls** switch on or off in the admin now changes that screen's menu within seconds. It used to take up to five minutes.
  - The audio picker of a film on a wall screen no longer says "Default" on every row when the file marks all of its tracks as default: at most one row says it. A track with no language is "Track 2" with its channels and format, or the file's own note ("Commentary"), not "Unknown".
  - Subtitles placed at the top of the picture stay readable while the player's controls are up. They used to slide off the top edge for those few seconds.
  - A camera's **Sharpness** and mains frequency set while the house camera is off now reach the camera right away, so a call that shows the camera and the admin's camera test use them too. They used to apply only when the stream next started (screen software 0.7.26).
- **Your own picture in a call is mirrored on a wall screen too (#242):** the small picture of yourself beside "Your camera is on" now shows as a mirror does, as it already did on a tablet. What the other end sees is not mirrored.
- **The admin says why a tablet's camera is not in calls (#242):** with a tablet app older than 0.24.0, or a tablet with no front camera, the tablet's **Intercom** card now says so in a sentence instead of leaving the switch on with nothing happening. While a call has the camera, the tablet's camera chip reads **Camera paused for a call** without a warning, and its Security camera section says the stream starts again when the call ends.
- **Subtitles out of a large film show in a second or two (#242):** text subtitles inside a film's file used to take 30 seconds to two minutes to appear the first time. The screen now shows the few minutes of them around where the film is at once, and the whole track once the server has read it. A track read once is kept on the server's disk, so it is instant the next time, after a restart too.
- **An honest line where a screen cannot switch audio tracks (#242):** on a screen whose browser cannot play Plex's converted stream, a film with several audio tracks used to show no audio choice at all. The list now says which one track plays there and that another can be heard on a TV. A browser that lists a file's audio tracks itself gets a real choice, switched at once without Plex.
- **Monitors over the cable: every monitor, and an optional standby (#246):** for a wall screen on an HDMI or DisplayPort monitor (a Raspberry Pi or a mini PC).
  - A screen with more than one monitor now has each of them dimmed over its cable (DDC/CI), not only the first. Each keeps its own full level, the one set with its own buttons. The screen's Device page lists them, and when one stops answering, the warning says which.
  - New **Monitor standby** switch on the screen's Device page, off by default. When it is on and the screen switches off, Homeframe also asks the monitor itself to sleep over its cable, and asks it to wake just before the picture comes back. It helps with a monitor that stays lit or shows "no signal" while the screen is off. Homeframe only uses power modes the monitor says it has, and never the one that works like its power button. Some monitors need their own button to wake from standby, so try it once while you are near the screen. If a monitor does not answer after a wake, Homeframe says so and stops putting that monitor in standby.
  - Nothing changes for a screen until the switch is turned on (screen software 0.7.27).
- **Doorbell quick replies: choose the voice (#261):** for a door whose speaker is a media player, Setup → Moments now has a **Voice** choice: which of Home Assistant's text-to-speech entities says the replies there. Left alone, it is the first one, as before. A voice satellite still speaks with its own.
- **Doorbell quick replies: Try the speaker (#261):** in Setup → Moments, each doorbell with a speaker has a **Try the speaker** button. It says one short test line at the door, with the speaker and voice chosen in the form (saved or not), and says so if the speaker did not take it or Home Assistant has no text-to-speech. It does not ring any screen.
- **TV app: doorbell quick replies (#261):** with a speaker set at the door, the doorbell alert on a TV now has the same replies as the wall screens ("Be right there", "Leave it at the door", "No thanks", or your own).
  - They sit under the alert's own buttons, so OK still does what it did; press Down to reach them. One press says it at the door, the ring goes on, and every TV showing it says what was said.
  - Needs TV app 0.16.4 and this server version. A doorbell with no speaker, a test ring and an older TV app or server show the alert as before.
- **TV doorbell alert: no quick replies once the ring is over (#261):** after a ring nobody answered, the TV's doorbell alert kept offering replies that could only fail with "The doorbell is no longer ringing". The alert now stays for the rest of its two minutes without them. This is a server change: no TV app update is needed.
- **FreeKiosk over REST: a note about App Brightness Control (#263):** FreeKiosk ignores brightness commands, without an error, while its own **App Brightness Control** setting is off, and its REST API does not report that setting. The screen's page and the night brightness field now say so for tablets added through the REST API.
- **A FreeKiosk tablet's REST address or API key can be changed in place (#263):** on the screen's page, give the new address, the new key, or both, and press **Test and save**. Homeframe checks that FreeKiosk answers before it saves; if it does not, the admin says why and nothing changes. The key is kept encrypted and is never shown. Before, the screen had to be removed and added again.
- **FreeKiosk over REST takes IPv6 addresses and more host names (#263):** the tablet's address can be an IPv6 address (`2001:db8::40` or `[2001:db8::40]:8080`), a name with an underscore, a trailing dot or letters outside ASCII, or a long name. An IPv6 address with a zone (`fe80::1%wlan0`) is not supported. Addresses that worked before are unchanged.
- **Basic view: a PIN pad (#264):** a tile or a scene the board guards with a PIN can now be used from the basic view for old iPads. A tap raises a pad of digits; the server checks the PIN, and the iPad never keeps it. Five wrong PINs in ten minutes, or twenty in a day, lock that screen's pad for a while. Before, a guarded tile was shown and could not be switched. With no PIN set in the house it still cannot.
- **Basic view: scenes (#264):** the basic view for old iPads now shows the board's scenes as a row of buttons under the tiles: its scene tiles and the room's own scenes, up to six. A tap runs the scene, with the same checks as a tile tap (the screen's board, its profile, the rate limit). A scene the board guards with a PIN is left out.
- **Basic view: sensor tiles (#264):** a tile for a temperature, humidity or battery sensor, or for a door or window contact, now shows on the basic view for old iPads as a reading (`68.4°`, `45%`, Open or Closed). Other sensors are still left out and counted on the screen's page in the admin.
- **A screen's sound in other rooms (#265, beta, off until you turn it on):** whatever a Raspberry Pi or mini PC wall screen is playing out loud can also play on the speakers of the rooms you pick, while the picture stays on the screen. Start it from the player on the Watch page (**Play this sound in rooms**) or from music mode. The rooms play in step with each other, a second or two behind the picture. When the screen's own room is picked, its speaker plays and the screen's own speakers are muted, unless you choose to keep them under **Screens → the screen → Sound in other rooms**. Rooms that are asleep, busy or whose sound is the TV are left out. Turn it on under **Features**, then press **Set up sound on this screen** once more on each screen.
- **A screen's sound in other rooms (#265, beta): start it from music mode with nothing playing.** With the feature on, music mode's start view has **Play Kitchen screen's sound** (with your screen's name) under the rooms you pick. The screen does not have to be playing anything yet; the rooms carry whatever it plays next. A room on the **never follow** list can now be picked by hand, and turning the feature off under **Features** stops a running stream at once.
- **YouTube on wall screens (#265, beta): captions and pictures.** The player's bar has a **CC** button (or press C) that turns YouTube's own captions on or off; each screen remembers its choice for the next video. Search results show YouTube's small picture of each video, loaded from YouTube's picture address only when you search (see the help article's privacy section).
- **YouTube on wall screens (#265, beta):** the Watch page gets a YouTube part. Paste or type a link on a wall screen and it plays there; from a phone, or a screen that cannot play video itself, paste the link and choose the screen. The last 12 videos played in the house are listed to play again, with Clear.
  - It is off until you turn it on under Features, and an upgrade never turns it on. A screen plays YouTube only where it could before: a top-tier mini PC with **Play video on this screen itself** and **Allow YouTube videos** on. Sending a link from a screen's admin page or from Home Assistant works as it did.
  - **Search** is optional and uses your own YouTube Data API key, entered under Settings → Integrations → YouTube search. The key stays on your server. Homeframe remembers each search for 10 minutes and stops at 90 searches a day, inside the key's free daily quota.
  - It plays in YouTube's own embedded player (`youtube-nocookie.com`), with YouTube's controls and ads. Homeframe does not download videos or block ads.
  - A live stream shows **LIVE** in place of the seek bar. When a video ends the player closes; it does not go on to another video.
  - A video YouTube will not play here now says why: its owner does not allow embedding, it was removed or is private, it needs a sign-in (age-restricted), or the screen is offline.
  - Kid and guest screens follow their profile's watching rule, as for films.
- **FreeKiosk can now be added through its REST API, with no MQTT broker (#72):** under Screens → Add a screen → Another screen app, choose FreeKiosk and then **REST API (address + API key)**. Type the tablet's address and its API key (turn on **Enable REST API** in FreeKiosk under Settings → Advanced), press Test, and add it. Homeframe then shows its page, turns its screen on and off, sets brightness, reloads, and reads its battery over the network, the same as through MQTT. The key is kept encrypted and is never shown again. If the tablet cannot be reached, the key is wrong, or its REST API is off, the admin says which. FreeKiosk tablets added through MQTT are unchanged.
- **A basic view for very old iPads (#77):** an iPad that stops at iOS 12 (iPad Air 1st generation, iPad mini 2 and 3), or one still on iOS 15.3 or older, can now be a screen. Paired at `/pair`, it shows the time and date, the weather, the next events, and its board's lights, fans and switches (tap to switch), with blinds, garage doors and the thermostat as readings. It goes dark and quiet at the screen's night, and wears the screen's theme colors. It was a "this browser is too old" page before.
  - The screen's page in the admin says it shows the basic view, and how many of its board's tiles (cameras, speakers, TVs, timers) have no basic version.
  - It keeps the screen's permissions: a profile's limits, the board's own scope, and no PIN-guarded tile can be switched from it.
  - Browsers that run the full boards (Safari 15.4+, Chrome 93+) see no change. Not yet checked on a real iPad: see `docs/BASIC-FACE.md` for what to try.
- **Groundwork for an iPad app (#92):** the server now knows a screen that
  says it is the Homeframe app on iOS, and shows it in the admin as a tablet
  with its battery and app version. The app itself is in development and not
  released yet ([docs/IPAD-APP.md](docs/IPAD-APP.md)).
- Basic view: leaving the page (to the full screen, to pairing, to the "too old" page) uses addresses relative to the page itself.
- **Home Assistant integration:** the API token is typed into a password field when you set up, confirm a found server or renew the token.
- Inbox on a wall screen: an unexpected failure while approving is answered in fixed words and logged.
- **Wall screens:** the "where to play" choices on the Watch page, and music mode's room and confirm sheets, are solid now. They let the posters show through.

### Security

- **Home Assistant integration:** the `notify` option of `homeframe.alert` and
  `homeframe.clear_alert` passed any service it was given on to Home
  Assistant, so a user allowed to call those actions could reach a service
  they were not allowed to call themselves. It takes notify services only now
  (`notify.<name>`); anything else is refused, and the notification is sent
  with the caller's own permissions.

## [0.3.4]

Wall screens watch films better and can join intercom calls: pick the audio
track, subtitle choices that hold on films Plex converts, and live intercom
with the screen's camera (off until you turn it on). The Raspberry Pi image and
the mini PC installers carry a day of setup fixes: Wi-Fi country and hidden
networks, language and keyboard on the setup stick, plain messages when the
network has no address, and a splash that stays up until the screen is ready.

- **Looking inside a screen, in Arabic (#190):** the support page speaks Arabic
  now: the device report and what it does and does not contain, each section it
  lists, and remote access over SSH with the key or one-time password, the time
  it stays on, and every reason it can fail.
- **Raspberry Pi screens: no black between the splash and the first page (#217):** after the splash the screen was black until the browser had drawn, a few seconds on a Pi 3. A screen whose kiosk runs under labwc (every Pi set up from the image or as a new Pi) now paints its dark ground at once and the page opens over it, and the splash, that ground and the "Starting" page are one color (`#0b0e13`, as on a mini PC), so nothing flashes. Screens already set up get it with screen software 0.7.25 and a small package (`swaybg`) their next look for system updates brings; the splash's new color shows from the next restart. A screen that runs cage cannot draw a ground: there the colors match and the black moment stays. `sudo hadash-quiet-boot off` still turns all of it off.
- **Raspberry Pi screens wear their daytime brightness (#217):** a Frame's "Brightness by day" was sent to a Pi screen and never used: its backlight was at full by day whatever the setting said. A Pi now wears that level whenever it is lit outside its night: by day, in the morning after a dimmed night, after a tap at night, and from its saved settings while Homeframe cannot be reached or after a restart. A change in the admin reaches a lit screen within a minute. No setting, or one that is not 1 to 100, is full brightness as before; a screen set to leave its backlight alone is not touched, and a screen whose brightness follows a sensor keeps the sensor's level. Needs screen software 0.7.25. On update, a Pi Frame whose "Brightness by day" is below 100 goes to that level; every other screen stays at full.
- **A restart you asked for is no longer counted as a failure (#217):** a Pi's screen software and the TV app now say themselves when they restarted because they were asked to (new browser settings, a touch guard restart, Restart in Device health), so these no longer show up as the screen restarting itself. The two Device health history lines for TVs have Arabic. Screen agent 0.7.21.
- **Raspberry Pi screens keep their day and night without the server (#217):** a Pi screen saves its screen settings and keeps dimming or switching off at night, and lighting up in the morning, while Homeframe cannot be reached, also after a restart. One case was wrong and is fixed in screen software 0.7.24: a screen with a dimmed night and a screensaver stayed at its night brightness the next morning until someone touched it, when the server was unreachable.
- **Raspberry Pi screens: the splash stays up until your screen appears (#217):** a Pi that starts with the Homeframe splash went black for a moment between the splash and the screen. The wordmark now stays on the display until the screen software has it, as on a mini PC. Screens already set up get this with screen software 0.7.24, from their next restart; the Pi image has it from the next image. `sudo hadash-quiet-boot off` still puts everything back, and `sudo hadash-quiet-boot status` says which way the splash ends.
- **Waiting to be set up no longer calls a mini PC a Pi (#217):** the list under **Add a screen** and its advice when a code is not on the screen now use words that are right for a Raspberry Pi and a mini PC.
- **Setup screens: Enter, language names and list layout (#233):** on the screen's first-run setup page, tapping a key on the on-screen keyboard (Clear, say) no longer makes Enter on a plugged-in keyboard press that key again: Enter always does the page's main action (Connect or Next). Screen software 0.7.25. On the setup stick, "Čeština" and the other keyboard names with accented letters now draw in one font instead of a mix, and the language and keyboard lists line up the same way (at the start of the row) in left-to-right and right-to-left languages.
- **Mini PC setup stick: choose the language and the keyboard (#233):** the first setup screen now has **Language** (English or Arabic, right to left) and **Keyboard** (22 common layouts: German, French, UK and more) under **Get started**. The keyboard choice is for a keyboard plugged into the PC, during setup and on the installed screen; the keyboard on the screen stays the same. Both work by touch alone or by keys alone. Needs a setup stick written from the new image.
- **Text installer: plain words when the network does not work (#233):** with a cable plugged in, the text installer now gets the address and checks the internet itself. When your network gives no address, or the internet does not answer (on a cable or on Wi-Fi), it says which, what to check, and **Try again** starts the network step over, where it used to end in Debian's own "Network autoconfiguration failed" or "Bad archive mirror" screens. Needs a stick written from the new text installer image.
- **Text installer: "Type the network settings by hand" goes straight to the questions (#233):** choosing it on "Your network did not give this PC an address" now opens Debian's address questions at once. It used to wait for an automatic address a second time and show Debian's "Network autoconfiguration failed" first.
- **Wi-Fi setup on a Raspberry Pi screen: hidden networks, signal strength, and nothing below the fold (#233):** the screen's own **Connect to Wi-Fi** page now has **My network is not listed**, for a network that hides its name: type the name, then the password, on the screen's own keys. Each network in the list shows its signal strength and a lock when it needs a password. The list shows a few networks at a time, the strongest first, with **More** for the rest, so **My network is not listed** and the Wi-Fi country stay on the screen however many networks are in range, also on the 7-inch touchscreen. The list of countries uses the names people look for (**South Korea**, **United Kingdom**, **Saint Lucia**). A hidden network is joined as WPA2 or open, like on the mini PC setup stick. Needs screen software 0.7.22; a Raspberry Pi card written from an older image keeps the older setup pages until it is adopted and updated.
- **Picture settings for a wall screen's own camera (#242):** the camera section in the admin now has **Sharpness** (when the camera has the control), the picture **Size** from what the camera offers (up to 5 MP, sent at a few frames a second so a small board keeps up), and a **Mains frequency** of 50 or 60 Hz for indoor flicker. Japan is 50 Hz in the east and 60 Hz in the west, by your Home Assistant location. The settings are applied every time the stream starts, so they last across a restart or replug. Needs screen software 0.7.22.
- **Intercom on a wall screen, with its camera (#242):** a Pi or mini PC wall screen with a microphone can now take and place live intercom calls (Admin, the screen, Device, **Intercom**, **Intercom calls on this screen**; off until you turn it on). With **Show this screen's camera in calls** on as well, the other end sees the wall's camera while a call is live: a picture in the corner of the tablet or phone, a tap makes it big. The wall shows its own picture and "Your camera is on" for as long as the camera is open, **Stop camera** closes it, and the camera is never opened while a call rings or on a call that answered itself. A camera that is also a house camera pauses that stream for the call and starts it again after (needs screen software 0.7.25). With no camera, or one that cannot be opened, the call is sound only. Nothing is recorded.
- **Audio track choice for video on a wall screen (#242):** a film with more than one audio track now lists them in the player's **CC** list, above the subtitles (or press A), with each track's language, channels and format. The track a browser plays of the file itself plays as before; any other restarts the film from where it was as a stream converted by Plex, where the screen's browser can play one. Your choice is saved in Plex for that film, and a film Plex already has another track selected for starts with it.
- **Styled subtitles keep their italics and placement (#242):** ASS and SSA subtitles on a wall screen now keep italics, bold, line breaks and top, middle or bottom placement. Typesetting tags and drawn shapes no longer show up as stray text. Fonts, colors and exact positions are still dropped.
- **Subtitle picker for video on a wall screen (#242):** the **CC** button now opens a list of the film's subtitle tracks and **Off**, by touch or with the arrow keys and Enter. Subtitles inside the film's file are shown too: the server reads text tracks out of the file (the screen says "Preparing subtitles" while a large film takes a moment), and picture subtitles from Blu-ray and DVD (PGS, VobSub) are drawn into the picture by Plex. Your choice is saved in Plex for that film.
- **Wall video in the playback bar and the phone's mini player (#242):** a video playing on a wall screen now shows in the bar at the foot of a classic board, with its title, pause and play, stop and volume, and a tap opens the player. On a phone, the mini player shows a wall screen's video when no music is playing, with pause, stop and a tap to open its controls. The phone side needs the updated Home Assistant integration.
- **Larger text on small screens (#250):** the Paper and Playroom looks show each tile's value again on an 800 x 480 panel in large and larger text, and the Mono look's "1 open" is no longer cut short.
- **Wi-Fi setup on the screen: pick your country, and the one-line install gets it too (#254):** a new screen with no Wi-Fi country, where no network in range announces one, now offers **Choose your Wi-Fi country** under the list of networks: a letter, then the country, no typing, and it fits the 7-inch touchscreen. The screen then looks again on the channels your country allows. A screen installed with the one line from **Add a screen** that has no network at all now shows the same **Connect to Wi-Fi** pages as a screen from the Homeframe image, where it only said it could not reach Homeframe. Needs screen software 0.7.21; a Raspberry Pi card written from an older image keeps the older setup pages until it is adopted and updated.
- **First-run wording matches the mini PC setup stick (#233):** the screen's own Wi-Fi setup now says when it has found no networks yet, says to plug in a network cable on a screen with no Wi-Fi at all, and uses the setup stick's words for a password that is too short and a network that could not be joined.
- **No login prompt between the splash and your screen (#255):** a Raspberry Pi that starts with the Homeframe splash could flash a text login prompt just before the screen appeared. The prompt is now off the screen itself. Screens already set up get this with screen software 0.7.21, from their next restart; the Pi image has it from the next image. To log in with a keyboard plugged into the Pi, press Ctrl+Alt+F2. `sudo hadash-quiet-boot off` puts the prompt back along with the boot text.
- **Remote access can read the logs right away (#256):** after signing in as `homeframe-support`, `journalctl`, `vcgencmd` and tools such as `iw` now work without `sudo`, and the sign-in says where to look. Applies the next time you turn remote access on, with screen software 0.7.21.
- **Raspberry Pi image, a lighter first start (#257):** the first start no longer trims the whole SD card while the screen is coming up (it happens within the week instead), and skips system housekeeping the image has already done. In the next Pi image.
- **Wall screen voice: no Home Assistant setting to tick, and no repair (#258):** a wall screen with the voice assistant on no longer asks Home Assistant for a timer list each time it connects, so Home Assistant no longer shows "<screen name> is not permitted to perform Home Assistant actions", and you do not need to tick "Allow the device to perform Home Assistant actions" on the screen's ESPHome entry (untick it if you did). Timers set by voice work as before: Home Assistant sends them to the screen. Screens already set up get this with agent 0.7.23, over the air, and their voice assistant restarts once. A repair that is already showing goes away when Home Assistant restarts, or choose Ignore on it. The setup note and help step from #244 are gone.
- **Screen software updates: no read-only error in the log (#258):** an update to 0.7.23 on a screen with the voice assistant logged "Read-only file system" once before finishing the job a second later. The update now leaves that step to the job that can do it, without the error.
- **Watch on this screen: audio and subtitle choices that take (#260):** on a film Plex converts, choosing another audio track or a picture subtitle (PGS, VobSub) restarted the film but played the old sound with nothing burned in. Plex is now asked for its decision before every conversion starts, which is when it reads the chosen tracks.
- **Watch on this screen: text subtitles no longer stop a converted film (#260):** choosing an SRT or ASS track inside the file while Plex converted the film ended playback within seconds, and the next start could fail too. Each screen now has its own client name at Plex for conversions, and the file is read under the server's.
- **Watch on this screen: fewer films converted (#260):** a film with an AAC track beside a DTS or Dolby one plays as it is. Before, Plex's one-word summary of the file's sound could send it through conversion.
- **Watch on this screen: Plex and the picker agree (#260):** an audio choice saves the subtitles the viewer has with it, so Plex does not pick subtitles of its own for the next play. One film is one line in Plex's "Now Playing" however many tracks are tried, and gone at the stop. A playback that fails is reported as over at once, not twelve seconds later.
- **Watch on this screen: cleaner track names (#260):** a track's note is shown only for what it adds: "Deutsch", not "Deutsch · German"; "Español · Latin America"; no format repeated beside the name.

## [0.3.3]

A new Raspberry Pi screen starts better: no blank white page while it waits to
be paired, no restart ten minutes after pairing, a Wi-Fi setup that fits a
small touchscreen, and a quiet start with the Homeframe name for Pis set up
with the one line too. Also: monitors dim over their cable, sunrise on an
alarm's own screens, the camera view fits small and large screens, a tablet
can be a speaker with its sensors in Home Assistant, a backlight setting per
screen, and more of the admin in Arabic.

- **Tablet speaker, sensors and brightness, the rest (#112):** a kitchen
  timer's chime and the doorbell now dip the music on a tablet used as a
  speaker, as a message's chime does. The tablet's Speaker section says what
  the speaker is doing: looking for Music Assistant, connected, or playing.
  Brightness that follows a Home Assistant entity glides to a new level over
  three seconds on a tablet (app 0.23.0) instead of jumping.
  - Home Assistant gets an event each time a tablet's motion starts
    (`event.<tablet>_motion_detected`, over MQTT) and a **Proximity** sensor
    for tablets that have one (app 0.23.0).
  - "Tablet as a speaker" is in the Features list (`tablet_speaker`, beta).
- **Home counts a service that is not working (#156):** a broken integration (Immich rejecting its key, Plex not answering) is now a row in Home's "Needs attention" list and in its count, so Home no longer says "Everything's working" above a red banner. It is a problem when screens rely on the service and a "check" when none does, and opens Settings → Integrations.
- **Settings' tabs all show at laptop width (#156):** a page's tabs wrap onto a second row when they do not fit, where the last ones used to be cut off with nothing to say there were more.
- **Sign-in with your own provider, two things tightened (#159):** an ID token is only believed in the algorithm its signing key is published for (a key published for RS256 no longer vouches for a PS384 token; a key that names none takes what its key type can do). And two people signing in for the first time at the same moment who would get the same new username each get an account (the second one's name gets a number), or a plain "try again", where one could get an error page.
- **A touchscreen switched off at start comes back by itself (#189):** when a screen starts without a touchscreen that was sending touches nobody made, Homeframe now listens to it again after ten seconds and then every few minutes, and gives it back to the running screen as soon as it is quiet, with no restart. Before, one noisy second at start cost touch until the computer restarted (screen software 0.7.15).
- **Backlight: automatic, leave it alone, or control it (#189):** a wall screen's Device page has a Backlight setting. "Leave it alone" means Homeframe never switches or dims that screen's backlight and rests the screen on a black page; "Control it" makes Homeframe try again on a screen whose backlight once did not answer. A change takes effect within a minute, with no reinstall. Homeframe also no longer writes to a backlight that is already on at the right level when the screen starts.
- **A screen whose backlight does not answer says so (#189):** the screen's Device page and the house status now say when Homeframe leaves a display's backlight alone and rests the screen on a black page, and that the screen needs one full power cycle (unplug it) for touch to recover (screen software 0.7.14).
- **Hardware list: DSI clone panels (#189):** a 7-inch DSI clone on a Pi 3 is
  listed as working, and so is what happens with a panel whose touch
  controller sends touches by itself: Homeframe works on it as a display.
- **Household chores in Arabic (#190):** the chores page speaks Arabic now: how
  a chore is made, the sensor that makes it due, taking turns, chores for a
  pet, offering an away person's chores to the house, and what finishing the
  day's chores turns on.
- **A screen's microphone, speaker and camera, in Arabic (#190):** the sound
  page speaks Arabic now: what each device is and how it is picked, the
  volumes, the three tests with everything they can report, setting sound up
  from the admin, and the voice assistant with its wake word and sensitivity.
- **Arrange: restore one kind of screen (#200):** **Restore to generated** now puts back only the screens you are arranging: all screens, phones or TVs. The others keep their arrangement. When phones or TVs have their own, **Restore every screen** clears everything at once, as the one button did before.
- **Shared boards with an arrangement say which Homeframe they need (#200):** a shared `.homeframe` file that carries an arrangement now asks for Homeframe 0.3.1 or newer, so an older Homeframe says it needs a newer one and does not report a file it can't read. Files shared from 0.3.1 and 0.3.2 import as before.
- **A shared board keeps its arrangement as a template (#200):** a room's window made from a board you installed as a template now starts with that board's arrangement: its order, sizes, pins, hidden tiles, tiles shown twice and times of day, and a phone's or TV's own. Before, only installing the board straight into a room kept it. A board you have arranged yourself keeps your arrangement.
- **Device health no longer counts restarts you asked for (#213):** a screen, tablet or TV that came back after an app update, a screen-software update, or **Restart** or **Refresh** in the admin is no longer shown as having "restarted itself", and Diagnose no longer warns about it. Only a restart nobody asked for counts. Restarts counted before this update stay in the week's number until they are a week old.
- **Find music and Meals in your language (#216):** Find music's search, its room picker and its "Start something" card, and the Meals page's own name on its back buttons, now show in the screen's language, with Arabic added (machine-written, to be checked by a native speaker).
- **A 5-inch panel fits four tiles upright, and shows "1 open" whole (#216):** on a 480 x 800 panel standing upright, four tiles now fit on the glass in the default look and in the Clear and Linen themes: the clock is a little smaller and the day shows its first two lines. Lying down (800 x 480) in the default look, a tile's value such as "1 open" is no longer cut off.
- **An upside-down camera's stills are turned too (#232):** with "The camera is mounted upside down" set, the admin's "Take one picture" and the picture Who's looking takes from the screen's own camera are turned the right way up, not only the stream to your camera system.
- **Why a wall screen's camera greeted nobody (#232):** Who's looking on a screen that uses its own camera now says how the last picture went (no face, a face with no name, a score under the one the screen asks for, a name that is on nobody in People), and keeps it up to date while the page is open. Somebody who walks up and then stands still is looked at twice more, so a first picture taken too early no longer means no hello (screen software 0.7.13).
- **A wall screen's voice pill shows the words (#232):** on a Pi or mini PC screen that is a voice assistant, the pill now shows what was heard and the answer, as a tablet's does, in the screen's language, and an error stays up long enough to read. A microphone that an older screen software had set up twice is put right at the next start (screen software 0.7.13).
- **A screen's Device page lists its touchscreen (#233):** the touch section now names each touchscreen, says whether it is connected over USB or by the display's own cable, whether Homeframe listens to it so a tap wakes the screen, and whether the screen's start-up check keeps it away from the screen's software and why. A screen with no touchscreen says so (screen software 0.7.19).
- **Wall screen voice: what the Home Assistant "not permitted to perform actions" repair means (#244):** a wall screen with the voice assistant on asks Home Assistant for its timer list each time it connects, and Home Assistant blocks that until you tick "Allow the device to perform Home Assistant actions" on the screen's ESPHome entry (Configure). The screen's voice section and the help pages now say so, with the exact steps. Voice works without it; only timers that run while the screen is off or disconnected can be missed.
- **The camera view fills a small screen (#245):** on a small wall screen, such as a 7-inch 800 x 480 touch panel, an open camera had its picture in a strip about a third of the screen's height with black on both sides. On screens under 640 px high the camera now takes the whole screen: the picture is as large as the camera's own shape allows and is never cropped, the camera's name and the close button sit over its top corners, and the other cameras are one row of buttons that scrolls sideways. Buttons keep their finger size. Bigger screens (1280 x 720 and up) are unchanged.
  - A room's board on a phone turned on its side gets the same view. Held upright, and on a 480 x 800 panel standing upright, the picture runs from edge to edge.
  - On those screens the board's camera tile shows its picture with a small name at the bottom, without the icon and the word "Live". An old or missing picture still says so.
- **Wall-screen leftovers (#246, #242):** the screen's `hadash-doctor` report has a DDC section (is `ddcutil` installed, is the I2C module loaded, is the screen's account in the `i2c` group, which monitors answer, the brightness it reads, and the screen's last DDC lines). A monitor that stops answering brightness commands now shows as a warning on the screen's status and counts among its problems, with a plain line where the Backlight setting is. A brightness that follows a Home Assistant entity writes to the monitor at most every two seconds, with the newest level (screen software 0.7.18).
  - The house camera's mains frequency (50 or 60 Hz) is set from the house's region when the camera has that control, so indoor light bands less. A camera without it, or a write that fails, changes nothing.
  - A restarted screen no longer logs a warning when it cannot signal the camera stream that systemd is just starting.
- **Tablet follow-ups, the rest (#247):** brightness that follows a Home
  Assistant entity now glides to a new level on a Raspberry Pi or mini PC
  screen too (screen agent 0.7.17), as it does on a tablet. A monitor dimmed
  over its cable gets there in a few steps.
  - The Home Assistant integration has the **Motion detected** event for a
    tablet when there is no MQTT broker. It fires within 30 seconds of motion
    starting.
  - A tablet's proximity sensor that flickers no longer floods Home Assistant
    with changes (app 0.23.3).
- **A newly paired Raspberry Pi screen no longer restarts itself ten minutes later (#248):** in its first minute a new screen picks up its browser settings, its sound setup, and then settings matched to its hardware. Only the first of these got a quick browser restart; the next one was held as a full restart of the Pi, which came about ten minutes after it was switched on, often while someone was using it. The sound setup now shares the first restart, and the later one is a quick browser restart too. Screen software 0.7.17.
- **Raspberry Pi screens set up with the one line start quietly too (#249):** a Pi installed on Raspberry Pi OS now starts with the Homeframe splash and no boot text, like a Pi from the Homeframe image. It shows from the next restart after installing, and the installer says so. `sudo hadash-quiet-boot off` on the Pi puts the boot text back, and `--no-quiet-boot` on the install line leaves the boot alone for good. A Pi that keeps its own desktop is not changed. Screens already set up get it when the install line is run on them again (screen software 0.7.20).
- **The camera view keeps the picture's shape on bigger screens (#250):** on a 1280 x 720 or larger screen an open camera showed a wide strip of its picture and cut about a quarter off the top and bottom. The picture's box now has the camera's own shape (16:9 for most cameras), centered in the card, and the whole picture is visible. This also holds on a tablet held upright.
  - When the row of other cameras is wider than the screen, the edge with more buttons behind it fades, so it is clear the row scrolls. The fade is still (no motion) and works in every theme.
  - With larger text on a 7-inch 800 x 480 screen, the camera tile's name on the board is smaller, no more than a third of the tile.
  - On that screen in the Clear theme with five tiles and no music, the tiles' values (such as "78%" or "1 open") are no longer cut off at the bottom.
- **Clear theme in larger text on a small screen shows every tile's value (#250):** on a 5-inch panel with larger text, the Clear look's tiles now put the value beside the name instead of squeezing it out. Other looks and normal text are unchanged.
- **A 4:3 camera no longer has bars at its sides in the camera view (#250):** on bigger screens the picture box takes the stream's real shape once the first frame is in, keeping its height so the camera buttons below do not move. Until then, and for 16:9 or wider cameras, it stays 16:9.
- **First start of a new screen, leftovers (#251, #254):** a newly paired Raspberry Pi screen restarts its browser once, not twice: it now tells Homeframe what hardware it is when it asks for its settings, so the first settings are already the right ones, and nothing is left to restart later (on a screen in constant use that later restart could be a full restart of the Pi). Screens set up before 0.7.18 that still started their browser on a blank white page now start on the dark "Starting" page; this arrives with the update, and an address somebody gave the browser is never changed. The screen's own Wi-Fi setup sets the Wi-Fi country when the card was written without one, from what the networks nearby announce, so networks on channels that are not allowed everywhere can be joined; a country that is already set is left alone. The "Type the address" page fits a 1280x800 screen without scrolling. The Wi-Fi country needs the next image. Screen software 0.7.19.
- **A new Raspberry Pi screen no longer sits on a blank white page when it can't reach Homeframe (#252):** a Pi set up with the one line from Add a screen used to load its pairing code page from the server. On a weak network that page never arrived, and the screen stayed white with no words, sometimes for minutes. The code is now drawn by a page on the Pi itself. It appears as soon as the Pi starts, says "Can't reach Homeframe at" with the server's address and "Check this screen's network" when the server does not answer, keeps trying, and shows the code by itself when it does. A screen made from the Homeframe image says the same when its server stops answering. The browser also starts on a dark "Starting" page instead of a white one, and pairing codes are no longer written to the Pi's log. Screen software 0.7.18.
- **Raspberry Pi image, first start (#253):** on a small touchscreen (800x480) the screen's own Wi-Fi setup now shows the password and its keys on one page with Back and Connect, and the code page says "Set up this screen". A card written without Imager's settings gets its Wi-Fi switched on at once instead of listing no networks for minutes. While the Wi-Fi from Imager is still joining, the screen says so. Between the start-up screen and the first page the browser is dark ("Starting Homeframe"), not white, and the first page comes up as soon as the browser is ready. A Pi whose window system fails at every start switches to the other one before it is adopted too. These arrive with the next image. Screen software 0.7.18.
- **Monitors dim over their cable (#59):** a Raspberry Pi or mini PC screen on
  an HDMI or DisplayPort monitor now sets the monitor's own brightness
  (DDC/CI), so night dim is a real dim and brightness that follows Home
  Assistant works there too. Full brightness is the level the monitor was set
  to with its own buttons. The screen's Device page says when a monitor does
  not answer, and "Leave it alone" under Backlight still means Homeframe
  writes nothing. Needs screen software 0.7.16; screens updated over the air
  get what they need by themselves within the hour.
- **AI assistants, four things tightened (#71):** **Sign out everywhere** under Account now also disconnects every assistant you connected. When an assistant asks to connect, the page lists only what it asked for: you can untick any of it, and nothing more can be granted than it asked for (to give it more, connect it again from the assistant with more asked for). An assistant that renews its sign-in with an empty list of permissions is refused, where it used to get a sign-in that could do nothing. And over plain `http://` an assistant can only connect at an address on your home network or the same machine; a public address, by name or by number, needs `https://`.
- **Sunrise on the alarm's own screens (#85):** an alarm can brighten the
  screens it rings on over the minutes before it rings, under a warm glow that
  goes from deep red to warm white. Turn on "Brighten the alarm's screens too"
  in the alarm's wake routine (or in the alarm defaults) and set the minutes
  above 0. It is silent, a tap hides the glow, and the alarm rings the same
  with or without it. A screen whose backlight cannot be set shows the glow
  only.
- **Inbox says where documents go once:** the Inbox page showed the same privacy note twice, above the list and again in its settings. It is shown once now, where you add things.
- **A Kid's voice no longer puts a camera on a screen unless you allow it:** on a Kid (or Guest) tablet, "show the front door camera" is now refused by default, on the tablet's own room's screens too. To allow it, tick **Show a camera on the room's screens** under Household → Permissions, in the profile's Voice options. The calendar, the photos and the brief by voice are unchanged.
- **"Raspberry Pi screens" is now "Wall screens":** the section under Settings → System that updates screen software covers mini PCs too, so it is named for both. The help pages point to the new name.

## [0.3.2]

A Raspberry Pi display whose backlight does not answer no longer has its
touchscreen upset by Homeframe resting the screen. Also: the wall screen's
camera can be turned the right way up, Now Playing has a switch per screen and
shows what is up next, the admin says why a Pi's page is not on its screen,
the mini PC installer is clear about WPA3-only Wi-Fi, a lighter start for
every screen, and more of the apps and the admin in Arabic.

- **A display whose backlight does not answer is left alone (#189):** when a write to a screen's backlight times out, the screen software remembers it and from then on leaves that backlight lit instead of writing to it again, since on one kind of DSI panel each such write left the touchscreen sending touches nobody made (screen software 0.7.12).
- **Signing in with your own provider, in Arabic (#190):** the OpenID Connect page speaks Arabic now: the provider's address, the client ID and secret, the redirect addresses, the test and what it reports, and the groups that decide who is an admin, an adult or a kid.
- **A wall screen's camera mounted upside down (#232):** a setting on the screen's camera turns the picture the right way up before it is sent to your camera system (screen software 0.7.11).
- **Mini PC text installer and WPA3-only Wi-Fi (#233):** the text installer cannot join a network that accepts only WPA3. It used to leave such a network off its list without a word; now it lists it, marked "WPA3 only", and choosing it says what to do: plug in a network cable for the install, or set the router to WPA2/WPA3. Networks set to WPA2/WPA3 together are joined as before. The setup stick joins WPA3-only networks.
- **TV and tablet apps, follow-ups:** Device health now shows a TV's restarts: how many this week, and when and why it last restarted. The TV app's setup, Home, settings, cameras, weather, music, search, morning and night screens, and the tablet app's setup, access and code-scanning screens, now show in the screen's language, with Arabic added (machine-written, to be checked by a native speaker). A screen reader names the two groups of choices when you share to a screen.
- **Now Playing follow-ups (#202):** each screen has its own switch for Now Playing on its page in the admin (on by default), the card lists what is up next for a Music Assistant speaker outside music mode too, and a resting screen says what plays in one quiet line.
- **Pi screens say why nothing is showing (#217):** when a Pi's board or pairing code is not reaching its display (a desktop has the display, a program it needs is not running), the admin now says why and what to do: next to the Pi under Waiting to be set up, and as the screen's status on Home, Screens, its own page and Device health. The bedside clock's "next alarm" line keeps naming the right morning when the server has been away for days, as the ring itself does. A Pi that only updates over the air gets `sudo hadash-doctor` within 15 minutes of its next update. The "Runs under cage (fallback)" chip has Arabic. Screen agent 0.7.10.
- **Wall screen sound, voice and camera (#232):** the speaker test now plays as loud as a voice reply (the voice assistant's own volume in Home Assistant counts too, and the page says so when it is below 100%); wake word sensitivity can be set per screen under the microphone; a level changed in the admin moves the slider on a Volume sheet that is open on the screen; "Take one picture" works while the camera streams as a house camera (the stream pauses for a few seconds, the green dot stays); the tablet's Volume sheet is translated; and the wall screen's security camera is listed under Features (beta). Screen agent 0.7.9.

### Security

- A refused registration of an AI assistant's client answered with the
  server's own error text. It answers in fixed words now, and the reason stays
  in the log.

## [0.3.1]

A mini PC as a full wall screen: its microphone, speaker and camera are
checked from the admin, it is a Home Assistant voice satellite, its camera can
be a house camera, and it plays YouTube and Plex. A Raspberry Pi whose
touchscreen sends touches by itself no longer stops its screen from starting.
AI assistants sign in by themselves, official US weather alerts, intercom and
doorbell follow-ups, and more of the product in Arabic.

- **Arabic and accessibility follow-ups:** Screens in Arabic now have the doorbell, meal plan, camera talk and speaker group words (machine-written, waiting for a native speaker's review); the speaker sheet's group words and its "can't be shared" line were never shown in another language and now are. On the sign-in, enroll and pairing pages a screen reader hears errors, keyboard focus stays visible in Windows High Contrast, and the pages follow the device's more-contrast setting.
- **Cameras and the doorbell, tightened (#135, #212):** a Guest screen could still open a camera's stream through its fallback socket, and no longer can. A screen can place an intercom call while the doorbell rings on it. A real ring takes a test ring down first, a second door that finds the screens busy is kept as a missed doorbell with its picture, and someone who is out gets one phone message per ring, cleared when the door is taken. The doorbell and Talk are in Arabic.
- **Morning, first motion (#155):** a bedroom's first motion now also reads the sensors you gave the room under Rooms & people → Rooms, not only the ones in its Home Assistant area, and a presence sensor that has seen the sleeper all night no longer counts as getting up at 5 AM.
- **Mini PC setup, when no disk can be used:** the setup stick's "No disk to install on" screen now lists each disk the PC shows and why it is not used (a USB disk, the stick itself, part of a RAID or LVM set, smaller than 8 GB), or says the PC shows no disk at all and where to look in its settings. A mini PC's page no longer calls it a Pi when its display program fell back or its screen cannot be turned.
- **Official weather alerts (#62):** with the US National Weather Service chosen for the forecast, its watches, warnings and advisories for your town show on the weather tile and the window's weather line, with the full text in the weather sheet. Severe and Extreme alerts can also raise the attention card (off until you turn it on under Calendars & weather).
- **AI assistants sign in by themselves (#71):** an assistant that speaks MCP no longer needs a pasted key. Give it Homeframe's address (Settings → API and assistants), and it opens Homeframe in your browser: sign in as an admin, check who is asking, tick what it may do, and connect. Connected assistants are listed there with Disconnect, and what they change is in Activity under their name. Keys still work for assistants that cannot sign in this way. An assistant on the web needs your Homeframe's public https name; nothing here is reachable until AI assistants is turned on in Features.
- **A faulty touchscreen no longer keeps a screen from starting:** some touch panels send a stream of touches nobody made, and that could stop a Raspberry Pi or mini PC screen as it started, over and over, so it flashed a login prompt instead of its board. Homeframe now listens to the touchscreen for a second before each start and leaves a faulty one out, so the screen comes up as a display; a mouse and a keyboard still work. It does the same when the screen stopped three times in a row for any reason. The screen's Device page and Device health say touch is off and why, with what to try (reseat the ribbon cable, try the other Raspberry Pi OS release). Touch is checked again at every start. **Ignore touch** now also switches touch off on the screen's computer itself, not only in the page. Screen agent 0.7.8. (#189)
- **Integrations in Arabic (#190):** the integrations page speaks Arabic now: what each service is doing and since when, its version and whether that version is supported, what it powers in the house, and the test button.
- **Wall voice:** a screen on Debian 13 no longer keeps a second, stale copy of its voice microphone after the microphone is put right.
- **Watch page, one Play button (#234):** a title on the Watch page has one Play button that asks where to play (this screen first, then each TV) and plays at once when there is only one place. A speaker volume set in the admin while a video plays on a wall screen now moves the player's slider, the admin asks for a Starting volume only on a screen whose speaker has no volume of its own, and a Plex title that is being converted shows the film's full length while you seek. Talking to a camera from the screen pauses the video until you stop.
- **Scoped voice: a warning for sentence automations (#109):** Home Assistant
  runs an automation with a "Sentence" trigger before any assistant, so one
  that unlocks a door also works from a Kid or Guest tablet. Permissions →
  Scoped voice now lists such automations (the ones that reach a lock, the
  alarm, a garage door, a gate or a door) with the fix: a condition on the
  device that heard the sentence.
- **Immich 3.2 and newer (#115):** albums, favorites, a person's photos, video
  clips and "on this day" memories are now asked for with Immich's newer
  search filter, so a later Immich that drops the old search fields does not
  empty Frames and screensavers. Older Immich servers are asked as before.
- **Intercom: missed calls that last, a phone that hears of them, everyone on screens too, and who may call as a setting (#197):**
  - Missed calls are kept on the server for a day, so a restart no longer
    forgets them.
  - A call to a person that they did not get is a missed call on their phone
    even when Homeframe was closed there, and the phone gets "Missed call from
    Kitchen" as a notification, the way a message for their phone is sent
    (their Homeframe app, the Home Assistant app or ntfy, as set under
    People). Not while their room is asleep, unless the call was urgent.
  - A message to everyone also plays in rooms that have no voice speaker: on
    a Homeframe tablet there as an announcement, and on any other screen with
    its page open through the screen's own sound, with "Message from Kitchen".
  - Whom a Kid, Guest or Simple profile may call is a setting (Permissions,
    the profile, Intercom): everyone, rooms and people, or nobody. As before
    unless changed: a Kid does not call everyone, a Guest only answers.
  - The intercom's words on the screens are in the translations, and a call
    that is refused says why in the screen's own language.
- **Video on a wall screen: a mini PC whose browser lists no decoders is asked the web's own way:** some browsers report hardware video decoding as on and then list no formats, which read as "cannot play video" on a PC that plays every usual format on its graphics chip. The screen software (0.7.6) now also asks the page which formats decode power-efficiently.
- **Wall voice: a speakerphone that comes up silent is put right after a restart with nobody asking:** the screen now listens to its voice microphone for a moment whenever it sets it up, and has it restarted when it gives no sound. Before, that happened only when someone ran the microphone test, so the voice assistant could wait on a dead microphone after every restart of the computer. The microphone test also no longer says "not sending sound" while the repair is still under way.
- **Watch on a wall screen (#234):** a capable mini PC wall screen can play
  video on the screen itself. Titles that are in Plex get a **Play here**
  button next to "Watch on" a TV, and a YouTube link can be sent to the screen
  from its admin page or from Home Assistant. Off until you turn it on for a
  screen (Screens → the screen → Device); YouTube is its own switch, and the
  screen connects to YouTube only while a video plays. A call, the doorbell
  or an alarm pauses the video, and so does the door's camera while it
  stays up on the screen that answered. The video shows in the board's Now
  Playing card, plays at the screen's own speaker volume (the one the
  Volume sheet sets), and a film with a subtitle file in Plex gets a CC
  button. A file that needs converting plays only where the screen's
  browser plays HLS streams; elsewhere the screen says so. Paid streaming
  services (Netflix and the like) are not supported. See the help page
  "Watch on a wall screen".
- **A top tier for capable mini PCs (#234):** a mini PC wall screen with a
  recent AMD or Intel GPU, four or more processor threads and 8 GB of memory
  now earns a tier above Full by itself, once its browser is measurably
  decoding video on the GPU. It can show up to 12 live cameras at once (was
  6) and an enlarged camera plays its full-quality stream. Mini PC screens now
  start their browser with hardware video decoding on. Needs screen
  software 0.7.4.
- **Home Assistant (#234):** a wall screen that can watch is a media player
  in the Homeframe integration: play a YouTube link on it, and pause, stop or
  set the volume of what it plays.
- **A wall screen's camera as a house camera:** a Raspberry Pi or mini PC
  screen with a USB camera can send it to Frigate through go2rtc, like a
  tablet's front camera: always, or only when nobody is home. Screens → the
  screen → **Security camera**, offered only where the screen reports a camera
  and off until you turn it on. The screen pushes the video out and signs in
  with the address you give; nothing on the screen listens, and the address is
  kept off the screen's disk and out of its logs. A green dot shows on the
  screen while the camera may be open, and the setting says whether the stream
  is live or why not. It uses the camera's own H.264 or the machine's video
  hardware where it can. Needs a go2rtc stream and a Frigate camera you add
  (docs/help/go2rtc.md), screen software 0.7.4, and on a screen set up
  before this, **Set up sound on this screen** once. Not yet tried on real
  hardware: see docs/WALL-VOICE.md.
- **Wall voice: the first words are no longer lost on an echo-cancelling speakerphone:** the voice assistant waited for its wake sound to end before it listened, so whoever spoke straight after the wake word lost a word or two. With a microphone that cancels the screen's own speaker (such as a reSpeaker) it now listens from the wake word on, and the wake sound is still not recorded. Other microphones are unchanged.
- **A misbehaving touchscreen on a mini PC gets its own advice (#222):** when
  a mini PC screen's touchscreen sends touches nobody made, its Device page
  now says what to check on a PC (the USB cable and port) instead of a
  Raspberry Pi's ribbon cable and setup file. The touch reading and the
  Ignore touch switch are in Arabic too, and the mini PC and Device health
  help pages have a line each.
- **Hello from a wall screen's own camera:** a Raspberry Pi or mini PC screen
  with a camera can greet whoever walks up, like a tablet. Screens → the
  screen → Who's looking → **This screen's camera**, offered only where the
  screen reports a camera and off until you tick it. The screen compares small
  pictures on its own and sends one still when something moves; your Frigate
  names the face, with the faces already in its library, and the same
  greeting, score and cooldown apply. No picture is stored anywhere. Needs
  Frigate 0.16 or later and a screen software update. Not yet tried on real
  hardware: see docs/WALL-VOICE.md.
- **Volume on the wall screen itself:** a wall screen with its own speaker or
  microphone (a mini PC or Raspberry Pi with a USB speakerphone) now has
  **Volume** in its menu, and as the round speaker button on a bedside board:
  a slider for the speaker, one for the microphone, and **Mute the
  microphone** while the voice assistant is on. They are the same settings as
  on the screen's Device page, so a change on the wall shows in the admin and
  the other way around. A screen changes only its own levels.
- A level changed from the wall or the admin is set on the screen's speaker
  or microphone at once; it used to take a couple of seconds. Needs the next
  screen software update.
- **Wall screen sound: fixes from the first run on a mini PC (screen
  software 0.7.3):**
  - A microphone that is listed and sends no sound is now said so ("is not
    sending sound") instead of "the test did not work". For microphones with
    a known fault of this kind (boards with the XMOS XVF3800 chip, such as
    Seeed's reSpeaker, after every start of the computer) the screen restarts
    the microphone itself, at every start and when a test finds it silent.
  - A reSpeaker Flex microphone array is heard properly: the screen listens
    to its voice channel alone instead of a mix with a raw and a silent
    channel (the voice assistant heard it 10 to 13 dB too quiet). It is
    listed once, under its own name, and Automatic picks it first.
  - The voice assistant no longer stops over and over on a screen where the
    sound setup installed it: its download folder now belongs to the user it
    runs as. Screens installed before put themselves right after the update.
  - **Set up sound on this screen** now says how it went on the Device page:
    setting up, set up and when, or not finished and why.
  - An update no longer leaves new files behind until the update after it
    (this is why a sound setup could fail with nothing said).
  - The speaker is at 80% when no volume is chosen (it came up at 40%), the
    chosen volume is set again when a speaker is plugged back in, and the
    test sound is as loud as everything else the screen plays.
  - Signing in with remote access no longer starts a second sound server
    that took the screen's microphone and speaker.
- **Fixed: a mini PC screen still showed UTC time (#231).** The server told
  only Raspberry Pi screens the home's time zone, so a mini PC set up from
  the setup stick never heard it; it also never heard **Help new screens find
  Homeframe**. Mini PCs are told both now. The screen then checks what its
  page shows: a screen from a current image changes its clock within a minute
  with no restart, and one updated over the air restarts its browser once.
- Screen software 0.7.1. A mini PC installed from a setup stick made before
  this release needs this update to take the time zone: Settings → System →
  Raspberry Pi screens → **Update**.
- **Look inside a screen: device report (#235):** a screen from the Homeframe
  image has no sign-in, so its Device page now has **Get the device report**:
  what the screen's computer has and detected (USB devices with the driver
  each got, sound, cameras, touch and keyboards, displays, network, recent
  system messages), in a box with Copy and Download. Keys, passwords, Wi-Fi
  names and addresses are left out on the screen. Admins only, written to
  Activity.
- **Remote access (SSH) on request (#235):** off by default. An admin turns
  it on for a screen with a public key or a one-time password shown once,
  for 1 to 24 hours (or until turned off, with a key). The screen signs you
  in as `homeframe-support`, shows the command and the time left, and turns
  itself off at the deadline, after a restart too. The screen only obeys a
  request signed by your server; the server never stores the password. A
  screen that already had its own SSH server keeps it as it was. Screen
  software 0.7.1; screens already installed get both with the update. The
  mini PC image now carries the SSH server, switched off. Not yet tried on
  real hardware: see docs/SCREEN-SUPPORT.md.
- **Microphone, speaker and camera on a wall screen (#232):** a Pi or mini PC
  screen lists its sound devices and cameras on its Device page, picks a USB
  device before a built-in one unless you choose, and has three tests: a
  microphone level (levels only, never the sound), a test sound, and one
  camera picture. Tests are admin-only and written to Activity. New screens
  get a shared sound server; a screen already on a wall gets it with **Set up
  sound on this screen**. The screen's browser may use the microphone and
  camera on your server's address without asking.
- **A wall screen as a voice assistant (#232):** turn it on per screen and it
  runs the Open Home Foundation's linux-voice-assistant, which Home Assistant
  finds as an ESPHome device like a tablet's satellite. Wake words on the
  device, the wall's edge light and pill, mute, and the board's sound turned
  down while it answers. Needs a 64-bit screen. Not yet tried on real
  hardware: see docs/WALL-VOICE.md.
- **The mini PC image is now the setup stick (#227):** `homeframe-pc-amd64.iso`
  starts a mini PC into Homeframe's own setup screens, with touch, a mouse or
  a keyboard: pick Wi-Fi (or skip it), confirm the disk, and it installs from
  the stick in about a minute, with nothing downloaded. Take the stick out
  and the screen shows its pairing code. It starts PCs with UEFI (Secure Boot
  can stay on) and with a legacy BIOS. **Add a screen**, then **Mini PC**, and
  the help describe the new steps.
  - The earlier text installer stays as a fallback for a PC the setup stick
    cannot start: `homeframe-pc-amd64-text.iso`, under **Other ways**. It
    installs over the network and takes 15 to 20 minutes.
  - A mini PC screen is now called a mini PC in the admin (it was labeled as
    a Pi), and it reports its processor temperature on **Device health**
    (screen software 0.6.4).
  - For builders: every release builds the setup stick from one pinned day of
    Debian's archive (`image/pc/live/snapshot`), and both ISOs are signed and
    listed with their packages.
- **Arranging a board in Arabic (#190):** the arrange page speaks Arabic now:
  moving and sizing tiles, pinning and hiding them, the rules that say when a
  tile shows, copies, and arranging phones and TVs apart from the rest.
- **New screens find Homeframe across networks:** a Raspberry Pi or mini PC
  screen on another part of your network than the server (wired and Wi-Fi on
  separate networks, a VLAN) used to look forever, because announcements stay
  on the network they are made on. Now every screen that is already set up
  announces Homeframe's address on its own network, Home Assistant does the
  same with the Homeframe integration, and a new screen also asks your network
  for the name `homeframe`. On by default; Settings → System → Raspberry Pi
  screens → **Help new screens find Homeframe** turns it off. A found address
  is only where a screen asks: it is still set up with its code and setup key.
- **The first-run screen says what it is doing:** "Looking for Homeframe" shows
  progress and a **Type the address instead** button from the first moment,
  and says plainly after about ten seconds when nothing was found, not after a
  minute. Add a screen shows the address to type.
- **Fixed: screens set up from an image showed UTC time.** The board's clock
  and "tomorrow at 4 AM" were hours off, and night mode and nightly system
  updates ran on UTC. A screen now takes your home's time zone from Homeframe
  (the browser restarts once to show it).
- Screen software 0.6.4.
- **Fixed: the mini PC installer never asked for Wi-Fi on some PCs (#226):** on a PC with a newer (Wi-Fi 7) card and
  no network cable, it went straight to "Network autoconfiguration failed". The installer now has its own Wi-Fi step:
  it lists the networks it found (and takes a hidden network's name), asks for the password, and says so and asks
  again when the password is wrong or the network gives no address. With a cable plugged in it still asks nothing,
  and with no cable and no Wi-Fi card it says to plug in a cable.
- **Mini PC setup stick (#227):** a new image, `homeframe-pc-amd64-setup.iso`,
  starts a mini PC straight into Homeframe's own setup screens: welcome,
  network (a cable, or pick a Wi-Fi network and type its password), which disk
  to erase, a progress bar, then "remove the USB stick". It installs from the
  stick itself in a few minutes with no network, and the first start shows the
  pairing code and setup key as before. Wi-Fi chosen during setup is carried
  over. The Debian-installer image stays the default download for now; see
  the mini PC help page to try the new one.
- **Next photo on the walls, and lists in the trash (#71):** an assistant or
  Home Assistant can now move a Frame, or a wall or tablet resting on photos,
  on to its next picture, and is told which screens were offline or not showing
  photos. Deleting a list (from the admin or by an assistant with the Delete
  key scope) now keeps it for 30 days in Settings → Activity, where it can be
  put back with its items.
- **Cameras go live sooner on a slow connection (#135):** if a camera's live video has not shown a picture a moment after opening, the backup stream starts alongside it and whichever shows a picture first is used. A camera that used to sit on its still for several seconds now goes live quickly.
- **A tablet's own sensors in Home Assistant (#85):** a tablet running the
  Homeframe app now has Charging and Illuminance (the room's light, from its
  light sensor) beside Battery, Plugged in and Motion over MQTT. Without MQTT,
  the Homeframe integration adds the same sensors to the tablet's device. The
  light level is published only when it changes noticeably.
- **Brightness from a Home Assistant entity (#85):** a screen's daytime
  brightness can follow a light level sensor, a 0 to 100 number or a light
  (Screens → the screen → Night and resting → Brightness follows), between a
  dimmest and a brightest level. Night brightness still wins at night. Works
  on tablets running the app and on Pi screens with a controllable backlight.
- **Fixed: the Raspberry Pi and mini PC image downloads in Add a screen:** the
  links pointed at a release named after the screen software's version, which
  does not exist. They now use the server's release.
- **A calmer doorbell (#135):** the doorbell's card and the light along the
  bottom of the screen are no longer red. Red stays for calls and alarms.
- **TV and tablet apps in Arabic (#133):** both apps carry Arabic for every string in their `strings.xml` (with all six plural forms), so Arabic's coverage of the TV and tablet apps goes from 0% to 100%. The tablet's pairing code and server address stay left to right on a mirrored screen. Most of the TV's on-screen words are not in `strings.xml` yet and stay English.
- **TV and tablet apps: "Remove animations" is respected (#133):** with Android's animations turned off, nothing in the TV app slides, lifts or grows (screens, alert chips, the film preview and announcements only appear), the weather icons hold still, the morning screen shows a still sky instead of its looping clip, the live dot stays lit and loading placeholders stop shimmering. The tablet app's sheets appear without sliding; its board already got the signal from Android.
- **TV and tablet apps: TalkBack (#133):** on the TV, buttons drawn as symbols say what they do ("Previous track", "Play", "Volume up"), settings say their value, volume and brightness say their level, tabs say which is showing and camera tiles say the camera's name. On the tablet, titles are headings, the pairing code is read digit by digit, and "Reconnecting" and pairing errors are announced as they change.
- **TV and tablet apps: Android's text size (#133):** a TV now multiplies its own Text size by the text size Android asks for (Text scaling on Google TV), up to 1.75 times. On the tablet and phone app, buttons stack when they no longer fit side by side, the alarm screen scrolls, and the big clock and the pairing code stay on one line.
- **Doorbell "Try it" says why nothing rang (#212):** when a test ring does
  not ring a screen, the admin now says why (quiet hours, busy, no page open,
  access ended) and names the screen. When quiet hours were the reason, "Ring
  it anyway" rings it as a test. A real press still follows quiet hours.
- **First tap on a dimmed screen only brightens it (#217):** a screen whose
  backlight is dimmed at night no longer passes that first tap to the tile
  under your finger.
- **Large text on e-ink displays (#133):** a display can be set to larger type for its lists, notes and footer, from its settings.
- **High contrast (#133):** a screen whose device asks for more contrast now wears the high-contrast look when no theme was chosen for it; a chosen theme always wins, and the setting can be turned off under Appearance. The admin follows the device's contrast setting too (stronger borders, text and focus rings) and stays readable in Windows High Contrast.
- **Reduced motion (#133):** with reduced motion on, the admin's dialogs, sheets and menus no longer slide or scale in (a short fade only), and the screens' cards, notes and now-playing pill no longer rise or drop.
- **Talk through a camera (#135):** on a camera's sheet and on the doorbell's card, a Talk button speaks through the camera's speaker, for a camera that takes sound and a screen the intercom lets call (with a microphone, on a secure page). The camera's own sound is played back while you talk.
- **Cameras open sooner (#135):** a camera's sheet, and the doorbell's card, show the picture at once and start the live stream beside it instead of after it, without fetching the same snapshot twice. A camera sheet opening, and a doorbell ring, have the server ready the camera's stream first, and the camera list no longer waits on the server once a screen has it. The ring's part can be turned off with the `doorbell_warm` moments setting. For a timing line per step, set `hf-camera-timing` to `1` in the screen's local storage.
- **Morning lights go back off with adaptive lighting (#155):** a light that
  adaptive lighting or another automation keeps adjusting no longer counts as
  changed by a person, so the lights the morning turned on are put out. A
  change made by a person (the app, a dashboard, voice) still keeps a light on.
- **See which lights the morning is waiting on (#155):** Settings, On its own,
  now lists the rooms the morning turned on and is still tending, with when
  each goes out or why it stays on.
- **A misbehaving touchscreen is noticed, and a screen can ignore touch (#222):**
  a Pi screen now watches its touch panel and says when it sends touches
  nobody made or touches at positions off the screen, which some clone
  displays do after a Raspberry Pi OS update. The screen shows as needing
  attention, and its Device page has a **touch** reading and says in plain
  words what is happening and what to check. A new **Ignore touch** switch on
  the Device page makes a screen take no touch at all, so a broken panel can
  still be a display; a mouse, a keyboard and the admin's remote tap still
  work. Pi screens get this with agent 0.6.3, over the air.
- **Household inbox in Arabic (#190):** the inbox is in the Arabic catalog now:
  what waits there, each proposal with its approve and edit, and the inbox's
  own settings, including the mailbox and the AI that reads it.
- **Who may do what, in Arabic (#190):** the permissions page is in the Arabic
  catalog now: profiles for screens and people, what each may switch, the
  voice limits, approved scenes, and temporary access.
- **AI assistants can propose board changes (#71):** with the new **Propose
  board changes** permission on its key (off for a new key), an assistant can
  read what a board's tiles could be and suggest adding, removing, moving,
  resizing or re-binding a tile, with a reason. Nothing changes on a screen:
  the board editor says "An assistant proposed changes" with what would
  change, and a person reviews, publishes (a normal publish, so History can
  roll it back) or discards it. Locks, alarms and garage doors are never
  offered as tiles.
- **Rooms and groups (#128):** in a speaker's window, each room's button now says whether it is in the music or out of it (add it to the group, take it out), a line over the rooms names the group as one thing playing in several rooms, and a room that cannot join (playing the TV or another app, or not available) says why on its row instead of losing its button.
- **Translation coverage (#133):** Design → Look → Language and units now shows, for each language, how much of the screens', the admin's, the TV app's, the tablet app's and the e-ink faces' words it has. A language needs at least 75% of the screens' words to be listed, and a check in the project's tests says which groups of words are missing when it does not.
- **Reduced motion (#133):** the camera event strip, the lyrics and the admin's "see the screens" link jump instead of scrolling smoothly when the device asks for reduced motion.
- **Try the doorbell (#135):** Settings, What Homeframe does on its own, has a **Try it** button for the doorbell. It rings the screens as a real press would, marked "Test ring", with a Silent option and a choice of one screen. It works with no doorbell in Home Assistant, is never a missed call and sends no message to anyone who is out.
- **Doorbell leftovers (#212):** a missed doorbell opens Frigate's picture of that moment when there is one. The message to people who are out goes when someone takes the door. Pressing the button again while it rings chimes again. The setting's wording now says what happens.
- **Waking a resting screen (#215):** the whole of the tap that wakes a resting screen is held back from the tiles under it, and the bedside clock and its lines now sit on a darker shade so they read over a bright photo.
- **One Audio page per screen (#128):** a screen's page in the admin has an Audio tab that gathers what it plays on, its speaker, its volume levels, its quiet hours, intercom calls and message chime. A tablet used as a speaker has a new "Lower the music for chimes and messages" setting (on, as before).
- **Preview a person's phone (#149):** Arrange mode's preview has a new "Phone, person's face" glass that shows the page a signed-in phone draws, not the wall board at a phone's size. The old one is now called "Phone, wall board".
- **Arrangement in shared boards (#149):** Share now carries how a board's tiles sit: their order, sizes, pinned and hidden tiles, tiles shown twice, times of day, and a phone's or TV's own arrangement. It travels by role, so installing the file puts it on the tiles you bound. A rule that watches one of your own things (a light, a person) stays home and is counted in the privacy preview. A board's backup export already carried its arrangement, copies included.
- **Arrange: one row limit (#149):** the six-tile row is one setting for the admin and the screens. A TV's row holds six tiles like a wall's, and Arrange's warning for a TV's own arrangement now says so.
- **Fixed: a slow doorbell automation rang beside Homeframe's, every time
  (#155).** A Home Assistant automation that put the doorbell on the screens
  more than 20 seconds after the press (a snapshot or an AI description
  first) was never noticed, so each press showed two cards. Homeframe now
  watches for as long as its own ring is up (two minutes), takes its ring
  back and leaves the doorbell to the automation from then on. After the
  first 20 seconds only a doorbell alert or the doorbell's own camera counts,
  so another camera shown as the visitor leaves does not hand it over.
- **The morning lights go back off (#155):** a room the morning lit
  (**Settings → On its own → Morning**, the lights on your way to the kitchen)
  is put out again when the morning is over, once it has been empty for ten
  minutes. Only lights Homeframe turned on, and only the ones nobody has
  switched, dimmed or recolored since; a room with somebody in it waits, and a
  room with no motion sensor stays lit unless you say otherwise. Choose **As
  soon as the room has been left** to put each room out behind you, or
  **Never**. Lights lit before a restart are still put out after it.
- **Fixed: the morning lights never noticed your own automations.** A room
  whose lights a Home Assistant automation had just turned on, or that went
  back off right after Homeframe lit it, was meant to be left to the house.
  Home Assistant's live times were not read, so it never was.
- **Your day follows you out of the bedroom (#155):** when you get up while
  somebody else still sleeps, the bedroom's screen stays dark and the first
  screen you pass (the bathroom, the hallway, the kitchen) wakes with your
  brief instead. The same in a bedroom with no screen: getting up there now
  counts, by **Where is everyone** or, where it does not follow anybody, by
  the next room with a screen whose motion starts. On from the start;
  **Settings → On its own → Morning** turns it off.
- **Speaker window and Intercom, small fixes (#215):** the Find music, Music mode and Watch something row now starts at the left edge instead of after an empty gap. The room volume sliders draw a thin track with a bright fill and a knob, still with a full-size touch area, so the level reads at a glance. In the Intercom sheet, Urgent is a switch above the list (it says it rings rooms that are asleep too), and a person who is in the room you are standing in is no longer offered.
- **Offline alarms on Pi screens and browser screens (#187):** a Pi screen's offline page and a browser screen now ring a repeating alarm from its time and days after the server has been away for more than two days, as the tablet app already does. Each morning's ring needs its own Dismiss.
- **Admin in Arabic and other right-to-left languages (#191):** the admin's own crawl now opens a few key pages in Arabic and checks they mirror, nothing is pushed off the page and no sentence reads in the wrong order. Going back to a left-to-right language clears the invisible direction marks the admin had put in its text. About 80 sentences the admin built in pieces around a name or a number (Home, the Screens, Rooms, Boards, TVs, themes, templates and more) are now single messages, so a translation can put the name where its language wants it. The English reads the same.
- **Admin size budget (#192):** the build now checks the admin's size as well as the screens', so a heavy addition to the admin shows up before it is deployed. A language with words for the screens but none for the admin keeps the admin in English, left to right, and a test now holds that.
- **Pi screens (#204):** a screen's page says "Runs under cage (fallback)" when its Pi switched away from the usual display program by itself. A reload asked for from the admin is no longer dropped when an automatic one is already waiting. A Pi that was only just set up now takes new browser flags right away, by restarting just the browser, instead of waiting for the ten-minute mark.
- **Small screens, the rest (#208):** on an 800 px wide screen, six or more
  people no longer run the top row off the glass: it shows as many faces as
  fit, with a "+N" for the rest, and wraps instead of overflowing. Under the
  themes with their own board layout, tile values are no longer cut off at
  480 px wide. The checks for small screens now also cover seven people, a
  480 px wide screen under each theme layout, and the bedside face.
- **Find music, Home Assistant away (#209):** the room chips and "Whole house"
  now go gray with the reason, like the room volume, while Home Assistant
  isn't answering, and come back with it. The gray reason line is one shared
  style now.
- **Meals words in every language (#210):** the Meals page's buttons, notes and
  errors now come from the translation catalog, so they follow the screen's
  language instead of staying English.
- **The doorbell is a call from the door (#135):** when it rings, every
  screen that is awake and every phone with Homeframe open shows the door's
  camera, live, with **I'll get it** and **Dismiss**. The first to take it has
  the door and keeps the camera; the others stop ringing and say who has it.
  A ring nobody took is listed with the screen's missed calls. Quiet hours and
  profiles are the intercom's own. A Pi with no microphone rings too.
  - With Frigate, the card says who is there: the faces it knows ("Sam is at
    the front door") and a package it sees. Without Frigate it says "Someone".
  - The ring opens at once. A house whose own automation rings its screens
    takes over the first time it does, as before.
  - Not yet: talking to the visitor and quick replies. Homeframe has no way
    to play sound at the door.
- **E-ink overdue (#151):** an e-ink display that has missed its check-ins now shows an "Overdue" tag in the admin, with a note that its screen is still showing the last picture.
- **Snooze while the server is away (#151):** an alarm snoozed on a screen that can't reach the server now rings again even if the snooze ends more than 30 minutes after the alarm's time, and gets its own 30 minutes of ringing, as it does on the server.
- **Outage across a reload (#151):** a screen reloaded while Home Assistant is away now shows the notice and grays its controls at once, with the time the outage really began, instead of starting the wait over.
- **Tablet heartbeat fields (#151):** the tablet app guide now lists the restart, crash, install and presence fields in the app's report, with where the server shows each.
- **Arrange mode warns when a wall row is full (#181):** a wall's row holds six tiles. When a duplicated tile pushes the last one off it, Arrange mode now says which tiles are not shown there, instead of dropping them silently.
- **The admin crawl opens Arrange mode (#182):** the crawl now walks into a board's Arrange mode at laptop and phone widths, so layout problems there are caught.
- **Board editor status messages wrap (#183):** a long status message in the board editor now wraps to a second line at laptop width, so the whole message can be read.

### Security

- A Guest screen, or one whose access had ended, could still open a camera's
  live picture through the stream's fallback socket, which skipped the cameras
  permission. It is checked there now, and a refusal is written to the audit
  trail.
- RTSP over TLS from a wall screen's camera names TLS 1.2 as its floor.

## [0.3.0]

Arrange mode with an arrangement per screen shape, intercom calls to a person
or the whole house, Now Playing on walls and tablets, the calendar on your
phone, Device health, an Integrations page, sign-in with your own provider,
screens and tablet alarms that keep working when the server or Home Assistant
is away, an Arabic admin, and a round of fixes for Raspberry Pi screens:
a Pi that already runs the desktop, pairing, the backlight and small
800 x 480 panels.

- **Meals page: a dish name is no longer cut off (#153):** with dinners
  planned, a day's dish name ("Pancakes") could be clipped in a narrow day
  column. The day columns are wider now, and a long word breaks instead of
  being cut.
  - Tonight's dinner, each day's dishes and each "Plan dinner" button are
    named by the words they show, so a screen reader says what is on the
    screen.
- **Calendar on your phone, in each person's language (#175):** a person's
  calendar link now says its own words ("Chore:", "Dinner:") in the language
  that person chose under Account → Your language. Without one it follows the
  house's language, as before.
- **Find music: room volume goes gray when Home Assistant is away (#193):**
  Find music keeps working without Home Assistant, but its room volume needs
  it. The volume track now goes gray and says "Home Assistant isn't
  answering", like the other controls, and comes back with it.
- **Counting people keeps going through a server error (#194):** when the
  server hit an error working out whether a tablet should count people and
  pets, it told the tablet to stop for one check-in. It now says nothing, and
  the tablet keeps counting.
- **Fixed: a tablet alarm lost after the clock was set back (#151):** when a
  tablet's clock ran ahead for a while (a wrong date after a restart, or set
  by hand) and was then put right, the alarms it passed over meanwhile were
  not set again and stayed silent. They are set again now as soon as the
  clock is right. Needs the tablet app from this release.
- **Small screens keep their tiles on the glass (#206):** on a short screen,
  such as a 5-inch 800 x 480 touch panel, a day with many lines pushed the
  row of tiles partly off the bottom, where a finger could not reach them.
  The last lines now give way and the tiles stay whole, and the clock is
  never more than a fifth of the screen's height.
  - The Now Playing card keeps its own room above the tiles and no longer
    covers the day's lines on a short screen.
  - Under a theme with its own board layout (Clear, Paper, Playroom and the
    others), the card sits in a row of its own at the bottom of the screen.
    On a small screen it used to cover the status, the people and the menu,
    or the first tiles, and took their taps.
- **Raspberry Pi screen software 0.6.1 (#189):** the fixes above for pairing,
  the backlight, a display program that keeps crashing and the screen that
  is not shown reach a screen as an update: Settings, System, Raspberry Pi
  screens.
- **Device health in Arabic (#190):** the Device health screen's words are in the
  Arabic catalog now, so an Arabic admin reads what each screen is doing, what
  went wrong and what to do about it in Arabic rather than in English.
- **A theme or Refresh screen always reaches the wall (#189):** trying several themes in a row, or pressing Refresh screen, is no longer ignored for ten minutes by the screen's reload-loop guard. Reloads a person asks for have their own, much higher limit; automatic reloads keep the old one. A theme for one screen now reloads only that screen, and a theme for a room only that room's screens.
- **A Pi goes to its board as soon as it is paired (#189):** after you typed
  its code in the admin, a Pi could keep showing the code until it was
  restarted. It now opens its board at once.
- **A display whose brightness cannot be set no longer goes dark or stalls
  its Pi (#189):** on some ribbon (DSI) displays every brightness change took
  most of a minute and then failed. The Pi stopped reporting while it waited,
  and a failed change could leave the screen dark while it read as on. Changes
  are now made in the background, "on" is written again until it goes through,
  1% brightness is never rounded down to off, and a display that keeps
  refusing is left on at full brightness. Screens says "This display's
  brightness can't be controlled", and `sudo hadash-doctor` shows the
  backlight's readings and the errors.
- **A Pi whose page keeps being judged dead no longer restarts every ten
  minutes for good (#189):** a restart held back until the Pi had been up ten
  minutes was not counted, so safe mode never spaced the restarts out.
- **`sudo hadash-doctor` says when the text console has the screen (#189):**
  the board can be drawn while the glass shows a login prompt.
- **`--replace-desktop` restarts the Pi once (#189):** given by hand on a Pi
  that already had Homeframe, it left the old desktop running beside the
  kiosk, and the two took the screen in turns until a second restart.
- **A screen whose browser keeps crashing as it starts says so (#189):**
  Screens names the crash (for example SIGSEGV) instead of "the screen isn't
  showing its board", the screen's Activity keeps how it ended, and
  `sudo hadash-doctor` counts the restarts.
- **A Pi whose labwc crashes at every start shows its board under cage
  (#189):** the agent switches the kiosk to cage by itself, says so in
  `sudo hadash-doctor`, and tries labwc again after an update. The shipped
  labwc config no longer has the empty title bar layout newer labwc versions
  refuse, and under cage the pointer's arrow is parked off screen on every Pi.
- **Now Playing on walls and tablets (#128):** while music plays in a
  screen's room, or on a tablet that is a speaker, a card above the tiles
  shows the cover, the track and artist, a progress line, previous,
  play/pause, next, the room's volume and, in music mode, what is up next. It
  leaves when nothing plays, shows no controls on a screen that may not
  control the music, grays with the reason while Home Assistant is away, and
  works without Music Assistant (no queue).
- **An arrangement per screen shape (#149):** Arrange mode's new **Arrange
  for** gives phones or TVs their own arrangement of a board's tiles (order,
  sizes, pins, hidden tiles, rules and copies), started from the one all
  screens have and removable at any time. A shape without its own shows the
  board's arrangement exactly as before, and saved arrangements load unchanged.
- **Arrange mode's preview decides a new rule at once (#149):** a rule added
  in the editor reads the house's live states before the draft is saved.
- **Phone-sized screens (#149):** the tile left alone at the end of the row
  takes the whole row counting only the tiles that show, so a tile hidden by a
  rule no longer leaves a hole or a stretched tile in the wrong place.
- **Intercom: call a person, ring every screen, missed calls (#135):** the
  Intercom sheet now lists people as well as rooms. A person is called
  wherever they are: the tablets of the room they are in and their phone ring
  together, and the first to answer takes the call; the others stop ringing
  ("Answered on another screen"). A room with several tablets rings them all
  the same way, and a house without voice speakers can call everyone.
  - A call nobody took, or one the caller gave up, is a missed call on the
    screen that rang; Menu → Intercom lists them and calls back with a tap.
  - Quiet hours: a sleeping room or a screen in its night is not rung or lit.
    The caller is told at once and the room keeps a missed call for the
    morning; Urgent still rings.
  - Permissions: a Guest screen answers but does not call, a Kid does not
    call everyone, and a screen whose access has ended is not rung.
  - API: `GET /api/intercom` adds `can_answer`, `missed` and people in
    `rooms`; new target `person:<id>`; new `POST /api/intercom/missed/seen`.
    A ring the caller hangs up now ends with the reason `withdrawn`
    (it was `hung_up`). See docs/INTERCOM.md.
- **A Pi that already runs the Raspberry Pi OS desktop (#189):** the one line
  from Add a screen used to install Homeframe beside the desktop, and the
  screen showed only a text cursor and never its code. The installer now sees
  a desktop that starts at boot before it changes anything: with the pairing
  line it turns the desktop off at boot (nothing is removed; `sudo
  hadash-restore-desktop` puts it back), says so, and restarts; where that is
  not plainly right (somebody's own kiosk, several accounts, an install by
  hand) it stops and names `--replace-desktop` and `--desktop-user`.
  - The kiosk now starts seatd itself, and the installer checks that seatd is
    enabled and running and says so loudly when it is not.
  - `sudo hadash-doctor` on the Pi prints everything a report about a blank
    screen needs in one go, with addresses, names and keys left out, and says
    what stands out.
  - The screen agent notices when its browser is running where it cannot be
    seen (a desktop session has the display, seatd is not running, a desktop
    is set to start at boot), logs why, and tells the server.
  - greetd, gdm and sddm are turned off and restored like lightdm.
- **A server error no longer clears a tablet's alarms (#186):** when the server
  could not work out a screen's alarms for one heartbeat, it answered as if
  there were none, and the tablet app dropped the alarms it had kept for when
  the server is away. The server now leaves the alarms out of that answer, and
  the tablet app and the Pi kiosk keep what they have; the same for a sleep
  sound that is playing. Deleting every alarm still clears them. Only the
  server needs updating: tablet apps already installed keep their alarms too.
- **Home Assistant not answering, the last places (#185):** the car's sheet
  and the buttons inside classic tiles gray with the reason; a classic doors
  tile says "Unknown" instead of "All secure"; Watch says that playing on a TV
  needs Home Assistant. Music, Music mode, Sleep sounds and Volume stay usable,
  since Homeframe runs them itself (the menu no longer grays Music).
- **Arabic admin (#74):** the admin speaks Arabic, right to left, beside the
  screens. A house that speaks Arabic sets up its screens in Arabic; messages
  English added since are said in English until a later pass.
- **Admin in a right-to-left language:** an English sentence the admin still
  says itself, rather than from a catalog, now reads in its own direction
  inside the mirrored page: its numbers and full stops stay where they belong,
  so the PIN field says "4 to 12 digits" instead of "to 12 digits 4".
- **Calendar on your phone: a year of all-day events, and your choice of
  calendars (#172, #174):** birthdays, holidays and other all-day events are
  on the calendar link about 13 months ahead, so a yearly birthday shows next
  year too; timed events stay at 12 weeks.
  - Under **People → Calendar on your phone** an admin can tick which
    calendars the whole household's link has. Until you do, it has what the
    screens show, which now counts calendars that are only on a calendar tile
    (never one person's own).
- **Tablet alarms keep ringing however long the server is away (#151):** the
  tablet app used to keep only the next two days of rings, so a tablet offline
  for longer went quiet. The server now also sends each alarm as it is set
  (time, days, on or off, a skipped next ring, sound and volume), and the app
  works out the later rings itself: for weeks, across a restart and across the
  clocks changing. Changes made elsewhere meanwhile take over when it
  reconnects. Needs the server and the tablet app both from this release; an
  older app or server keeps the two days as before. "Skip when away" cannot be
  judged offline past the two days, so the tablet rings then. See
  docs/OFFLINE.md.
- **Home Assistant not answering, said everywhere (#178, #179, #180):** open
  sheets, the house menu's Music, Heating & cooling and Rooms, a phone's car
  card and player bar, and classic tiles now gray with the reason, as board
  tiles do. One wording throughout: "Home Assistant isn't answering" ("Not
  answering" on a small tile).
- **Fixed: "All secure" from before an outage (#180):** while Home Assistant
  isn't answering, the doors' pill says "Doors unknown" instead of repeating
  the last state it heard, and returns to the truth when Home Assistant is back.
- **Calendar on your phone (#146):** the house's calendar as a private link
  for any phone's calendar app (Apple Calendar, Google Calendar, Outlook),
  for the whole household or one person, read-only. Off until you turn it on
  under **People → Calendar on your phone**; a link can be reset, and the old
  one stops working at once. See docs/help/calendar-feed.md.
- **Duplicate a tile (#149):** in Arrange mode a tile has a **Duplicate**
  button. The copy sits next to the tile, shows the same thing live, and has
  its own size, pin, place and "only show when" rule: the front door camera
  small all day and large at night. Up to 8 copies a board; a copy can be
  removed, and goes with its tile if the room stops having it.
- **Board editor on a laptop (#149):** the board name and the theme are no
  longer cut off at 1280 and 1366 wide. The name is as wide as it is long,
  each choice shows its words, and anything squeezed ends in an ellipsis and
  says the rest in its tooltip.
- **Home Assistant away, seen before you press (#151):** when Home Assistant
  has not answered for 20 seconds, every tile that needs it goes gray with the
  words "Home Assistant is away" on it, and is marked unavailable for screen
  readers. A press says the same words. Tiles Homeframe serves itself (pages,
  its own lists and calendars, Frigate cameras) keep working, and the gray
  tiles come back by themselves when Home Assistant does.
- **Calendar on your phone: chores and shift rotations (#171, #170, #173):**
  the calendar link now carries shift rotations and the next two weeks of
  chores as all-day events. The whole household's link has everyone's chores
  with whose each one is; a person's link has only their own. A calendar app
  does not duplicate them when it reads the link again.
  - Calendar on your phone is listed under Features with everything else, and
    its switch there and under People is the same switch.
  - "Dinner:", "Chore:" and the calendar's name follow the household's
    language.
- **Guides for the questions people ask (#139):** five honest guides on the
  docs site under **Guides**: a self-hosted alternative to Skylight or Hearth,
  managing several Home Assistant wall panels, turning old tablets and TVs
  into smart displays, getting your family to use Home Assistant, and the
  best self-hosted family hub. Each says where another product is the better
  choice and ends with the steps to a first working screen.
- **The phone app sends messages, adds tasks and takes shared text (#127,
  tablet app 0.22.0):** on someone's own Homeframe app, the **+** has
  **Message**: to someone in the household or a room, where they are, on
  their phone or both, and on the **screens you choose** (a wall, a tablet, a
  Frame or a TV). The admin's **Send a message** can choose the screens too.
  On a screen outside the person's room the words stay private by the
  privacy setting. A Kid's phone messages people, not rooms, and doesn't
  choose screens. Quick add adds a **task** (a to-do with a due date, on a
  list that keeps one), and long-press the app icon now offers **Add task**.
  **Settings → Home screen shortcuts** puts Add event, Add task, Add to list,
  Add meal or Send a message on the home screen as an icon of its own.
  **Share to Homeframe** takes text too (an email, a message, a link), to the
  household inbox. Messages and shared text sent with no connection wait on
  the phone and go once it's back. The app's Settings are now translatable,
  in US English, with a British English variant.
- **Bring your own services (#138):** Homeframe now works with the accounts a
  family already has, with or without Home Assistant.
  Everything is off until you connect it, and every app password and token is
  kept in the encrypted store, never shown again and never logged.
  - **Apple iCloud, Nextcloud and any CalDAV calendar, read and write.**
    Settings → Calendars & weather → **Connect iCloud or CalDAV** signs in with
    a user name and an app password (for iCloud an app-specific password; your
    Apple password is never asked for). Homeframe finds the account's
    calendars and you pick which to show. Events added, changed or deleted on
    a phone, or on a wall whose board allows calendar edits, land in the
    calendar they belong to and show at once. A change to a repeating event
    applies to that day only, and a change made elsewhere a moment earlier is
    never overwritten. An older CalDAV calendar added by its own address can
    be allowed changes too (its **Edit** button).
  - **Todoist, Microsoft To Do and Nextcloud Tasks, two-way.** Lists → **Link
    to a task manager** keeps a Homeframe list (Shopping, To do, or a new one)
    in a Todoist project (an API token), a Microsoft To Do list (the Microsoft
    sign-in, with **Also my Microsoft To Do lists** ticked) or a CalDAV task
    list. A change on a screen goes there first; a change there shows here
    within about five minutes or with **Sync now**; items the list already had
    are sent up once. A list Home Assistant already brings in is pointed out
    instead of being linked twice.
  - **Paperless-ngx and Nextcloud files for the household inbox.** Settings →
    Calendars & weather → **Documents** connects Paperless-ngx (address, API
    token, your tags). Each photo or PDF in the household inbox (Home and
    Household → Inbox) then has **Store in Paperless-ngx**, which files it with
    those tags and marks it done once nothing it proposes still waits; store
    it before the inbox's retention setting deletes the original. Documents
    carrying your inbox tag in Paperless-ngx are copied into the inbox, each
    once, and read like anything else shared there. A Nextcloud account can
    name a folder to store inbox documents in instead.
  - **One place for each connection's health:** **Connected services** at the
    top of Calendars & weather, `GET /api/connections`, and the status board
    as `connection.<id>`.
  - Help pages: icloud-calendar, caldav, nextcloud, todoist, microsoft-to-do,
    paperless.
- **Photo rules per room (#122):** Frames and screensavers gain rules for
  which photos show and which come first. **Favorites only**, a minimum
  **rating**, and photos archived in Immich left out. **No repeats**: each
  screen remembers what it showed and does not show a photo again until every
  one has had its turn, across reloads and every time a wall comes to rest.
  **Favor recent photos**, **On this day** (photos from the screen's own
  albums taken on this day in earlier years come first, saying so) and
  **Birthdays** (on the birthday of somebody named in Immich, their photos
  first). A **room** can have photos and rules of its own (Setup → Rooms →
  Photos in this room) that every screen and TV in it shows, and a room or a
  screen can simply be **the same as** another. **Show a photo now** puts a
  photo from the house's albums on a chosen screen at once: from a screen's
  page in the admin, from **Send a photo → From the library** on a phone, and
  from **Quick add → Show a photo on a screen** in the phone app; nothing is
  uploaded or copied. Photos cropped or turned in Immich's editor show as
  edited, and a screensaver can caption its photos with the date and,
  if you choose, the place. Nothing is ever written to Immich.
  docs/help/frames.md, "Photo rules".
- **Tablet voice hears you again on Home Assistant 2026.12 (tablet app
  0.21.1):** Home Assistant 2026.12 started applying a satellite's own volume
  setting to what it hears, and the tablet app never sent one, so every
  request reached speech to text as silence and nothing happened after "Okay
  Nabu". The app now asks for unity gain as a Voice PE does. A request that
  hears no words shows "Sorry, I didn't catch that" on the screen instead of
  ending without a sign, and the app's log notes how loud each request's audio
  was, with a warning when it was all silence.
- **Every change is tested on the current Home Assistant (#144):** the
  integration's tests ran on Home Assistant 2026.2, ten months old, so a break
  in a newer release showed only in the nightly run. They now run on the
  current stable release (2026.12, Python 3.14, Home Assistant's own test
  harness) on every push, and the run warns when that pin is one Home
  Assistant release behind and fails when it is more. The integration still
  works with Home Assistant 2025.2 and later.
- **Sign in with your own provider (#140):** a house that runs Authentik,
  Authelia, Keycloak or another OpenID Connect sign-in can put a **Sign in
  with…** button on Homeframe's sign-in page (Settings → Network & sign-in →
  **Sign in with your own provider**: issuer, client ID and secret, a **Test**
  button, and the redirect address to copy). Groups at the provider map to
  admin, adult and kid, and a change there takes effect at the next sign-in.
  A first sign-in makes an account, matched ever after by the provider's own
  ID for the person, never by a username or an email alone; an existing
  account is connected with **Link my account**, or by an email the admin
  pairs with it. Homeframe's own usernames and passwords keep working and
  cannot be turned off, the provider can never demote the house's own admin,
  and the client secret is kept encrypted and never shown again. See
  docs/help/sign-in-with-your-provider.md and docs/OIDC-SIGN-IN.md.
- **Household voice actions as standard Home Assistant intents (#131):**
  "show the front door camera on the kitchen screen" (or "on the TV"), "put
  the calendar / the photos / the morning brief on the living room screen",
  "add milk to the shopping list" and "what's on today?" (for a room or a
  person) now work with any voice setup. The integration registers four
  intents (`HomeframeShowCamera`, `HomeframeShowOnScreen`,
  `HomeframeAddToList`, `HomeframeWhatsOn`): Assist and voice satellites hear
  them with `sentences/en/homeframe_actions.yaml` (copy it into
  `/config/custom_sentences/en/`), an AI agent gets them as tools through Home
  Assistant's LLM API with nothing to copy, and a custom agent can fire them.
  Cameras are found by name or area, screens by name or room, and with no
  screen said it is the room you are in. A list that is not one of Homeframe's
  is handed to Home Assistant's own to-do intent. Homeframe checks every one
  when it runs: a Kid or Guest screen's voice reaches only its own room's
  screens (a Guest no cameras at all), and a person's calendar is said only
  where the screens would show it. A wall screen opens its calendar when
  asked; the integration API has `voice/action`. docs/HOME-ASSISTANT.md,
  "Household actions by voice".
- **The household inbox reads what you share (#52):** snap a school flyer,
  share a PDF, drop one on Household → **Inbox**, paste an email, or forward
  mail to a mailbox of the house's (optional, off by default), and Homeframe
  proposes the events, list items and meals in it: when (in your time zone,
  daylight saving included, "every Tuesday" as a repeating event), where, who
  it is for and which calendar or list, with how sure it was and the words it
  came from. **Nothing is added until someone approves it**; each proposal is
  approved, edited or rejected on its own, in the admin or on the phone ("3
  things from the school flyer"), and every decision is in Activity. It reads
  with Home Assistant's **AI Task**, so it uses the AI your house already set
  up, local or cloud, or with an OpenAI-compatible server of your own; with
  neither, the inbox is a list of things to file by hand. A Kid's phone
  shares and approves a list item, never a calendar event. Originals stay on
  your server, are sent only to the AI you chose (a photo smaller and without
  its GPS position, a PDF as its words), and are deleted after 30 days unless
  you change it. docs/help/household-inbox.md has the setup.
- **Chores the house knows about (#145):** a chore can be **made by a
  sensor**: the dishwasher reports clean, the washer finishes, the trash
  calendar turns on, and the chore appears for whoever's turn it is, due two
  hours later (or the next morning), never twice while one is open. Household
  → Chores finds the likely appliances by name and fills in the state that
  means finished. Chores can **take turns** round two or more people.
  **Finishing chores unlocks**: when all of a person's chores and routines for
  the day are done, a switch or helper turns on (screen time, the TV, a
  console's plug), and off again at a set time; never a lock, the alarm or a
  garage door. **Away means up for grabs**: an away person's pressing chores
  are offered to whoever is home, and whoever does one gets the points.
  **Pets** are part of the household: each has a row on the chart that says
  "Fed at 7:12 AM by Sam", and a second feeding within two hours asks first.
  New events for automations: `homeframe_chore_created`,
  `homeframe_chores_unlocked`, `homeframe_pet_fed`. See the help article
  "Chores the house knows about".
- **Family calendar: repeating events, school feeds, filters, all-day band and
  meals (#129):** a new event can **repeat** daily, weekly on chosen days,
  monthly (on the date, or "the second Tuesday", or the last one) or yearly,
  every 1 to 99 of them, ending never, on a date or after a number of times.
  A repeating event says how it repeats in plain words, and is changed as
  **This event** or **This and following**, or deleted as one, this and
  following, or every one, on calendars Home Assistant can change that way
  (its Local Calendar and Google). Repeats keep their wall time across clock
  changes. A **school or team calendar** added by link can be **Its own**:
  shown in its own name and color in the legend instead of under Family, and
  a feed that could not be read says how old what it shows is. **Tap a name in
  the legend to show only that person**; tap others to add them, and
  **Everyone** brings everyone back. The choice is now remembered by each
  screen, through the night and a restart. **All-day events** are a band at
  the top of each day in the list, side by side and a month's day, and an
  all-day event of several days is on each of them on the calendar tile too,
  and the glance says "Today: Pajama day" for one instead of "at 12 AM".
  The **day's dinner** (from Mealie's meal plan) is shown under each day in the
  list and side by side, where the board offers Meals. A person can keep a
  **shift rotation** (People → the person → **Shift rotation**: "4 on, 4 off",
  "2 days, 2 nights, 4 off"), shown as a light band in their column side by
  side and a line under each day of the list.
- **Who can do what, rooms per person, temporary access and unknown voices
  (#126):** Rooms & people → Permissions now opens with **Who can do what**,
  every person and screen against rooms and lights, heating and cooling,
  cameras, locks and the garage, the alarm, music, the calendar and admin, as
  the server decides it, in plain words, with unsaved changes previewed. A
  person can have **their own rooms** ("Mia: her bedroom"), allowed on their
  phone and by voice wherever Homeframe knows it's them; a Kid or Guest
  screen's own rule still wins. **Temporary access** gives a person or a screen
  something until a time ("the sitter can use the front door until 9:00 PM"):
  it ends by itself, can be ended early, and each grant, early end and expiry
  is in Activity. A lock, the alarm or a garage door is never ticked for you,
  needs an explicit confirmation, lasts at most 7 days, and is never given to
  a Kid, a TV or the visitors, nor used by voice. An Adult tablet can hold
  **unknown voices** to the Kid or Guest profile when the house has voice ID
  (off unless chosen). docs/PERMISSIONS.md has the rules.
- **The phone app adds things in two taps (#127):** someone's own Homeframe
  app has **Quick add** (the **+** on the board, or long-press the app icon for
  **Add to list**, **Add event** and **Add meal**): a list item goes to the
  shopping list, an event to today on your own calendar, a meal to tonight's
  dinner, each a tap to change. **Share to Homeframe** in any app's share sheet
  sends a photo or a PDF to the new **household inbox** (it waits on the
  admin's Home for someone to open and mark done), or shows a photo on a
  chosen screen now, for a minute or until dismissed. Two new home-screen
  widgets: **Your chores** (today's, ticked from the widget) and **Household**
  (who's home, any door, window or garage open, your next event). Anything
  added with no connection waits on the phone and is sent when it's back, once
  only, so the wall and the phone show the same. A Kid's phone follows the
  Kid profile: it adds to lists but not to calendars, and isn't told what's
  open.
- **Device health (#123):** **Screens → Device health** shows every screen on
  one page, trouble first, under a summary line ("8 screens, 1 needs
  attention."): its status in words, when it was last seen, its board and
  whether it's actually drawing, its app or agent version and when it last
  updated, its Wi-Fi signal, battery, temperature, storage left and how long
  it has been running (where it reports them), its last problem and its
  restarts this week. **Diagnose** checks a screen there and then (can
  Homeframe reach it, is it drawing, does its board load, is Home Assistant
  connected, is there room on it, is an update waiting) and says what it
  found in plain words with what to do. Beside it: **Restart** (a Pi's
  browser, the tablet app over the network, a TV's app), **Refresh**,
  **Update** and **Report a problem**. Raspberry Pi screens, the tablet app
  and the TV app now report their Wi-Fi signal, temperature (Pi and TV),
  storage left (tablet and TV) and uptime. The TVs' morning check-in moved
  under it. The Raspberry Pi screen software is now 0.6.0: Restart needs it,
  and a Pi on an older version says **Update this screen first** (update it
  under Settings → System → Raspberry Pi screens, or from Device health).
  [Help](docs/help/device-health.md).
- **Screens keep working when the server or the network drops (#134):** a
  wall or Pi screen now rings its alarms at their time even with the Homeframe
  server away, from the last alarms it heard (also after its browser
  restarts), and sends the Snooze or Dismiss once the server is back. A Pi that
  starts while the server is away shows its own offline page (the time, the
  next alarm, which it rings, and "Reconnecting to Homeframe…") instead of the
  browser's error page, and goes to its board as soon as the server answers.
  The tablet app's offline screen shows the time and its next alarm, retries
  at once when the Wi-Fi comes back, and reloads a page that stopped drawing.
  Pis and tablets report how often they restarted themselves, and why; the
  admin shows it under the screen's health. An e-ink display that has not
  checked in is marked overdue. What each screen does offline:
  docs/OFFLINE.md.
- **Integrations page (#132):** Settings → **Integrations** lists every service
  Homeframe connects to (Home Assistant, Immich, Music Assistant, Plex,
  Frigate, Seerr, Mealie, Google and Microsoft calendars, calendar links, the
  weather, shared albums and the MQTT broker). Each says whether it is working
  and since when, what is wrong in plain words ("Immich rejected the API key",
  "Plex didn't answer at 192.0.2.10:32400") with **Fix it**, the version it
  reports and whether Homeframe is tested with it, and what it powers ("Photos
  on 3 screens", "Music in 4 rooms", "Doorbell camera"). **Test** asks it now.
  When something the screens rely on is broken, **Home** shows a banner. The
  tested versions live in `backend/homeframe/integrations/tested.yaml`, which
  CI checks against the code (docs/INTEGRATIONS.md).
- **The phone app's Settings are one tap from the board (#127):** on someone's
  own Homeframe app, the board's **⋮** menu ends with **App settings**, which
  opens the app's Settings; before, the only way in was a long press on the
  app icon. Settings has a bar at the top with a back arrow that returns to
  the board (the phone's back gesture still does too). A room's screen never
  shows the entry: its way out stays the hidden exit and its PIN.
- **Phone notifications only when away:** People → the person → Phone
  notifications has **Send to the phone**: **Always**, **Only when away** or
  **Only for urgent**. Only when away (the default for a new setup) sends a
  message to the Home Assistant app or ntfy only while the person is not home;
  at home, the room's screen shows it alone. A message sent to their phone on
  purpose (**Their phone** or **Both**) always goes. People who already had
  notifications set up keep **Always**.
- **The tablet says when its voice is limited (#109, first part):** on a Kid or
  Guest screen whose voice runs through Homeframe's scoped assistant, the voice
  pill wears a small **Voice: kid-safe** or **Voice: guest** tag while it
  listens and answers, and the app's PIN menu says the same at the top. While
  Home Assistant does not route that tablet through the scoped assistant yet,
  the PIN menu says **Voice is off until it's set up** (and says so when the
  profile's voice is off or a guest's stay has ended). Never a banner on the
  room's screen.
- **Scan a code on large screens (#110):** the QR scanner's camera picture is
  no longer stretched or sideways where Android 16 ignores the orientation
  lock (tablets, foldables): it is turned with the screen and keeps its aspect
  ratio, cropped at the edges.

- **Fixed: Kid and Guest tablets' voice on Home Assistant 2026.12 (#120):**
  Home Assistant 2026.12 renamed the built-in agent's recognizer
  (`async_recognize_intents`, which can return more than one reading of a
  sentence), so the scoped voice agent found nothing to check and answered
  every request with "I can't check that right now" (nothing ran). It now uses
  the new recognizer, and the old one on earlier releases, and asks Homeframe
  about every reading Home Assistant might act on: a request runs only when all
  of them are allowed.
- **Arrange mode (#121):** a board's tiles can now be arranged by hand under
  Boards → a board → **Arrange tiles**. Drag a tile by its handle to reorder
  it (or use the arrow keys on the handle, or its Move up and Move down
  buttons), size it small, medium or large, pin it so it leads on every screen
  (and in a phone's Quick tiles), hide it, and show it only at some hours,
  when someone is home or in the room, or when an entity is in a state. The
  preview beside it is the real board at the shape you pick (this screen, an
  upright tablet, a TV or a phone) and changes as you do. Undo, redo, save,
  publish and History work as for any other change; **Restore to generated**
  undoes the arrangement and **Duplicate board** makes an unpublished copy.
  The arrangement is stored beside the room's generated tiles, so changing the
  room's tiles or bringing a starter board up to date keeps it, and a board
  without one looks exactly as before. Rules decide the same way on the walls
  and in the e-ink pictures, show a tile at once and hide it only after a
  minute, and keep a tile as it was while Home Assistant cannot say. Still a
  flow, not a free grid: every screen fits the tiles to its glass. See
  [Arranging a board](docs/help/arranging-boards.md) and
  [Boards](docs/BOARDS.md).

- **A guest arrives, morning, and a page for it all (#142):** **Settings → On
  its own** in the admin shows and switches every moment, names the doorbells
  and their cameras, and says what it left to your Home Assistant
  automations, with **Take it back**. A Guest screen's menu has the guests'
  Wi-Fi as a card with a code to join (kept in the encrypted secret store),
  and the guest room's lights can come on in the evening. In the morning a
  bedroom's screen wakes when you get up or at your usual time, alarm or not,
  the kitchen shows everyone's brief, and, if you turn it on, the lights follow
  you to the kitchen while it is dark, leaving any room your own automations
  light. A Guest screen no longer shows the doorbell's camera or calls the
  household to dinner (they were checked against the wrong screen key).
- **What Homeframe does on its own (#142):** two moments that need no
  automation. **The doorbell rings:** Homeframe finds Home Assistant's
  doorbell and the camera beside it by itself; a press puts the door's camera
  on the screens of every room someone is awake in, with a ding-dong, opens it
  picture-in-picture on the TVs over what is playing, and sends "Someone is at
  the front door." to the phones of whoever is out, while a room asleep stays
  quiet and a Guest screen gets the words without the camera. A house whose
  own automation already does it keeps its own, and Homeframe remembers to
  leave it. **Dinner's ready:** one tap in any screen's menu tells everyone at
  home where they are (the screen of their room, else their phone), clears for
  each once seen, and goes by itself after an hour. Both are on by default and
  switched under `PUT /api/moments/settings` ([MOMENTS.md](docs/MOMENTS.md)).
- **A camera opens without stalling the page (#114):** the first open of a
  live camera on a phone ran one long main-thread task (400–700 ms under the
  crawl's load). A CDP trace showed no decoder, WebRTC or import in it: a new
  sheet's first look at its animations styled and laid out the whole page in
  the tap's task, the phone's scroll lock read the scroll position there too,
  and the camera widget was built there. The look now waits for the frame that
  draws the sheet, the phone keeps its scroll position from scroll events, and
  the camera sheet rises on its poster with the live picture built a frame
  later. With the CPU slowed 4x, the tap's own work went from about 55 ms to
  20 ms and its longest task from about 80 ms to 50 ms (about 200 ms to 85 ms
  on a busy host).
- **Faster start (#75):** the camera player, the generic detail screen (with
  its controls and history graph) and the calendar's event editor load on
  demand, fetched ahead in idle time after the first paint, so the first tap
  still finds them ready. The start-up bundle is 7.7 KB smaller gzipped
  (227.2 to 219.5 KB of JavaScript), and its budget is now 292 KB instead of
  300 KB.

- **Fixed:** a phone paired as someone's personal app no longer shows in
  Screens as a "Tablet" that "Needs attention" because "the Homeframe service
  on the tablet has stopped". It is called a Phone (a personal tablet stays a
  Tablet), reads "Checks in from Sam's phone" while its app has checked in
  within the last 45 minutes, and "Asleep, last checked in 9:40" after that,
  never an alert: a personal app has no always-on room service, and a phone off
  the network is resting, not broken.
- **The phone app updates itself (#111):** the Homeframe app as someone's
  personal app (a phone, or any device the server has no ADB to) asks the
  server every few hours for a newer build, says so once with a quiet
  notification, and shows **Update available** under **App updates** in its
  Settings. **Install update** downloads it with the app's own key, checks its
  SHA-256 and that it is signed with the same key as the installed app, and
  hands it to Android's package installer, which asks the person to confirm
  (and, the first time, to allow installs from Homeframe). A room's tablet is
  still updated by the server over ADB and never asks. The Google Play build
  has none of this and no install permission: Play updates it. **Add a
  screen** has a new **Download the app** link and QR code for a first
  install, open without a sign-in on the house's own network.
- **Frames: video clips, leaving people out, date order (#83):** a Frame and
  a screensaver can **Include videos** (off by default): the short clips (up
  to 30 seconds) in their Immich albums play muted among the photos, from
  Immich's transcoded playback copy, never the original, and the Frame moves on
  when a clip ends. Screens too slow for video (the low tier, 1 GB of memory or
  less, saving data, reduced motion) show only the photos. **Leave these
  people out** picks Immich people whose photos and clips never show there,
  through Immich's person search; if Immich cannot say, no Immich photos show
  rather than unchecked ones. A screensaver's choice applies to the TVs
  resting on it too. **Order** gains newest first and oldest first, by when
  each photo was taken.
- **Family calendar: a month of bars, and shared events once (#81):** the
  full calendar has a **Month** view next to List and Side by side, with one
  calendar too. Each event is a bar in its person's color, an event of
  several days is one bar across them (and carries on into the next week),
  and an event people share is one bar with each of their colors and
  initials. A day is the touch target: a tap opens all of it, and a day with
  more than fits says "+2". The arrows step through months. In the list, on
  e-ink displays and in the glance's next events, an event on several
  people's calendars is one row naming everyone, not one row per calendar.
  A calendar tile's month view draws the same bars instead of dots.
- **Approved scenes and scripts for Kid and Guest (#65):** an admin can list
  the scenes and scripts a Kid or Guest profile may run ("Movie night",
  "Bedtime lights"), one list per profile for its screens' taps and its scoped
  voice (a list saved under Voice before moves there). Homeframe reads each one
  in Home Assistant, through the scripts, scenes and automations it runs in
  turn, and refuses it while anything it does touches a lock, the alarm, a
  garage door, a gate or a door, or when it can't read it (a template, a
  blueprint). It checks when the list is saved (approving a script that
  unlocks a door is refused, with why) and again whenever Home Assistant
  reloads its scripts, scenes or automations or its registries change. The
  Permissions page says under each one whether it is allowed, and why not.
- **The TV app draws only what a Kid or Guest TV may use (#66):** as the wall
  screens are served their boards, a Kid or Guest TV is sent its config without
  the quick controls and one-press buttons its profile could never use (no
  "Lock up", no button for a scene nobody approved), its alert chips without
  the buttons it may not press ("Lock it"), and `access` saying the rest: locks,
  the alarm and the garage as status only, and the lights, heating and speakers
  it may not switch drawn without their controls. Saving a TV's profile sends it
  its config at once.
- **Fixed: a Kid or Guest TV always goes through the server (#113):** a TV
  set to reach Home Assistant "direct" used its own token, so its calls skipped
  the profile check. A TV whose profile restricts anything (Kid, Guest, Simple)
  is now always sent the server connection whatever its setting says, is handed
  no Home Assistant token when paired or installed, erases one it holds, and no
  longer falls back to direct when the server is away. Changing a TV's profile
  sends it the change at once, and a refused call on the TV shows its words on
  screen ("Ask an adult").
- **A tablet as a speaker (#85):** a screen's new Speaker section has "Use as
  a speaker" (off by default). The tablet then becomes a Music Assistant player
  that plays in sync with the house's other speakers (Sendspin, Music
  Assistant's own protocol: the app is a Sendspin client with Noise encryption,
  approved as a guest, PCM, kept within a millisecond of the server's clock),
  and Home Assistant gets a media player for announcements, chimes and links
  (the tablet's ESPHome device, run for its media player alone when the voice
  assistant is off). The music gets quieter while the voice assistant listens
  or speaks and during an announcement, and goes silent during an intercom call
  or an alarm. Music Assistant finds the tablet at its own address, or the one
  set on the screen. AirPlay reaches it through Music Assistant's AirPlay
  Receiver plugin.
- **Messages by voice (#70):** "tell Sam dinner's ready", "let Sam know the
  package is here", "remind Sam to take out the trash", "tell Sam on their
  phone I'm running late" and "tell everyone dinner's ready" send a message
  through the same delivery as the admin's (the screen in their room with its
  chime, else their phone; quiet hours; private by default), noted as from the
  speaker when known, else the room, and answered aloud ("Okay, I'll tell
  Sam."). Names are matched against the household, close spellings included.
  The integration ships `sentences/en/homeframe_messages.yaml` and a
  `HomeframeSendMessage` intent; Kid and Guest tablets' scoped assistant hears
  messages itself. A new **Messages to the household** voice category is on
  for Kid and off for Guest until ticked, and never reaches a room.
  `homeframe.notify_person` takes `sender`, `satellite` and `dry_run` (and
  `person: everyone`) for a house's own voice assistant, and the integration
  API has `voice/message`.
- **Scoped voice on Kid and Guest tablets (#68):** a Kid or Guest tablet keeps
  its wake word instead of having its voice assistant turned off. Its voice goes
  through the Homeframe integration's new scoped agent in Home Assistant, which
  asks Homeframe before anything runs: by default lights in the tablet's room,
  timers, weather, the time and adding a song to the queue, and never locks,
  the alarm, garage doors, doors, announcements or requests. A refusal is
  answered calmly ("That needs a grown-up", "That's not available on this
  screen") and written in the audit trail. Each profile has a Voice section
  under Permissions (categories, listed scenes, voice off), and an optional
  "a grown-up's voice gets full access" for Kid with the house's voice ID. The
  integration makes the "Homeframe scoped voice" Assist pipeline and
  points those tablets at it; until it has, their voice stays off.
- **Pairing finds the server and the device across networks (#108):** the
  Homeframe app and the TV app, when nothing announces itself (a phone on
  another VLAN than the server), now try the server they were last paired to,
  `homeframe.local`, `homeframe` and `homeframe.<the network's domain>`; the
  tablet app can also **Scan a code**, a QR code on the admin's Add a screen
  with the server's address and a one-time invite (the camera is asked for
  only then, during setup). When nothing answers, the app says to type the
  admin's address or scan that code. In the admin, **Found on your network**
  lists the app, TV app or browser waiting with a code within a couple of
  seconds ("Homeframe app on moto g play - 2024 · code XKN-KF6 · Set it up"),
  where before it listed only what the network look found and never a phone;
  someone's own app is named "Sam's phone" (or tablet) as soon as Sam is
  chosen.

- **Messages can go to a person's phone:** a message to a person now says where
  it goes: where they are (as before), only their phone, or both their room
  and their phone at once. Choose it in Household → Send a message (Where),
  with `deliver` in the API and `homeframe.notify_person`, or set each person's
  default under People. A message for their phone never shows on a room's
  screen, and Got it anywhere still clears it everywhere.
- **Instant phone notifications for messages:** under People → the person →
  Phone notifications, link the Home Assistant app's notify service (suggested
  from their device tracker) or an ntfy topic (with an optional access token,
  kept encrypted), or both. A message for their phone arrives at once with a
  Got it button; tapping it opens their Homeframe app or board and marks it
  seen. No Firebase.
- **The phone app checks sooner and works away from home:** after you use it,
  the personal app checks for messages every minute or so for a while, then
  falls back to its 15-minute check. Away from home it reaches Homeframe
  through the house's public address and switches back to the home network on
  its own. Tapping a message's notification marks it seen.
- **Messages chime:** a soft chime when a message arrives on a room's screen
  (the screen itself, the TV, or the room's voice speaker); urgent ones repeat
  once after 30 s. Off per message (Silent), per screen, or for the house.
- **Requests need an adult on Kid screens (#103):** a Kid screen's media tile
  no longer requests movies and shows from Seerr; it says "Ask an adult" (a
  Guest screen: "Not available on this screen"), as the TVs already did, and
  the refusal is in Settings → Activity. By voice, a request from a satellite
  whose room has a Kid or Guest screen is refused too; Home Assistant's voice
  intent now says which satellite heard it, and `homeframe.request_media` and
  the automation API take an optional `satellite`. A request from an unknown
  voice elsewhere is unchanged.
- **A TV follows its screen's language (#95):** a TV's page has the same
  **Language on this screen** row as the walls, and the TV app takes its own
  language, else the house's, as the app's language (Android's per-app
  language on Android 13+, and on the Shields too): Arabic mirrors the screens
  and the remote's Left and Right with them. Dates and times on the TV use the
  language's own formats instead of US ones everywhere ("Thursday 3 December",
  a 24-hour clock in British English), and Homeframe's own weather reads in
  the TV's units when the house leaves units to the language.
- **Weather units follow a screen's language (#95):** when the house leaves
  units to the language, Homeframe's own weather now reads in each screen's
  units: a screen or e-ink display in British English in a US house shows °C
  and km/h. A unit chosen for the house or the weather's place still wins. The
  e-ink preview for a display not added yet has a Language choice
  (`/api/eink/preview.png?locale=`).
- **TVs no longer look "playing" on their home screen (#107):** Home
  Assistant's Android TV integration could show a TV as playing or paused,
  flipping every few minutes, while Homeframe's home screen or photos were on
  it in an empty room, which fooled automations that ask "is the TV playing?".
  The TV app now tells Android it is playing only while it plays something you
  chose (music mode, a camera with its sound on) and idle otherwise. The
  morning screen's muted background clip no longer opens any sound output.
- **A Guest TV shows only the music it can use (#106):** a TV with the Guest
  profile (or set to Queue only) now shows what is playing, the queue and "Add
  songs", like the wall screens. It no longer shows play/pause, skip, shuffle,
  repeat, volume, rooms, speakers or End, and its remote's media and volume
  keys stay the TV's own. Changing a TV's profile reaches the TV at once.
- **Guest music (#67):** a new **Queue only** music setting lets guests see
  what is playing and the queue and add songs, and nothing else: no skipping,
  pausing, seeking, volume, choosing rooms, or removing and reordering. The
  server refuses those, and guests' screens don't show them. The Guest profile
  has it by default, and any screen or person can be set to it (an Adult
  screen at a party, for example). Guests add to the end of the queue, or next
  if you allow it on that screen, and are told where their song landed
  ("Added · 3rd in line"). Each room holds at most 3 guest songs at once (you
  can change the number). Optionally, your own screens show who added each
  guest song.
- **Titles over photos on light themes (#100):** recipe card titles, the
  recipe and meal headers, camera names in the Cameras sheet and on the phone,
  and the play glyph on music covers were dark text on a dark photo shade under
  light themes. They now use a new theme color, "Text on photos": light in
  every theme with a soft shadow, and checked at 4.5:1 or better over both
  bright and dark photos. The shade under recipe and meal titles is now dark
  enough behind every line of the title, not just the bottom one.
- **Turning a screen on at night holds (#104):** a Frame or any screen that
  sleeps at night no longer goes dark again a few seconds after someone turns
  it on from Home Assistant's screen switch or the admin. The "on" holds for an
  hour or until the night ends, whichever comes first. The screen's page in the
  admin has a new **Screen now** row with Turn on and Turn off, and shows the
  hold as "On until 1:30 AM · End now". The Home Assistant screen switch has
  `held` and `held_until` attributes. A manual "off" during the day already
  held until the next scheduled change, and still does.
- **A flapping sleep signal no longer wakes screens at night (#105):** inside
  the night window, a screen that follows a sleep entity now counts "somebody
  got up" only after the entity read asleep that night and then held an up
  state for 5 minutes (set per screen under "Up for at least"). A sleep state
  flipping between awake and watching all night no longer lights the room. A
  Frame can follow its own sleep signal instead of the house's, and the
  screen's page in the admin says why a screen woke at night ("Woke at
  3:00 AM: sleep state went awake").
- **Alarm follow-ups (#97):** a snooze pressed on the board while the server
  is away now survives a page reload (kept in the page's offline store, and
  still sent when the server is back). While it runs, the bedside face says
  "Snoozed until 6:39" instead of "No alarm". A dismiss pressed on the tablet's
  own ring screen while offline no longer rings the board for a second on
  reconnect before the queued dismiss lands.
- **The app as your personal app (#90):** the Android app now asks on its
  first screen how the device will be used: **as a screen for a room** (the
  wall screen it always was) or **as my personal app**. A phone offers the
  personal app first. The personal app pairs to a person instead of a room and
  is listed under them in Accounts. It shows their own board (home or away)
  with their events today and their chores, opens when they want it, and has
  no kiosk lock, always-on screen, wake word, camera or microphone. Messages to
  them show as Android notifications (checked about every 15 minutes while
  closed, no Google services), a home-screen widget shows their next event,
  and a quick-settings tile runs a scene or script they choose (never a lock,
  the garage or the alarm). Switch between the two from the app's settings or
  the screen's **Used as** in the admin, without pairing again. Also: a phone
  showing a room's board scrolls back to the clock when it rests, and on its
  side the now-playing popup no longer covers the status row
  (docs/help/phone-app.md, docs/TABLET-APP.md "Phone mode").
- **Request from the TV's Search and by voice (#102):** with Seerr (Overseerr,
  Jellyseerr) connected, a TV's Search has a third section, "Not in your
  library · Request it": Seerr's results not in Plex, with poster, year, movie
  or show and status; OK asks "Request *title*?" (for a show, all seasons or
  one) and the tile then says "Requested ✓". Kid and Guest TVs can look but not
  request. Home Assistant gets `homeframe.request_media` and a voice intent
  ("request Dune Part Two", "download the new season of Severance") that
  requests only a clear match and otherwise asks which one ("the Up series" no
  longer means Pixar's Up). On a TV whose default keyboard is Google TV's
  phone-keyboard bridge, Search now shows its own D-pad keyboard instead of
  only "use your phone", and the admin's TV page offers "Use the on-screen
  keyboard" to set Gboard back (docs/help/overseerr.md).
- **Store builds, before the Play test (#88):** the TV explains "Display over
  other apps" (what alerts over other apps need, and what works without it)
  once after pairing and under Settings → Alerts over other apps, with a
  button to the TV's own page, or says plainly when the TV has none. Both apps'
  connection notification now shows in the TV's notification panel and the
  phone or tablet shade ("Homeframe is connected to your home"). The demo
  house has made-up meals and recipes, reads the weather in °F and mph on a
  US screen, and the TV's Lights button says what it just did.
- **Turn a screen from the admin:** every screen's page has a Rotation row:
  0°, 90°, 180° or 270°, and Flip to mirror it, with a small preview of which
  way up the picture ends. A Pi turns its own display at once, keeps it through
  restarts, sleep and wake and a monitor switched off and on, and turns touch
  with it, so taps land under the finger; no SSH or reinstall. The tablet app
  offers Android's orientations (Android has no mirror). A plain browser
  screen or another kiosk app turns its page in the browser instead, labeled as
  a fallback with its limits. The Pi guide asks for Flip too. A Pi installed
  before keeps its turn until one is picked; reinstalling its agent makes touch
  follow (docs/help/screen-rotation.md, docs/PI-SETUP.md).
- **Tablet alarms with no server (#86, #87):** with the server or the network
  down, the tablet now rings right at the alarm time instead of about 20
  seconds late. Snooze and Dismiss work on the tablet and on the board while
  offline, and the server is told later. A late snooze counts from when it was
  pressed. A one-minute snooze taken offline now rings again. When the board
  rings, the tablet turns its screen on, and the ring screen shows the time now
  instead of the minute the alarm first rang. On the Play build, if Android
  doesn't allow exact alarms, the access screen says so first and offers the
  setting, and the alarm still rings on the minute. The access screen's "Home
  screen" check now asks Android's home role. Before, it always showed
  "Allowed" on Android 11 and later (docs/TABLET-APP.md, "Alarms").
- **A room's board on a phone:** the tablet app on a phone (or a board opened
  in a phone's browser) now has a layout of its own instead of a squeezed wall:
  tile names wrap to two lines and end in "…" rather than being cut mid-word,
  the board scrolls with a fade and an arrow at the bottom when there is more,
  the gesture bar and notch are kept clear, and on its side the clock sits on
  the left with the tiles on the right. Walls and tablets are unchanged (#89).
- **Photos that fit the screen (#83):** Frames and screensavers have a new
  **Fit to this screen** setting: show every photo, prefer the photos whose
  shape and size suit the screen (the default for new Frames), or only those.
  A portrait Frame then shows portrait photos edge to edge instead of
  landscapes over a blurred fill. Each photo's shape comes from Immich (turned
  upright for photos taken sideways) or from the file, and the screens get it
  with their photo list, so they no longer load a photo to learn its shape. On
  a Frame's page, **Best for this screen** shows the photos that fit best, says
  how many fit ("312 of 1,840 photos fit this screen"), can look through the
  whole Immich library, and adds a photo to an album in one tap
  (docs/help/frames.md, "Photos that fit the screen").
## [0.2.0]

Frames, messages for people, the automation API and AI assistants, a family
calendar, Arabic and right-to-left layouts, more weather services, calendars by
signing in, adopting screens that already run a kiosk app, and a TV morning
screen that never fails silently.

- **A language per screen:** each screen's page has "Language on this screen":
  the house's by default, or any language Homeframe speaks (with how much of
  it is translated, and Arabic's own digits), so a guest room or a
  grandparent's bedside can speak another language than the kitchen. It
  changes on the screen at once, without a reload, right to left included.
  E-ink displays have the same choice; a signed-in person's own language
  still wins on their phone. TVs keep following Android's language.
- **Frames (beta):** a screen with nothing to touch (an old monitor, a TV, a
  lobby display) can be a Frame: your photos full screen with a fade, a slow
  pan, a slide, a blur, a stack or shuffle, never black bars (a blurred fill or
  a smart crop), shuffled into a new order every round, two portraits side by
  side on a landscape screen, and an optional corner with the time, date, weather, next
  event and a caption whose colors follow each photo. Night, dim, an empty room
  and brightness are set per Frame; Home Assistant gets Next, Previous, Paused
  and Album. Pair any browser as a Frame by its code (docs/help/frames.md).
- **Immich favorites and people:** Pictures can follow your Immich favorites,
  or every photo of one person, as an album any screen shows.
- **A desktop Pi made a screen only:** the Pi guide can turn off a desktop that
  starts at boot (kept, and can be turned back on with
  `sudo hadash-restore-desktop`) and install Homeframe's own kiosk, as on a
  new Pi.
- **Fixed:** the Home Assistant app no longer stops when another app (such as
  Music Assistant) already uses its port; it picks a free one and says which
  (#79).
- **The morning screen over a video left on overnight:** if a video is still
  playing at the morning screen's time and nobody has touched the remote for
  half an hour, the TV pauses it and shows the brief. If someone is watching,
  it waits as before. Each TV now answers every command, and the server logs
  whether it was shown, held or failed. When a screen doesn't come up, the
  server asks again and then brings it up over ADB, so it never fails silently
  (docs/ADD-A-TV.md, "When something else is on the TV").
- **Kiosk Satellite screens:** a tablet running Kiosk Satellite joins the
  Screens page as it is (Screens → Add a screen → Another screen app). It is
  found in Home Assistant as its ESPHome device, and by the network sweep on
  its remote admin's port. Homeframe turns its screen off and on, sets
  brightness and wakes it through its Home Assistant entities, and sends it
  the screen's board through its remote admin when you give the admin
  password (or shows how to set the board by hand without it). Its voice
  assistant and speaker stay Kiosk Satellite's, and the screen's page says so
  (docs/help/kiosk-satellite.md) (#84).
- **Screens that already run a kiosk app:** a tablet or Pi running FreeKiosk,
  Panel Assistant, TouchKio, WallPanel or Fully Kiosk joins the Screens page as
  it is (Screens → Add a screen → Another screen app). FreeKiosk, TouchKio and WallPanel
  on the house's MQTT broker, and Panel Assistant panels in Home Assistant, are
  found by themselves. Homeframe sends the app the screen's page, which pairs
  it, and runs its screen on the same schedules, presence wake and Home
  Assistant controls as every other; what an app cannot do is said before it
  is added. Pairing the Homeframe app onto the screen later keeps its room,
  board and schedule (docs/ADOPT-KIOSKS.md).
- **A family calendar:** the calendar shows a legend with each person's color
  and name, **Side by side** shows one column per person for today and
  tomorrow, and a tap on a name hides or shows that person's events on that
  screen until it next rests. A board can start with some calendars hidden
  (Boards → This room → Calendars hidden at first). Uses the calendars and
  colors set under People (docs/help/calendars.md).
- **Kid, guest and simple screens:** give a screen or a person a profile under
  Rooms & people → Permissions. Kid: lights, switches, fans, blinds, TV and music
  (in the hours you set), no settings, nothing deleted. Guest: the room the
  screen is in, its lights, heating and fans, no cameras, ending on a date.
  Simple: the Clear theme, the largest text, the essentials. Locks, the alarm,
  garage doors and doors are never controllable from Kid or Guest, and no option
  changes that; a Kid or Guest tablet's voice assistant is off too, since
  Assist would act past the profile. The server enforces every profile, whatever a screen sends; a
  screen says "Ask an adult" or "Not available on this screen" rather than an
  error; Preview as shows a board as a kid or a guest would see it; refusals are
  in Activity. Every screen and person stays Adult, as before, until you choose
  (docs/PERMISSIONS.md).
- **Automation API, webhooks and AI assistants:** scripts, Node-RED, other hubs
  and webhooks can show messages, message a person, switch screens to a board,
  raise alerts, keep the lists, leave notes and start timers without Home
  Assistant, with API keys made under Settings → API and assistants, each
  holding only the scopes ticked for it. AI assistants that speak MCP (Claude,
  ChatGPT and others) connect to the same actions; they are off until turned on
  in Features. Locks, garage doors and alarms are never reachable this way,
  deleting needs a scope no key has by default, and every change is in the audit
  trail and in Activity. Home Assistant's integration runs the same actions, now
  audited too; an alert's buttons that would touch a lock, a garage door or an
  alarm are dropped (docs/AUTOMATION-API.md).
- **Messages for people, not devices:** send "the package is here" to Sam, or
  to the kitchen, and Homeframe shows it on the screens in the room Sam is in,
  else on Sam's phone, else waits until Sam is home. Quiet at night unless
  urgent, private on shared screens ("Message for Sam" until tapped), and gone
  from every screen once seen on one. From Household → Send a message, the
  `homeframe.notify_person` action, or the integration API; the last ones are
  under Settings → Activity (docs/MESSAGES.md).
- **Chores every few weeks:** a chore or routine on some days can now repeat
  every other week, or every 3 or 4 weeks, counted from the week you pick
  (bin day, changing the sheets). Chores → the chore → Repeats.
- **Back to the home board after a quiet spell:** a screen nobody has touched
  for 2 minutes closes the page, sheet or camera somebody left open and goes
  back to the top of its board. A call, a running timer, a camera popup, a
  playing video or the on-screen keyboard holds it off. Change the time, or
  turn it off, under Screens → the screen → Go back home. A person's own phone
  stays where they left it. Recipes and cooking and music mode stay open
  through it unless you untick them under "Stay open while showing", per
  screen or for the whole house; cameras, the calendar, lists, music and
  timers can be added.
- **One type system per theme:** code in a note or a message now draws in the
  theme's own text face (or its mono face, for Instrument and Mono), not a
  third face, so every surface of a theme uses only its display and text faces.
- **Reload one screen:** a screen's menu in the admin has **Reload page**, for
  a screen that looks stuck or out of date, without restarting it.
- **More weather services without Home Assistant:** Settings → Calendars &
  weather → Weather → **Forecast from** chooses the US National Weather
  Service, MET Norway (yr), Germany's DWD (through Bright Sky), or
  OpenWeatherMap with your own key, instead of Open-Meteo. Same tiles, same
  units. When the chosen service does not answer, Open-Meteo stands in and the
  admin says why (docs/help/weather-providers.md).
- **Calendars by signing in:** Google and Microsoft 365 calendars, read-only,
  without finding a secret link. The admin shows a code, you sign in on your
  phone, and you pick calendars from the account's list. You bring your own
  sign-in app (the help has the steps for both); the sign-in is stored
  encrypted on the server, and Disconnect forgets it (and ends it at Google)
  (docs/help/calendar-sign-in.md).
- **Arabic, right to left:** Arabic can be chosen for the house (Design → Look →
  Language and units) or for a person (Account → Your language), and every
  screen, the admin, the e-ink faces and the TV and tablet apps are laid out
  right to left for it: mirrored rows, start and end, chevrons, sliders and
  swipes, with Noto Sans Arabic behind every theme's font, fetched only when
  Arabic is shown. The screens' greetings, who is home, commutes and notes are
  in Arabic; what is not translated yet is said in English, and the pickers say
  how much is. Dates and numbers follow Intl for the language (Western digits
  for Arabic, or Arabic-Indic ones as a choice of their own). Hebrew, Persian
  and Urdu lay out right to left too once they have a catalog.

## [0.1.0]

The first public release.

- **Arabic screens:** the screens' words (greetings, who is home, commutes, notes
  after a press) are available in Arabic with `?locale=ar`, or on a device set
  to Arabic when the house follows each device's language. The admin, the
  Android apps and a full right-to-left layout are not translated yet.
  A language other than English is fetched only by a screen that says it, and
  a sentence not yet translated is said in English.
- **US English, and British English:** Homeframe's words, docs and dates are
  US English ("color", "Monday, December 1", °F and miles where Homeframe picks
  the unit). Design → Look → Language and units chooses English (US), English
  (UK) or each device's own language, with temperature and distance; a person
  can choose their own under Account (their admin follows a British browser
  until they do). British English is made from the US words, so it never
  falls behind (docs/TRANSLATING.md).
- **Updates in one place:** Settings → System → Updates lists the server, the
  Raspberry Pi screens and every TV and tablet app with its version. The
  add-on links to Home Assistant's update; a Docker install checks GitHub once
  a day (Tell me / Install security fixes / Don't check) and shows the exact
  commands, or installs and rolls back with one tap through the optional,
  signature-checking updater helper (`deploy/compose.release.yml`).
- **Report a problem:** a redacted diagnostic report (names, addresses,
  tokens, entity ids replaced) to preview, download, or attach to a prefilled
  GitHub issue. TV and tablet app crashes are kept on the server and shown in
  Activity. Crash summaries can go to a self-hosted Sentry
  (`HOMEFRAME_CRASH_REPORT_DSN`), off by default.

- **Server** (Docker image for x86-64 and ARM, or the Home Assistant add-on):
  walls, tablets, phones and TVs from one server, set up from the admin at
  `/admin` with a guided setup.
- **Screens:** Raspberry Pi wall panels with the screen agent, any browser,
  the Homeframe tablet app, e-ink displays (TRMNL firmware, ESPHome).
- **Homeframe for TV:** an Android TV home screen, installed and updated by
  the server over the network; the signed APK is attached to the release and
  inside the server image.
- **Home Assistant:** the add-on (runs Homeframe inside Home Assistant OS) and
  the integration (HACS custom repository: devices per screen, services to
  raise alerts, show cameras, announce, leave notes and send the TVs a
  command, each TV's activity as a sensor). Nothing has to be written in
  Home Assistant's YAML; a household's own scripts are optional hooks.
