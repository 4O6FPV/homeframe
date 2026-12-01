# UI sign-off (2026-11-28)

An independent pass over every surface at a consumer-device bar, after the
rounds in [UI-QUALITY.md](UI-QUALITY.md). The job was to find what is still
wrong, including what nobody had reported. The matrix below is surface × area.
Each cell names the check that covers it, and the check is automated wherever it
could be, so it stays.

## Key

**Evidence**
- *gate*: the crawl gate (`tools/uiqa/crawl`), in CI.
- *edge*: the gate on the edge house (`?data=edge`, `scripts/uiqa-crawl.sh edge`, and in the full set).
- *unit*: a vitest or pytest test.
- *probe*: a Playwright script at the device's glass, including a fake clock and a time zone (method below).
- *code*: review only.
- *device*: on the real device. These still need the lead's go-ahead (walls busy, rooms occupied).

**Status**
- **pass**: checked, nothing wrong.
- **fixed (branch)**: found and fixed on that branch.
- **open**: found, not fixed. The owner is named.
- **todo**: not checked yet.

## Matrix

Surfaces: Wall = kitchen and bedroom (Pi 5); Desk = Pi 3 low tier; Bedside = Tab A11; Liv tab = living room tablet; Phone = web behind Authelia; TV = Shield and Streamer.

### Data

| Area | Wall | Desk | Bedside | Liv tab | Phone | TV |
|---|---|---|---|---|---|---|
| Long / unbroken / emoji / CJK / RTL names | fixed (signoff-edge-data, signoff-pictures); edge | fixed; edge | fixed: faces over the clock, tiles off the glass; edge | edge | fixed: pill and ⋮ squeezed to slivers; edge. Open: Arabic letters unjoined inside an LTR sentence (no `<bdi>`) | tv-comprehensive |
| Gone devices (unknown, unavailable, None, timestamps) | fixed: "Dryer None", raw ISO time (signoff-edge-data); edge | same | same | same | same | – |
| Many items (30 lights, 8 people, 40 list items, 30 events) | edge pass | edge pass | fixed (faces cap) | edge pass | fixed (faces cap) | – |
| Empty states (empty room, no events, empty week) | edge pass | edge | edge | edge | edge | – |
| Broken pictures (avatars, sent photo, art) | fixed (signoff-pictures) | same | same | same | same | – |
| 12 / 24 h, plurals, rounding | fixed: 24 h "at 20" (signoff-time). Open (low): AM/PM case drifts (ambient "pm" vs window "PM"), "60 min" for 58 min, "-5 minutes ago" | same | same | same | same | – |

### Connectivity and recovery

| Area | Wall | Desk | Bedside | Liv tab | Phone | TV |
|---|---|---|---|---|---|---|
| Server restart / deploy mid-use | code pass (jittered idle-gated reload, mount gate); fixed: 0.5 s reconnect storm when the server fails after accept (signoff-auth-expiry) | same | same | same | same | tv-comprehensive |
| Slow HA call drops the socket and reports a tap that worked as failed | fixed (signoff-ws-calls); unit | same | same | same | same | – |
| HA down: honest, timely, no flapping | fixed: cold-boot blame, flap on blips (signoff-status); unit | same | same | same | same | – |
| Sign-in lapsed (Authelia / session) | n/a (device token): a refused token gets a page that says so (signoff-auth-expiry) | same | same | same; fixed: a 404 for an unpublished board was JSON for good; now a dark page that looks again every minute (signoff-missing-board) | fixed: "Offline" for ever, then JSON on reload (signoff-auth-expiry); unit | – |
| Raw error text on the glass | fixed (signoff-errors); unit | same | same | same | same | – |
| Cold boot / reload first paint | fixed: the day photo at full strength at night, and the light ground before the bundle (signoff-night-boot); unit; device todo (grim at night) | same | same | same | same | – |
| Phone background → resume | – | – | – | – | fixed: a visibility ping and an immediate reconnect on resume, and the pill counts from when the page was seen again, so no "Offline since <long ago>" flash (signoff-resume, deployed) | – |

### Time

| Area | Wall | Desk | Bedside | Liv tab | Phone | TV |
|---|---|---|---|---|---|---|
| Midnight rollover, never reloaded | probe (fake clock 23:59 → 06:00): see Results | – | – | – | probe | – |
| DST | fixed: the agenda listed fall-back-day events twice, and "Tomorrow" was wrong on the 23 h day (signoff-time); unit in America/New_York | same | same | same | same | – |
| Clock on the minute | fixed: window clock up to 15 s late, photo frame up to 20 s (signoff-time) | same | same | same | – | – |
| Day / night palette timing | fixed: up to 59 min late after sunset or the night window (signoff-theme-minute) | same | same | same | same | – |
| Device clock wrong before NTP | open (low): nothing compares with server time before NTP's first sync. After the sync the minute clock is right within a minute (each tick reads the time again, on a timer that does not follow the wall clock). The kiosk starts after the network is up, so the window is seconds | same | same | same | – | – |

