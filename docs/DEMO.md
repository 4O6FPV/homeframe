# Try Homeframe without installing it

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
Music Assistant, and the TV app (a TV needs a real Android TV). The screens in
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

## Screen-recording script (60–90 seconds)

For a short video or GIF in the README and the launch posts. Record the demo
container at 1440×900, cursor visible, no audio needed (captions below).

| Time | Shot | Caption |
| --- | --- | --- |
| 0:00–0:06 | The kitchen wall's board, full screen: lights, weather, today's calendar, the family note | "Every screen in your home, one calm system." |
| 0:06–0:14 | Tap the Kitchen Main light tile, then the Blinds in the living room board: the tiles change | "Your Home Assistant, on the wall. No YAML." |
| 0:14–0:22 | Open the admin (Home): the five screens, one "Setting up" | "One web page sets up every wall, tablet, phone and TV." |
| 0:22–0:32 | Screens → Kitchen wall: its state, its board, its room | "Each screen looks after itself: dark at night, wakes when you come close, updates when nobody is looking." |
| 0:32–0:42 | Features: scroll the list; open one that needs something missing (e.g. camera popups → Frigate) | "Everything is opt-in, and each feature says what it needs." |
| 0:42–0:54 | Rooms & people → Chores: Jamie's chores and the reward | "Family hub features, with no subscription." |
| 0:54–1:04 | The phone view at phone size: the same rooms in your pocket | "The same house on your phone." |
| 1:04–1:15 | Back to the wall board; end card with the repository URL and `docker run … homeframe-demo` | "Try it in one command." |

Keep the cursor slow, pause about a second after each tap, and crop to the
browser's content (no browser chrome, no bookmarks bar).
