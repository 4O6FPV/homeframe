# uiqa: real-device UI evidence

Records what a real screen actually showed during an interaction, frame by
frame, and judges it: tap-to-first-change, time to settle, frame gaps and
stalls, flashes, background-over-foreground frames, color flashes, layout
jumps, long tasks. Every run leaves a `result.json` and a contact sheet
(`sheet.jpg`) of numbered frames with their ms offsets for a human to check.
This is the "Evidence" part of [docs/UI-QUALITY.md](../../docs/UI-QUALITY.md).

Needs Python 3.10+ and `ffmpeg`/`ffprobe` on the machine running it. No Python
packages (YAML scenarios need PyYAML; the examples are JSON). Run it from the
repository root as `python3 -m tools.uiqa ...`.

## Targets

Targets live outside the repo (they name real devices): copy
`tools/uiqa/targets.example.json` to `~/.config/uiqa/targets.json` (or pass
`--targets FILE`, or set `UIQA_TARGETS`).

**Wall panel / kiosk (Chromium).** Chromium must run with
`--remote-debugging-port=9222` (bound to localhost on the device). Forward it:

    ssh -N -L 19222:127.0.0.1:9222 user@panel            # direct
    ssh -L 19222:127.0.0.1:29222 user@jump \
        "ssh -N -L 29222:127.0.0.1:9222 user@panel"       # through a jump host

and point the target at it: `{"surface": "chromium", "host": "127.0.0.1",
"port": 19222, "page_match": "/dashboards/"}`. `page_match` picks the tab whose
URL contains it. Nothing is written on the device: inputs are DevTools input
events and a `console.timeStamp` marker per input.

**TV / tablet (Android).** `{"surface": "android", "serial": "IP:5555",
"adb": ["adb"]}`. If adb lives in a container, make `adb` the command that
runs it there, e.g. `["docker", "exec", "screens", "adb"]`. If that adb server
can be down (the container was just recreated), pass the server's own key
environment (`-e HOME=... -e ADB_VENDOR_KEYS=...`, see backend `tv/adb.py`
`_env()`): the first adb command starts the shared server, and one started
without the TVs' trusted key leaves every TV "unauthorized" and asking to
allow a stranger (2026-11-26; RSA C5:9A:CE…). Images built since 2026-11-27 set
`ADB_VENDOR_KEYS` themselves (deploy/Dockerfile), so a plain `docker exec` is safe
there; older images still need it passed. The recording is
written to `/data/local/tmp/uiqa-<pid>.mp4` on the device, pulled and deleted.

## Running a scenario

    python3 -m tools.uiqa run tools/uiqa/scenarios/panel-wake.json --target wall-panel
    python3 -m tools.uiqa run tools/uiqa/scenarios/tv-music-walk.json --target living-room-tv --out /tmp/walk

Prints a summary; the run directory (default `uiqa-runs/<time>-<name>-<target>/`)
holds `run.json` (frame times, input times, long tasks, expectations),
`frames/` or `rec.mp4`, `trace.json` (panels), `result.json` and `sheet.jpg`.
Exit status is 1 when the verdict is `fail`.

Other commands:

    python3 -m tools.uiqa analyse RUN_DIR [--set budget_settle_ms=700]   # re-judge a run
    python3 -m tools.uiqa import-trace trace.json --out DIR              # any Chrome trace with screenshots
    python3 -m tools.uiqa frames DIR_OR_VIDEO --input-ms 300 --fps 60    # a folder of images or a video
    python3 -m tools.uiqa targets

## Scenario files

JSON (or YAML): a surface, a capture mode, analysis overrides and steps. See
the docstring of `runner.py` for every field; in short:

| step | chromium | android |
|---|---|---|
| `{"tap": [x, y]}` | touch (`"via": "mouse"` for a click), `hold_ms` | `cmd input tap`; `hold_ms` = long press |
| `{"tap": ".css-selector"}` | the element's center, now | – |
| `{"key": "..."}` | `Escape`, `Enter`, `ArrowDown`, a letter... | `UP` `DOWN` `LEFT` `RIGHT` `OK` `BACK` `HOME` `MENU` `PLAY_PAUSE` `NEXT` `VOLUME_UP`..., any `KEYCODE_*`; `"long": true` |
| `{"type": "text"}` | `Input.insertText` | `cmd input text` |
| `{"swipe": [x1, y1, x2, y2], "ms": 300}` | touch moves | `cmd input swipe` |
| `{"wait_ms": 500}` | | |
| `{"repeat": N, "steps": [...]}` | | |
| `{"expect": {...}, "on_fail": "skip"/"warn"/"abort"}` | `{"js": expr, "equals": v}` | `{"activity": "substr"}`, `{"like_start": true, "max_diff": 12}` |