### Input

| Area | Wall | Desk | Bedside | Liv tab | Phone | TV |
|---|---|---|---|---|---|---|
| Pinch zoom left on a kiosk | fixed: reload at rest when zoomed (signoff-pinch); unit | same | WebView | WebView | n/a | – |
| iOS input zoom (fields under 16 px) | – | – | – | – | gate ZOOM (new): all fields 17 px, pass | – |
| Hover stuck on touch | code pass (all 25 `:hover` rules inside `@media (hover:hover)`) | same | same | same | same | – |
| Keyboard over the field | gate [keyboard] pass | same | native keyboard | native | WebKit check 3 (2026-12-01): Recipes and Find music pass; Send a photo's Send sat under the keyboard and now shares the caption's row. iOS's own keyboard pan is a hand check | – |
| Rapid / multi-touch, mid-transition | gate sequences + soak | | | | | tvcrawl |

### Overlays and visual

| Area | Wall | Desk | Bedside | Liv tab | Phone | TV |
|---|---|---|---|---|---|---|
| Stacking: alert + camera + timer + announcement | code pass (one arbiter, priorities, suspend/resume; snapshot timers cleared) | | | | | |
| Ghost on the glass | gate GHOST; see "Gate red under load" below | | | | | |
| Text fit at every viewport | gate FIT; edge | | | | fixed: Find music fits (phone music-mode redesign); edge titles (signoff-final); music mode on ten viewports | |
| Night: nothing bright | fixed (night boot). Open (low): intercom hang-up `#fff`, now-playing progress fill at .85 white, phone camera stills not dimmed | | | | | |
| Contrast | gate collects `lowContrast` but never judges it; the ratios it reports (1.1 on visible text) come from picking the wrong background, so it is not trustworthy yet: todo | | | | | |

## Findings (ranked)

### Critical: process

The gate is red under load on production code.
- **Seen:** the fast crawl at host load 24–32 on a0dc97e: kitchen 37 failures, phone 45. Most were GHOST ("the glass was not drawn again"), plus NAV-STACKED on Back-and-reopen at 60/90/110 ms, and ANIM-FILL-HELD on music mode.
- **Root of part of it:** 6963187 (layer-stuckfix: "never judged stuck by a starved loop") had not reached shore-up. The lead merged it as 0da0a81.
- **Why CI missed it:** the crawl ran only when the diff against the deployed base touched board code, and three TV-only merges shipped layer code the crawl had passed only on another tree. Fixed by `signoff-ci-crawl-tree`: ci.sh records the hash of the tree the crawl last passed on and crawls whenever it differs.

### High

| Finding | Branch |
|---|---|
| The glass showed the old minute for more than 10 s after the page turned it (kitchen, clean production 7db8a0d: grim bursts at about 10 frames/s from :58 to :09 on three boundaries, with the DOM read over DevTools turning at :00.0). The owner saw it flip "11:00 11:01 11:00 11:01". This is the Pi 5 stale-buffer fault. The window clock never settled its digit, and any small change over a still background (a timer, a tile, a title, a chip) is exposed the same way | signoff-time 69a4906 (clock), signoff-all2 620b943 (core/settle.js: every board change on the high tier) |
| A reload while resting dark (the bedroom at 23:00, not at night) would put the day photo up | signoff-night-boot 5f2c2c7 |
| Every idle wall with cameras spun a timer loop about every 4 ms, resting included. The Cameras still prefetch called `whenIdle` from inside its own idle callback, and an idle panel answers that with `setTimeout(0)`. Found by the idle-cost probe | signoff-idle-loop |
| A slow HA call (script, slow speaker) held the panel socket's read loop. The 5 s pong timeout dropped the socket and rejected the call: a tap that worked showed as failed | signoff-ws-calls |
| A phone whose Authelia or proxy session lapsed said "Offline" for ever while the server was fine; a reload showed raw JSON | signoff-auth-expiry |
| A reload at night (every deploy) painted the day photo at full strength on the bedroom wall; a board with no photo painted the light ground | signoff-night-boot |

### Medium

| Finding | Branch |
|---|---|
| "Home Assistant unreachable" on every cold boot, and flapping during Wi-Fi blips | signoff-status |
| Raw engine and client text in toasts | signoff-errors |
| Palette and phase up to 59 min late | signoff-theme-minute |
| DST duplicates; clocks off the minute; 24 h "at 20" | signoff-time |
| Faces over the bedside clock; glance lines running the tiles off the glass; raw "None" and ISO timestamps | signoff-edge-data |
| Emoji initials cut in half; broken pictures (empty circles, the broken-image box) | signoff-pictures |
| A kiosk left pinch-zoomed until the next deploy | signoff-pinch |
| Phone Find music: a nested 624 px scroller cuts "Whole house" mid-chip with 126 px of dead band below; at 360x640 the whole "Play in" row is hidden; Back overlaps the title | fixed by the phone music-mode redesign (02b5b7b); the crawl's phone board passes |

