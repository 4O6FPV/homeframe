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

Then open **http://localhost:8080/admin** and sign in:

| User | Password | What it is |
| --- | --- | --- |
| `demo` | `homeframe-demo` | the admin: open `/admin` |
| `sam` | `homeframe-demo` | a family member's phone: open `/panel` on a phone-sized window |

The first start takes about half a minute while the demo house is set up; the
container's log says `demo: ready` when it is done. Stop it with Ctrl+C.
Nothing is kept: every start is a new demo house.

(Until the first release is published, build the image yourself, below.)

## What is in the demo house

- **Home Assistant** (a mock inside the container, on its loopback): five
  areas (Living Room, Kitchen, Hall, Bedroom, Office) with lights, blinds, a
  thermostat, speakers, a TV, a front-door lock, a garage door, motion and
  presence sensors; a weather forecast, two calendars with events in the
  coming days, and a shopping list. Lights, blinds, locks, speakers and the
  shopping list answer when you use them, the way Home Assistant would.
- **Homeframe**, set up the way the guided setup leaves it: a room for each
  area, a board for each room, every feature switched on (those that need
  something the demo house lacks, like Frigate or Plex, say what is missing),
  and five screens:
  - Kitchen wall and Living room wall: Raspberry Pis whose agents report in;
  - Hall tablet and Office desk: browsers checking in;
  - Bedside: added but never opened, so it shows "Setting up".
- **Family:** Jamie is a kid with chores (feed the cat, homework, tidy your
  room), a bedtime routine and a reward; Alex has a morning brief; a family
  note ("Swimming bag is by the door") is on every screen.

What the demo cannot show: real cameras, photos from your library, music from
Music Assistant, and the TV app (a TV needs a real Android TV, but the TV app
has the demo house built in: [In the apps](#in-the-apps)). The screens in
the admin are simulated check-ins, not real devices.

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

**Without Home Assistant** (a switch beside the screens) shows the board a home
with no Home Assistant gets ([STANDALONE.md](STANDALONE.md)): its calendars by
link in their own colours, the weather for its town, a shopping list,
countdowns and photos, and nothing to control (`STANDALONE_BOARD` in
`frontend/demo/shim/server.js`). `?solo=1` opens the demo on it.

- **Where the house comes from:** `frontend/demo/fixtures/capture.json`, what
  the real server answered about this demo house: every JSON answer the screens
  and the admin asked for, and the opening frames of every screen's socket.
  `scripts/demo-capture.sh` makes it: it runs `python -m demo.run`, opens every
  screen, a phone and every admin page in a headless browser, and writes down
  the answers (`tools/demo/capture.py`, which replaces the server's own
  secrets, such as screen tokens, with stand-ins). Run it again when the server's
  answers change shape, and commit the file.
- **The stand-in server** (`frontend/demo/shim/`): `install.js` answers
  `fetch`, `WebSocket` and the pictures before the app starts; `server.js`
  replays the capture, moved to now; `house.js` is the house's states and how
  it answers a tap (the rules of `demo/house.py`); `time.js` makes the
  calendar, the forecast and the sun on the visitor's own day, so the demo is
  daytime by day and dark at night wherever it is opened. Music mode runs on
  the music-mode stand-in (`pages/music-mode/mock.js`) and plays nothing.
  A visitor can add a screen, pick a theme and switch features in the admin;
  those changes last until the page closes. Anything else that would change the
  house says the demo runs in the browser.
- **The landing page** (`frontend/demo/index.html`): a device switcher (wall,
  tablet, phone, TV, admin), the room, the time of day (now, day, evening,
  night) and the eleven themes, which reach the screen the way the admin's
  theme gallery does (`?theme=` and `homeframe:preview` messages).
- **Build:** `cd frontend && npm run build:demo` (`vite.demo.config.js`),
  into `.demo-site/demo/`. The docs workflow builds it and publishes it under
  the docs site's `/demo/`.
- **Check:** `scripts/demo-site.sh` builds it and runs `tools/demo/smoke.py`:
  a headless browser with no network opens each device's screen, the landing
  page's switches and the admin, and fails on a page error, a refused change
  while booting, or any request that leaves the page. `scripts/ci.sh` runs it
  when the frontend or the demo changes.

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
- **Labelled:** a "Demo house" badge over the app's screens (Home, Settings,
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
| `homeframe-tour.mp4` | The tour, about 70 seconds, H.264 1280×720, no sound, under 10 MB |
| `homeframe-tour.png` | Its poster frame |
| `wall.webp`, `day-night.webp`, `themes.webp`, `music.webp`, `phone.webp`, `admin.webp` | Each scene as a short looping animated WebP, under 3 MB |
| `social-card.png` | 1280×640, for the repository's social preview (Settings → Social preview) |

The tour's scenes, steps and captions are data (`tour.json`): edit the words
there. The clock is fixed and the page's randomness seeded, so every run films
the same house at the same moment (frame timing still follows the machine's
load).
`--outro-url owner.github.io/repo/demo` names the live demo on the closing
card (it is filmed in, so a tree still holding the owner placeholders must pass
it); `--only music` films one scene's loop; `--music FILE` lays a soft track under
the video (off by default, and none is shipped: use one you may share, such
as a CC0 track). The `media` workflow films it again on each release and
attaches the files to the run.

GitHub's README shows a video player only for a file uploaded through
GitHub's editor (a `user-attachments` link), not for an MP4 in the repository.
So the README shows the loops (images, which GitHub animates) and links to the
docs site's home, which plays the MP4 from the repository. To get a player in
the README itself, drag `docs/media/homeframe-tour.mp4` into the README while
editing it on github.com and keep the link it makes.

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