Each input opens a segment that is judged up to the next input. Per input:
`label`, `after_ms` (how long to watch; default 1500 panel / 1200 TV),
`budget` (`first_change_ms`, `settle_ms`; defaults 100 and 300 from the UI
standards), `expect_change: false` for a press that should show nothing.
Leading `expect`s are preconditions, checked before anything is recorded or
pressed (default: skip the run). **The scenario decides what gets pressed**:
keep scenarios to inputs that cannot act on the house (no OK on a light tile,
no transport keys on someone's music).

Examples in `scenarios/`: `panel-wake.json` (tap an empty part of the photo of
a resting window panel), `panel-sheet.json` (open the house menu sheet, close
it with its X), `tv-music-walk.json` (Home -> OK on Now playing -> Music, walk
the rail with the D-pad, Back to Home).

## Capture

- **Panels, `trace` (default):** a DevTools trace with
  `disabled-by-default-devtools.screenshot`: one JPEG per compositor frame,
  timestamped on the device's clock, the same clock as the input events and
  main-thread tasks. The input time is the browser's first input-latency event
  after the marker (else the renderer's dispatch). Long tasks = main-thread
  tasks >= 50 ms.
- **Panels, `screencast`:** `Page.startScreencast`. Lighter, but frames can be
  skipped under load and there are no long tasks.
- **Android, `screenrecord` (default):** the mp4's Winscope metadata track
  (Android 12+) gives every frame's device timestamp; inputs are bracketed by
  device `date` reads (`window_ms` in run.json, typically 50-90 ms; the
  midpoint is used). Without that track, times come from pts plus an estimated
  start (+-200 ms).
- **Android, `screencap`:** PNG bursts for devices without screenrecord: what
  it showed, not frame pacing.

## Reading the result

Per segment: `first_change_ms`, `settle_ms`, `moving_frames`,
`worst_interval_ms`, `gaps`, `duplicates`, `worst_step_pct`, `worst_tint`,
`long_tasks`, and `flags`:

| flag | means | |
|---|---|---|
| `flash` | a frame (or two) far from the interpolation of its neighbors | error |
| `blank` | a frame much flatter than before and after: background over foreground, a layer before its content | error |
| `colour_flash` | the color cast of a frame is off the start->end path of the transition (a ground color showing through a fade) | error |
| `layout_jump` | a block of still content shifts by a large offset in one frame and is still again | error |
| `no_response` | nothing visible changed after an input | error |
| `pop` | one step carries most of an animated transition (content popping in mid-fade) | warning |

plus warnings for budgets (first change, settle) and frame gaps
(> 2.5 x nominal frame time while moving). Verdict: `fail` on any error or a
failed expectation, `warn` on warnings, else `pass`. Thresholds are in
`analyse.DEFAULTS`; override per scenario (`"analysis": {...}`) or with
`--set`.

The contact sheet: one row per input; `base` = the last frame before the
input, `first` = first visible change, `settled` = last moving frame; flagged
frames have a red border; captions are frame number and ms from the input.

## Progress smoothness

A scenario with a `progress` block is judged differently: nothing is pressed,
the playing progress bar is followed for `seconds` (default 10) and its fill's
edge is measured on every frame (`tools/uiqa/progress.py`).

    python3 -m tools.uiqa run tools/uiqa/scenarios/panel-music-progress.json --target wall-panel
    python3 -m tools.uiqa run tools/uiqa/scenarios/tv-music-progress.json --target living-room-tv

- **Panels:** the edge is read from the DOM on every animation frame (the
  first of `selectors` on screen: music mode, the speaker sheet, the dock).
  Read-only, safe on a panel in use.
- **TVs:** `screenrecord`, then the bright fill's edge inside `crop`
  (`[x, y, w, h]` at the recording size; re-measure from a screencap when the
  layout moves). `open` / `restore` are optional `adb shell` commands run
  before and after (the TV scenario opens music mode by intent and goes back
  Home).
- **Flags:** `backward` (the edge went back), `jump` (more than 2x what the
  elapsed time explains), `stall` (still longer than the music takes to cross
  2 px, at least 250 ms), `uneven` (a 1 s window off the music's speed by more
  than 25%: a glide restarted by every push). A move of more than a quarter of
  the bar (a new track, a seek) splits the run instead. `jitter_p95_ms` is how
  far the edge strays from a straight line, in ms of music.
- `result.json`, `samples.json` and `sheet.jpg` (the edge over time with the
  flagged frames red, and the screen at the start and end).
- Without a playing panel to measure, `frontend/music-harness.html` with
  `&prodlike=1` pushes the way production does (a push every 0.4-3 s, the
  position re-read up to 0.45 s off): `?mm=playing&prodlike=1` for music mode,
  `?sheet=media&session=1&prodlike=1` for the speaker sheet.

## Limits

- Frames are judged at 96x54: small things (a 2 px focus ring, a one-line
  reflow) can fall under the thresholds; the sheet is the backstop.
- `settle_ms` counts any motion: a clock tick, a slideshow, a playing video or
  a slow image fade-in all extend it.
- Layout-jump detection is a block-matching heuristic; repetitive grids and
  content swaps can fool it either way.
- DevTools screenshots are the compositor's frames, not the panel's scanout;
  screenrecord on a busy TV box can itself drop frames (cross-check a gap
  before calling it the app's).
- screenrecord only writes a frame when the screen changes, and its last
  frames can go missing at the stop: give the last step a long `after_ms`
  before trusting a `no_response` on it.
- screenrecord stamps a frame when the encoder hands it out, and a TV's
  hardware encoder hands one out only after later frames push it through. An
  app that draws nothing between presses therefore records each change late,
  up to the next press (office Streamer, 2026-11-26: a Back drawn in 30 ms
  recorded at 3.9 s; rail moves "one press behind"). Measure the Homeframe TV
  app with its QA build (`gradle :app:assembleDirectQa`, FramePulse.kt: a faint 2 px
  dot that changes every 50 ms, below the 96x54 thresholds), which keeps frames
  flowing. The pulse costs a little GPU, so its numbers are pessimistic.
- On TV, a focus move or a pane swap is an instant change by design: `pop`
  (a warning) is only meaningful for fades.
- Focus-ring presence on TV is not judged automatically; `no_response` after a
  D-pad press is the proxy for "focus moved somewhere invisible".

## The crawl gate (regression)

`tools/uiqa/crawl/` crawls a board the way a person explores it and fails on
anything that slipped. It presses every control on a navigation whitelist
(menus, tiles, entries, rooms, rows that open a device, camera cells, recipe
cards, search fields) depth-first, never one that acts (switches, sliders,
scenes, covers, timers, play, volume, "Watch on"; locks and alarms are not
even opened), and for every screen and press it judges:

| check | fails when |
|---|---|
| FIT | text or a control cut, overlapping or covered, off the glass sideways, sideways scroll |
| TCH | a control under the touch floor (`--hd-touch-min`) |
| TXT | raw system words (entity ids, `unavailable`) on the glass, text under 11 px |
| PRESS | the pressed control's own look did not change within 100 ms of the touch |
| OPEN | a press that should open something changed nothing |
| BACK | Back (or Close, or an alert card's backdrop) did not land where the press was made |
| LONG | a main-thread task over 200 ms while a screen opened (headless, shared host) |
| FRAME | full set only: a flash, blank or color-flash frame while it opened (uiqa analysis) |
| GHOST | a way back after which what closed is still drawn past 400 ms, a layer is left on (parked, under, closing, a second one over the board), or the glass was not drawn again after it left (core/glass.js; not on the low tier) |
| INV | once the glass settles after a press or a Back, an invariant broke (`crawl/invariants.js`) |
| SEQ | a scripted rapid sequence (`crawl/sequences.py`) ended somewhere other than where it should |
| CONTRAST | text under WCAG AA contrast (4.5:1, large 3:1) on the board as it is, and on every shipped theme by day and at night (`gate.py THEMES`: each theme a job of its own over a shallow crawl of the set's boards) |
| A11Y | the day, edge and stage variants: an axe-core WCAG 2.0/2.1 A or AA violation on the top layer (a control with no name, a wrong role, a control inside a control) (`crawl/a11y.py`) |
| FOCUS | the same variants, the keyboard: Tab leaving a sheet for the board under it, a focused control that looks no different from itself unfocused, a control Tab never reaches |
| MOTION | the reduced-motion variant (the browser asked for reduced motion): an animation or transition still running over 100 ms, or looping |

**Accessibility** (`crawl/a11y.py`) runs on every surface of the day, edge and
stage variants: axe-core (from the frontend's `node_modules`, put in the page
over DevTools, never fetched) with the WCAG 2.0/2.1 A and AA tags only, scoped to
the top layer as the fit checks are; then a keyboard walk: real Tab key events
through the page, each stop asked whether it is inside the top layer and whether
it looks focused (its look against a clone of it laid beside it, never focused,
and up to three containers that may ring it with `:focus-within`), and at the
end which visible controls no Tab reached. The walk puts the focus and every
scroller back as they were. The grid board (`crawl/boardcheck.py`) gets the
same audit on each device, the TV included, under both of its themes; the admin
crawl (`tools/admincrawl`) runs axe on every route at every view and the keyboard
walk at the desk, as ratchet findings.

A press over a timing budget (PRESS, LONG) is pressed four more times from where
it was made and judged on the median of the five; each board prints the host's
load. A busy moment on the CI host does not fail a build; a press slow every time does.

**Invariants** are what must hold on the glass once nothing moves, whatever was
pressed before; the crawl's own probes skip anything closing, inert, parked or
covered, which is exactly how a layer stuck half faded passed them. They check
the surface arbiter against the glass (one front, nothing waiting, no transition
left open), every layer (no fade or slide class outlived its timer, parked means
opacity 0 and inert, no page, card or detail screen without its arbiter entry,
one reachable top, a page over a page is stacked), nothing big half drawn, no
finite animation running or a finished one's fill held, the board reachable and
uncovered when nothing is in front (no inert, no `pointer-events: none`, no
`<html>` class left), focus and the keyboard on a live field, no press left
pressed, no music mode screen built ahead on a press still parked at a settle (PREPARED-LEFT); and between settles, a closing layer drawn again without being opened.

**The media stage** (`?stage=1`: the room's TV on in an app) is the living room
tablet's evening face: now playing, the TV's remote and the rooms' levels, the
board hidden under it. The crawl treats it as a root of its own (`stage`, as
`board`): its pages are crawled from it, then "Back to the room" is pressed and
judged, then the board. The TV's keys, its transport and the levels are never
pressed. The fast set crawls the living room tablet's stage, as the tablet is:
an Android user agent, so its own keyboard rather than the on-screen keys, and
`native-keys-back` checks that the page's Back with a field typing puts the
keyboard away and stays (a second Back leaves); the full set crawls every
board's stage. The invariants also fail a horizontal fill narrower than it is tall
(`SLIDER-LENS`: a lens or a half moon at a quiet level), and, on a real device
(no harness arbiter, `window.__hf`), read what is in front off the glass.

**Glitches** are what the eye sees between settles, never on a settled glass
(`crawl/glitches.js`, sampled after every frame is produced, read with the
invariants): `SHEET-GREW` a sheet drawn as a sheet and then grown into a page
(a jump in size), `PLACEHOLDER-DRAWN` an empty placeholder drawn where a page
was still to be built, `IMG-POP` a picture drawn before it loaded (it pops in
and, with no reserved box, shifts what is round it), `THEME-MIDMOVE` the
day/night palette switched while a layer moved, `SCROLL-JUMP` a page's scroll
moved with no finger or wheel moving it. The gate's server delays
`/__slow/<ms>/...` so the fixtures' pictures arrive late and a pop is seen
every run, not by luck; the crawl marks its own scrolls (`__hfScrollBy`).
An `IMG-POP` line ends with its evidence in brackets: where the picture's
bytes come from (`blob:`, `http:`, `data:`), its classes, the elements before
and after it, what is drawn on top at its middle, its opacity and box when it
was first drawn unloaded, and how many frames and milliseconds later it
loaded. A broken invariant also leaves a picture of the glass as it was then
(`<board@variant>/inv-NN.jpg`, named in the log; `Crawl.evidence_shot`). Both
only on a candidate or a finding: a green crawl pays nothing.

**One job, or the red ones first.** `gate.py --only kitchen@larger-text,phone@*`
(`UIQA_ONLY`; `scripts/ci.sh --crawl-only ... --repeat N --load`) crawls just
those jobs, named as the report names them: a fix checked against the exact
failing case, optionally beside synthetic CPU load. `--first` (`UIQA_FIRST`)
runs the named jobs first and the rest only when they are green; `scripts/ci.sh`
passes the jobs that were red in the last crawl, so a fix that did not work is
red in minutes (docs/CI.md, "The crawl after a fix").

**Sequences** are the re-entry the crawl never makes: the house menu opened,
closed and opened again 80 ms later; a double tap on ⋮; Back from Recipes, Meals
or Find music and reopened as the Back's own clean-up is due (taps timed just
past the arbiter's guards, which swallow a tap made on a moving layer or the
same tap again within 400 ms; and clicks scheduled in the page at 60, 90 and
110 ms, where the race is narrower than a DevTools touch); the palette switched
mid-slide and mid-fade (`night-midslide`); a greeting and a sent photo whose
pictures arrive late (`greet-photo`, `photo-card`); on the phone, a page pushed
over and Back inside the push (`scroll-fast-back`); and every heavy page's
first-ever open, with nothing built ahead (the `cold` variant, `?cold=1`:
sequences only, no crawl), and a Doors sheet taller than the glass (`?locks=30`,
`doors-grow`: grown into a page before its first frame). The fast set runs
sixteen on the kitchen, five cold, one on the phone.

**A room's board on a phone** (#89, `frontend/src/pages/window-pocket.js`):
the tablet app on a phone shows the wall face at 412 x 915 CSS px. The `pocket`
board (the kitchen's board, the tablet app's device class) is crawled upright in
the fast set; the full set adds `pocket-land` (on its side), `pocket-bedside`
and `pocket-family` (the family calendar of a house without Home Assistant),
each with Larger text and Arabic. On these boards FIT also fails text cut by
the box it sits in rather than by its own ellipsis (`cut` in `audit.js`: a
tile's name wider than its tile, "Bedroom Spea"); on the others it is a
`WARN-CUT` line until the walls are judged by it too.

**Variants** are the states a wall lives in: every board is crawled with a photo
behind it (`?photo=1`); the full set also crawls the kitchen at night, with music
playing, with an alert up, after a rest and wake, after the heavy pages, after
fifty open/close cycles (`MATRIX` in `gate.py`).

**Known failing**: `KNOWN` in `gate.py` marks failures of bugs not fixed yet
(the 2026-11-27 audit's ids): XFAIL, not red. A mark the fast set no longer sees
is XPASS, which is red: the change that fixes the bug takes its mark out.

**The soak** (on demand, never scheduled) is a seeded monkey over one board:
bursts of one to four actions 50-300 ms apart (taps, Back, Close, double taps
mid-transition, open glass) with state changes in the middle (photo, night,
music, an alert, a rest and wake, an announcement card, a passing line), the
invariants after every burst. A violation saves a screenshot and the burst;
`--seed` replays it:

    python3 -m tools.uiqa.crawl.soak HARNESS_DIR OUT --board kitchen --bursts 500 [--seed N] [--query photo=1]

(in the Playwright image, as scripts/uiqa-crawl.sh runs the gate). Exit 1 on a
violation that is not KNOWN.

**Stale glass** (`tools/uiqa/staleglass.py`) is the one check that needs a real
panel: whether the display shows what the page drew. The Pi 5's GPU path can
keep presenting an old paint of a region (core/motion.js `settleRepaint`), so a
layer faded out over a still photo can stay on the glass while the DOM and any
DevTools screenshot (a fresh frame) are clean. It compares the compositor's own
output (a capture command, e.g. `grim` on the kiosk's Wayland display) with a
DevTools screenshot and the output again; masked where things move by
themselves. Running it on a panel is an action on a Pi (see its docstring).

It runs on a **fixture house** (`frontend/src/harness/crawl-fixtures.js`: no
real names, entities or pictures), mounted by `frontend/crawl/index.html` at each
device's glass (viewport, pixel ratio, touch floor, tier: `PROFILES` in
`gate.py`). Services the board would call are recorded, never sent; a crawl
that made one fails (SAFETY).

    scripts/uiqa-crawl.sh fast [OUT]     # kitchen + phone, two levels: scripts/ci.sh runs it on UI changes
    scripts/uiqa-crawl.sh full [OUT]     # every board and tier, frames judged: scripts/ci.sh --full, on demand

Each board leaves `OUT/<board>.json` (every surface's audit, every press) and a
screenshot per surface; `OUT/gate.json` is the summary. The same engine drives a
real panel or a tablet's WebView over DevTools (`Crawl({"host", "port",
"page_match"}, out)`), which is how docs/UI-QUALITY.md's device matrices were
measured; on a real house it is navigation only, as above.

## WebKit phone checks (Safari's engine)

`tools/uiqa/crawl/webkit_phone.py` runs the sign-off's "real phone" checks
(docs/UI-SIGNOFF.md) in Playwright's WebKit at iPhone glasses: iPhone 15/16
portrait (393x659 with Safari's bars), on its side (734x343, the island's
59 px and the home bar's 21 px emulated by rewriting `env(safe-area-inset-*)`)
and the iPhone SE (375x548). Everything else here is Chromium.

    scripts/uiqa-webkit.sh [OUT] [CHECKS]          # all six; on the CI runner
    UIQA_WEBKIT_SERVER=0 scripts/uiqa-webkit.sh    # the crawl page's checks only

| check | target | fails when |
|---|---|---|
| WK-1 session lapse | demo server, through `crawl/authgate.py` (a stand-in for Authelia behind the proxy) | back on screen after Homeframe's session, the proxy's or both ended, no sign-in page within 6 s, "Offline since" or JSON on the glass, or signing in does not land on the board |
| WK-2 resume after 10+ min | demo server | hidden (visibilitychange, pagehide, freeze), the network gone, the clock frozen and jumped 10.5 min, then shown: "Offline since" after coming back, not connected or no fresh `states` within 2 s, or the tier changed over the time away. Variants: socket dropped, socket half-open, shown before the timers run, back-forward cache |
| WK-3 keyboard over a field | crawl page | Recipes search, Find music search, Send a photo caption: with the layout 55 % tall and the field brought into view, the field or its button not wholly on the glass, the page behind moved, or the field lost focus |
| WK-4 pinch-zoom | both | the meta viewport turns pinch off or lacks initial-scale=1, a field under 16 px, focusing a field leaves the scale off 1, touch-action turns pinch off on a large surface |
| WK-5 cellular | demo server, authgate throttled (300 ms, 750 kbit/s) and not | the music library, recipes or posters fetched in the first 5 minutes before they were opened (the clock run forward); requests and bytes reported for both links |
| WK-6 landscape | crawl page | Recipes (the book, a recipe) and music mode (now playing, the queue, the rooms): a control on the top layer under the notch or the home bar, a scroller whose end stays under the home bar, the music-mode audit, or Close/Back outside the safe area or covered |

`crawl/authgate.py` is the network as well as the proxy: `lapse()`, `down()` /
`up()`, `stall()` (sockets left open with nothing behind them), `throttle()`,
and a log of every request with its bytes. WebKit has no network emulation in
Playwright; this is it.

What WebKit on Linux does not have, and so these do not prove: the iOS
keyboard (it is emulated as a shorter viewport; iOS keeps the layout and pans
the visual viewport), real safe-area insets (rewritten into the CSS), pinch
(no visual-viewport scale control), iOS's own freezing of a backgrounded tab
(emulated with events and a frozen clock) and its process killing, Low Data
Mode (Safari tells a page nothing about the link), and Authelia itself
(authgate behaves as NPM's `auth_request` does, a 302 on every request and on
the socket's upgrade). The image is Playwright 1.62 (WebKit 26): 1.49's
WebKit 18.2 renderer crashed on the runtime under `is_mobile`.