## Results of the probes

All emulation ran on the crawl harness (no house, no services), in the Playwright
image, with CPU capped. The scripts are kept with the evidence, outside the repo.

- **Edge house:** 5 boards × 8 screens, audit per screen.
  - Before the fixes: raw words on every board; the bedside tiles off the glass and its faces over the clock; the phone pill and ⋮ at 26 px and 22 px.
  - After: clean on all five.
- **Normal data at 12:13 (the widest clock), bedside / kitchen / desk:** clean.

- **Idle cost:** rAF callbacks and timers counted over 10 s on an idle board (kitchen day, night, music, rest; phone; bedside).
  - rAF: about 0.1 per second, and no running CSS animation on any board.
  - Timers: 20 per second from `whenIdle` (the loop above).
  - Real panels before the fix, chromium CPU over 60 s idle, as a percent of one core: kitchen 20 (another agent's A/B was running), bedroom 3, desk Pi 3 10.
- **Idle-loop fix on the real panels** (7db8a0d): chromium CPU over 60 s idle, as a percent of one core.
  - Bedroom: 3.0 → 0.3.
  - Desk Pi 3: 8.9 → 1.7 (renderer 7.5 → 0.7).
  - Kitchen: 30.8 → 1.1.
- **Night reload on the real bedroom** (grim just after the 7db8a0d deploy reload): black.
- **Pi clocks:** all three Pis run America/Los_Angeles, synchronised. The same zone as the house's other hosts, so not a fault.

## Night of 2026-11-28: further results

| Area | Result | Branch |
|---|---|---|
| Clock on the glass (kitchen, grim at about 18 frames/s, DOM read over DevTools at the same time) | Production (control injection): the glass went old → new → old (back to the old minute at 0.28 s), or kept the old minute for more than 9 s. With the fix: it turns 20–60 ms after the DOM and never goes back (5 boundaries) | signoff-time 69a4906 |
| A general settle for every board change (core/settle.js) | Works, but costs the House open a late frame: slide median 27 ms against 22–24 ms without it (2 interleaved rounds of 10 opens). Shipped off (`SETTLE_BOARD = false`); open | signoff-all2 |
| Idle CPU after the idle-loop fix (real panels, 60 s, % of one core) | Bedroom 3.0 → 0.3; desk 8.9 → 1.7; kitchen 30.8 → 1.1 | signoff-idle-loop |
| Contrast (WCAG AA) | The audit misread `color(srgb …)`, which is where every 1.1:1 came from. Real cases: the music stand-in letter (now aria-hidden: it is art); the bedside night face at 2.1–2.5:1 and away faces at 3.6:1, both dim by design and listed for the owner. The gate now judges contrast | signoff-contrast |
| A test that reads CSS was never run by CI | design-rules.test.js was red on production (the phone music-mode cq font). ci_select now runs every test that reads a stylesheet whenever one changes; the letter is on the ledger with its reason | signoff-css-tests |
| An alert pill at night | The amber pill was full #ffc266 on the bedside at night. Now half strength | signoff-night-pill |
| Times in words | "60 min" for 58 minutes, "-5 minutes ago" for a time ahead | signoff-wording |
| A service-worker shell after a deploy on a slow network | The page ran the old bundle and never learned it was stale. The shell now says its build | signoff-stale-shell |
| Camera stills | No timeout: a half-open fetch hung for ever without a service worker. Now 8 s | signoff-snapshot-timeout |
| Soak (300 bursts, kitchen; alert, popup, toast, rest, night and music arriving mid-sheet) | 3 violations, all the invariants' own false positives (a note caught inside its 450 ms leave; the playing bar's song-long glide). Invariants fixed; soak rerun | signoff-inv |
| Desk Pi 3: House > Watch after Find music and music mode | The panel hung for 8–17 s, then nothing opened: the keep (two pages on the low tier, Find music pinned, the menu on the glass) dropped the page it was just given, so openKept and openUnbuilt called each other until the stack gave out. Found by the edge crawl on the desk, profiled in the harness. Fixed: a page is never dropped as it is put | signoff-keep-loop |
| A room with no devices | Opened a blank page with only Back and close. Now shows its name and "Nothing in this room yet" | signoff-empty-room |
| Back from a recipe | Returned to the top of the book; the place is now kept (phone, 400 px down: before 0, now 400) | signoff-recipe-scroll |
| Back from a recipe on the glass | The recipe could stay on a Pi 5's glass (GHOST at depth 3, which the fast set never reaches) | signoff-recipe-glass |
| Day/night under a chip's press colour | The soak's THEME-MIDMOVE fired on a chip's 150 ms colour transition. Narrowed to the layers moving, which is what core/layer.js waits for | signoff-inv |
| A recipe being cooked | The panel rested five minutes into a recipe and closed it under the cook. A recipe on the glass now holds the panel awake for 45 minutes after the last touch | signoff-cook-awake |
| Phone recipe book | 480 px of content in a 372 px sheet: the search's keyboard button and every card's right edge were off the glass, and the sheet scrolled sideways (normal data, production). Fixed; the gate now fails a sheet that scrolls sideways | signoff-phone-recipes, signoff-inv |
| Real-device checks on 1d6dee1 | Desk: Music, music mode, then Watch opens in about 2.5 s, longest task 123 ms (it hung for 8–17 s before). Kitchen: wake, House, a recipe and Back all land; the clock's glass turns 10–60 ms after the DOM on five boundaries and never goes back. Idle chromium CPU: kitchen 0.4 %, bedroom 0.3 %, desk 1.7 % | – |
| Crawl's phone profile | It ran with a desktop user agent, so the phone got the wall's on-screen keyboard where a real phone has its own. The phone profiles now use a mobile user agent | signoff-inv |
| A phone on a slow network (production through the LAN, DevTools 3G at 400 kbit/s, mobile user agent) | The runtime went out uncompressed (650 KB of JavaScript, 307 KB of CSS), by the server and by the proxy, so the bundle took 20 s. Now gzip on /assets, /pages and /fonts: 217 KB and 50 KB. The phone's hello is 14 KB and its states 72 KB. Open: on a phone, the pages built ahead in idle time (music library, recipes, posters) spend mobile data nobody asked for yet | signoff-gzip |
| A phone's session lapses (production, signed in, cookies cleared, then the socket dropped) | Within 2 s the page is on the sign-in form, with next= pointing back to the board. It used to sit on "Offline" for ever and then show JSON. Pass | signoff-auth-expiry (deployed) |
| Full traced crawl (every board and variant, frames judged) on all6 | Kitchen: clean by day, at night, after a wake. With music playing, the speaker tile cut a long title mid-letter (fixed: the value is no wider than the tile, so it ends in an ellipsis). With an alert up, the amber pill had no pressed look (fixed). The other boards are still running | signoff-tile-ellipsis, signoff-pill-press |
| Home Assistant down, server fine | No board said so (only the retired status strip did): tiles kept their last values and taps failed. The connection pill now says "Home Assistant isn't answering · as of …" once the outage has lasted 20 s | signoff-ha-pill |
| A page pushed over another (after heavy use; real kitchen, grim crop, about 9 frames/s) | Production: on every push one or more frames show the room's sheet and the light's page drawn through each other (the stacked page faded in over what it covered for 140 ms). Tried: sliding the page in whole from the right (worse frames, pops); hiding what it covers at once (the board showed through the backdrop). Shipped: the page comes in opaque and slides its 6 %. grim: no mixed frame in 3 of 3; 50 traced pushes (Recipes over House, a light over its room) with no stuck layer. The first push frame lands about 20 ms later (it draws the page instead of a transparent one) | signoff-push-slide |
| Crawl: a row under the foot of a long list (edge data, kitchen and bedroom) | The crawl reported "Not responding" rows as opening nothing. A crawl bug: it counted a control as hittable when the touch hit the page behind it. Now a control is only hittable where the touch lands on it, and anything else is scrolled to the middle first. On the glass, the row opens | signoff-inv |
| Desk stage remote (TV on, 720 px glass) | The compact remote had 53 px keys and 47 px chips against the desk's 74 px floor. Now at the floor; the TV card still fits | signoff-desk-dpad |
| Night under music mode's grow (soak, kitchen, 300 bursts) | Night came while music mode's detail screen was still growing (1 in 300). The night switch now waits for a detail screen's own animation too | signoff-night-detail |
| Low-tier stage art | The crawl called the dimmed album art "half drawn" (9 times on the desk). It is dimmed on purpose; listed | signoff-inv |
| A board unpublished in the admin (tablet, wall) | The screen showed the JSON 404, white, until somebody reloaded it. Now a dark page says so and looks again every minute; an API client keeps its JSON | signoff-missing-board |
| A tablet page that stops answering | Nothing listened for the WebView's unresponsive reports, so a page stuck in a loop stayed frozen. Now the renderer is ended after 20 s and the board is loaded again | signoff-tablet-hang |
| A phone on mobile data | Pages were built ahead in idle time, fetching the library, recipes and posters. Not on a cellular, 2G or 3G link, or with the data saver on. Safari does not say: a phone there now builds nothing ahead (WebKit check 5, 2026-12-01) | signoff-save-data |
| Nothing playing (music sheet, stage) | The three choices were pushed to the end of an empty row, 250 px in from every other left edge. Now they start at the left | signoff-np-chips |
| Arabic names (edge house) | "سارة 2" reads correctly: the number is on the name's left, as the bidi algorithm puts it. In the crawl container the letters are drawn unjoined because it has no Arabic font; check on a device with real Arabic names before calling it | – |
| Phone recipe book with the keyboard up (mobile user agent; 390x844, 390x450 as a keyboard-shrunk window, 844x390 landscape) | Back, the close and the search field stay apart and on the glass at every size. The Back/close overlap seen earlier came from the wall's on-screen keyboard, which the crawl wrongly gave the phone (desktop user agent; fixed in the gate). A real phone keeps its layout height when its keyboard opens (Chrome and Safari resize only the visual viewport), and the search is at the top of the sheet, so the field stays in view | – |
| Midnight rollover (fake clock, America/New_York) | Kitchen date turns at 00:00. Pass | – |
| 2 h uptime (fake clock, music playing) | DOM 666 → 670 nodes, no running animations. Pass | – |
| Night: popups and toasts (emulation) | The announcement card is dark at night. Pass | – |

