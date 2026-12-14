# Try Homeframe without installing it

**The quickest way: [the live demo](https://homeframe.github.io/homeframe/demo/)**,
in your browser. It is the real wall, tablet, phone and TV screens and the
real admin, on the made-up house below, with nothing to install: the server is
played by your browser, so nothing you do leaves it (see
[In-browser demo](#in-browser-demo)). To run the real server with the same
house, read on.

The demo is the real Homeframe server with a made-up house: the Rivera family
(Alex, Sam and their kid Jamie) in a five-room home, played by the project's
mock Home Assistant. You need nothing but Docker: no Home Assistant, no
screens, no accounts.

```bash
docker run --rm -p 8080:8080 ghcr.io/homeframe/homeframe-demo
```

Then open **http://localhost:8080**. The demo's **Start here** page has three
buttons, each signing you in: a wall screen, a family member's phone, and the
admin. To sign in yourself (at `/admin`, or `/panel` for a screen):

| User | Password | What it is |
| --- | --- | --- |
| `demo` | `homeframe-demo` | the admin: open `/admin` |
| `sam` | `homeframe-demo` | a family member's phone: open `/panel` on a phone-sized window |

The first start takes about half a minute while the demo house is set up; the
container's log says `demo: ready` when it is done. Stop it with Ctrl+C.
Nothing is kept: every start is a new demo house.

## What is in the demo house

- **Home Assistant** (a mock inside the container, on its loopback): five
  areas (Living Room, Kitchen, Hall, Bedroom, Office) with lights, blinds, a
  thermostat, speakers, a TV, a front-door lock, a garage door, motion and
  presence sensors; a weather forecast, two calendars with events in the
  coming days, and a shopping list. Lights, blinds, locks, speakers and the
  shopping list answer when you use them, the way Home Assistant would.
- **Homeframe**, set up the way the guided setup leaves it: a room for each
  area, a board for each room, every feature switched on (those that need
  something the demo house lacks, like Frigate or Plex, say what is missing)
  but custom tiles, a beta left off as in a new house (`LEFT_OFF` in
  `demo/seed.py`),
  and one of each kind of screen:
  - Kitchen wall and Living room wall: Raspberry Pis whose agents report in;
  - Hall tablet and Office desk: browsers checking in;
  - Den tablet: a tablet that keeps its kiosk app (Fully Kiosk, played by
    `demo/kiosk.py` on the container's loopback);
  - Living room TV: an Android TV whose app checks in (`demo/run.py`);
  - Hall e-ink: an ESPHome display asking for its next picture;
  - Bedside: added but never opened, so it shows "Setting up".
- **A guest:** Grandma Rose is staying for a week with the Guest profile, which
  ends by itself, and the guest Wi-Fi is set, so a Guest screen shows its code.
- **Photos at rest:** a resting screen is a photo frame of the painted
  landscapes the server ships, with Jamie's drawings among them (an album
  marked as a child's drawings, drawn by `demo/drawings.py`): each shown
  whole over its own blurred colors, with "Jamie" and the month under the
  clock.
- **Family:** Jamie is a kid with chores (feed the cat, homework, tidy your
  room), a bedtime routine, a reward that is their goal, a four-day streak and an allowance wallet; the dishwasher finishing puts "Empty
  the dishwasher" on the chart, Sam (away) has a chore up for grabs and is passed over for "Set the table", which goes round by the day, the cat
  has a "fed" row, and finishing everything unlocks screen time; Alex has a morning brief with two
  commutes (the office and the studio, from travel-time sensors); a family
  note ("Swimming bag is by the door") is on every screen, and two countdowns
  (Jamie's birthday, a beach trip).
- **Screens:** the Bedside screen's board is made from the bedside template
  (the night face), and the Hall tablet is on larger text.

What the demo cannot show: real cameras, photos from your library, music from
Music Assistant, and the TV app itself (the TV in the admin is a check-in with
no TV behind it; the TV app has the demo house built in:
[In the apps](#in-the-apps)). The screens in the admin are simulated
check-ins, not real devices.

### Look at a screen

Sign in as `sam` and open **http://localhost:8080/panel**: that is Sam's
phone, showing the living room's board with the demo house's data, and its
buttons work. Make the browser window narrow to see it at phone size, or wide
for a wall screen.

## Build it yourself

From a clone of the repository:

```bash
docker build --target demo -f deploy/Dockerfile -t homeframe-demo .
docker run --rm -p 8080:8080 homeframe-demo
```

The `demo` stage is the server image plus `demo/` (the house, the seeder and
the runner) and the mock Home Assistant from `backend/tests/doubles/`. Its
pieces:

| File | What it does |
| --- | --- |
| `demo/house.py` | The demo house's Home Assistant state, and how it answers service calls |
| `demo/seed.py` | Sets the house up through Homeframe's own API, as a person would; keeps the screens checking in |
| `demo/run.py` | Starts the mock Home Assistant, the server and the seeder (`python -m demo.run`) |
| `backend/homeframe/core/demo.py` | The read-only guard, for a hosted demo |

Settings it reads: `HOMEFRAME_PORT` (default 8080), `HOMEFRAME_DATA_DIR`
(default a fresh directory in the container), and `HOMEFRAME_DEMO_READONLY`
(below).

## A read-only demo

```bash
docker run --rm -p 8080:8080 -e HOMEFRAME_DEMO_READONLY=1 homeframe-demo
```

With `HOMEFRAME_DEMO_READONLY=1`, anyone can sign in and look at everything,
but every change through the admin is refused with "This is a read-only demo,
so changes are switched off." Signing in and out still work, and a screen's
buttons still drive the mock house (they talk to the mock Home Assistant, not
to the admin's API). The demo's own seeder sets the house up with a key made
fresh at each start and never shown.

## Plan: a hosted read-only demo

Not deployed. This is what a public demo would take, for when the project
wants one.

- **Where:** one small container host (1 vCPU, 1 GB RAM is plenty): a
  free-tier or few-dollars-a-month VM, Fly.io, or Google Cloud Run with
  min-instances 1 (the demo keeps state in memory between requests, so a
  scale-to-zero host would reset it mid-visit). Never on a home network, and
  never on the same host as a real Homeframe or Home Assistant.
- **Image:** the released `homeframe-demo:<version>`, pinned, upgraded with
  each release.
- **Read-only:** `HOMEFRAME_DEMO_READONLY=1`. Visitors share one account
  (`demo` / `homeframe-demo`, printed on the landing page or the README), so
  read-only is what stops one visitor changing what the next one sees.
- **Reset:** restart the container every hour (and on every deploy). A
  restart is a new demo house, so whatever the screens' buttons changed in the
  mock house is undone.
- **In front of it:** HTTPS from the host or a reverse proxy, with
  `HOMEFRAME_TRUSTED_PROXY_IPS` set to the proxy so the sign-in rate limit
  sees each visitor's own address. A request rate limit at the proxy (for
  example 10 requests a second per address, bursts of 50) and a body size limit
  of 1 MB.
- **What is not exposed:** the TV port (8520) is not published; only 8080
  behind HTTPS. The mock Home Assistant listens on the container's loopback
  only.
- **Watching it:** an uptime check on `/healthz`; the container's logs are
  enough. There is nothing private in it to protect, but a defaced demo is
  still a bad first impression, so it stays read-only.
- **Cost of abuse:** the worst a visitor can do is toggle the mock house's
  lights until the next reset.

## Screenshots for the README

All taken from the demo house (no real house's data), at 1440×900 for the
admin and at each device's size for screens. Taken with a headless browser
against `docker run … homeframe-demo`; see `docs/images/`.

| File | What it shows |
| --- | --- |
| `docs/images/hero-wall.png` | The living room's wall screen at 1920×1080, woken: clock, weather, today's calendar, the family note, who is home, and the room's lights, blinds, TV and heating |
| `docs/images/admin-home.png` | The admin's Home: everything working, one screen still to set up |
| `docs/images/admin-screens.png` | Screens: two wall Pis, a tablet, a desk browser, one never opened |
| `docs/images/admin-features.png` | Features: what is on, whether it works, and what each one needs |
| `docs/images/phone.png` | Sam's phone (390×844): the same room in a pocket |

To retake them: run the demo, open each page signed in (`demo` for the admin,
`sam` for the phone at `/panel`), and for the wall open the living room
screen's `/panel?token=…` link from Screens → Living room wall, tap once to
wake it, and capture at 1920×1080.

## In-browser demo

The live demo on the docs site (`/demo/`) is the real screens and the real
admin, built from the same source as the server's, over a stand-in server that
runs in the visitor's browser. Nothing is sent anywhere: no server, no Home
Assistant, no network request outside the page.

**Home Assistant: without it** (a switch beside the screens) shows the board a
home with no Home Assistant gets ([STANDALONE.md](STANDALONE.md)): its calendars
by link in their own colors, the weather for its town, a shopping list,
countdowns and photos, and nothing to control (`STANDALONE_BOARD` in
`frontend/demo/shim/server.js`). `?ha=0` opens the demo on it.

- **Where the house comes from:** `frontend/demo/fixtures/capture.json`, what
  the real server answered about this demo house. `scripts/demo-capture.sh`
  makes it: it runs `python -m demo.run`, opens every screen, a phone and every
  admin page in a headless browser, and writes down the answers
  (`tools/demo/capture.py`, which replaces the server's own secrets, such as
  screen tokens, with stand-ins). It runs on the CI runner when there is one
  (in its own directory there, `~/ci/capture`, never a `ci.sh` lane) and copies
  the files back; `CI_RUNNER=local` runs it here at a capped CPU, `--out DIR`
  writes somewhere else. The demo it captures runs on a set clock, 09:00 on a
  Tuesday in the house's zone (`HOMEFRAME_DEMO_NOW`, `demo/clock.py`), so the
  morning brief, the calendar and the greeting are a normal morning whenever it
  runs; the shim moves it all to the visitor's now. The file holds:
  - `http`: every JSON GET the screens and the admin made, and every GET the
    admin's sources name (scanned from `frontend/admin`), so a visitor clicking
    around the admin finds the real answer: the update center, Report a
    problem, each step of the setup guide ("What do you have?", standalone
    mode, countdowns), pairing by code, each room's board editor with every
    template (`/api/window/rooms/<room>?template=<id>`), each room's starter
    and blank board, the help articles, each screen, board, brief and rule. A
    GET asked again at another moment (a calendar polled every few seconds)
    is kept once: the stand-in server computes calendars itself.
  - `sockets`: the opening frames of every board's socket (hello, states, and
    the rest, one of each kind), and the admin's.
  - `eink`: the e-ink board for the hall and the kitchen at 800×480, in 2 and 4
    grays (ordered dithering), drawn by the server's own renderer
    (`/api/eink/preview.png`) and saved beside the file as
    `fixtures/eink/<room>-<levels>.png`; each entry is `{file, room_id, width,
    height, levels, dither}`. The pictures are drawn, not converted in the
    browser, so they are taken twice: as the house is (metric), and last of
    all with the house as a US Home Assistant (`demo.us_units`,
    `demo/house.py`), saved as `<room>-<levels>-us.png` with `units: "us"`.
    The landing page shows the set that matches the visitor's units.
  - `events`: what the kitchen's screen is sent when the house does something,
    each cleared before the next and captured last, so nothing else sees it:
    `doorbell` (the call the server rings the screens with, with the front
    door's camera; the capture takes it on the screen to end it),
    `timer` (the oven timer running out: its states, then the timer alert the
    server raises), `reminder` (a calendar reminder as a house alert) and
    `note` (a note for the kitchen). The mock Home Assistant fires the events a
    real one would (`demo/house.py`: `script.house_alert`, `timer.*`).
  - `panels` (each screen's board), `pictures` (the image URLs asked for).

  The demo house shows what is new: the Bedside screen's board is the
  bedside template's night face, Alex's morning brief has two commutes, the
  Hall tablet is on the largest text step, and there are two countdowns.
  The household report (Settings, System) holds a made-up month
  (`system/household_report.py`, `sample_days`), the same every time.
  The Watch page shows the YouTube part (#265) with a made-up recent row
  (`frontend/demo/shim/server.js`, `DEMO_YOUTUBE`); the demo never loads
  YouTube, and a press says so.
- **Drift check:** `tools/demo/drift.py` compares the shapes (keys and kinds
  of values, never the values) of the committed capture with a fresh one, per
  GET, per socket and event frame type, and the e-ink list, and fails saying
  what moved and to run `scripts/demo-capture.sh` and commit
  `frontend/demo/fixtures/`. `scripts/ci.sh` runs it (step `demo-drift`) when
  what shapes the server's answers changes and on `--full` (so weekly), and
  a release runs it on its own server before pushing any image
  ([CI.md](CI.md#demo-drift)).
- **The stand-in server** (`frontend/demo/shim/`): `install.js` answers
  `fetch`, `WebSocket` and the pictures before the app starts; `server.js`
  replays the capture, moved to now; `house.js` is the house's states and how
  it answers a tap (the rules of `demo/house.py`); `time.js` makes the
  calendar, the forecast and the sun on the visitor's own day, so the demo is
  daytime by day and dark at night wherever it is opened. Music mode runs on
  the music-mode stand-in (`pages/music-mode/mock.js`) and plays nothing.
  `shared.js` is what the frames on one landing page share (sessionStorage and
  a BroadcastChannel, in that tab only): a board built in the admin, a screen
  waiting with a pairing code, the setup guide's answers. A visitor can add or
  pair a screen, build a room's board, answer the setup guide, pick a theme and
  switch features in the admin; those changes last until the tab closes.
  Anything else that would change the house says the demo runs in the browser.
- **A mouse is welcome:** the screens are made for a finger, and a real wall
  panel hides the pointer. The stand-in server tells each demo screen it is
  being looked at (`preview` in its hello, as the admin's preview is), so the
  pointer stays, and the demo's own sheet (`frontend/demo/app.css`) gives what
  can be pressed the hand and a hover, and keeps scrollbars off the glass.
- **Build:** `cd frontend && npm run build:demo` (`vite.demo.config.js`),
  into `.demo-site/demo/`. The docs workflow builds it and publishes it under
  the docs site's `/demo/`. The landing page loads only `themes.json` (the
  themes, the rooms, the e-ink pictures' list) and the frames on its stage,
  when they are shown, so a phone's first load is small.
- **Check:** `scripts/demo-site.sh` builds it and runs `tools/demo/smoke.py`
  (below). `scripts/ci.sh` runs it when the frontend or the demo changes.

### The landing page

`frontend/demo/index.html` and `landing.js`, with `landing/scenes.js` (the
devices and where they stand) and `landing/tour.js` (the tour). Its words are
in `frontend/src/i18n/en/demo.json`, through `t()` like the product's.

- **Every kind of screen, where it stands, at its real size and shape**
  (`landing/scenes.js`, in centimeters): a 15.6-inch wall screen in its flush
  frame beside a light switch, a 10-inch kitchen tablet over the backsplash, an
  8-inch bedside tablet on a nightstand, a phone in a hand, a 55-inch TV over a
  console, a 7.5-inch e-ink frame, and the admin in a plain browser window. The
  switch plate (8.6 cm) is there for scale. No brand's device is drawn. The
  room is lit for the time of day.
- **The TV** shows the Android TV app's own screens: the store screenshots
  (`docs/store/graphics/screenshots/tv-*.png`, the app in its built-in demo
  house), made smaller for the web by `tools/demo/tv_shots.py` into
  `frontend/demo/media/` and labeled "Android TV app · screenshot".
  `tools/demo/tests/test_tv_shots.py` fails when a screenshot changed and the
  copies were not made again. **Browser layout** switches to the board a TV
  gets in a browser (`?tv=web`).
- **E-ink** shows what the server's e-ink renderer drew for the demo house
  (capture.json `eink`, `frontend/demo/fixtures/eink/`), black and white or 4
  grays (`?eink=4`), with the panel's refresh flash.
- **The bedside** is the bedroom's bedside face; at **Night** the screen gets
  the window's own night the way the admin's "test the night face" gives it
  (a `preview` directive), so the clock is the deep red one.
- **Make something happen** (`shim/events.js`): the doorbell (a call from the
  door, with the front door's camera on its card and **I'll get it**; the
  camera picture is painted, `pictures.js`), a timer running out (the
  timer alert and its Stop), new music (music mode, opened from the screen's
  menu; its **Follow Alex** walks a made-up person to the next room every few
  seconds), the night (the bedside face), an OK-to-wake clock for a child's room (the
  rest a screen with one is sent, on a made-up schedule that runs moon,
  rising sun and sun within two minutes), a calendar reminder (a message held on
  the screens), a sample official weather alert (made up, and it says so: on
  the weather line, in the weather sheet in full, and on the attention card)
  and a note to the kitchen screen (the note under the weather
  and the announcement card). Each is the frame the real server sends, sent to
  the screen's own socket, so the screen answers with its real parts; when the
  capture holds the real server's frames for an event, those are sent.
- **Set it up**, simulated in four steps: **Add a screen** (a new screen runs
  the server's own pairing page, `demo/pair/`, and shows a code; Adopt in the
  admin, type it, and the screen opens its board), **Home Assistant?** (the
  guide's choice, as a new install sees it), **What you have** (the guide's
  checklist) and **A starter board** (the kitchen's, with Use this board; the
  tablet beside it shows the result).
- **Build a board:** the admin's room editor (Rooms → Tiles & scenes) works in
  memory; Publish changes and the room's board on a wall, a tablet and a phone
  beside it reloads with it.
- **The tour** (`landing/tour.js`): on a first visit, nine short notes, each
  pinned to a real element (the screen, a tile in it, a switch) and placed
  again every frame, so they never drift. It is the pitch in a minute: the
  room at a glance, the doorbell, Dinner's ready, the family's chores, the TV,
  the night, the phone, adding a screen, and making it yours. Skip or
  Escape ends it for good (localStorage); **Take the tour** starts it again.
- **The time of day:** a first visit opens at **Day** whatever the hour (a
  visitor at night would otherwise meet a dark screen), with one line under
  the switch pointing at **Night**; **Now** follows the visitor's clock.
- **Links:** every view has one, kept in the address bar as you go, and
  **Copy link to this view** copies it:

  | Parameter | Values |
  | --- | --- |
  | `device` | `wall`, `tablet`, `bedside`, `phone`, `tv`, `eink`, `admin`, `setup`, `build` |
  | `room` | a room's id (`living_room`, `kitchen`, `hall`, `bedroom`, `office`) |
  | `theme` | a theme's id (`artifact`, `linen`, `cinema`…) |
  | `time` | `day` (the default), `evening`, `night`, `auto` (the visitor's hour) |
  | `ha` | `1` (with Home Assistant), `0` (without) |
  | `text` | `standard`, `large`, `larger` (the screen's text size) |
  | `tour` | a tour step, from 1 |
  | `event` | `doorbell`, `dinner`, `chores`, `morning`, `timer`, `music`, `night`, `reminder`, `weather`, `note`: starts it once the screen is up |
  | `tv`, `eink`, `setup` | `web`; `4`; `pair`, `ha`, `have`, `starter` |

  The first demo's `phase=` and `solo=1` still work.
- **Phones and the keyboard:** under 900 px the stage comes first, then what
  to make happen, then the switches; the phone is the default screen on a
  phone. Every switch is a radio group with arrow keys, every frame has a
  title, and motion stops with reduced motion.

### The smoke test

`tools/demo/smoke.py` serves the build as Pages does, with no network, and
fails on a page error, a refused change while booting, or any request that
leaves the page. It checks each board on its own, then the landing page: the
tour (it starts, points at a real element, has a link per step, ends), the
links (a deep link opens its view, Copy link gives it, `ha=0`, a theme with no
reload), every screen (the bedside night face, the TV app's screens and its
browser layout, e-ink's 800 × 480 render), every event on the screen's real
parts, setup (a code shown, adopted, the screen appearing on its board; the
guide's steps), Build a board (a tile removed and published reaches the
wall), a phone's size (no sideways scroll) and the keyboard (names on every
control, arrows in the radio groups). A desktop visitor's mouse, moved and
clicked at places on the page the way a hand does it (not a locator's click,
which passes with the pointer hidden): over a wall, a tablet, a phone and the
bedside screen the pointer shows everywhere, is a hand over what can be
pressed, and a click reaches a tile, a light's switch, the timer and a chore's
check, with the tour open too. A last pass opens the phone in WebKit,
Safari's engine, at an iPhone's size.

## In the apps

Both Android apps offer **Try a demo house** on their first screen, beside
pairing: the same house, with no Homeframe server, no Home Assistant and no
network. It is how somebody without a server sees the apps, and how Google
Play's reviewers do (docs/store/DECLARATIONS.md, "App access").

- **The TV** (`tv-app/app`, `Demo.kt`) runs its own native screens on the demo
  house: Home with the weather, today's calendar, who is home, the note, the
  room's lights and thermostat, a New in Plex row, the music card and music mode.
  The app talks to an in-app hub (`DemoHub.kt`) exactly as it talks to a server,
  and its HTTP clients are answered in the app (`DemoNet.kt`) for the demo's own
  address, a `.invalid` name nothing can resolve; any other request is refused
  before it leaves the app. Lights, blinds, the lock, the speakers and the
  thermostat answer the way Home Assistant would (`DemoHouse.kt`, the rules of
  `demo/house.py`). The films and playlists are made up, and every poster and
  cover is painted by the app (`DemoArt.kt`): no artwork of any real film or
  record is in it.
- **The tablet** (`tv-app/tablet`, `Demo.kt`) shows the in-browser demo's board
  (above) from its own assets, through `WebViewAssetLoader`; every request that
  is not the APK's own is refused.
- **Where the house comes from:** at build time, `tv-app/scripts/demo-assets.sh`
  makes `tv-app/demo-assets/` (never committed) from the same fixtures as the web
  demo: `tools/demo/app_house.py` turns `frontend/demo/fixtures/capture.json`
  into the TV's `house.json` (the states, calendars, forecast and note, and the
  config a new living-room TV would get, by the rules of `backend/homeframe/tv/defaults.py`),
  and `vite.demo.config.js` with `DEMO_ONLY=app` builds the tablet's board. A
  release build refuses to go without them; CI, `build.sh`, `build-tablet.sh`
  and the release workflow make them first.
- **The viewer's day:** the calendar's events are moved to the viewer's own days
  at the same hours, the forecast starts today, and the sun is up from 07:00 to
  18:30, as in the web demo.
- **The viewer's units:** the capture is metric, as the demo's Home Assistant is
  set; on a screen whose language reads Fahrenheit (US English, the TV's or the
  board's), the weather, its forecast, the thermostat and the temperature
  sensors are reported in °F and the wind in mph, as a US Home Assistant would
  (`DemoHouse.kt` `usUnits`, `frontend/demo/shim/units.js`).
- **Meals and recipes:** the demo house has no Mealie, so the board's Meals,
  Recipes and cook mode are answered by `frontend/demo/shim/meals.js`: eight
  made-up recipes in US measures, a week planned from today, with painted
  pictures, kept for the browser tab.
- **Labeled:** a "Demo house" badge over the app's screens (Home, Settings,
  weather, music, music mode, the morning brief); **Leave demo** is on the
  TV's Home (a button in the row under the clock) and at the top of its
  Settings, and on the tablet's badge. Leaving goes back to the pairing screen,
  or to the TV's own set-up when it had one: the demo never touches it.
- **Over ADB** (the TV, for the store's screenshots):
  `am start -n app.homeframe.tv/.ProvisionActivity --ez demo true [--ez demo_clean true]`
  starts it (`demo_clean`: no badge, no Leave demo); `--ez demo false`, or the
  server's own deploy of the TV, ends it.

## Video and loops for the README

Filmed by a script, never by hand: `scripts/media-record.sh` builds the demo
and runs `tools/media/record.py` in `tools/media/Dockerfile` (Chromium and
ffmpeg), with no network. It plays `tools/media/tour.json` on the landing
page's filming mode (`?stage=1`), where the captions are a lower third in the
product's own type and the title cards are the brand lockup, records every
painted frame with Chrome's screencast, and writes into `docs/media/`:

| File | What it is |
| --- | --- |
| `homeframe-tour.mp4` | The tour, about 60 seconds, the doorbell first, H.264 1280×720, no sound, under 10 MB |
| `homeframe-tour.png` | Its poster frame |
| `homeframe-promo.mp4` | The narrated video, about 70 seconds: a day in the house with a voice-over and music, H.264 1920×1080 with AAC sound (`scripts/media-record.sh --promo`, then copied here). The README and the docs home show this one |
| `homeframe-promo.png`, `homeframe-promo-play.png` | Its poster frame (the doorbell scene) and the same frame with a play button for the README |
| `wall.webp`, `day-night.webp`, `themes.webp`, `music.webp`, `phone.webp`, `living.webp`, `bedside.webp`, `eink.webp`, `admin.webp`, `setup.webp`, `chores.webp`, `calendar.webp` | Each scene as a short looping animated WebP, under 3 MB, filmed tight (`--tight`): the screen fills the picture and the caption sits in a band under it, so it reads at the README's width |
| `hero.png` | Five screens, one morning (`tools/media/hero.py`, taken by `scripts/media-record.sh --stills docs/media --only hero`): the README's top picture. The same five are on the social card |
| `tv.webp` | The TV app's music mode, its playlists and the weather as a crossfade loop (the three store screenshots in US English and Fahrenheit). Not filmed: made with ffmpeg from the store screenshots (`docs/store/graphics/screenshots/tv-*.png`, 960×540, 10 frames a second), until a TV scene can be filmed |
| `social-card.png` | 1280×640, for the repository's social preview (Settings → Social preview) |
| `moment-doorbell.webp`, `moment-dinner.webp` | The doorbell and Dinner's ready ([MOMENTS.md](MOMENTS.md)): the tour video's first two scenes, and loops of their own |

The tour's scenes, steps and captions are data (`tour.json`): edit the words
there. The clock is one moment for everything filmed, the loops, the video, the
hero and the promo: the moment the demo house was captured (`"clock":
"capture"`), read in the house's time zone, US English and Fahrenheit, so every
screen in a picture shows the same day, weather and events as the e-ink boards
the server drew then. The page's randomness is seeded, so every run films
the same house at the same moment (frame timing still follows the machine's
load).
`--outro-url owner.github.io/repo/demo` names the live demo on the closing
card (it is filmed in, so a tree still holding the owner placeholders must pass
it); `--tight` films the loops alone, large (`scripts/media-record.sh --tight`); `--only music` films one scene's loop; `--music FILE` lays a soft track under
the video (off by default, and none is shipped: use one you may share, such
as a CC0 track). The `media` workflow films it again on each release and
attaches the files to the run.

GitHub's README shows a video player only for a file uploaded through
GitHub's editor (a `user-attachments` link), not for an MP4 in the repository.
So the README shows the loops (images, which GitHub animates) and a poster
with a play button (`docs/media/homeframe-promo-play.png`) that opens the narrated MP4
on the docs site, which is always the current cut. An uploaded player would
have to be uploaded again by hand after every new cut, so the README does not
use one. The poster is the tour's own poster frame with the button drawn on
(make it again when the tour's first scene changes).

## The promo (voiceover and music)

`scripts/media-record.sh --promo [OUT]` makes a promo of 60 to 75 seconds with a
voice and music, and the 30-second cuts for social posts, into `.media-promo/`
(not committed):

| File | What it is |
| --- | --- |
| `homeframe-promo.mp4` | The promo: 1920×1080, H.264 with AAC audio, under 15 MB |
| `homeframe-promo-30s.mp4` | The 30-second cut, 16:9 |
| `homeframe-promo-30s-square.mp4` | The same cut filmed at 1:1 (1080×1080), for feeds |
| `*.png` | Their poster frames |

- **The words** are in `tools/media/promo-script.md` (the script, for people to
  edit) and `tools/media/promo.json` (the same words, with the shots, the
  captions and the phrase of the voice each caption arrives with).
- **The voice** is spoken first, on the machine you run the script on
  (`tools/media/voice.py`). It uses `--tts kokoro` (the default: a local
  Kokoro server at `KOKORO_URL`, voice `af_heart`, and nothing leaves the
  network) or `--tts elevenlabs` (ElevenLabs, voice set in `promo.json`). The
  ElevenLabs key is read from `~/.config/elevenlabs-key` only if that file
  exists. It never goes into a container, a log, CI or the repository. Spoken
  lines are kept in `.media-voice/<engine>/`, and a line is spoken again only
  when its words change.
- **The music** is `tools/media/music/inspiration.mp3`, "Inspiration" from
  FreePD (CC0). `licensing/inventory.toml` records its source.
- **The edit** is `tools/media/promo.py`:
  - It finds the music's tempo and first beat.
  - It gives each line a slot rounded to whole half-bars, so cuts land on the
    beat.
  - It films each slot with a slow push-in and kinetic captions that arrive
    with their phrase, so the promo still works with the sound off.
  - It ducks the music under the voice with a sidechain compressor, fades it
    in and out, and normalizes the loudness to -16 LUFS.