## Final pass (2026-11-28 evening, on shore-up 4b6dc8ba, then 940cb8ed)

The boards the night's full run had not reached, crawled with the full set
(depth 5, frames traced) on the fixture house, in the Playwright image at
3 CPUs. No real panel was used.

| Run | Result | Branch |
|---|---|---|
| Kitchen, media stage | 52 surfaces, 72 presses. The Weather Back GHOST came back at host load 4.3 (404.7 ms against the 400 ms budget; 413.2 ms at load 11.2 the night before). See the next row. Three FRAME blanks: see "levels swept up" | – |
| Weather Back, measured on its own (kitchen, day and stage, three times each) | Untraced, the page is gone 130–210 ms after the touch, like every other page, with no long task. With screenshot tracing on (what the full set does) it is 255–332 ms, and under the crawl's own load 405–413 ms. In the crawl it is the slowest Back of 64 (the next is 269 ms): it is the biggest page to fade in software raster with a screenshot per frame. Not a fault of the board; it stays red in the traced full set until the kitchen confirms it (open, low: one `realdrops.py` Back on the kitchen when it is free) | – |
| Levels swept up on every open (kitchen stage, bedside stage, living room tablet day and edge: 10 FRAME blanks) | **Fixed.** A sheet was painted after it was put on the glass, so every level in it (a light's brightness, a room's group level, a speaker's volume) slid its fill up from the slider's minimum under the push: 62 → 710 px over 250 ms on every light page, day and stage alike. Now painted before: the fill is whole in the first frame | signoff-final ede68d1 |
| Phone, normal data | 49 surfaces, 71 presses. Three SCROLL-JUMPs after a Back (Weather, a camera, a blind): the crawl's own. It scrolled every open sheet to the top before pressing Back, the page under too, and then read the page under's place as a jump once the host was slow enough. On the harness Back keeps the place (394 px before, 394 after). **Fixed in the crawl**: only the page in front goes to its top, so a Back that loses the place still fails | signoff-final 5271417 |
| Bedside, media stage | 45 surfaces, 62 presses. The two FRAME blanks are the levels above (fixed). The two keyboard sequences were skipped, so red: they opened Recipes, which the bedside hides. **Fixed in the crawl**: they use Find music's search when there is no Recipes; both now run and pass (Back with the keyboard up stays on Find music, a second Back leaves) | signoff-final a233da5 |
| Living room tablet, day / edge data / media stage | 50, 80 and 52 surfaces; 69, 111 and 72 presses. Only the level sweeps above (2, 5 and 2): nothing else. On the stage both keyboard sequences pass | – |
| Phone music mode, `phone_music.py --set full` (ten viewports × seven states, and every phone sheet) | 65 of 66 clean, landscape included. Red: on a 360x640 Android the up-next row left its title 162 of 328 px (MM-ROW; the words still wrapped to two lines, nothing cut). **Fixed**: the grip's 6 px margin is gone and the art sits 10 px from the words; rerun on the merged build: 360x640 (four states), landscape (three states) and the small iPhone, 0 failures | signoff-final cd0c9b9 |
| Phone and phone away, normal and edge data (the fixed crawl) | 49 / 42 surfaces by day, 78 / 71 on edge data: 0 failures by day, 4 phone sequences pass. Find music fits at 390x844 (the open row above is closed by the phone music-mode redesign). Edge data: a light named with one 40-letter word ran its page 586 px wide in a 372 px sheet. **Fixed**: a sheet title breaks inside a word it cannot break otherwise (372 of 372) | signoff-final bd72017 |
| Phone, media stage | The room's TV in an app put a phone on the tablet's media stage (its remote poll paints the stage past the phone's own update): the stage covered the pill, the faces and the menu, and its parts overlapped (FIT, both phone boards; a flash on its Back). **Fixed**: no stage on a phone, which has its own player; the full set no longer crawls a phone's stage | signoff-final 2a52434 |

## Where each kind of screen stands

What is verified, and how. "Crawl" is the gate on the fixture house at the
device's glass (viewport, pixel ratio, touch floor, tier, user agent); "device"
is the same crawl or a probe on the real screen over DevTools or adb.

| Screen | Verified | How | Known limits |
|---|---|---|---|
| **Walls, Pi 5** (kitchen, bedroom; 1920x1080, high tier) | Every page and Back, fit, touch floor, raw words, press feedback, ghosts and layers, invariants after every settle, glitches between settles; day, night, music, alert, after a wake, after the heavy pages, after 50 cycles, edge data, cold first opens, the media stage. Clock on the glass, night boot, idle CPU, push without double exposure | Crawl, full set (kitchen in every state) and fast set on every UI change; soak (300 bursts); device: crawl round 4, grim against DevTools for the clock and the push, idle CPU over 60 s | The Pi 5's stale-buffer fault can only be seen with `staleglass.py` / grim on the panel, never in the crawl. The general board settle (core/settle.js) ships off; only clocks settle. The Weather Back in the traced full set (above). Evening `saturate` filter on tiles still costs the Pi 5s a pass (desk-perf follow-up) |
| **Desk, Pi 3B** (1280x720, low tier, software compositing) | The same crawl at the low tier (no GHOST repaint judgement: nothing to converge), edge data, the House > Watch hang (fixed), touch floor 74 px including the TV remote | Crawl full and edge; device: the desk probe (`desk/dk.py`: long tasks, Event Timing) | Weak hardware. desk-perf (in production since 940cb8ed) took press feedback from 136 to ~48 ms and Back from Find music from a 490 ms task to none; heavy first opens (Find music, music mode) still take a few hundred ms. Frames are not judged on the low tier |
| **Tablets** (bedside Tab A11 1006x601, living room 1280x800; app 0.10.2) | Crawl at both glasses, day, edge data and the media stage with an Android user agent (its own keyboard: Back puts it away first); device: both tablets crawled through the WebView (fit 63/63, press p50 14 ms on the living room tablet), hang watchdog (a stuck page is reloaded after 20 s), the unpublished-board page | Crawl full set; device crawl over adb; app unit tests | A tablet's WebView answers ~40 ms later than the walls (its first frame after a touch). Samsung can switch wireless debugging off on a Wi-Fi reconnect; the server now falls back to adb on 5555 |
| **Phones** (web behind Authelia; 390x844 in the crawl, eight sizes for music mode) | Crawl with a mobile user agent (the phone's own keyboard), normal and edge data, the away board, the scroll-and-Back sequence; music mode on ten viewports including Safari's bars and landscape (MM-FIT, MM-HEAD, MM-NEST, MM-TABS, MM-ROW, MM-END, LEAK, SHEET); iOS input zoom (fields at 17 px); sign-in lapse → sign-in page (production, signed-in phone); gzip on a 3G link; no building ahead on cellular or data saver | Crawl full set + `phone_music.py --set full`; production checks over the LAN with DevTools throttling | The crawl is Chromium. Safari's engine is measured by the WebKit phone checks below (WebKit 26 at iPhone glasses); what WebKit on Linux cannot show (Authelia itself, iOS's keyboard and pinch, iOS freezing a tab) is left to the two hand checks |
| **TVs** (2 Shields, 2 Google TV Streamers; app 0.16.x) | Home walk, focus graph both ways, key-to-frame latency (median 27–29 ms), every end state, music mode, alert chips, leaving for apps and back, the Sofabaton and Harmony remotes replayed, a 2 h soak (7,015 keys, memory flat) | `tools/tvcrawl` on the real TVs (adb), uiqa screenrecord with the QA build's frame pulse ([UI-QUALITY.md](UI-QUALITY.md), TV rounds 1–3, and the living room night pass) | Real playback only on the office and bedroom; the living room Shield's full end-state run was interrupted (the house slept it). screenrecord on a TV delays frames when nothing moves (see the uiqa README) |

## Checks only a person with a phone can make

Both people in the house use iPhones, so the six checks below were first run in
**WebKit** (Safari's engine), at iPhone glasses, on 2026-12-01:
`scripts/uiqa-webkit.sh` (`tools/uiqa/crawl/webkit_phone.py`, the uiqa README
says how). Checks 1, 2 and 5 run against a real server with the demo house and
its public phone account, behind a stand-in for Authelia (`crawl/authgate.py`:
a 302 to a sign-in origin on every request and on the socket's upgrade, as
NPM's `auth_request` does); 3, 4 and 6 run on the crawl page. Devices: iPhone
15/16 portrait (393x659 with Safari's bars), on its side (734x343, the
island's 59 px and the home bar's 21 px written into `env(safe-area-inset-*)`)
and the iPhone SE (375x548).

| # | Check | WebKit result | What WebKit proves | What it does not |
|---|---|---|---|---|
| 1 | Session lapse → sign-in → board | Pass. Homeframe's session ended elsewhere: its sign-in form in 0.28 s, then the board. The proxy's session lapsed: the proxy's sign-in in 0.16 s, then straight back to the board. Both: the proxy's, then Homeframe's, then the board. No "Offline", no JSON | Safari's engine follows the proxy's 302s for the page, refuses the socket, and `fetch(redirect: 'manual')` gives the `opaqueredirect` the sign-in probe needs | Authelia itself (its cookie domain, its second factor, its own redirect page) |
| 2 | Resume after 10+ min | Pass after a fix. Hidden, network gone, clock frozen and jumped 10.5 min, back: socket dropped, half-open, shown before or after the timers ran, and a back-forward navigation: connected and a fresh state in 0.03–0.41 s (a fresh state 1.06 s when half-open), no "Offline since" | The pill, the reconnect and the 5-minute resume reload in Safari's engine, timers and events in either order | iOS's own freezing and process kills; WebKit here loaded the page again rather than restoring it from the back-forward cache, so a restored page is not exercised |
| 3 | Keyboard over a field | Pass after a fix (Send a photo). Recipes and Find music: the field and its row at 148–259 px, above the keyboard on both phones, the page behind still | With a 55 %-tall glass and the field brought into view, the field and its button both stay on the glass; nothing behind moves; the field keeps focus and takes text | The iOS keyboard keeps the layout and pans the visual viewport; that pan is not emulated |
| 4 | Pinch-zoom, then rest | Pass for what WebKit can check: `initial-scale=1`, pinch not turned off, every field 16–17 px (no focus zoom), the scale still 1 after focusing each field, no surface with `touch-action` that blocks pinch | That nothing on the page stops a person zooming or makes Safari zoom by itself | A pinch and its release: WebKit on Linux has no visual-viewport scale |
| 5 | iPhone on cellular / Low Data Mode | Pass after a fix. First 5 min of the board: 40 requests, ~925 KiB on Wi-Fi and on a 300 ms / 750 kbit/s link (the board in 4.3 s there); no library, recipes or posters until opened (before the fix: 46 requests, the recipes, the meal plan, recent media and the watch targets) | What the page fetches when the browser says nothing about the link, which is what Safari does (no `navigator.connection`, no Save-Data, no `prefers-reduced-data`) | iOS Low Data Mode itself, which a page cannot see. Of the ~925 KiB, ~430 KiB are the board's wallpapers rotating |
| 6 | Landscape | Pass. Recipes (the book, a recipe) and music mode (now playing, the queue, the rooms): nothing under the island or the home bar, the music-mode audit clean, Close/Back inside the safe area and the top element at its centre | Layout, safe areas as written in the CSS, reach | The real notch's insets as iOS reports them |

**Found and fixed** (each with tests):

- *Resume:* a notice painted while the phone was in the pocket (its timers run
  as it wakes) was the first thing seen on it: "Offline since …" until the
  socket was back. The pill is now judged again the moment the page is shown,
  and a notice younger than five seconds of being seen is taken down
  (`runtime/boot-status.js`).
- *Resume:* the tier's frame-rate sample (4 s after the first hello) taken
  while the phone was locked measured "0fps" over the time in the pocket and
  stepped the phone down to the low tier. A frame gap over 1 s or a hidden page
  is no measurement now; it measures again (`core/tier.js`).
- *Keyboard:* in Send a photo, Send sat two rows under the caption, under the
  keyboard on every iPhone. The caption and Send now share one row
  (`pages/window-photo.js`).
- *Cellular:* Safari never says what the link is, so a phone built Recipes,
  Meals and Watch ahead in its first seconds. A phone (the phone face, or a
  person's browser with a touch pointer) now builds ahead only where the browser
  says the link is not metered (`pages/window-keep.js`).
- *The demo image* died on its first start (`IsADirectoryError`): the screens'
  token file name had slipped into a `# noqa` comment (`demo/run.py`).

**Left for a real iPhone: two checks, five minutes in all.**

1. **The pocket and Authelia.** Open the board over mobile data, lock the
   phone for 10+ minutes, unlock: no "Offline since …", tiles current within a
   second or two. Then sign out at the Authelia portal in another tab and go
   back to the board's tab: Authelia's sign-in within a few seconds, and after
   it the board.
2. **The keyboard, a pinch and the side.** Send a photo: choose one, tap the
   caption: the caption and Send stay above the keyboard, the page behind does
   not move. Close it, pinch the board bigger, let go and wait: back at 100 %.
   Turn the phone on its side in music mode: Close reachable, nothing under the
   island.

The original wording of the six, for reference:

1. **iOS Safari through Authelia.** Sign in, open the board, then let the
   session lapse (or sign out in another tab) and come back. It must land on
   the sign-in page within a few seconds and, after signing in, back on the
   board. Never "Offline" for ever, never raw JSON.
2. **Resume after 10+ minutes** in the background. The pill must
   not show "Offline since …" before it reconnects, and the tiles must be
   current within a second or two.
3. **The keyboard over a field.** Search in Recipes and in Find music, and the
   photo caption in Send a photo: the field and its Send or Save must stay above
   the keyboard, and the page behind must not scroll.
4. **Pinch-zoom, then leave it.** It should be back to 100 % at rest.
5. **An iPhone on cellular / Low Data Mode.** Open the board on mobile data and
   look at the data used in the first 5 minutes: the library, recipes and
   posters must not be fetched until opened.
6. **Landscape.** Recipes, and music mode (now playing, the queue, the rooms):
   nothing cut, nothing under the notch, Close reachable.

## What runs on each change (standing policy)

The aim: a normal change is tested and deployable in 10–20 minutes, and the
expensive checks run when what they guard has changed, once. `scripts/ci.sh`
picks the sets from the diff ([CI.md](CI.md)); the times are medians of the
last 60 runs on the build host.

| Change | Runs | Typical |
|---|---|---|
| Docs, deploy files, scripts | `check-private` only | seconds |
| A backend module | its pytest files and their importers' (two levels), ruff | 1–5 min |
| A shared backend file (`settings.py`, `models/*` incl. `tiers.py`, `app.py`, `context.py`, test doubles, the lockfile) | the whole backend suite | ~24 min: batch these, never one per fix |
| Frontend sources (`frontend/src`, `frontend/runtime`) | `vitest related` at two clocks, eslint, tsc for .ts, every test that reads a stylesheet when CSS changed, **and the crawl's fast set** (kitchen with sequences and cold opens, phone, living room tablet stage) | ~20 min, of which the crawl is ~16 |
| `tools/uiqa`, `tools/tvcrawl` | their unit tests (and the fast crawl, as it is the gate) | 1 min (+ crawl) |
| TV app / tablet app | that Gradle module's unit tests and lint, one Gradle run at a time; then the `tvcrawl` home walk on one TV before pushing to all | ~4 min + 5 min |
| Home Assistant integration | `test-ha-integration.sh` | minutes |

**On demand, once, not per fix:**

- `scripts/ci.sh --full` (every suite and the crawl's full set, ~1.5–2 h at
  `CI_CPUS=3`): before a release; after a change to the layer and motion core
  (`core/layer.js`, `core/motion.js`, `core/glass.js`, `pages/window-nav.js`,
  the arbiter) or a new board, profile or tier. Read a red there against this
  document's known limits before acting on it.
- `scripts/uiqa-crawl.sh edge`: after a change to how names, values or times
  are written on tiles and rows.
- `python3 -m tools.uiqa.crawl.phone_music … --set full`: after a change to the
  phone's music mode or phone sheets.
- The soak: after a change to how layers open and close.
- On a device, only for what emulation cannot see: `fidelity.py` (and
  `staleglass.py`) / grim on a Pi 5 for paint, press and layer changes
  (UI-QUALITY.md, "The transition fidelity probe"), the desk probe for low-tier performance,
  `tvcrawl` for the TV app, and the hand checks above for anything Safari.
- Nightly, when the host is quiet: `ci-nightly.sh` (the full suites).

**Never** run full gates from parallel agents: one `ci.sh` at a time (it
locks), at most about four agents building on the house's host, and each agent
runs only the tests for its own change.

## Still open

- **Weather Back on the kitchen**, once, with `realdrops.py` when the kitchen is
  free: the traced full set calls it at 405–413 ms against 400 (above). Until
  then the full set's kitchen stage shows that one GHOST.
- **Night boot on the kitchen**: grim during a deploy reload at night. The
  bedroom was black.
- **Arabic names** on a device with an Arabic font (the crawl container has
  none).
- **The general board settle** (core/settle.js) is superseded: core/glass.js
  `watchGlass` gives every change a 2 px tail of frames (UI-QUALITY.md,
  "Frames that never reached the glass"). The platform fix, a newer Mesa on
  the Pi 5s, is the follow-up.
- The six hand checks above, with a phone.
