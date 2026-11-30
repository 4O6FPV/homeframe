# UI quality program

Goal: Homeframe feels like a finished consumer product on every surface (TVs,
wall panels, tablets, phones, e-ink), not a set of features. Nothing ships on
"it renders"; it ships when the use cases below pass on real devices,
measured, and survive an adversarial pass. docs/MUSIC-MODE-QA.md is the music
part of this.

## 1. Standards (what "good" means)

`docs/UI-STANDARDS.md` (researched from platform guidelines and usability
literature: Android TV / Google TV design and focus guidance, Material, Apple
HIG, WCAG 2.2, 10-foot UI practice, touch-target and latency research)
turns into checkable rules, for example:

- **Response:** visible feedback to a tap/press within 100 ms; a sheet or
  screen open within 300 ms; never a blank, flashed or half-drawn frame
  (background over foreground, a layer before its content).
- **Motion:** only composited properties (opacity, transform); no dropped
  frames during transitions on the weakest supported device of each class.
- **Fit:** nothing cut off, overlapping or scrolling sideways at any supported
  size; text never reflows on a tick.
- **Remote:** D-pad only navigates; one visible focus; no traps; Back is never
  a dead end; media and volume keys do what they say.
- **Touch:** targets ≥ 44 px (larger on walls); one tap, one action; keyboards
  never hide what you're typing into.
- **Consistency:** one component set: a sheet, list, button, slider or
  confirm behaves the same everywhere.

## 2. Use cases (what people actually do)

`docs/USE-CASES.md`: journeys per person and situation (at home, away, guest,
night, morning, cooking, watching TV), each with steps a person would take on
each surface and acceptance criteria. Every journey gets an automated script
where possible and a manual device check where not.

## 3. Evidence (how we know)

A capture toolkit that records what the screen actually showed, not what the
code thinks it showed:

- **Walls (Chromium):** DevTools screencast frames + performance traces per
  interaction; tap-to-first-change, frame gaps, long tasks.
- **TVs and tablets (Android):** `adb screenrecord` video + key/tap injection;
  frames extracted and analysed. The TV's D-pad gate, `tools/tvcrawl`: a
  focus-graph crawl, scripted walks (Back lands where you were) and atrace key →
  frame budgets, run before every TV release.
- **Phones:** Playwright device emulation + real-phone spot checks.
- **Analysis:** frame-by-frame diffs flag flashes (a frame that is mostly
  background, a brightness spike), dropped frames, late feedback, layout
  overflow, focus loss; contact sheets for human review.

Runs per surface × use case; results recorded with frame evidence.

## 4. The loop

1. Run every use case on every surface; collect findings (numbered, with
   evidence).
2. Group findings by root cause; fix at the shared layer.
3. Re-run everything (not just the failing case); compare numbers.
4. **Adversarial pass:** try to break it: double taps, taps mid-animation,
   rapid A-then-B, Back spam, long-press everywhere, rotate/resize, network
   drop, server restart mid-action, two screens changing the same thing,
   empty and huge data, slow images, a device asleep.
5. Repeat until a full run is clean. Gates go into CI where they can.

## 5. Features in this program

- **Per-person phones:** each person's own phone board, and an automatic
  **away** board for whoever isn't home (each person independently), switched
  live by presence.
- **Voice search:** a mic button in search; the room's voice satellite chimes
  and listens; the recognised text fills the search. Only on an explicit press.
- **Music mode** to the standard of docs/MUSIC-MODE-QA.md on every surface.

## 6. Interaction architecture (root causes, not symptoms)

Bugs kept appearing on the walls and TVs because each feature brings its own
sheet, layout and timing, nothing decides which surface is in front, and
nothing says when a task deserves its own page. The review fixes the
structure:

- **One navigation model per surface.** Walls and tablets: a stack of pages
  (slide in/out, Back) for tasks with depth (music, cameras, rooms, settings);
  sheets only for quick, shallow actions (one decision, one control). A sheet
  that grows a second level becomes a page. TVs: screens with a focus map
  (docs/MUSIC-MODE-QA.md section 0), no overlays stacking on overlays.
- **One arbiter for what is in front.** Camera popups, alerts, timers ending,
  rest/screensaver, presence reroutes, music mode opening, voice feedback and
  user-opened sheets all ask one manager; it has a priority order, queues or
  defers lower ones, and never lets two animate at once or one tear another
  down mid-gesture. Nothing changes under a finger.
- **One layout system.** Every page declares how it adapts per surface class
  (wall, desk/low tier, tablet, phone, TV) instead of fitting by accident; no
  fixed pixel rows that cram; content that doesn't fit gets its own page or a
  "more" step, never shrinks below the touch/text minimums.
- **One component set** with built-in pressed states (< 100 ms), loading and
  empty states, and composited motion only.
- **A user's-eye review**: walk every menu as a first-time user and as a
  hurried one, with the adversarial list from section 4, on the kitchen and
  bedroom walls, a tablet, a phone and two TVs; anything confusing, crammed,
  hidden or slow is a finding, with frame evidence.

### Built so far (walls and tablets, 2026-11-26)

- **The arbiter:** `frontend/src/core/surface-manager.js`. Everything that
  wants the front calls `request({ key, layer, policy, show, suspend, resume,
  onEnd })`. Layers, low to high: `sheet` < `page` < `detail` < `notice` <
  `popup` < `alert` < `critical` < `alarm`. Policies: `preempt` (newest of its
  layer), `queue` (FIFO), `drop` (now or never), `defer` (waits for
  `ready()`), plus `maxWaitMs`, `exclusive`, same-key replace. A covered entry
  is *suspended*, not closed, and resumed when the cover ends. The front never
  changes under a held finger (`urgent` excepted) or during a running
  `transition(ms)`. A tap whose finger came down during a transition is
  swallowed, except Back and Close. `busy()` (a person mid-task) holds
  reloads, server page switches and board remounts (`runtime/mountgate.js`).
  `afterGesture(fn)` lands the server's rest after the finger lifts, and
  `rest()` ends what should not outlive a rest.
- **The navigation stack:** `frontend/src/pages/window-nav.js`. From the
  board, one thing's controls are a *sheet*; a task with depth (the house
  menu, a room, Find music, cameras, calendar, people…) is a *page*. Anything
  opened from what is open is *pushed*: it slides in, and the level under it
  is kept (laid out, not drawn). Back pops to it as it was left. Opening a
  route already in the stack goes back to it. A sheet that does not fit
  becomes a page in place. Routes give deep links inside the panel
  (`?nav=house/rooms`, `openPath`).
- **Migrated:** the window's attention card (camera popups, announcements,
  alerts, cook timers, sent photos), the house menu and all its entries, the
  room page (tile and Rooms), Find music / Watch / Recipes / Meals (kept
  pages), the speaker sheet → Find music, the detail screens (music mode),
  the server's rest, reconnect/publish remounts, and press feedback (on the
  touch, not the lift).
- **Not yet migrated:** the alarm ring and intercom cards (they draw over
  everything on their own), the classic boards' overlay host
  (`runtime/overlays.js`), the greeting card (it polls for a free glass rather
  than queueing with the arbiter), Find music's own two-column layout (the
  music agents' code), and the TV app (a separate focus model).

### TV loop, all four TVs (2026-11-27, app 0.16.2 → 0.16.4)

Measured with `atrace` on the TV's own clock (key event to the app's frame
drawn; works on release builds, unlike screenrecord's late stamping) plus
uiqa on the office QA build for blank/flash checks, and a uiautomator focus
dump after every key for the focus map.

| | Streamer (office) 0.16.2 | Streamer (office) 0.16.4 | Shield (living / bedroom) 0.16.2 |
|---|---|---|---|
| Home D-pad, key → frame | median 66, max 198 ms | median 36–43, max 49–56 ms | median 32 / 37, max 62 / 124 ms |
| Tab switch (New in Plex row) | 106–198 ms | 35–49 ms | – |
| OK held like a thumb, first frame | (no press state) | 45 ms | – |
| Open Settings / Weather, uiqa first change | 213 / 279 ms | 178 ms (adb's OK has no hold) | – |
| Back to Home, key → frame | 35 ms | 35 ms | 27 ms |
| Music mode stage, key → frame | – | median 24, max 38 ms | – |
| Home idle 60 s (uiqa) | – | 0 moving frames | – |

Fixed (see the commits): Home's focus map (the left column was reachable only
by a quick double press; Left from the right column landed on the tab row; the
poster preview made Up skip the tabs), semantics work for the app's own key
service, tab switches composing in the highlight's frame, no press state, arrows
that changed settings and light brightness, music mode opening on "Leave", the
top right unreadable over a poster's backdrop, a speech-to-text silence line
searched as words, R8.

Open: a crash or force-stop of Homeframe leaves the TV on the app underneath
(YouTube on the living room Shield) until someone presses Home; the voice listen
ran 18 s on silence (VOX-5 wants 8 s); cameras' favourite is hold-OK only
(DPAD-11); Now playing's "Here" is unclear and its room list disagreed with
music mode's; the search field's focus is a thin outline only (DPAD-3); the
music-mode search field's placeholder is cut off. Not run: Cast takeover (no
session; the music agent owned it), volume/mute keys (adb-injected keys bypass
KeyService), morning/night screens (outside their hours), the ambient view on
the final build.

### TV exhaustive crawl (2026-11-27, bedroom Shield, 0.16.6 → 0.16.7, branch crawl-tv)

Every reachable screen walked with the D-pad on the bedroom Shield: a
uiautomator focus dump after every key, a screenshot at each stop, a focus-graph
crawl of Home and the music mode stage (each arrow, then its opposite: does it
come back?), `atrace` key → frame on the TV's clock, and a virtual HID remote
for held and mashed keys. Music mode ran on a QA build's pretend session
(nothing reached the server or a speaker). The TV stayed silent: nothing
played, and OK was pressed only on named elements that open a screen. The crawl
is now a repeatable gate: [tools/tvcrawl](../tools/tvcrawl/README.md).

| Surface / check | 0.16.6 (before) | 0.16.7 (after) |
|---|---|---|
| Home: arrow then its opposite comes back (graph crawl) | **fail**: 9 irreversible of 34 elements. Up from Search or All apps and Down again landed on Cameras; Up from any poster to the tabs and Down again landed on the first poster. An OK meant for Search opened Hulu | **pass**: the app row, the poster row and the room's buttons remember their place (Google TV rows) |
| Home idle, 60 s (atrace) | **fail**: the whole screen redrawn once a second (22 frames / 4 s), for nothing visible | **pass**: no frame drawn in 12 s; the clock's 5 s check composes nothing |
| Home arrows, key → frame | median 30 ms, max 111 ms | median 32–36 ms, p95 107 ms (presses at a row's end draw nothing and are not counted) |
| Plex preview: one highlight | **fail**: the preview's white Resume button looked highlighted while the highlight was on a poster | **pass**: primary buttons are glass with an edge; white means focus only |
| Settings: open, adjust (OK, ◀ ▶ shown), Back leaves adjust, Back home on the gear | pass | pass |
| Weather: open, arrows, Back on its card | pass | pass |
| Search: box, OK types, Back closes the keyboard | box, keyboard, results pass; after the keyboard's Back the highlight fell to the Recent row (seen on a 0.16.7 test build, same path) | **pass**: Back closes the keyboard and typing together, highlight on the box; Back again home on the Search tile |
| All apps: grid, Back on its tile | pass | pass |
| Cameras grid (muted): tiles, pages, Back | pass | pass |
| Cameras: favourite button, Down | **fail**: Down landed on the far tile, and the button's camera changed with it | **pass**: Down returns to the camera it names |
| Music screen: Left from the playlists | **fail**: Left landed on Now playing and swapped the pane away | **pass**: Left returns to the tab showing |
| Music mode stage: Up/Down (graph crawl) | **fail**: 6 of 11 not reversible; Down from play/pause went to Join at the far left | **pass**: straight down to the nearest control, the opposite key undoes it |
| Music mode: Rooms, Queue, End (confirm on Keep playing), volume adjust | pass | pass |
| Music mode search: Back levels | **fail**: three Backs (keyboard, an invisible typing state, the panel) | **pass**: two (keyboard and typing, then the panel) |
| Music mode ambient after 3 min; OK wakes it and presses nothing | pass | pass |
| Screensaver: any key leaves it, the key does nothing else, focus kept | pass | pass |
| Adversarial: 40-key mash, Back × 6, OK/Back mid-transition, Right/Left held 3 s | pass (held keys stop at the row's end, one highlight) | pass |

Fixed (branch `crawl-tv`):

1. **Rows remember their place** (`RowMemory` in FocusKit): coming back into the
   app row, the poster row or the room's buttons lands on the tile you left,
   if it is on screen, else the nearest. This is DPAD-5's "focusRestorer() on
   containers" done by hand (the framework's restorer would override the
   rows' own ends).
2. **Music mode stage:** Up/Down go to the control nearest across (laid-out
   centres), and the opposite key undoes the last Up or Down
   (`MusicModeLogic.moveFocus`, unit-tested).
3. **Idle Home stopped redrawing:** the alert chips' and the room buttons'
   one-second clocks recomposed and re-laid out Home's columns every second.
   The chips on Home need no clock; the buttons tick by the second only while a
   countdown runs. Now playing's and the ambient view's progress lines scale in
   the draw phase instead of re-measuring each second (MOT-1); Now playing's
   tick recomposes only its progress, not the whole pane.
4. **Keyboard Back:** the search box stays under the field (Home and the music
   search alike); the keyboard closing ends typing and puts the highlight back
   on the box.
5. **Music screen:** Left from the pane enters the tab rail on the tab showing.
6. **Cameras:** the favourite button's Down goes to the camera it names.
7. **Primary buttons** (Play / Resume on the preview, Open music mode, Stop
   listening): no white fill when not focused.

Open:

- The weather card's Left goes down-left to the thermostat chip (the only thing
  to its left); a diagonal, but the nearest.
- Music mode's volume in its adjusting state differs from focused only by its
  ◀ ▶ (with a white accent the fill is the same).
- Search results scrolled down show the cut-off foot of the row above under the
  box.
- A press at a row's end shows nothing (as on Google TV).
- tvcrawl on 0.16.7 test builds: home walk 15/15, graph 19 elements with 0
  irreversible arrows (stopped early when a camera chip took the highlight),
  latency median 36 ms / p95 107 ms; music mode walk 21/21 twice. One earlier
  music run ended its Right walk on "Rooms & volume" instead of Volume; not
  reproduced in two reruns and a manual walk (watch for it).
- Alert chips that arrive mid-walk take the highlight by design (a real
  "Front door unlocked" and a camera chip did, during the crawl); a gate run
  that meets one reports `lost` and should be repeated.
- Not run: a camera full screen and anything that plays (sound), the volume and
  mute keys (Shield: Dolby passthrough refuses volume changes over adb, so the
  TV could not be muted that way), morning and night screens (outside their
  hours; the morning brief was on screen at the start and left on Down), alert
  chips beyond one real "Front door unlocked" chip that took the highlight
  mid-crawl (nothing was pressed on it; Down/Left/Right held on it).

Evidence: screenshots, focus logs, graphs and traces in the session's
`scratchpad/tv/` (before/ = 0.16.6, r1–r2 = before, r3 and gate/ = after).

#### Round 2: 0.16.7 → 0.16.8 (branch crawl-tv-2)

| Open item from round 1 | 0.16.8 |
|---|---|
| Weather card Left went diagonally to the thermostat chip | **fixed**: Left holds (nothing to press beside it); the panel layout still goes left |
| Music volume adjusting looked like plain focus | **fixed**: a dark blue control, the level as a filled track, "Adjusting · OK to finish" over ◀ 33% ▶ (Rooms & volume's controls the same) |
| Search results: a cut strip of the row above under the box | **fixed**: a row whose top has scrolled above the list's top is hidden (`hiddenWhenCut`, draw phase); music search the same. A pivot-to-top scroll was tried first and dropped: on the Shield the TV's own pivot spec and the list's end left the strip in place |
| One music mode run ended a Right walk on "Rooms & volume" | **root cause found in code, fixed**: a chip arriving on Home while another screen covers it asked for the highlight on Home; HomeRoot bounces any focus on a covered Home into the covering screen's first control, wherever the remote was. Home's chips now never take (or give back) the highlight while Home is covered. Not reproduced on the TV: sending a test chip needs the bridge token, which this session was not allowed to read. The music gate now presses fast (Right ×5, Left ×4, Down+Up in one go after opening) and a failed step carries the app's `HFStage` / `HomeframeChip` log: 3 of 3 runs pass |
| Camera full screen not checked (sound) | **checked silently** on a QA build that starts full screen muted (`HF_CAMERA_MUTED=1`): grid → full screen (snapshot, then live), "Sound off" shown, ◀ ▶ switch camera, Back lands on the camera's tile, Back home; no audio player from the app. **Fixed:** muting now holds across ◀ ▶ (each switch used to turn the sound back on) |

CI: `tools/tvcrawl` and `tools/uiqa` unit tests now run when those kits change (`scripts/ci_select.py` TOOL_SUITES).

End states and fuzz (`tools/tvcrawl/scenarios/states.json`, new expectations
`settled` = gfxinfo frames at rest plus two looks 0.7 s apart, and `looks_like`
= the screen as it was before; bursts of keys a few ms apart in one `input`
call). On the 0.16.8 test builds it found, and the fixes cleared:

- **OK, Down, Back back to back on Search left the highlight on the thermostat
  chip.** Home covered and uncovered within two frames; the effect that noted
  "covered" was cancelled before it ran, so nothing put the highlight back.
  Now noted in the apply phase, and the return settles until the tile really
  has it.
- **The night face drew 60 frames a second all night** (twinkling stars and
  drifting clouds on a full-screen canvas; MOT-7 also forbids a drifting
  background). The sky is still now; the morning brief's fallback sky too.
- **Music mode's progress line redrew every frame** for a line that moves a few
  pixels a second; it now steps once per pixel (about 110 ms for a 4-minute song).
- **The Weather screen's icon looped at 20 fps for as long as it was open** (33
  frames in 1.5 s at rest); it now plays twice and rests on its first frame.
- **Under music mode's ambient view the stage's progress line kept drawing**
  (10 frames in 1.5 s, out of sight); it stands still while the ambient view
  is up and picks up again on the key that wakes the stage.
- Also passed: Settings → Start the slideshow, any key out of it lands back on
  that row and does nothing else; music mode at rest; the ambient view after
  3 minutes and its wake with the highlight where it was.
- Passed: Home at rest; OK+Back, OK+Down+Back, OK+Back+OK+Back bursts on Search
  and All apps (back on the tile, the screen as before); Settings, Weather,
  Search, All apps, Music opened by the server and Back (Back ×3 burst from
  Music); the night face and any key out of it.
- By design and left: the morning brief's background is a looping muted video
  clip (it is meant to move); the stage's progress line and the ambient view's
  line tick while music plays.
- Not run: an alert chip arriving mid-navigation (a test chip needs the bridge
  token, which this session could not read).


#### Round 3: every TV model, real playback, remotes (2026-11-28, 0.16.8 → 0.16.9, branch tv-comprehensive)

Crawled on all four TVs: office and garage Google TV Streamer (Android 14), bedroom
Shield (Android 11, 1080p output) and the living room Shield (4K output; all four
render 1920x1080 at density 320, the 4K one is scaled by the display hardware).
Remotes: the Shield remote, the Google remote, both Harmony hubs (BT keyboard to the
box, IR to the TV) and the living room's Sofabaton X1S, replayed exactly
(`tools/tvcrawl` `sofabaton` steps: its hub's own HID reports through Android's `hid`).

| Area | Office (Streamer) | Garage (Streamer) | Bedroom (Shield) | Living room (Shield, 4K) |
|---|---|---|---|---|
| Home walk (home.json) | pass 15/15 | pass 15/15 | pass 15/15 | pass 15/15 |
| Focus graph (arrow and its opposite) | **fixed**: Up from the quick actions jumped to the thermostat chip, Down from there to a Plex tab; now 0 irreversible / 40 | – | same fix; 0 irreversible | first run spoiled by a real camera chip taking the highlight (by design); rerun cut short (household back) |
| Key → frame latency | median 28 ms, p95 40 ms | – | median 29 ms, p95 45 ms | median 27 ms, p95 47 ms |
| End states (states.json: at rest, bursts, every server screen, night face, screensaver, ambient) | pass (one 3-frame flake after the night face) | – | pass 34/34 | interrupted (house-away slept the Shield) |
| Music mode (pretend session) | pass 24/24 | – | pass 24/24 | not run (store build) |
| Real music mode, two rooms (office + bedroom) | start, add/remove room, room and global volume, next/prev, voice search: pass; speakers in sync (same track, one group) | – | room volume keys move only the bedroom speaker | not run |
| Leaving for YouTube / Plex and back (apps.json) | pass: Back lands on the tile, Home on the first app, no ghost | – | – | not run |
| Alert chips (alerts.json, admin test trigger) | – | pass (manual): waits for a still remote, Back returns the highlight | pass 15/15 | – |
| Camera full screen with sound | opened, live, Back → grid → Home on its tile | – | – | – |
| Sofabaton replay (sofabaton.json) | – | – | pass 3 of 4 (one unreproduced transient) | not run |
| Wake from sleep / screensaver | – | – | key wakes, Home drawn in < 1.5 s, highlight kept; screensaver after 10 min, a key leaves it and does nothing else | – |
| Soak (2 h random D-pad, end-state checks, memory) | – | see below | – | – |

Fixed (0.16.9 and server):

1. **Quick actions' Up** jumped across the screen to the thermostat chip; it now stays.
2. **Chips over other screens**: a chip arriving under Settings, Search or music mode
   was invisible until Back (and music mode's volume chip was never seen). New chips
   show top right over any screen, never taking the highlight.
3. **Remote volume in music mode is this room's** (2 % a step, held keys rate-limited,
   up unmutes); CHANNEL / PAGE (and ⏩ ⏪ where a remote's CH± send them,
   `music_ff_rew`) are the whole home's level (3 %); NEXT / PREVIOUS skip tracks. A
   Streamer's system takes volume keys before any app can see them, so a Streamer room
   whose remote sends VOL by IR uses the TV-volume route below. (A remote-volume media
   session was tried and removed in 0.16.10: Android showed its bar and nothing moved.)
4. **A room whose remote sends VOL by IR to its TV** (office: Harmony → LG): the TV's
   own volume change is taken as the room's music volume in music mode and the TV put
   back (`RoomSetting.tv_volume_entity`, music/tv_volume_mirror.py). Verified with real
   presses.
5. **Living room Sofabaton CH±** → Home Assistant webhook → `POST
   /api/integration/v1/music_volume`; the pressing room's TV shows the same chip.
6. **A speaker left muted from before** joined music mode silently while every screen
   said it was playing; joining now clears a leftover mute (and leaving keeps it clear).
7. **Voice search**: "Nori Jones." came back with the full stop; a stopped listen left
   a "Task exception was never retrieved" traceback.
8. **Admin TV test trigger** `POST /api/admin/test/tv` (info, warn, camera, timer,
   reminder chips; `/tv/clear`), used by the new alerts scenario.
9. Banner app tiles are named (they read as blank to the crawler).

New in tvcrawl: `sofabaton`, `back_out`, `test_chip` (+ `while_sofabaton`), `chip_waits_ms`,
`soak`, Android 14's activity line; scenarios apps.json, alerts.json, sofabaton.json;
the home graph budget is now 0 irreversible.

Open:

- The bedroom Shield cannot forward volume over HDMI-CEC from adb-injected keys (NVIDIA's
  Dolby check); real Harmony BT keys do go out over CEC.
- Fixed in 0.16.10: a chip over a covering screen is a glance (no OK / Back hint, no
  buttons); the QA build's pretend session opened its screen twice and could come back
  after a quick Back (1 in 50 on the garage; 0 in 50 after).
- Garage soak (2 h, 0.16.9): 21,440 keys, 24 checks, all pass; PSS 137–147 MB with
  short 181–190 MB peaks, no growth.
- Living room night pass (real Shield, 4K output, Arc muted, gated on nobody in the room):
  home walk 15/15 (key → frame median 26 ms), states 34/34 (QA build: ambient view,
  screensaver, every server screen), music mode (pretend) 24/24, alerts 15/15, Sofabaton
  replay 13/13, 2 h soak 7,015 keys / 22 checks all pass (PSS 126 MB after). Graph: Down
  from a room button far right skipped the Plex tabs for a poster (Up then landed on a tab):
  fixed in 0.16.11, Down goes to the active tab. One graph run met a Down from the "This
  week" tab with no highlight 0.45 s later; not reproduced (12 fast tries on the office,
  a 39-element rerun on the living room).

### Walls, tablets and phones: final validation (2026-11-27, build 12be114)

Devices: kitchen Pi 5 (1920x1080, scale 1), bedroom Pi 5 (1920x1080), desk Pi 3
(1280x720, low tier, scale 1.47), bedside tablet (1006x601 CSS, scale 1.5),
living room tablet (1280x800, scale 1.5; off limits after the first pass:
someone was using the room), phones as the admin preview of the four phone
boards at 390x844, 412x915, 360x640 and 844x390 (Playwright, mobile + touch).
Method: CDP on the walls and the tablets' WebViews (touch events, a DOM audit
for clipping, sideways overflow, cut controls, raw words, small targets and
overlaps, a screenshot of every page), uiqa traces for wake / tiles / menu /
adversarial runs, Playwright sweeps of every phone menu entry, and the branch's
bundle injected on the bedside and the phones to check fixes before a deploy.

| Use case | Kitchen | Bedroom | Desk | Bedside | Living tab | Phones |
|---|---|---|---|---|---|---|
| UC-01 glance, board drawn, nothing clipped | pass | pass | pass | pass | pass | fixed: ⋮ half off a 390 px phone, page zoomed out (f99d3bb) |
| UC-38 wake (uiqa) | pass | pass | pass 451 ms (≤1 s, 1280 px photo) | pass 294 ms | warn: bare photo frame before the media face fades in | – |
| House menu, every entry opens, Back returns (sweep) | pass | pass | pass | pass | pass | pass after f99d3bb |
| Adversarial: double tap menu, tap mid-slide, Back spam, open/close spam, A-then-B | pass | pass | fixed: double tap opened and closed the menu (1c86011) | – | – | – |
| Tiles → sheet → close by X / scrim | pass | pass | pass | pass | pass | – |
| UC-09 timer: start, countdown, double tap starts one | fixed: tile stuck at 01:00 (42fdff7); finish does not ring on the wall (owner) | – | – | – | – | – |
| Cameras grid / stale still | fixed: half-decoded paint, leaked URLs (e4f37d1); Stale at 2 min, "Camera not responding" at 10 min, back ≤15 s: pass | pass | fixed (e4f37d1) | pass | pass | pass |
| ERR-4 reconnect (socket cut 20 s) | Reconnecting at 5.1 s, Offline at 15 s: pass; cleared 15 s after return: fixed (7a7fe10, ≤4.6 s) | – | – | – | – | – |
| ERR-10 restart / new build (deploy of 12be114) | took the build resting, stayed resting: pass | took the build | took the build, stayed resting | took the build, stayed resting | – | – |
| Music mode layout (5 rooms, all muted) | fixed: room chips cut (f4c7f7d) | fixed (f4c7f7d) | fixed: title 28 px (25a88c1) | fixed: two columns at 1.5x, transport cut (99c6aad) | fixed (99c6aad) | fixed: title squeezed, transport off glass on low tier (25a88c1) |
| Find music | pass (scrolls) | pass | pass | pass | pass (card scrolls 52 px) | fixed at 360 px: shortcut names over each other (b398e74) |
| Recipes, Meals, Shopping, Calendar, Weather, People, Chores, Climate, Rooms, Watch | pass | pass | pass | pass | pass | fixed at 360 px: Recipes past the glass, Watch pill over its heading (b398e74) |
| Sleep sounds / Volume / Alarms (bedside) | – | – | – | fixed: Play cut under the fade (280227b); Volume, Alarms pass | – | – |
| Intercom directory | – | – | – | fixed: offered "Claude (automation)'s phone" (27d7d7d) | – | – |
| People "Away since" (right day) | pass | pass | pass | pass | pass | pass |
| Times in one format | fixed: "Stale · 19:30" beside a 12-hour clock (dc6aba5) | – | – | – | – | – |

Not run, and why: scenes, lights, blinds and climate commands, Good night,
locks and the garage (they act on the house or are excluded); the night face
and a night wake (outside night hours); alarm ring, intercom call, camera
popup, house and critical alerts (no safe trigger while people are home);
presence flips on phones (the admin preview cannot change presence); music
controls (a live music session belonged to the music run); the living room
tablet after the first pass (in use).

### Test triggers (admin only)

To check what the screens do for things the house rarely does on cue, an admin
can pull these (backend `api/admin_test.py`; every call is logged with who made
it). Each shows a labelled TEST through the path the real event takes, never on
a TV, and never locks, opens, arms, announces or plays a speaker.

| Call | What the screens show | Ends |
|---|---|---|
| `POST /api/admin/test/alert` `{severity: info\|warn\|critical, rooms?, seconds?}` | a house alert "Test … — nothing is wrong" on walls, tablets and phones | Dismiss on any screen, `POST /api/admin/test/alert/clear`, or `seconds` (default 180) |
| `POST /api/admin/test/camera` `{camera, screens: [panel ids], seconds?}` | that camera's popup on those screens only | tap, or `seconds` (default 30) |
| `POST /api/admin/test/night` `{screen, seconds?}` | that screen's night face | `seconds` (default 60, at most 600) |
| `POST /api/admin/test/presence` `{user, away: true\|false\|null, seconds?}` | that account's open phone rerouted as if they left (or came home); nobody else's | `seconds` (default 120), or `away: null` |

### Final validation, all four TVs (2026-11-27, 0.16.5 → 0.16.6 test builds)

Every TV screen and flow, walked with the remote on the TVs themselves: a
uiautomator focus dump after each key, a screenshot at each stop, `atrace`
key → frame on the TV's clock, and uiqa on the office QA build (R8, the
fixes below). Keys that only a real remote reaches (volume, mute, sleep and
colour keys) were sent from a virtual remote: `uinput` on the Streamers and
Android 11's `hid` tool on the Shields. Both create a real input device, so
the key goes through the accessibility key filter the way a Bluetooth
remote's does (`adb input` skips that filter). Music mode controls were tested
on the QA build's pretend session (nothing reaches the server), and one short
live garage-only session at 20 % was used for Cast and the keys. Nothing that
locks, opens or arms anything was pressed; alerts were tested with a harmless
test chip sent through the bridge.

| | Office Streamer | Bedroom Shield | Garage Streamer | Living room Shield |
|---|---|---|---|---|
| Home: rows, tabs (holiday rows, Coming soon), posters, preview, apps row, quick actions, weather, info, now playing | pass after fixes 2, 5, 6 | pass | pass after a config fix (no Plex entities: row missing) | pending: room in use |
| Launch and Home back, every installed app (22) | pass (Disney+, FOX, Tubi, YouTube TV show their own sign-in / update screens) | Home row apps pass | Home row apps pass | pending |
| Cameras: grid, pages, favourite button, full screen, Left/Right, Back | pass after fix 3 | pass (empty box while connecting: fix 3) | – | pending |
| Music screen: tabs, playlists, typed search | pass | pass | pass | pending |
| Voice search ("Ask the speaker"), silent: listening shown, "Didn't catch that" ≤ 8 s, OK / Back cancel | pass | – | n/a (no speaker) | pending |
| Music mode, pretend session: transport, shuffle, repeat, volume adjust, rooms add/remove/mute, Mute all, queue play/next/move/remove/clear with confirm, search and add, End confirm (defaults to Keep playing), ambient after 3 min, the waking key presses nothing | pass after fix 8 | ambient seen live | ambient seen live | ambient seen before hands-off |
| Cast takeover (music mode in a TV-sound room) | – | – | pass: asleep → woke on music mode over the Cast receiver; End → asleep again | pending |
| Settings, Weather, All apps, Search, morning brief, night screen, screensaver (start, any key out, Back stays home, OK opens nothing) | pass | pass | pass | pending |
| Alert chips on Home: fit, label, Down/Right, Back dismisses, focus returns; a chip arriving mid-navigation waits for a still remote | pass after fix 2 | pass | pass | pending |
| Sleep key → sleep timer menu | n/a (none set) | pass once fix 1 rebound the key service | n/a | pending |
| Volume / mute keys | mute reaches Homeframe; volume keys never do (the box sends them to the TV) | volume and mute reach Homeframe | as office; two quick mutes in a live session sent mute, unmute | pending |
| Sleep / wake (CEC standby and on) | pass after fix 9 | – | pass | pending |
| Adversarial: Back spam on every screen, 40-arrow mash, held Right, keys during an opening screen, Back ×5 on Home | pass | pass | pass | pending |
| Install mid-use: Home (and music mode) come back | pass | – | – | – |

Numbers:

- **Key → frame drawn (`atrace`).**
  - Bedroom Shield, Home arrows: median 27 ms, max 51 ms.
  - Bedroom Shield, Back to Home: 38–43 ms.
  - Garage Streamer, Home arrows: median 33 ms.
  - Garage Streamer, Back: 25 ms.
  - Living room before hands-off, music mode stage: 38 ms.

  A "max" of 0.7–1.1 s in these runs is a press at a row's end, which draws
  nothing until the next press.
- **uiqa on the office QA build, under host load 40+.**
  - Home D-pad: first change 65–91 ms; no blank, flash or colour flash. The
    only flag is "pop" on the tab swap, which is by design.
  - Home idle 60 s: 0 moving frames.
  - Settings, open: first change 170 ms (adb's OK has no hold, so the press
    state can't show).
  - Back to Home: 79 ms, and the screen matches the start.

Found and fixed (branch `final-tvs`):

1. **Shields' key service dead.** Both Shields listed KeyService as crashed and
   unbound. The bedroom's sleep key and music mode's volume and mute keys did
   nothing. Rebound over adb on both. The app now rebinds it itself
   (KeyKeeper).
2. **Alert chip squeezed on Home.** With music mode on, the right column ran
   out of height. The front door chip's Lock button was drawn with its label
   clipped to two dots, a second chip did not show at all, and Down from the
   chip went up to the room's buttons. Now chips get the room first (FitColumn),
   Down goes to the tab row, and Right off a chip stays put.
3. **Camera opened to an empty box.** For 2–4 s before the stream started,
   full screen and picture-in-picture showed nothing. They now show the
   latest snapshot, starting from the grid tile's frame.
4. **Junk in Search's Recent row.** Speech-to-text junk ("We'll be right back")
   stayed in Recent, and nothing could remove it. Voice queries are now kept
   only when they find something, and the row has a Clear button. Down from
   the box goes to the first recent, and the row's ends hold.
5. **Now playing card dropped out between songs.** The card vanished for a
   moment and the highlight jumped to the thermostat chip. It now stays
   through the gap.
6. **Home's glass too thin.** White text over a bright photo was about 2:1.
   All of Home's glass, the thermostat chip included, is now .55 black.
7. **Two quick mute presses both unmuted** (seen by the music agent on the
   bedroom TV). Both presses were taken from a stale push. What this TV sent
   now wins over pushes for 4 s.
8. **Rooms & volume's "Mute all" was cut to "Mute…".** It now fits.
9. **No highlight after waking on a screen other than Home.** The first press
   was lost finding one. The highlight is now back inside the screen.
10. **Smaller fixes.**
    - Left from the right column stays put when nothing on the left can take it
      (garage).
    - A press during a server-opened screen no longer moves Home's "where you
      were".
    - The morning brief says how to leave it.
    - The night screen joins names like the brief.

Config: the garage TV had no Plex entities. Discovery found none (`only()`
needs exactly one match), so it had no Plex row while Settings said On. It is
now set in its config.

Open or not verifiable:

- **Volume keys on the Streamers.** They never reach Homeframe: the remote
  sends them by IR or CEC, and the box hands even a virtual remote's to the
  TV. Music mode's volume there is the on-screen control only.
- **Living room Shield.** Pending: the room was in use and testing there was
  stopped. Its key service was rebound over adb.
- **Camera popup over a playing app (PiP).** Not triggered: there is no safe
  test path without a real detection.

### Round 2: verified on afb04ba, then more (2026-11-27)

Verified on the devices after the deploy of afb04ba (final-walls merged):

| Check | Result |
|---|---|
| Music mode, kitchen, 3 rooms in two rows of chips, all muted | pass: nothing cut, the column does not scroll |
| Desk double tap on the menu button | pass: one menu, stays open |
| Sleep sounds on the bedside | pass: Play beside "Nothing playing", nothing cut |
| Socket cut 20 s on the kitchen | pass: Reconnecting at 5.1 s, cleared 4.0 s after it returned |
| Phones 390 and 360 px, every menu entry | pass: no sideways overflow, ⋮ on the glass, every entry opens |
| Wake (uiqa trace), kitchen / bedroom | pass: 87 / 98 ms to first change, 324 / 340 ms settled, no flags |
| Restart / new build: kitchen, bedroom, desk, bedside resting before the deploy | pass: all took the build and stayed resting |

Found and fixed in this round (branch final-walls-2):

- Timer tile: a Home Assistant timer finishing rang nothing on the walls.
  Now a timer on a Timer tile rings like a cook timer: the interrupting card
  with a big Stop (cook timers get the same Stop).
- Dimmers (kitchen, measured with a 70 → 20 → 90 % drag): the lights were
  chosen again for every command, so the drag lit the dark cabinets and then
  left the bar lights at 67 % while the cabinets reached 90 %; commands went
  every 126 ms. Now one gesture dims the same lights to the end, a group whose
  members the screen does not know is addressed as itself, and commands go at
  most every 250 ms (TCH-10). Verified on the kitchen with the branch bundle:
  only the lit bar lights moved, all ended at 90 %, 250 ms apart.
- Rooms: an unavailable light (the bedroom's fan light) read "Off" and its
  switch flipped for nothing. Now "Not responding", switch disabled (ERR-9).
- A command that fails now names the device ("Side Left Window did not
  respond: try again") instead of "That did not go through".
- Chores: a double tap ticked the dishes and took the tick back off; now once.
- The living room tablet's wake into its media face showed a bare photo for
  a frame; the board under the stage now hides only once the stage is in.

Run with no fault found: kitchen and bedroom light switches (feedback 67 ms,
the house in 0.7 s), tap on the slider's track, scenes (Read, Relax), the
main floor thermostat (68° on the glass in 150 ms, the house in 0.8 s; two
taps are two steps), a chore tick (and its undo by tapping again). All lights
and the thermostat were restored and checked against Home Assistant after.

For the owner: the kitchen's Side Left Window blind did not move (its last
report was four hours earlier and Home Assistant's own call timed out); the
bedroom's fan light is unavailable in Home Assistant.


### Round 3: on production 28ec2e0 (2026-11-27, 22:30–22:50 local)

| Check | Result |
|---|---|
| Night face, preview on the bedside and the desk (`/api/admin/test/night`) | pass: dim red rest clock; awake, warm dim face with no photo on the desk; the bedside keeps its album at 40 % over black (the owner's choice, 2026-11-02); the preview ended by itself |
| Night face: the desk's camera tile still shows its picture at 45 % brightness | decided (owner, 2026-11-27): it stays, dimmed to 45 %; TXT-5 now says so |
| Test alert, warn | pass: the pill on kitchen, bedroom, desk and bedside within 2 s; cleared on all within 1.5 s |
| Test alert, critical | fixed: the card showed over the rest faces, small and dim, and left them resting (now wakes, verified on the kitchen with the branch bundle); Dismiss on the bedside cleared it on every screen within 1 s |
| Camera popup on kitchen and bedside (not the TVs) | pass: picture in the card within 0.5 s, left by itself at 20 s; once the bedside's first card was black at 3 s (not reproduced); fixed: popups now wait for the day on a night face unless urgent |
| Timer tile: 1 min | pass: the tile counts down (0:54, 0:49 …); rings on kitchen, bedroom, bedside and desk with Stop (156x83 px on the kitchen); fixed: two cards rang (this server's and the house automation's own alert for the same timer) — now one |
| Dimmer drags 70 → 20 → 90 %, kitchen / bedroom / office | pass: only the lit lights, 250 ms apart, all at 90 % at the end; every light restored and checked |
| Unavailable light (bedroom fan light) | pass: "Not responding", switch disabled |
| Chore double tap (kitchen) | pass: ticked once; untick by a later tap; restored |
| Phone away switch with a temporary viewer account | not run: creating the account was refused by this session's permissions; `/api/admin/test/presence` is ready and tested in CI |

### Exhaustive crawl — kitchen, bedroom (2026-11-27, production 768f7d4, branch crawl-walls)

**Method.** A crawler driving the real panel over DevTools (`uiqa` traces plus a
DOM audit; scripts kept outside the repo, built on `tools/uiqa`). From the board
it pressed every control on a navigation whitelist (the pill, the faces, the
menu, every tile but scenes, every menu entry, camera cells and the camera
switcher, every room, every row that opens a device page, recipe cards, Meals'
Recipes and week arrows, Find music's Music mode and More rooms, each search
field), depth-first, and for every step recorded: a trace of the tap (time to
the first visible change anywhere, time to the tapped control's own pressed
state, settle, frame gaps, long tasks, flash / blank / colour-flash /
layout-jump flags), a screenshot and an audit of the top layer (sideways
scroll, cut text, text or controls off the glass, overlapping or covered
controls, targets under `--hd-touch-min` = 52 px = 9 mm here, text size,
contrast, raw words). Then Back (or Close at the first level), traced, and a
check that it landed exactly where the tap was made. Nothing that acts on the
house was pressed: no switch, slider, scene, cover button, lock, timer
duration, play, volume, "Watch on" or keyboard key (each is listed per screen
as seen, not pressed). Budgets: feedback ≤ 100 ms, open settle ≤ 400 ms, no
flagged frame, no long task > 100 ms.

**Kitchen: 64 surfaces, 81 opens, 73 Backs** (61 crawled, plus the recipe
page, Meals' recipe book and the camera switcher run separately). It was night
on the glass (the night palette), which is how the tile finding showed.

| Check (kitchen, production) | Pass | Fail | Notes |
|---|---|---|---|
| FIT: nothing cut, off the glass, overlapping, sideways | 64 | 0 | Find music and Recipes scroll their lists (by design); with the keyboard up the field and the first row stay above the keys (FIT-6) |
| TCH: targets ≥ 52 px (9 mm) | 64 | 0 | switches count their full-finger hit area |
| TXT: words, size, contrast | 64 | 0 | smallest text 11.5 px (eyebrows) on browse pages read at arm's length; the DOM contrast probe's hits (Play, room chips) were checked on the screenshots and read fine |
| Feedback ≤ 100 ms (open) | 27 | 54 | fixed: night tiles (170–220 ms), rows that open a device (115–135 ms), Back on full screens (240 ms); open: search fields 175–285 ms, Meals' week arrows and buttons |
| Feedback ≤ 100 ms (Back/Close) | 67 | 6 | the 6 are full-screen Backs: fixed |
| Settle ≤ 400 ms (open) | 54 | 13 | cameras 440–810 ms are the live picture arriving (motion, not the page); Doors 545, Meals 517, Find music 488, Recipes 408 (late images); speaker → Find music for another room 669 (open) |
| Frames: no flash / blank / colour flash / layout jump | 68 | 13 | fixed: music mode and Find music full screen rose out of 2–9 black frames; a camera page rose as an empty box; a recipe showed "Opening…" first; open: Meals week change and More rooms are content changes the heuristic calls jumps (the layout really changes) |
| Long task ≤ 100 ms | 80 | 1 | Shopping list "New item" (keyboard build, 109 ms): open |
| Back lands where the tap was made | 67 | 6 | the 6 are Back with the keyboard up: it leaves the page (the keyboard has its own ✕); fixed separately: Back inside Recipes and Meals left the whole page from a recipe or the book |

**Found and fixed (branch crawl-walls), verified on the kitchen with the branch bundle injected:**

1. *Black frames opening any full-screen page* (music mode, Find music from
   Watch): the board was hidden the moment the screen was added, while the
   screen was still at opacity 0 — 2–9 black frames, then a fade up from black.
   Now the board stays painted until the screen's entrance ends
   (`hd-detail-entering`, detail/screen.js; timer-idle.css). After: 0 flagged frames.
2. *No press on tiles at night*: the night tile rule outranked
   `.hd-win__tile.is-pressed`, so a tile showed nothing until its sheet,
   170–220 ms. Night pressed states for tiles, camera tiles, solid chips.
   After: 28–64 ms.
3. *No press on rows that open a light, TV, speaker or blind*: brightening
   text on nothing changed nothing. A state layer. After: 31–41 ms (was 115–138).
4. *No press on full-screen Back/Close*: those screens are outside the
   window and had only `:active`. `pressFeedback` on every detail screen.
   After: 31–40 ms (was 218–250).
5. *Camera page rose as an empty box* (1–8 blank frames, first open after a
   load): the poster was the snapshot URL fetched again through the service
   worker. Now it is the still the panel already holds decoded for that camera
   (`holdStill`/`heldStill`, core/snapshot.js), whatever its tick. After: 0 blank on all six.
6. *A recipe opened on an empty "Opening…" card*: the grid (or the week) now
   stays, its card pressed, until the recipe is in (≤ 350 ms, then
   "Opening…"). After: 0 blank.
7. *Back skipped a level in Recipes and Meals*: the page's Back (and Escape)
   left the page from an open recipe or from Meals' recipe book. Pages with
   views of their own now step back inside first (`inner` in window-nav.js,
   `back()` on the recipes and meals faces). After: recipe → grid → menu; book → week → menu.

**Open (not fixed here):**
- Search fields (Find music, Watch, Recipes, Shopping list): the keyboard
  arrives 175–285 ms after the touch, the field shows no press, and building
  it is a 54–109 ms task. Building the keyboard once and keeping it would fix it.
- Find music for another room's speaker (Rooms → a room → Speaker → Find
  music) is built on open: the page rises empty and fills at ~750 ms.
- Watch → Find music opens the full-screen music search, House → Music the
  window's Find music: two looks for one task.
- Meals' week arrows, Meals' Recipes and other `hd-btn`/`hd-iconbtn` controls
  inside pages: brightening is too faint to see (feedback 140–250 ms).
- The on-screen keyboard keeps its day colours at night (pink Enter).

**Bedroom: not crawled.** At the time of the crawl (00:00–01:15 local) the
bedroom was occupied (TV on, sleep state "watching"); waking its panel there
was not acceptable. Its board shares every page with the kitchen (same window
code; tiles: lights, heat, ceiling fan, speaker), so fixes 1–7 apply to it;
the crawl is to be run when the room is empty.

#### Round 2: production cac371f → 46cb8f8 (2026-11-27, 08:15–10:30 UTC)

Re-crawled against production after each deploy (no injection for the counts
below), then fixed what was still open (b02df38, 46cb8f8, 007fc55).

| Check (kitchen) | 768f7d4 | cac371f | 46cb8f8 |
|---|---|---|---|
| Surfaces / opens / Backs | 64 / 81 / 73 | 65 / 97 / 87 | 63 / 88 / 76 |
| FIT / TCH / TXT fails | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Open feedback > 100 ms | 54 | 18 | 8 (camera cells 100–144, a recipe card 147, two rows 134–140; repeated below) |
| Back feedback > 100 ms | 6 | 3 | 1 (Weather 115) |
| Open transition settle > 400 ms | 13 | 22 | 4: the camera grid (stills arriving), the board's camera tile (live picture), Find music from Watch 501 and from a speaker 603 |
| Flagged frames | 13 | 19 | 7, all by design: tapping the camera already shown and the only chores tab (no change expected), More rooms and the week arrows (the layout really changes), a speaker row's press layer read as a jump |
| Long tasks > 100 ms | 1 | 2 | 0 |
| Back lands where you were | 67 / 73 | 71 / 87 | 76 / 76 |

Run to run (production 46cb8f8, 10 taps each, open then Back): Blinds tile
median 33 ms, p90 41; House → Meals chip 58 / 67; a Bedroom light row 36 / 43
(one 127). Camera cells, 8 each after 1 s and 3 s waits: 38 / 42 and 45 / 103.
Every case passes median ≤ 100 ms and p90 ≤ 150 ms. The single slow taps
(100–147 ms) in a crawl coincide with the trace starting on the device; they
do not repeat.

Settle is judged on the transition: the first run of motion after the tap,
until 150 ms of stillness. Later changes (a picture arriving, a live camera,
a press released behind a sheet) are counted separately.

Fixed in round 2:
- Search fields: the keyboard is built once in idle time and kept, its height
  written once, and the lift read on the next frame (the tap's task went
  from 54–119 ms to ≤ 70 ms). It shows in the same frame the sheet makes
  room for it (it slid up under an already shrunken sheet and the dimmed
  board flashed through). The field shows the press on the touch. Back with
  the keys up puts them away and stays on the page. The shopping list keeps
  its Back, title and Close on the glass with the keys up. The keyboard
  follows the night palette.
- Find music is one kept page for every way in: another room's speaker opens
  it with that room picked (it rose empty, filled at ~750 ms); Watch → Find
  music pushes the same page (it opened a second, full-screen music search).
  It is pinned outside the four-sheet parking cap (007fc55; the Pi 5 has
  8 GB, 7.1 GB available, the GPU process ~240 MB): after four other heavy
  pages it was detached and took ~560 ms to come back.
- One visible pressed layer for every other control in the window and on full
  screens (tint plus an inset ring, warm at night); recipe cards dim their
  photograph. Brightening had been invisible (140–250 ms to any change).
- A press that opened something lets go once it is covered: held for 450 ms
  it repainted behind the new sheet and every open "settled" at ~550 ms.

Still open: the camera grid's stills and Find music's shelves arrive after
the page has landed (content, 500–600 ms). Music mode is built on every open
(it lands clean in ~275 ms, so it is not pinned).

**Bedroom: pending a free window.** The room was occupied for the whole
session (TV on, then lights out); its panel was not woken. It runs the same
page code as the kitchen.


#### Round 3: pictures, and every other board (2026-11-27, branch crawl-walls on shore-up a1d4f3f)

**Pictures (kitchen Pi 5, branch bundle injected over DevTools, production 552800d as the baseline).**

| Case | Production | Branch |
|---|---|---|
| Cameras grid, cells with a picture 120 ms after the tap (of 6), first open after a load | 1 | 6 |
| Cameras grid, the same, second open | 0 | 6 |
| A kept page (Recipes, Meals, Watch, Find music) on the glass | popped in whole at 450–550 ms, no slide | slides in, on the glass by ~200 ms |
| Late picture or backdrop changes after a page landed (full kitchen crawl) | 14 of 69 opens | 3 (two cameras' fresh stills cross-fading, Find music) |
| Transition settle > 400 ms (full crawl) | 4 | 3, all camera pages (the live picture arriving) |
| Feedback > 100 ms (full crawl, 86 opens) | 4 | 3 (103–180 ms, single taps that do not repeat) |

Root causes and fixes:
- **Kept pages popped in late.** Their parked sheets sit earlier in the window
  than the house menu they are pushed over; with equal z-index the menu stood on
  top for the whole slide and the page appeared whole when the menu was covered
  (~500 ms). Present since round 1; the press state hid it from the first-change
  number. Now what a page covers is beneath it.
- **The photo brightened a step at the end of every push (by day).** Covering
  the page under hid its overlay, which carries the one dimming of the photo a
  stacked page relies on. Now only its contents hide.
- **Camera stills:** the grid and the tile show the still the panel already
  holds (kept per camera between opens), else the service worker's last copy of
  that camera from Cache Storage (fresh page loads), else a placeholder; the
  fresh still cross-fades over it (opacity, under the content). The stills are
  also fetched in idle time every two minutes while awake. Memory: one per
  camera, superseded ones freed.
- **Find music:** one kept page for every way in, pinned (kept and parked outside
  the four-sheet cap, drawn while parked); the same library read again repaints
  nothing; covers once proven draw in the first frame.
- **Covers and art** (speaker sheet, now-playing chip, music mode) are decoded
  before they are drawn; music mode keeps the old cover until the new one is
  decoded and decodes the next track's ahead; a recipe opens with its photograph
  decoded. Caps: 200 remembered covers.
- Other picture surfaces checked: recipe cards are built (and their pictures
  loaded) ahead in idle time; people's faces are drawn with the board; the
  screensaver photos already decode before they fade; weather icons are inline
  SVG.

**Every other board, emulated.** Headless Chromium at each device's viewport,
pixel ratio, touch and user agent, on a private copy of the server (the branch
build, production's boards mirrored that day, Home Assistant behind the
read-only guard; Music Assistant, Plex and Mealie not reachable there, so Find
music, Watch and recipe data are empty states). The same crawler as the
kitchen; phones scroll to reach what is below the fold. Nothing was done to the
physical bedroom panel, the bedside tablet or the living room tablet.

| Board (viewport) | Surfaces / opens / Backs | FIT | TCH | TXT | Feedback > 100 ms | Flagged frames | Back lands right |
|---|---|---|---|---|---|---|---|
| Bedroom wall (1920x1080) | 51 / 69 / 63 | pass | pass | pass | 2 | 1 (the camera already shown: by design) | 63 / 63 |
| Desk (1280x720, low tier) | 51 / 72 / 66 | pass | pass | pass | 4 | 1 (same) | 66 / 66 |
| Bedside tablet (1006x601 @1.33) | 52 / 69 / 62 | pass | pass | pass | 3 | 5 (a chip's press read as a jump) | 61 / 62 (*) |
| Living room tablet (1280x800 @1.5) | 58 / 85 / 76 | pass | pass | pass | 6 | 1 (Meals' week, no data here) | 73 / 76 (*) |
| Phone 1, home (390x844 @3) | 59 / 88 / 79 | pass | pass | pass | 6 (camera cards: fixed) | 9 (press read as a jump; Meals data) | 76 / 79 (*) |
| Phone 1, away | 54 / 79 / 73 | pass | pass | pass | 8 (camera cards: fixed) | 7 (press read as a jump) | 71 / 73 (*) |
| Phone 2, home | 59 / 99 / 90 | pass | pass | pass | 8 (camera cards: fixed) | 9 (press read as a jump; Meals data) | 87 / 90 (*) |
| Phone 2, away | 53 / 79 / 73 | pass | pass | pass | 8 (camera cards: fixed) | press read as a jump | see (*) |

(*) Every wrong Back is Back pressed with the native keyboard up (the tablet and
phone keyboards are the system's): Back leaves the page, as there.

Fixed from the emulated boards: a phone sheet's Back and Close scrolled away
with a long page (now they stick to its top); "All secure" was cut to "All
secu…" on a 390 px phone; a phone's camera cards showed no press (170–270 ms);
the shopping list's ticks were under the touch floor (38 px).

#### Round 4: the real bedroom, bedside and living room devices (2026-11-27, production d85230a / e839221 / 69b1eba)

Crawled on the glass against production (no injection), silent, the house's
own boards; the tablets through their WebViews (adb, persistent since
e839221). Music state was never changed. Wake from rest measured with the
uiqa wake scenario.

| Device | Surfaces / opens / Backs | FIT / TCH / TXT | Feedback median / p90 (open) | Back median / p90 | Flagged frames | Back lands right | Wake (first / settle, flags) |
|---|---|---|---|---|---|---|---|
| Kitchen Pi 5 | 64 / 92 / 80 | pass | 56 / 94 ms | 52 / 60 ms | 5: by design (current camera, chores tab, week change, More rooms) | 80 / 80 | 87 / 324 ms earlier, clean |
| Bedroom Pi 5 | 53 / 67 / 58 | pass | 57 / 81 ms | 53 / 63 ms | 3: current camera, a press read as a jump, music mode's colour on entry | 57 / 58 (a doorbell card: closed by its backdrop) | 99 / 328 ms, clean |
| Bedside Tab A11 | 55 / 76 / 69 | pass | 77 / 89 ms | 75 / 86 ms | 3: a press read as a jump | 68 / 69 (*) | 224 / 298 ms, clean (a 60 % step as the chrome fades in) |
| Living room tablet | 64 / 95 / 83 | pass | 94 / 127 ms | 93 / 104 ms | 8 (a recipe hero, the shopping list's keyboard) | 80 / 83 (*) | 219 / 329 ms, clean |

(*) Back with the system keyboard up leaves the page there (native IME).

Open from this round: the living room tablet answers ~40 ms later than the
walls on every press (its WebView's first frame after a touch: 70–130 ms,
p90 127 ms); a tablet's wake answers at ~220 ms (the photo face's first frame
after the waking touch). Both need a look on the device itself (frame timing of
the WebView), not the page.

#### The crawl gate (permanent)

tools/uiqa/crawl (README "The crawl gate") is the same crawl as a regression
gate on a fixture house: `scripts/ci.sh` runs its fast set (kitchen and phone,
two levels, ~4 min) whenever what a board draws may have changed, and
`scripts/ci.sh --full` (on demand: before a release or after a big UI change; never on a
schedule) every board and tier with frames judged. Its
first runs found and fixed: a phone sheet's sticky Back and Close hiding their
press; a grid sheet pushing a phone's title and Close down; the shopping list's
38 px ticks.


#### Layers (core/layer.js, step 1: the window's page stack, 2026-11-27)

An audit of everything that puts a layer on the glass found each one running
its own state machine out of classes and timers, guarded by "is it still in
the stack?". Kept pages (Recipes, Meals, Find music, Watch, and now the house
menu) share ONE overlay between the sheet objects that wrap it, one per open,
so the guard was asking about the wrong object: open, close and open again
inside a close's 170 ms and the first close's timer took the second open's
overlay apart (M1: a ~100 ms full-page flash; the reopened page lost
`is-stacked` and dimmed the photo twice, reproduced on the kitchen). An
in-place swap's `is-swap` was never taken off (L1), and a page handed back
under a popup, or a parked page covered within two frames of its show, lost
its `inert` (L2).

`createLayer(node)` owns the node's lifecycle instead: show / hide (park or
remove) / cover / uncover / swap, each a promise; a generation on the node so
a superseded op never commits; completion on the node's own animations raced
with their time + 100 ms (never transitionend or rAF alone); synchronous where
nothing moves; explicit final states (transients off, inert / parked /
removed, focus and the keyboard let go, the glass redrawn). Every live layer
is registered and checked when a transition window ends: a violation throws in
the tests and the crawl harness (gate: LAYER), and is checked at idle every
minute and reported in the heartbeat (`layer_violations`) on a panel. Step 1
moves window-nav, window-park and window-open onto it; the attention card,
greeting and track chip (step 2) and the detail screens, sheets and music mode
(step 3) follow.

The house menu became a kept page in the same change, and the page motion was
measured again on the walls, counting only frames while an open moves (uiqa
traces, kitchen and bedroom Pi 5, 6-8 opens each). Production (cecf890): one
43-52 ms frame in every house-menu open. Two causes: the menu was built fresh
on every open (laid out and rastered in its first frame), and a page's sheet
faded (opacity) while it slid, inside the overlay's own fade, a second
offscreen pass of a 1728x972 sheet. Kept, parked and primed like Recipes, and
with the sheet only sliding while the overlay carries the fade (a stacked
page's overlay fades in its place), the open is 17-24 ms on both walls with the
slide intact. A parked page is now put off-stage while still parked and let go
a frame later: in one frame its transitions turned round and it only faded.
Pages pushed over the menu (Recipes, Meals, Music, Watch, Rooms) improved too
but still drop a 36-75 ms frame: the heavy page's own raster and the cover
underneath, the next thing to take apart.

#### The ghost on the glass (2026-11-27, production 27c980a)

The owner found the house menu hanging at ~40 % over the kitchen's day board
after closing it. The page was clean: every close, traced frame by frame in
the page, faded the menu 1 → 0 in 150 ms and took it out of the document 170
ms after the touch, and Chromium's screenshots showed the board. The glass did
not: read from the compositor itself (`grim` on the kitchen Pi, as the wall's
user), 5 of 12 menu closes left the menu ghosted 1.2 s later, and a synthetic
layer faded and removed left a ghost 4 of 4 times (removed with no fade, at
full strength). It is the stale-buffer fault core/motion.js `settleRepaint`
already lives with on the clock's digits: ANGLE on the Pi's V3D presents from a
chain of buffers and a frame repaints only its damage into one of them, so an
area something left is still the old picture in the others, and is shown again
for as long as nothing repaints it. Over the day photo nothing does; at night
there is no photo and the board around it moves, so it was never seen there.

The fix (core/glass.js `refreshGlass`): after anything leaves the glass (a
page or sheet closed, put away or covered; a detail screen; the alert card; a
note, greeting, track chip, camera layer, the dock, a toast), a layer the size
of the screen is drawn for five frames in a row at a different opacity under
one level of 8-bit colour each frame, so every buffer is drawn whole. On the
kitchen with the fix injected: 0 ghosts in 24 closes (the same sequence left 3
in 9 without it, and 1 in 16 with a single repainted frame). Not on the low
tier (software compositing has no buffers to converge). No pinned or parked
sheet was involved: with the pinned Find music not drawn at all the menu
ghosted as often.

Why the crawl missed it: it judged the page (DOM, computed styles, Chromium's
own frames) and the fault is below the page, in which buffer the GPU presents.
No screenshot over DevTools can see it. The gate now checks the page's half of
the contract on every way back: the leaving layer stops being drawn within 400
ms, nothing is left on (parked, under, closing, a second layer over the board),
and the glass is drawn again after it left (GHOST); without `refreshGlass` the
fast set fails 27 ways on the kitchen. The glass itself is checked on the wall
with `grim` (scratchpad tooling, not in CI: it needs the device).

The same day CI went red once on "House > Music mode: 395 ms task" with no code
change in that path (0, 94 and 395 ms on five runs; 0 long tasks in four opens
on the real kitchen). The gate now presses a press that is over a timing budget
four more times from where it was made and judges the median, and prints the
host's load with each board: a busy moment no longer fails a build, a press
that is slow every time still does.

<details><summary>Kitchen Pi 5, production 69b1eba (real device): every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| hd-win__attn: /  (board) | 145.3 / 290.3 | clean | ok (181.8) | pass | pass | pass |
| People (board) | 52.4 / 308.8 | clean | ok (42.4) | pass | pass | pass |
| House (board) | 50.4 / 329.8 | clean | ok (55.7) | pass | pass | pass |
| Cameras (House) | 78.0 / 869.7 | clean | ok (54.9) | pass | pass | pass |
| Front door (Cameras) | 62.7 / 549.6 | clean | ok (51.2) | pass | pass | pass |
| Patio (Front door) | 45.9 / 873.7 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 63.4 / 874.8 | clean | ok | pass | pass | pass |
| Living room (Front door) | 57.8 / 1566.9 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 51.5 / 1442.2 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 61.1 / 639.4 | clean | ok | pass | pass | pass |
| Find music (House) | 52.5 / 636.5 | clean | ok (55.7) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 94.9 / 415.2 | pop | ok (54.8) | pass | pass | pass |
| Find music [keyboard] (Find music) | 106.6 / 680.0 | clean | keys put away | pass | pass | pass (12.5px) |
| Watch something (House) | 78.5 / 214.0 | clean | ok (45.5) | pass | pass | pass (12.5px) |
| Watch something [keyboard] (Watch something) | 51.1 / 256.6 | clean | keys put away | pass | pass | pass (12.5px) |
| Shopping list (House) | 93.9 / 394.2 | pop | ok (49.4) | pass | pass | pass (12.5px) |
| Shopping list [keyboard] (Shopping list) | 58.0 / 580.0 | clean | keys put away | pass | pass | pass (12.5px) |
| Recipes (House) | 83.1 / 231.2 | clean | ok (56.2) | pass | pass | pass (11.5px) |
| Recipes [keyboard] (Recipes) | 59.7 / 592.6 | clean | keys put away | pass | pass | pass (11.5px) |
| recipe:The Best Brussels Sprouts of Y / Recipes (Recipes) | 68.0 / 358.6 | clean | ok (44.3) | pass | pass | pass (11.5px) |
| recipe:Yule Log / Recipes (Recipes) | 69.1 / 334.6 | clean | ok (48.2) | pass | pass | pass (11.5px) |
| recipe:How to Make Beef Wellington / Recipes (Recipes) | 69.7 / 373.1 | pop | ok (43.4) | pass | pass | pass (11.5px) |
| Meals (House) | 67.0 / 177.3 | clean | ok (52.1) | pass | pass | pass (11.5px) |
| Meals [keyboard] (Meals) | 66.6 / 592.1 | clean | keys put away | pass | pass | pass (11.5px) |
| Calendar (House) | 73.3 / 334.3 | clean | ok (42.3) | pass | pass | pass |
| Weather (House) | 68.0 / 374.9 | clean | ok (103.9) | pass | pass | pass |
| Chores (House) | 97.1 / 334.8 | clean | ok (49.8) | pass | pass | pass |
| Heating & cooling (House) | 57.4 / 336.5 | clean | ok (40.6) | pass | pass | pass |
| Main Floor (Heating & cooling) | 96.7 / 371.3 | layout_jump | ok (53.8) | pass | pass | pass |
| Window AC (Heating & cooling) | 52.7 / 194.2 | clean | ok (41.9) | pass | pass | pass |
| Rooms (House) | 52.0 / 341.5 | clean | ok (50.5) | pass | pass | pass |
| Living room lights (Rooms) | 56.1 / 346.9 | clean | ok (55.7) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 56.9 / 274.0 | clean | ok (51.1) | pass | pass | pass |
| Living Room Lights (Living room lights) | 56.3 / 250.4 | clean | ok (53.0) | pass | pass | pass |
| Living room TV (Living room lights) | 50.8 / 306.1 | clean | ok (51.1) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 45.3 / 300.1 | clean | ok (53.5) | pass | pass | pass |
| Speaker (Living room lights) | 53.8 / 313.6 | clean | ok (58.6) | pass | pass | pass |
| Big Main Window (Living room lights) | 63.8 / 306.5 | clean | ok (52.2) | pass | pass | pass |
| Front Left Window (Living room lights) | 55.8 / 291.1 | clean | ok (49.2) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 51.9 / 284.3 | clean | ok (48.8) | pass | pass | pass |
| Front Right Window (Living room lights) | 60.0 / 273.9 | clean | ok (51.7) | pass | pass | pass |
| Side Left Window (Living room lights) | 56.4 / 270.1 | clean | ok (54.0) | pass | pass | pass |
| Side Right Window (Living room lights) | 63.5 / 270.3 | clean | ok (58.2) | pass | pass | pass |
| Kitchen lights (Rooms) | 55.5 / 308.1 | clean | ok (50.1) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 46.9 / 278.0 | clean | ok (60.4) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 52.3 / 256.9 | clean | ok (40.3) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 53.0 / 250.9 | clean | ok (58.9) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 56.0 / 268.0 | clean | ok (47.9) | pass | pass | pass |
| Office lights (Rooms) | 60.4 / 325.3 | clean | ok (47.5) | pass | pass | pass |
| Office Lights (Office lights) | 50.2 / 298.8 | clean | ok (55.3) | pass | pass | pass |
| Office Lamp (Office lights) | 54.0 / 254.9 | clean | ok (45.9) | pass | pass | pass |
| Office Under Desk (Office lights) | 51.0 / 282.8 | clean | ok (47.4) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 55.7 / 253.0 | clean | ok (50.2) | pass | pass | pass |
| Office Wall Lights (Office lights) | 59.0 / 284.0 | clean | ok (77.2) | pass | pass | pass |
| Office TV (Office lights) | 65.9 / 287.2 | clean | ok (52.6) | pass | pass | pass |
| Bedroom lights (Rooms) | 63.1 / 294.9 | clean | ok (55.8) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 58.8 / 286.6 | clean | ok (55.8) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 48.1 / 241.1 | clean | ok (60.3) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 60.7 / 276.4 | clean | ok (49.3) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 58.3 / 267.4 | clean | ok (47.1) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 53.9 / 263.7 | clean | ok (56.2) | pass | pass | pass |
| Doors (board) | 164.4 / 298.0 | clean | ok (44.7) | pass | pass | pass |
| Kitchen Timer (board) | 51.0 / 309.3 | clean | ok (44.5) | pass | pass | pass |

</details>

<details><summary>Bedroom Pi 5 (real device): every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 144.6 / 273.9 | clean | ok (63.2) | pass | pass | pass |
| People (board) | 42.8 / 300.9 | clean | ok (58.1) | pass | pass | pass |
| House (board) | 53.8 / 340.6 | clean | ok (65.2) | pass | pass | pass |
| Cameras (House) | 69.5 / 959.6 | clean | ok (60.5) | pass | pass | pass |
| Front door (Cameras) | 49.6 / 603.9 | clean | ok (47.3) | pass | pass | pass |
| Patio (Front door) | 59.1 / 837.2 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 62.5 / 948.9 | clean | ok | pass | pass | pass |
| Living room (Front door) | 62.5 / 794.8 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 57.4 / 516.4 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 53.5 / 473.4 | clean | ok | pass | pass | pass |
| Find music (House) | 63.5 / 566.3 | clean | ok (45.4) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 98.6 / 364.2 | clean | ok (59.4) | pass | pass | pass |
| Find music [keyboard] (Find music) | 66.1 / 611.9 | clean | keys put away | pass | pass | pass (12.5px) |
| Watch something (House) | 91.8 / 216.6 | clean | ok (54.1) | pass | pass | pass (12.5px) |
| Watch something [keyboard] (Watch something) | 61.8 / 247.3 | clean | keys put away | pass | pass | pass (12.5px) |
| Calendar (House) | 170.0 / 474.2 | clean | ok (52.5) | pass | pass | pass |
| Weather (House) | 80.6 / 383.9 | pop | ok (108.3) | pass | pass | pass |
| Heating & cooling (House) | 70.5 / 358.9 | clean | ok (47.3) | pass | pass | pass |
| Main Floor (Heating & cooling) | 60.3 / 269.5 | layout_jump | ok (56.2) | pass | pass | pass |
| Window AC (Heating & cooling) | 54.4 / 224.8 | clean | ok (49.7) | pass | pass | pass |
| Rooms (House) | 69.3 / 290.1 | clean | ok (62.8) | pass | pass | pass |
| Living room lights (Rooms) | 58.8 / 343.3 | clean | ok (59.3) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 51.5 / 287.9 | clean | ok (53.1) | pass | pass | pass |
| Living Room Lights (Living room lights) | 49.7 / 299.6 | clean | ok (52.8) | pass | pass | pass |
| Living room TV (Living room lights) | 43.7 / 282.5 | clean | ok (51.5) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 41.7 / 299.3 | clean | ok (51.5) | pass | pass | pass |
| Speaker (Living room lights) | 94.4 / 307.0 | clean | ok (62.7) | pass | pass | pass |
| Big Main Window (Living room lights) | 44.8 / 305.6 | clean | ok (47.4) | pass | pass | pass |
| Front Left Window (Living room lights) | 56.2 / 291.5 | clean | ok (54.6) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 52.0 / 288.7 | clean | ok (47.8) | pass | pass | pass |
| Front Right Window (Living room lights) | 48.9 / 286.8 | clean | ok (50.2) | pass | pass | pass |
| Side Left Window (Living room lights) | 57.0 / 384.5 | clean | ok (59.8) | pass | pass | pass |
| Side Right Window (Living room lights) | 61.9 / 279.8 | clean | ok (54.6) | pass | pass | pass |
| Kitchen lights (Rooms) | 56.1 / 303.7 | clean | ok (48.8) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 54.5 / 272.6 | clean | ok (56.8) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 63.3 / 273.4 | clean | ok (57.6) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 57.2 / 270.3 | clean | ok (50.2) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 43.6 / 300.2 | clean | ok (41.5) | pass | pass | pass |
| Office lights (Rooms) | 64.2 / 320.2 | clean | ok (42.1) | pass | pass | pass |
| Office Lights (Office lights) | 61.8 / 287.6 | clean | ok (62.5) | pass | pass | pass |
| Office Lamp (Office lights) | 52.2 / 272.4 | clean | ok (52.7) | pass | pass | pass |
| Office Under Desk (Office lights) | 46.2 / 271.1 | clean | ok (57.5) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 49.4 / 276.8 | clean | ok (51.6) | pass | pass | pass |
| Office Wall Lights (Office lights) | 44.1 / 258.5 | clean | ok (49.3) | pass | pass | pass |
| Office TV (Office lights) | 52.2 / 337.2 | clean | ok (45.1) | pass | pass | pass |
| Bedroom lights (Rooms) | 62.9 / 328.4 | clean | ok (56.1) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 57.0 / 267.9 | clean | ok (40.2) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 51.7 / 311.1 | clean | ok (52.6) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 55.1 / 259.3 | clean | ok (40.8) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 60.3 / 319.6 | clean | ok (49.6) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 47.1 / 254.5 | clean | ok (58.3) | pass | pass | pass |
| hd-win__attn: /  (board) | 206.8 / 474.7 | clean | WRONG | pass | pass | pass |

</details>

<details><summary>Bedside Tab A11 (real device): every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Alarms (board) | 67.0 / 372.5 | clean | ok (208.5) | pass | pass | pass |
| Sleep sounds (board) | 70.7 / 350.6 | clean | ok (67.5) | pass | pass | pass |
| Doors (board) | 210.7 / 386.0 | clean | ok (185.3) | pass | pass | pass |
| People (board) | 262.6 / 389.3 | clean | ok (68.2) | pass | pass | pass |
| House (board) | 82.6 / 386.7 | clean | ok (78.4) | pass | pass | pass |
| Cameras (House) | 66.9 / 705.3 | pop | ok (80.6) | pass | pass | pass |
| Front door (Cameras) | 93.7 / 543.9 | clean | ok (86.0) | pass | pass | pass |
| Patio (Front door) | 92.7 / 1055.6 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 79.9 / 1140.2 | clean | ok | pass | pass | pass |
| Living room (Front door) | 77.9 / 897.3 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 84.9 / 619.6 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 82.0 / 531.5 | clean | ok | pass | pass | pass |
| Find music (House) | 83.7 / 239.4 | clean | ok (82.0) | pass | pass | pass |
| Music mode (Find music) | 76.1 / 456.1 | pop | ok (56.1) | pass | pass | pass |
| Watch something (House) | 82.9 / 268.9 | clean | ok (75.6) | pass | pass | pass |
| Watch something [keyboard] (Watch something) | 75.9 / 755.3 | clean | leaves page (native keyboard) | pass | pass | pass |
| Intercom (House) | 82.4 / 331.5 | layout_jump | ok (82.4) | pass | pass | pass |
| Volume (House) | 87.5 / 331.8 | clean | ok (71.0) | pass | pass | pass |
| Calendar (House) | 84.9 / 331.1 | clean | ok (62.6) | pass | pass | pass |
| Weather (House) | 83.4 / 457.6 | layout_jump, pop | ok (83.5) | pass | pass | pass |
| Heating & cooling (House) | 87.9 / 318.2 | clean | ok (64.4) | pass | pass | pass |
| Main Floor (Heating & cooling) | 77.1 / 341.8 | clean | ok (82.3) | pass | pass | pass |
| Window AC (Heating & cooling) | 71.3 / 337.6 | clean | ok (94.2) | pass | pass | pass |
| Rooms (House) | 87.9 / 340.6 | clean | ok (67.5) | pass | pass | pass |
| Living room lights (Rooms) | 97.0 / 374.8 | pop | ok (80.4) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 79.5 / 365.0 | clean | ok (75.6) | pass | pass | pass |
| Living Room Lights (Living room lights) | 70.6 / 323.1 | clean | ok (67.0) | pass | pass | pass |
| Living room TV (Living room lights) | 82.7 / 343.0 | clean | ok (67.0) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 70.2 / 344.7 | clean | ok (64.6) | pass | pass | pass |
| Speaker (Living room lights) | 68.0 / 388.5 | clean | ok (85.8) | pass | pass | pass |
| Big Main Window (Living room lights) | 68.9 / 368.4 | clean | ok (75.3) | pass | pass | pass |
| Front Left Window (Living room lights) | 70.4 / 358.3 | clean | ok (75.7) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 70.5 / 336.7 | clean | ok (78.3) | pass | pass | pass |
| Front Right Window (Living room lights) | 77.2 / 336.5 | clean | ok (77.5) | pass | pass | pass |
| Side Left Window (Living room lights) | 90.5 / 328.7 | clean | ok (69.0) | pass | pass | pass |
| Kitchen lights (Rooms) | 77.4 / 339.5 | clean | ok (70.3) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 80.4 / 322.6 | clean | ok (68.6) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 69.8 / 356.2 | clean | ok (76.0) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 66.6 / 334.6 | clean | ok (74.7) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 89.4 / 314.1 | clean | ok (75.1) | pass | pass | pass |
| Office lights (Rooms) | 63.4 / 302.0 | pop | ok (59.4) | pass | pass | pass |
| Office Lights (Office lights) | 81.7 / 361.5 | clean | ok (75.5) | pass | pass | pass |
| Office Lamp (Office lights) | 75.0 / 332.4 | clean | ok (54.4) | pass | pass | pass |
| Office Under Desk (Office lights) | 75.6 / 331.2 | clean | ok (74.5) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 66.4 / 308.4 | clean | ok (68.6) | pass | pass | pass |
| Office Wall Lights (Office lights) | 66.0 / 342.9 | clean | ok (58.2) | pass | pass | pass |
| Office TV (Office lights) | 74.6 / 352.4 | clean | ok (58.5) | pass | pass | pass |
| Bedroom lights (Rooms) | 76.1 / 317.6 | clean | ok (79.8) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 63.5 / 319.8 | clean | ok (73.9) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 71.9 / 316.5 | clean | ok (75.0) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 79.9 / 327.2 | clean | ok (66.5) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 65.0 / 347.4 | clean | ok (40.0) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 65.2 / 322.8 | clean | ok (66.8) | pass | pass | pass |
| hd-win__attn: /  (board) | 180.0 / 345.9 | clean | ok (202.2) | pass | pass | pass |

</details>

<details><summary>Living room tablet (real device): every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 80.7 / 367.5 | clean | ok (97.6) | pass | pass | pass |
| People (board) | 305.3 / 487.3 | clean | ok (75.6) | pass | pass | pass |
| House (board) | 100.1 / 449.9 | clean | ok (107.9) | pass | pass | pass |
| Cameras (House) | 106.1 / 422.8 | pop | ok (93.4) | pass | pass | pass |
| Front door (Cameras) | 85.0 / 1101.8 | clean | ok (72.7) | pass | pass | pass |
| Patio (Front door) | 95.1 / 957.4 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 129.0 / 1264.9 | clean | ok | pass | pass | pass |
| Living room (Front door) | 103.8 / 1225.8 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 65.7 / 1269.5 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 91.5 / 1050.1 | clean | ok | pass | pass | pass |
| Find music (House) | 112.0 / 553.8 | pop | ok (88.0) | pass | pass | pass |
| Music mode (Find music) | 92.5 / 480.7 | clean | ok (73.6) | pass | pass | pass |
| Find music [keyboard] (Find music) | 198.6 / 1518.3 | pop | leaves page (native keyboard) | pass | pass | pass |
| Watch something (House) | 103.3 / 268.0 | clean | ok (100.8) | pass | pass | pass |
| Watch something [keyboard] (Watch something) | 107.6 / 774.7 | layout_jump | leaves page (native keyboard) | pass | pass | pass |
| Intercom (House) | 113.8 / 353.1 | clean | ok (106.2) | pass | pass | pass |
| Volume (House) | 121.6 / 484.1 | pop | ok (92.3) | pass | pass | pass |
| Shopping list (House) | 126.5 / 376.4 | pop | ok (97.3) | pass | pass | pass |
| Shopping list [keyboard] (Shopping list) | 141.5 / 633.9 | flash | keys put away | pass | pass | pass |
| Recipes (House) | 121.8 / 278.5 | clean | ok (97.7) | pass | pass | pass |
| Recipes [keyboard] (Recipes) | 117.6 / 677.5 | pop | leaves page (native keyboard) | pass | pass | pass |
| recipe:The Best Brussels Sprouts of Y / Recipes (Recipes) | 162.0 / 1145.5 | blank, pop | ok (103.4) | pass | pass | pass |
| recipe:Yule Log / Recipes (Recipes) | 123.5 / 979.2 | pop | ok (98.4) | pass | pass | pass |
| Meals (House) | 110.6 / 535.3 | clean | ok (98.0) | pass | pass | pass |
| Meals [keyboard] (Meals) | 100.9 / 658.5 | pop | keys put away | pass | pass | pass |
| Calendar (House) | 97.2 / 563.8 | clean | ok (82.2) | pass | pass | pass |
| Weather (House) | 94.2 / 661.1 | pop | ok (91.8) | pass | pass | pass |
| Chores (House) | 108.9 / 430.5 | clean | ok (95.4) | pass | pass | pass |
| Heating & cooling (House) | 98.5 / 398.5 | clean | ok (85.6) | pass | pass | pass |
| Main Floor (Heating & cooling) | 93.4 / 358.3 | clean | ok (101.2) | pass | pass | pass |
| Window AC (Heating & cooling) | 144.1 / 481.5 | clean | ok (103.5) | pass | pass | pass |
| Rooms (House) | 101.1 / 378.5 | clean | ok (98.4) | pass | pass | pass |
| Living room lights (Rooms) | 102.5 / 384.8 | clean | ok (81.4) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 74.2 / 354.5 | clean | ok (91.6) | pass | pass | pass |
| Living Room Lights (Living room lights) | 63.1 / 483.6 | clean | ok (80.3) | pass | pass | pass |
| Living room TV (Living room lights) | 85.1 / 380.7 | clean | ok (95.2) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 78.4 / 424.1 | clean | ok (89.4) | pass | pass | pass |
| Speaker (Living room lights) | 88.4 / 351.7 | clean | ok (75.0) | pass | pass | pass |
| Big Main Window (Living room lights) | 70.3 / 344.7 | clean | ok (96.8) | pass | pass | pass |
| Front Left Window (Living room lights) | 76.7 / 360.9 | clean | ok (100.8) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 90.6 / 407.5 | clean | ok (96.1) | pass | pass | pass |
| Front Right Window (Living room lights) | 107.3 / 446.8 | clean | ok (95.7) | pass | pass | pass |
| Side Left Window (Living room lights) | 74.9 / 627.8 | clean | ok (101.9) | pass | pass | pass |
| Side Right Window (Living room lights) | 81.3 / 348.8 | clean | ok (89.9) | pass | pass | pass |
| Kitchen lights (Rooms) | 98.0 / 407.6 | clean | ok (93.5) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 84.8 / 376.3 | clean | ok (95.6) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 95.7 / 433.5 | clean | ok (96.5) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 97.7 / 447.2 | clean | ok (94.0) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 100.7 / 379.3 | clean | ok (84.2) | pass | pass | pass |
| Office lights (Rooms) | 105.6 / 428.5 | clean | ok (85.3) | pass | pass | pass |
| Office Lights (Office lights) | 85.6 / 346.5 | clean | ok (82.5) | pass | pass | pass |
| Office Lamp (Office lights) | 81.6 / 363.0 | clean | ok (104.3) | pass | pass | pass |
| Office Under Desk (Office lights) | 84.7 / 427.5 | clean | ok (101.3) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 86.8 / 416.8 | clean | ok (101.7) | pass | pass | pass |
| Office Wall Lights (Office lights) | 79.1 / 502.0 | clean | ok (87.7) | pass | pass | pass |
| Office TV (Office lights) | 75.1 / 360.1 | clean | ok (92.2) | pass | pass | pass |
| Bedroom lights (Rooms) | 96.5 / 354.9 | clean | ok (93.3) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 90.2 / 336.2 | clean | ok (95.0) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 88.1 / 333.0 | clean | ok (91.9) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 80.4 / 309.9 | layout_jump | ok (101.3) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 86.4 / 342.2 | clean | ok (94.1) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 98.5 / 370.6 | layout_jump | ok (98.9) | pass | pass | pass |
| Lights (board) | 97.4 / 396.9 | clean | ok (74.8) | pass | pass | pass |

</details>

<details><summary>Desk, emulated (low tier): every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 18.7 / 85.4 | clean | ok (95.7) | pass | pass | pass |
| People (board) | 130.5 / 130.5 | clean | ok (19.5) | pass | pass | pass |
| House (board) | 22.7 / 89.4 | clean | ok (29.9) | pass | pass | pass |
| Cameras (House) | 27.2 / 510.5 | clean | ok (20.9) | pass | pass | pass |
| Front door (Cameras) | 31.5 / 131.5 | clean | ok (40.5) | pass | pass | pass |
| Patio (Front door) | 41.2 / 557.9 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 43.8 / 560.5 | clean | ok | pass | pass | pass |
| Living room (Front door) | 37.7 / 554.3 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 43.7 / 560.3 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 116.9 / 550.2 | clean | ok | pass | pass | pass |
| Find music (House) | 23.0 / 356.3 | pop | ok (23.4) | pass | pass | pass |
| Music mode (Find music) | 21.4 / 104.7 | clean | ok (18.2) | pass | pass | pass |
| Find music [keyboard] (Find music) | 22.6 / 555.9 | clean | keys put away | pass | pass | pass |
| Watch something (House) | 20.2 / 336.9 | clean | ok (26.8) | pass | pass | pass |
| Calendar (House) | 25.1 / 108.5 | clean | ok (25.7) | pass | pass | pass |
| Weather (House) | 21.9 / 88.5 | clean | ok (30.9) | pass | pass | pass |
| Heating & cooling (House) | 33.0 / 99.7 | clean | ok (26.5) | pass | pass | pass |
| Main Floor (Heating & cooling) | 32.7 / 99.3 | clean | ok (22.5) | pass | pass | pass |
| Window AC (Heating & cooling) | 30.2 / 96.9 | clean | ok (31.5) | pass | pass | pass |
| Rooms (House) | 27.2 / 93.8 | clean | ok (17.7) | pass | pass | pass |
| Living room lights (Rooms) | 18.1 / 118.1 | clean | ok (22.1) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 26.4 / 93.0 | clean | ok (22.6) | pass | pass | pass |
| Living Room Lights (Living room lights) | 28.6 / 95.3 | clean | ok (23.9) | pass | pass | pass |
| Living room TV (Living room lights) | 28.6 / 111.9 | clean | ok (23.1) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 20.9 / 87.5 | clean | ok (32.9) | pass | pass | pass |
| Speaker (Living room lights) | 30.8 / 130.8 | clean | ok (32.0) | pass | pass | pass |
| Big Main Window (Living room lights) | 31.5 / 98.2 | clean | ok (17.2) | pass | pass | pass |
| Front Left Window (Living room lights) | 24.8 / 124.8 | clean | ok (22.5) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 23.2 / 106.5 | clean | ok (22.6) | pass | pass | pass |
| Front Right Window (Living room lights) | 30.9 / 97.6 | clean | ok (18.7) | pass | pass | pass |
| Side Left Window (Living room lights) | 33.2 / 99.9 | clean | ok (30.9) | pass | pass | pass |
| Side Right Window (Living room lights) | 28.9 / 112.2 | clean | ok (26.9) | pass | pass | pass |
| Kitchen lights (Rooms) | 27.9 / 127.9 | clean | ok (33.3) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 26.1 / 109.4 | clean | ok (33.1) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 17.4 / 84.0 | clean | ok (31.4) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 29.2 / 95.8 | clean | ok (19.3) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 24.2 / 90.8 | clean | ok (19.6) | pass | pass | pass |
| Office lights (Rooms) | 24.0 / 124.0 | clean | ok (20.4) | pass | pass | pass |
| Office Lights (Office lights) | 18.6 / 85.2 | clean | ok (20.8) | pass | pass | pass |
| Office Lamp (Office lights) | 30.6 / 97.3 | clean | ok (29.6) | pass | pass | pass |
| Office Under Desk (Office lights) | 17.6 / 84.3 | clean | ok (31.6) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 23.6 / 90.3 | clean | ok (32.5) | pass | pass | pass |
| Office Wall Lights (Office lights) | 28.6 / 95.3 | clean | ok (28.9) | pass | pass | pass |
| Office TV (Office lights) | 32.8 / 99.5 | clean | ok (27.4) | pass | pass | pass |
| Bedroom lights (Rooms) | 32.1 / 98.8 | clean | ok (19.0) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 23.2 / 89.8 | clean | ok (17.2) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 17.9 / 84.5 | clean | ok (25.2) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 22.3 / 88.9 | clean | ok (38.8) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 27.1 / 143.8 | clean | ok (24.4) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 18.6 / 85.3 | clean | ok (28.9) | pass | pass | pass |

</details>

<details><summary>Phone 1, home, emulated: every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 27.6 / 211.0 | clean | ok (21.4) | pass | pass | pass |
| People (board) | 103.4 / 236.8 | clean | ok (23.3) | pass | pass | pass |
| House (board) | 23.8 / 240.4 | clean | ok (20.4) | pass | pass | pass |
| Cameras (House) | 28.9 / 428.9 | clean | ok (21.9) | pass | pass | pass |
| Front door (Cameras) | 27.8 / 244.5 | clean | ok (43.3) | pass | pass | pass |
| Patio (Front door) | 42.2 / 558.8 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 40.0 / 556.6 | clean | ok | pass | pass | pass |
| Living room (Front door) | 18.6 / 568.6 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 39.4 / 589.4 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 37.9 / 287.9 | clean | ok | pass | pass | pass |
| Find music (House) | 21.4 / 388.1 | layout_jump | ok (31.7) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 33.8 / 350.4 | clean | ok (25.9) | pass | pass | pass |
| Find music [keyboard] (Find music) | 30.0 / 530.0 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Watch something (House) | 30.5 / 397.2 | layout_jump | ok (18.0) | pass | pass | pass |
| Shopping list (House) | 20.1 / 403.4 | layout_jump | ok (29.1) | pass | pass | pass (12.5px) |
| Shopping list [keyboard] (Shopping list) | 32.6 / 532.6 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Recipes (House) | 25.2 / 391.9 | layout_jump | ok (33.1) | pass | pass | pass (11.5px) |
| Recipes [keyboard] (Recipes) | 31.7 / 531.7 | clean | leaves page (native keyboard) | pass | pass | pass (11.5px) |
| Meals (House) | 21.6 / 388.3 | layout_jump | ok (23.5) | pass | pass | pass (11.5px) |
| Meals [keyboard] (Meals) | 20.4 / 520.4 | clean | keys put away | pass | pass | pass (11.5px) |
| Calendar (House) | 20.3 / 387.0 | layout_jump | ok (22.1) | pass | pass | pass |
| Weather (House) | 30.7 / 397.4 | clean | ok (46.4) | pass | pass | pass |
| Heating & cooling (House) | 21.2 / 387.9 | clean | ok (28.3) | pass | pass | pass |
| Main Floor (Heating & cooling) | 21.9 / 238.5 | clean | ok (21.0) | pass | pass | pass |
| Window AC (Heating & cooling) | 27.8 / 227.8 | pop | ok (28.8) | pass | pass | pass |
| Rooms (House) | 24.4 / 391.1 | clean | ok (26.1) | pass | pass | pass |
| Living room lights (Rooms) | 20.8 / 254.2 | clean | ok (24.1) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 26.5 / 243.2 | clean | ok (23.4) | pass | pass | pass |
| Living Room Lights (Living room lights) | 30.2 / 246.9 | clean | ok (25.4) | pass | pass | pass |
| Living room TV (Living room lights) | 25.5 / 258.9 | clean | ok (24.3) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 28.6 / 245.3 | clean | ok (32.2) | pass | pass | pass |
| Speaker (Living room lights) | 23.7 / 240.4 | clean | ok (29.5) | pass | pass | pass |
| Big Main Window (Living room lights) | 26.0 / 259.3 | clean | ok (28.5) | pass | pass | pass |
| Front Left Window (Living room lights) | 32.1 / 248.8 | clean | ok (29.8) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 25.8 / 242.5 | clean | ok (27.1) | pass | pass | pass |
| Front Right Window (Living room lights) | 26.2 / 276.2 | clean | ok (19.1) | pass | pass | pass |
| Side Left Window (Living room lights) | 22.6 / 255.9 | clean | ok (22.1) | pass | pass | pass |
| Side Right Window (Living room lights) | 22.8 / 256.1 | clean | ok (34.2) | pass | pass | pass |
| Kitchen lights (Rooms) | 25.3 / 242.0 | layout_jump | ok (25.2) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 22.6 / 239.2 | clean | ok (19.4) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 20.6 / 237.3 | clean | ok (21.1) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 28.7 / 262.1 | clean | ok (31.4) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 28.4 / 261.8 | clean | ok (25.2) | pass | pass | pass |
| Office lights (Rooms) | 29.4 / 246.0 | clean | ok (34.1) | pass | pass | pass |
| Office Lights (Office lights) | 27.5 / 244.1 | clean | ok (20.5) | pass | pass | pass |
| Office Lamp (Office lights) | 32.4 / 249.0 | clean | ok (31.4) | pass | pass | pass |
| Office Under Desk (Office lights) | 21.0 / 237.7 | clean | ok (26.5) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 31.0 / 231.0 | clean | ok (24.4) | pass | pass | pass |
| Office Wall Lights (Office lights) | 24.6 / 241.3 | clean | ok (33.4) | pass | pass | pass |
| Office TV (Office lights) | 26.7 / 243.4 | clean | ok (23.4) | pass | pass | pass |
| Bedroom lights (Rooms) | 28.2 / 311.6 | clean | ok (31.4) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 25.7 / 275.7 | clean | ok (24.7) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 24.7 / 291.3 | clean | ok (22.4) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 22.4 / 272.4 | clean | ok (23.1) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 30.5 / 263.8 | clean | ok (27.4) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 25.9 / 275.9 | clean | ok (31.6) | pass | pass | pass |
| Kitchen Timer (board) | 23.5 / 290.2 | clean | ok (38.3) | pass | pass | pass |
| The car (board) | 35.2 / 285.2 | clean | ok (19.8) | pass | pass | pass |

</details>

<details><summary>Phone 1, away, emulated: every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 31.3 / 264.6 | clean | ok (21.7) | pass | pass | pass |
| People (board) | 157.0 / 323.7 | clean | ok (25.6) | pass | pass | pass |
| House (board) | 35.7 / 402.4 | clean | ok (23.0) | pass | pass | pass |
| Cameras (House) | 20.3 / 770.3 | pop | ok (32.2) | pass | pass | pass |
| Front door (Cameras) | 35.1 / 568.4 | clean | ok (45.1) | pass | pass | pass |
| Patio (Front door) | 37.2 / 1270.5 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 33.4 / 1216.6 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 35.4 / 1085.4 | clean | ok | pass | pass | pass |
| Living room (Front door) | 102.9 / 1069.5 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 33.2 / 583.2 | clean | ok | pass | pass | pass |
| Find music (House) | 31.5 / 398.1 | layout_jump | ok (32.6) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 26.5 / 493.1 | clean | ok (48.4) | pass | pass | pass |
| Find music [keyboard] (Find music) | 39.6 / 539.5 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Watch something (House) | 37.2 / 420.5 | layout_jump | ok (22.5) | pass | pass | pass |
| Shopping list (House) | 30.0 / 463.3 | layout_jump | ok (21.3) | pass | pass | pass (12.5px) |
| Shopping list [keyboard] (Shopping list) | 17.8 / 551.1 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Calendar (House) | 42.2 / 508.9 | layout_jump | ok (18.7) | pass | pass | pass |
| Weather (House) | 22.1 / 455.4 | layout_jump | ok (61.7) | pass | pass | pass |
| Heating & cooling (House) | 23.9 / 440.6 | clean | ok (31.0) | pass | pass | pass |
| Main Floor (Heating & cooling) | 30.1 / 296.8 | clean | ok (26.0) | pass | pass | pass |
| Window AC (Heating & cooling) | 39.0 / 289.0 | pop | ok (19.1) | pass | pass | pass |
| Rooms (House) | 29.6 / 412.9 | clean | ok (33.9) | pass | pass | pass |
| Living room lights (Rooms) | 32.6 / 332.6 | clean | ok (25.2) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 18.9 / 302.3 | clean | ok (33.5) | pass | pass | pass |
| Living Room Lights (Living room lights) | 37.9 / 287.9 | clean | ok (32.7) | pass | pass | pass |
| Living room TV (Living room lights) | 26.8 / 293.4 | clean | ok (24.6) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 26.4 / 293.0 | clean | ok (23.6) | pass | pass | pass |
| Speaker (Living room lights) | 21.6 / 354.9 | clean | ok (27.8) | pass | pass | pass |
| Big Main Window (Living room lights) | 21.0 / 304.4 | clean | ok (22.9) | pass | pass | pass |
| Front Left Window (Living room lights) | 32.2 / 298.9 | clean | ok (52.3) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 26.6 / 259.9 | clean | ok (28.7) | pass | pass | pass |
| Front Right Window (Living room lights) | 35.7 / 369.0 | clean | ok (28.4) | pass | pass | pass |
| Side Left Window (Living room lights) | 32.1 / 282.1 | clean | ok (26.3) | pass | pass | pass |
| Side Right Window (Living room lights) | 24.4 / 241.0 | clean | ok (30.3) | pass | pass | pass |
| Kitchen lights (Rooms) | 34.7 / 284.7 | layout_jump | ok (30.6) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 27.7 / 294.3 | clean | ok (28.8) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 33.2 / 266.5 | clean | ok (21.6) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 30.5 / 297.1 | clean | ok (26.7) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 33.5 / 283.5 | clean | ok (25.1) | pass | pass | pass |
| Office lights (Rooms) | 43.1 / 276.5 | clean | ok (28.3) | pass | pass | pass |
| Office Lights (Office lights) | 28.6 / 261.9 | clean | ok (33.4) | pass | pass | pass |
| Office Lamp (Office lights) | 21.8 / 288.4 | clean | ok (28.5) | pass | pass | pass |
| Office Under Desk (Office lights) | 19.2 / 269.2 | clean | ok (22.7) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 21.1 / 221.1 | clean | ok (19.1) | pass | pass | pass |
| Office Wall Lights (Office lights) | 29.1 / 262.4 | clean | ok (23.8) | pass | pass | pass |
| Office TV (Office lights) | 22.3 / 289.0 | clean | ok (32.8) | pass | pass | pass |
| Bedroom lights (Rooms) | 41.2 / 324.5 | clean | ok (34.0) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 25.7 / 259.0 | clean | ok (28.8) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 35.3 / 268.6 | clean | ok (22.8) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 24.2 / 274.2 | clean | ok (29.2) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 33.1 / 249.7 | clean | ok (26.2) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 29.7 / 246.4 | clean | ok (31.4) | pass | pass | pass |
| The car (board) | 24.7 / 324.6 | clean | ok (18.7) | pass | pass | pass |

</details>

<details><summary>Phone 2, home, emulated: every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 28.2 / 294.9 | clean | ok (35.2) | pass | pass | pass |
| People (board) | 144.1 / 260.8 | clean | ok (22.4) | pass | pass | pass |
| House (board) | 33.2 / 299.8 | clean | ok (29.3) | pass | pass | pass |
| Cameras (House) | 21.5 / 654.8 | clean | ok (24.5) | pass | pass | pass |
| Front door (Cameras) | 21.9 / 388.6 | clean | ok (31.9) | pass | pass | pass |
| Patio (Front door) | 21.9 / 571.9 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 37.4 / 620.7 | clean | ok | pass | pass | pass |
| Living room (Front door) | 45.4 / 595.4 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 34.6 / 701.2 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 37.4 / 904.0 | clean | ok | pass | pass | pass |
| Find music (House) | 32.8 / 416.1 | layout_jump | ok (29.7) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 20.2 / 320.1 | clean | ok (18.7) | pass | pass | pass |
| Find music [keyboard] (Find music) | 30.9 / 530.9 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Watch something (House) | 25.6 / 408.9 | layout_jump | ok (38.0) | pass | pass | pass |
| Shopping list (House) | 28.8 / 412.1 | layout_jump | ok (23.3) | pass | pass | pass (12.5px) |
| Shopping list [keyboard] (Shopping list) | 18.3 / 534.9 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Recipes (House) | 31.2 / 414.6 | layout_jump | ok (32.1) | pass | pass | pass (11.5px) |
| Recipes [keyboard] (Recipes) | 33.1 / 533.1 | clean | leaves page (native keyboard) | pass | pass | pass (11.5px) |
| Meals (House) | 26.4 / 393.0 | layout_jump | ok (20.3) | pass | pass | pass (11.5px) |
| Meals [keyboard] (Meals) | 25.8 / 525.8 | clean | keys put away | pass | pass | pass (11.5px) |
| Calendar (House) | 30.1 / 413.5 | layout_jump | ok (18.9) | pass | pass | pass |
| Weather (House) | 29.4 / 446.1 | clean | ok (124.6) | pass | pass | pass |
| Heating & cooling (House) | 26.0 / 392.7 | clean | ok (22.3) | pass | pass | pass |
| Main Floor (Heating & cooling) | 33.9 / 250.5 | clean | ok (18.0) | pass | pass | pass |
| Window AC (Heating & cooling) | 23.6 / 240.2 | pop | ok (20.1) | pass | pass | pass |
| Rooms (House) | 30.6 / 397.2 | clean | ok (29.4) | pass | pass | pass |
| Living room lights (Rooms) | 32.3 / 249.0 | clean | ok (28.6) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 32.0 / 282.0 | clean | ok (28.1) | pass | pass | pass |
| Living Room Lights (Living room lights) | 21.9 / 255.3 | clean | ok (27.7) | pass | pass | pass |
| Living room TV (Living room lights) | 26.3 / 259.6 | clean | ok (31.0) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 20.8 / 254.1 | clean | ok (17.6) | pass | pass | pass |
| Speaker (Living room lights) | 25.9 / 275.9 | clean | ok (17.7) | pass | pass | pass |
| Big Main Window (Living room lights) | 19.8 / 253.1 | clean | ok (29.4) | pass | pass | pass |
| Front Left Window (Living room lights) | 26.2 / 276.2 | clean | ok (31.4) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 23.5 / 240.2 | clean | ok (23.9) | pass | pass | pass |
| Front Right Window (Living room lights) | 23.1 / 239.8 | clean | ok (26.6) | pass | pass | pass |
| Side Left Window (Living room lights) | 22.2 / 255.5 | clean | ok (23.6) | pass | pass | pass |
| Side Right Window (Living room lights) | 30.8 / 247.5 | clean | ok (27.8) | pass | pass | pass |
| Kitchen lights (Rooms) | 31.7 / 248.4 | layout_jump | ok (30.9) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 34.0 / 250.6 | clean | ok (20.9) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 27.1 / 243.8 | clean | ok (30.0) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 27.3 / 277.3 | clean | ok (30.4) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 27.6 / 244.3 | clean | ok (25.1) | pass | pass | pass |
| Office lights (Rooms) | 23.4 / 240.1 | clean | ok (28.8) | pass | pass | pass |
| Office Lights (Office lights) | 19.5 / 236.1 | clean | ok (33.0) | pass | pass | pass |
| Office Lamp (Office lights) | 30.6 / 247.3 | clean | ok (31.6) | pass | pass | pass |
| Office Under Desk (Office lights) | 25.4 / 242.1 | clean | ok (29.8) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 21.0 / 221.0 | clean | ok (23.3) | pass | pass | pass |
| Office Wall Lights (Office lights) | 17.5 / 584.1 | clean | ok (26.0) | pass | pass | pass |
| Office TV (Office lights) | 30.7 / 247.4 | clean | ok (28.9) | pass | pass | pass |
| Bedroom lights (Rooms) | 27.4 / 244.1 | clean | ok (29.1) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 21.9 / 238.5 | clean | ok (25.7) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 26.0 / 242.6 | clean | ok (28.0) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 25.3 / 242.0 | clean | ok (23.5) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 31.9 / 248.6 | clean | ok (22.4) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 24.1 / 240.8 | clean | ok (21.9) | pass | pass | pass |
| Kitchen Timer (board) | 22.4 / 222.4 | clean | ok (29.8) | pass | pass | pass |
| Lights (board) | 18.4 / 268.4 | clean | ok (27.7) | pass | pass | pass |

</details>

<details><summary>Phone 2, away, emulated: every screen reached</summary>

| Screen (from) | Feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 28.7 / 262.1 | clean | ok (19.8) | pass | pass | pass |
| People (board) | 112.1 / 262.1 | clean | ok (19.8) | pass | pass | pass |
| House (board) | 20.6 / 253.9 | clean | ok (45.6) | pass | pass | pass |
| Cameras (House) | 31.0 / 464.3 | clean | ok (28.1) | pass | pass | pass |
| Front door (Cameras) | 28.8 / 245.5 | clean | ok (38.1) | pass | pass | pass |
| Patio (Front door) | 35.3 / 568.7 | clean | ok | pass | pass | pass |
| Back yard (Front door) | 45.7 / 562.4 | clean | ok | pass | pass | pass |
| Kennel (Front door) | 34.6 / 551.3 | clean | ok | pass | pass | pass |
| Living room (Front door) | 42.7 / 559.3 | clean | ok | pass | pass | pass |
| Living room 2 (Front door) | 38.6 / 288.6 | clean | ok | pass | pass | pass |
| Find music (House) | 28.8 / 395.4 | layout_jump | ok (20.5) | pass | pass | pass (11.5px) |
| Music mode (Find music) | 18.0 / 301.4 | clean | ok (23.6) | pass | pass | pass |
| Find music [keyboard] (Find music) | 32.5 / 532.5 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Watch something (House) | 28.8 / 412.1 | layout_jump | ok (30.3) | pass | pass | pass |
| Shopping list (House) | 21.6 / 388.2 | layout_jump | ok (20.5) | pass | pass | pass (12.5px) |
| Shopping list [keyboard] (Shopping list) | 25.3 / 525.3 | clean | leaves page (native keyboard) | pass | pass | pass (12.5px) |
| Calendar (House) | 18.1 / 418.1 | layout_jump | ok (21.9) | pass | pass | pass |
| Weather (House) | 20.3 / 386.9 | layout_jump | ok (44.7) | pass | pass | pass |
| Heating & cooling (House) | 33.7 / 383.7 | clean | ok (26.0) | pass | pass | pass |
| Main Floor (Heating & cooling) | 21.0 / 237.7 | clean | ok (33.4) | pass | pass | pass |
| Window AC (Heating & cooling) | 33.1 / 233.1 | pop | ok (26.3) | pass | pass | pass |
| Rooms (House) | 22.9 / 406.2 | clean | ok (36.8) | pass | pass | pass |
| Living room lights (Rooms) | 30.0 / 263.3 | clean | ok (41.6) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 28.8 / 245.4 | clean | ok (27.7) | pass | pass | pass |
| Living Room Lights (Living room lights) | 33.2 / 266.5 | clean | ok (29.5) | pass | pass | pass |
| Living room TV (Living room lights) | 58.2 / 324.9 | clean | ok (33.4) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 41.6 / 308.3 | clean | ok (42.4) | pass | pass | pass |
| Speaker (Living room lights) | 39.9 / 289.9 | clean | ok (71.0) | pass | pass | pass |
| Big Main Window (Living room lights) | 34.8 / 268.1 | clean | ok (38.4) | pass | pass | pass |
| Front Left Window (Living room lights) | 47.4 / 280.7 | clean | ok (45.6) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 44.8 / 261.5 | clean | ok (37.2) | pass | pass | pass |
| Front Right Window (Living room lights) | 47.1 / 263.7 | clean | ok (39.4) | pass | pass | pass |
| Side Left Window (Living room lights) | 47.6 / 280.9 | clean | ok (37.2) | pass | pass | pass |
| Side Right Window (Living room lights) | 40.3 / 256.9 | clean | ok (90.4) | pass | pass | pass |
| Kitchen lights (Rooms) | 42.6 / 259.2 | layout_jump | ok (41.7) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 44.7 / 328.1 | clean | ok (40.8) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 39.9 / 306.5 | clean | ok (41.9) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 34.4 / 267.7 | clean | ok (49.0) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 45.6 / 262.2 | clean | ok (33.7) | pass | pass | pass |
| Office lights (Rooms) | 39.8 / 323.1 | clean | ok (48.2) | pass | pass | pass |
| Office Lights (Office lights) | 33.5 / 266.8 | clean | ok (49.8) | pass | pass | pass |
| Office Lamp (Office lights) | 43.9 / 293.9 | clean | ok (36.9) | pass | pass | pass |
| Office Under Desk (Office lights) | 35.4 / 252.0 | clean | ok (42.2) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 43.7 / 277.1 | clean | ok (46.5) | pass | pass | pass |
| Office Wall Lights (Office lights) | 38.0 / 288.0 | clean | ok (47.1) | pass | pass | pass |
| Office TV (Office lights) | 41.9 / 308.6 | clean | ok (36.3) | pass | pass | pass |
| Bedroom lights (Rooms) | 43.4 / 310.0 | pop | ok (38.2) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 45.5 / 312.2 | clean | ok (33.6) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 33.0 / 283.0 | clean | ok (38.1) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 38.4 / 271.7 | clean | ok (42.3) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 38.1 / 254.7 | clean | ok (42.4) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 39.9 / 289.9 | clean | ok (48.9) | pass | pass | pass |

</details>

<details><summary>Kitchen matrix (production 768f7d4, before the fixes): every screen reached</summary>

| Screen (reached from) | Open: feedback / settle ms | Frames | Back | FIT | TCH | TXT |
|---|---|---|---|---|---|---|
| board | – | – | – | pass | pass | pass |
| Doors (board) | 44.8 / 545.2 | clean | ok (32.7 / 272.0) | pass | pass | pass |
| People (board) | 41.6 / 259.0 | clean | ok (42.1 / 248.7) | pass | pass | pass |
| House (board) | 38.4 / 311.3 | clean | ok (57.1 / 266.5) | pass | pass | pass |
| Cameras (House) | 38.9 / 470.3 | clean | ok (56.7 / 237.5) | pass | pass | pass (smallest 14 px) |
| Front door (Cameras) | 51.5 / 476.8 | clean | ok (49.0 / 273.9) | pass | pass | pass |
| Patio (Cameras) | 46.9 / 712.0 | pop | ok (53.3 / 318.2) | pass | pass | pass |
| Back yard (Cameras) | 39.9 / 692.0 | clean | ok (54.7 / 277.5) | pass | pass | pass |
| Living room (Cameras) | 101.4 / 382.8 | clean | ok (48.0 / 287.7) | pass | pass | pass |
| Living room 2 (Cameras) | 44.4 / 665.4 | clean | ok (48.2 / 292.5) | pass | pass | pass |
| Kennel (Cameras) | 101.6 / 443.9 | clean | ok (54.5 / 278.4) | pass | pass | pass |
| Find music (House) | 46.7 / 487.8 | clean | ok (39.1 / 221.6) | pass | pass | pass (smallest 11.5 px) |
| Music mode (full screen) (Find music) | 187.5 / 366.3 | blank | ok (242.5 / 242.5) | pass | pass | pass |
| Find music [keyboard] (Find music) | 262.1 / 358.1 | pop | Back leaves the page; the keyboard has its own ✕ | pass (field + first row above the keys) | pass | pass (smallest 12.5 px) |
| Watch something (House) | 51.5 / 396.1 | clean | ok (34.5 / 173.4) | pass | pass | pass (smallest 12.5 px) |
| Watch something [keyboard] (Watch something) | 175.9 / 313.2 | pop | Back leaves the page; the keyboard has its own ✕ | pass (field + first row above the keys) | pass | pass (smallest 12.5 px) |
| Find music (full screen, from Watch) (Watch something) | 180.7 / 541.2 | blank | ok (249.8 / 249.8) | pass | pass | pass (smallest 11.5 px) |
| Find music (full screen, from Watch) [keyboard] (Find music (full screen, from Watch)) | 285.9 / 342.5 | colour_flash | Back leaves the page; the keyboard has its own ✕ | pass (field + first row above the keys) | pass | pass (smallest 12.5 px) |
| Shopping list (House) | 62.6 / 277.0 | clean | ok (42.0 / 229.0) | pass | pass | pass (smallest 12.5 px) |
| Shopping list [keyboard] (Shopping list) | 260.5 / 381.3 | clean | Back leaves the page; the keyboard has its own ✕ | pass (field + first row above the keys) | pass | pass |
| Recipes (House) | 65.4 / 407.5 | pop | ok (36.8 / 165.2) | pass | pass | pass (smallest 11.5 px) |
| Recipes [keyboard] (Recipes) | 201.3 / 356.8 | pop | Back leaves the page; the keyboard has its own ✕ | pass (field + first row above the keys) | pass | pass (smallest 11.5 px) |
| Meals (House) | 61.9 / 516.6 | clean | ok (42.8 / 175.3) | pass | pass | pass (smallest 11.5 px) |
| Calendar (House) | 63.8 / 275.0 | clean | ok (46.4 / 220.4) | pass | pass | pass |
| Weather (House) | 43.8 / 297.9 | clean | ok (119.4 / 366.1) | pass | pass | pass |
| Chores (House) | 50.7 / 268.0 | clean | ok (49.3 / 214.9) | pass | pass | pass |
| Heating & cooling (House) | 51.3 / 254.9 | clean | ok (48.5 / 229.2) | pass | pass | pass |
| Main Floor (Heating & cooling) | 117.6 / 142.2 | clean | ok (47.7 / 189.2) | pass | pass | pass |
| Window AC (Heating & cooling) | 122.2 / 140.6 | clean | ok (51.3 / None) | pass | pass | pass |
| Rooms (House) | 45.2 / 281.1 | clean | ok (37.3 / 231.5) | pass | pass | pass |
| Living room lights (Rooms) | 37.0 / 237.1 | clean | ok (40.8 / 228.0) | pass | pass | pass |
| Living Room Light Group (Living room lights) | 127.2 / 304.6 | clean | ok (50.2 / 219.6) | pass | pass | pass |
| Living Room Lights (Living room lights) | 133.0 / 283.5 | clean | ok (40.8 / 218.8) | pass | pass | pass |
| Living room TV (Living room lights) | 113.8 / 213.7 | clean | ok (46.2 / 201.3) | pass | pass | pass |
| LG Living Room TV (Living room lights) | 105.2 / 128.4 | clean | ok (52.1 / 232.1) | pass | pass | pass |
| Speaker (Living room lights) | 123.2 / 259.3 | clean | ok (31.4 / 213.8) | pass | pass | pass |
| Big Main Window (Living room lights) | 137.5 / 205.8 | clean | ok (35.4 / 177.3) | pass | pass | pass |
| Front Left Window (Living room lights) | 122.3 / 194.8 | clean | ok (36.8 / 187.6) | pass | pass | pass |
| Front Left 2 Window (Living room lights) | 125.8 / 197.7 | clean | ok (37.3 / 191.1) | pass | pass | pass |
| Front Right Window (Living room lights) | 127.5 / 199.2 | clean | ok (49.5 / 175.4) | pass | pass | pass |
| Side Left Window (Living room lights) | 122.0 / 267.1 | clean | ok (35.4 / 232.4) | pass | pass | pass |
| Side Right Window (Living room lights) | 137.9 / 212.6 | clean | ok (37.3 / 170.0) | pass | pass | pass |
| Kitchen lights (Rooms) | 34.8 / 272.3 | pop | ok (41.9 / 198.4) | pass | pass | pass |
| Kitchen Lights (Kitchen lights) | 133.8 / 260.2 | clean | ok (45.9 / 201.6) | pass | pass | pass |
| Kitchen Bar Lights (Kitchen lights) | 118.4 / 241.9 | clean | ok (57.2 / 218.9) | pass | pass | pass |
| Kitchen Above Cabinets 1 (Kitchen lights) | 116.3 / 240.2 | clean | ok (57.1 / 221.5) | pass | pass | pass |
| Kitchen above cabinets 2 (Kitchen lights) | 122.9 / 246.4 | clean | ok (56.1 / 218.9) | pass | pass | pass |
| Office lights (Rooms) | 34.3 / 261.3 | pop | ok (42.0 / 173.7) | pass | pass | pass |
| Office Lights (Office lights) | 134.5 / 244.1 | clean | ok (42.7 / 207.8) | pass | pass | pass |
| Office Lamp (Office lights) | 124.6 / 268.4 | clean | ok (57.2 / 213.4) | pass | pass | pass |
| Office Under Desk (Office lights) | 118.1 / 243.4 | clean | ok (56.7 / 217.3) | pass | pass | pass |
| Office Ceiling Light (Office lights) | 113.2 / 133.8 | clean | ok (51.5 / 195.7) | pass | pass | pass |
| Office Wall Lights (Office lights) | 117.4 / 205.8 | clean | ok (46.5 / 202.7) | pass | pass | pass |
| Office TV (Office lights) | 122.6 / 218.4 | pop | ok (44.7 / 202.3) | pass | pass | pass |
| Bedroom lights (Rooms) | 39.5 / 266.2 | clean | ok (53.5 / 186.3) | pass | pass | pass |
| Bedroom Lights (Bedroom lights) | 124.7 / 215.9 | pop | ok (47.1 / 212.6) | pass | pass | pass |
| Bedroom Lamp Left (Bedroom lights) | 136.4 / 266.2 | clean | ok (38.6 / 209.4) | pass | pass | pass |
| Bedroom Lamp Right (Bedroom lights) | 118.5 / 137.2 | clean | ok (47.9 / 191.9) | pass | pass | pass |
| Master bedroom fan Light (Bedroom lights) | 121.0 / 140.8 | clean | ok (46.8 / 254.2) | pass | pass | pass |
| Master bedroom fan (Bedroom lights) | 124.4 / 215.9 | clean | ok (50.2 / 193.4) | pass | pass | pass |
| Kitchen Timer (board) | 183.3 / 183.3 | clean | ok (37.9 / 237.9) | pass | pass | pass |

</details>

#### Glitches between settles (2026-11-28, branch ui-leftovers on shore-up 0da0a81)

Every check the crawl had judged a settled glass, or the first change after a
tap. The glitches left were the ones in between: a sheet that jumped, a page
swapped in under the eye, the palette switching under a slide, a scroll that
moved by itself, a face popping into the greeting. The crawl now watches every
frame between settles (`tools/uiqa/crawl/glitches.js`, sampled after each frame
is produced) and fails on each of them. Each was reproduced in the harness
first: the new checks fail 10 ways on production's frontend (and on the
bedroom Pi 5, where the production pass and the injected one were each run)
and pass on the branch.

| Glitch (check) | Cause | Fix | Harness: production → branch | Bedroom Pi 5: production → branch |
|---|---|---|---|---|
| A sheet that did not fit jumped into a page (SHEET-GREW) | window-nav.js measured it two rAFs after it was put on the glass; by then a frame had been drawn at the sheet's size (1134 px wide on the kitchen, 631 on the bedside), and the next was the page's (1728, 944) | measured by a ResizeObserver, told after layout and before paint: grown in the first frame's own rendering step | `doors-grow` (`?locks=30`): fail → pass; first frame 1728x972 | not seen: the bedroom's Doors sheet fits (1134x411, 3 of 3) |
| Empty placeholder swapped for the page ~240 ms in (PLACEHOLDER-DRAWN) | window-open.js openUnbuilt slid in an empty slot and built the page into it after the rise | built first, parked primed until its sheet has been still 120 ms (its own reads painted; at most 600 ms), then two frames, then slid in from its parking like any kept page | `cold-open:{recipes,meals,watch,music}` (`?cold=1`): 4 fail → 4 pass | 14 frames of empty page on each first open, 6 of 6 → 0 of 6. The slide's worst frame: 36 ms (as on any open). The Find music hitch (116-156 ms, its first paint) is now before the slide, under the press, not in or after it. Cost: a first-ever open starts its slide 310-430 ms (Watch) or 560-600 ms (Find music) after the tap, against ~120 ms. Only before idle time has built it (the first ~10 s after a reload) or after the keep let it go |
| Day/night switched mid-slide (THEME-MIDMOVE) | window.js toggled `is-night` on every state batch, wherever the glass was | `setNight`: waits until no layer op of that window is in flight (core/layer.js `whenLayersStill`, at most 2 s), the latest wish winning: a flip and back while something moves is no switch | `night-midslide`: 2 fail → pass | the admin night preview 60 ms into a house-menu open: 4 of 4 mid-slide → 0 of 4 |
| A page came back scrolled where it was the time before (SCROLL-JUMP) | window-nav.js copied the sheet's scroll when a push *landed* and put the copy back on Back: a Back inside the push restored the previous push's copy | no copy: a covered page stays in the document, so its scroll is the DOM's; a kept node that has to leave the document (past the parking cap, the low tier) takes its offsets with it and gets them back before it is drawn (core/layer.js detach) | phone `scroll-fast-back`: 0 → 40 jump → pass | no scrolling page on the bedroom |
| The greeting's face popped in (IMG-POP) | window-greet.js put a bare `<img>` in the card as it rose | decoded first (at most 1.5 s, then the initial letter); the card rises whole | `greet-photo` (300 ms late picture): fail → pass | not run: a greeting comes from the server |
| A sent photo's card grew and its photo popped in (IMG-POP) | the card's picture had no box (width 100%, height its own) and was put in still loading | decoded before the card is built (at most 3 s; it shows with its words if the picture fails) | `photo-card`: fail → pass | not run (a send acts on the house) |
| Watch's posters popped in (IMG-POP) | media-center.js posters: lazy, no decode | `revealWhenDecoded` (their 2:3 box was already reserved) | not in the fixtures | 12 posters popped in on a first Watch open → 0 |
| Chores' faces | a bare `<img>` | `revealWhenDecoded` | not in the fixtures | – |

Verified clean by the sweep (crawl with the frame watch, every board, depth 2):
the menu's avatars, the recipe and meal photos (now in the fixtures, 300 ms
late), Find music's and music mode's covers, the camera stills. One pop is left
that is not in these files: the backdrop photo after a reload
(`hd-album__photo.is-instant`, the wall's first paint; the boot-look work).

The harness itself: night was by the clock as well as the sleep state, so the
"day" crawl ran at night for seven hours of every UTC day (and the greeting, a
day thing, was never shown). The fixtures' night is now the sleep state alone.

#### Music mode opens on the press (2026-11-28, branch mm-intent on shore-up 4eb6013)

Music mode was the one screen still built in the tap that opened it: the
view's DOM, then its style and layout forced by the arbiter's blur, then its
raster in the entrance's first frame. With a session that was a ~50 ms task
in the tap and one 45-70 ms frame in every entrance (kitchen Pi 5). Earlier
tries (a kept, parked screen; content-visibility; will-change alone; CPU
raster) cost the other opens or did not move the frame.

It has its own lifecycle now (pages/music-mode/screen.js), outside the shared
detail opener (detail/screen.js only gained `buildDetailFrame` /
`presentDetail`, the two halves `openDetail` is made of, unchanged for every
other screen):

- **prepare** on press intent (pages/music-mode/intent.js `musicModePress`, on
  every way in: the house menu's entry, the speaker sheet's chip, the music
  face's button, the dock's line and chip, a phone's player bar): a finger
  still within 10 px for 50 ms builds the screen (view, frame, origin) in
  chunks between frames (`scheduler.yield`). Only once it has stayed down and
  still (4 px) for 150 ms is it also put in the document, parked
  (core/layer.js: `is-parked`, inert), drawn at opacity .001 in the one
  composited layer it is shown in (`will-change: opacity, transform` for its
  whole life), up next filled to its measured pane, its pictures decoded.
- **commit** on the click (`openMusicMode`): the prepared screen, if it is the
  one asked for, shown from its parking through its layer (only the root's
  opacity and transform change: its entrance animation, on the compositor;
  inert lifted a frame later, the focus after that). What prepare had not done
  is done first, synchronously: never a half-built screen. Without a press (a
  key, the remote, voice, a script, a press under 50 ms) it is built and shown
  in the tap as before.
- **cancel** on a move past the slop, a pointercancel, a scroll of what the
  control is in, the finger leaving it, or a lift with no click within 500 ms:
  out of the document and the layers at once. The build is kept out of the
  document for 4 s (one at most) for a quick re-press or the tap after a
  scroll.

Why the drawing waits for 150 ms: drawn ahead inside a quick tap, its first
frame (~40 ms of style, layout and paint on the main thread) and its raster
(~70 ms of GPU) landed on the lift. The release reached the page 25-75 ms late
(CDP traces, touch and mouse input alike) and the open started later than in
production, and a scroll that started on the entry at ~55 ms dropped to
107 ms frames. Built but not drawn, a quick tap loses the tap's long task and
the entrance's long frame; a press held longer gets the screen already
rastered.

Also: the screen's own read of the session (`controller.refresh()`) waits for
idle time when the push already has the state (its reply, a whole queue window
parsed and every listener repainted, landed on the release or in the
entrance); up next builds what the glass can show (`rowsInView`), `fit()`s its
pane when laid out ahead, and builds the next rows at once when scrolled toward
the end of what is built; the parked screen is never hit through `inert`, not
`pointer-events` (an inherited property: taken off in the tap it restyled
every node of the screen).

Kitchen Pi 5, side by side, both arms injected the same way (base = 4eb6013,
byte-identical to production), 8 opens each, a pretend 200-item session where
said. "After release" is the first whole-screen frame after the page saw the
lift; "motion" the longest frame interval of the entrance.

| Case (8 opens each) | Production 4eb6013: start after release / whole from touch / motion (frames >34 ms) | Branch: same | 
|---|---|---|
| Music mode, session, 110 ms tap | 140 / 258 ms / 55 ms (8 of 8) | 122 / 249 ms / 21 ms (2 of 8) |
| same, second round (host under CI) | 173 / 294 ms / 46 ms (8 of 8) | 122 / 249 ms / 21 ms (3 of 8) |
| Music mode, session, 60 ms tap | 139 / 202 ms / 44 ms (8 of 8) | 132 / 208 ms / 40 ms (4 of 8) |
| same, second round | 146 / 209 ms / 49 ms (8 of 8) | 128 / 206 ms / 31 ms (3 of 8) |
| Music mode, session, 300 ms press (drawn ahead) | 148 / 453 ms / 68 ms (8 of 8) | 108 / 423 ms / 20 ms (0 of 8) |
| Music mode, no session, 110 ms tap | 78 / 196 ms / 20 ms (0) | 73 / 210 ms / 18 ms (0) |
| same, second round | 84 / 205 ms / 20 ms (0) | 73 / 197 ms / 19 ms (0) |
| Music mode, no session, 60 ms tap | 78 / 150 ms / 18 ms (0) | 81 / 153 ms / 19 ms (0) |
| same, second round | 84 / 148 ms / 20 ms (0) | 78 / 162 ms / 18 ms (0) |
| Music mode, no session, 300 ms press | 87 / 396 ms / 20 ms (0) | 57 / 361 ms / 17 ms (0) |
| Touch then scroll away, drag from 30 / 80 / 150 ms (longest frame while the sheet scrolls, p50) | 61 / 60 / 60 ms | 52 / 60 / 48 ms |
| same at 30 ms, second round | 61 ms | 57 ms |
| House, Recipes, Meals, Cameras, Find music (6 each, start after release) | 75 / 78 / 76 / 66 / 72 ms | 71 / 75 / 79 / 66 / 72 ms |
| 50-cycle regression: ghosts (grim) / invariant violations / layers left | 0 / 0 / 0 | 0 / 0 / 0 |

The first round is the branch before the session read was deferred (arm3), the
second the branch as merged (arm4). Left as it is: a tap of ~60 ms with no
session can lose 5-15 ms on its lift, when the build's one JS chunk (~15 ms)
runs as the finger comes up; with a session the same tap still gains. The
house menu does not scroll on the kitchen, so the scroll-away case was run on
it padded to scroll (the same CSS in both arms); production already drops to
~60 ms frames scrolling that sheet. The input is CDP's, which waits for a
frame between a touch's start and its end: a release over a busy frame is
delayed more than a finger's would be, so the drawn-ahead numbers are, if
anything, pessimistic. The bedroom, the tablets and the phones were not
measured; on a phone a press builds the screen the same way (the crawl's
phone sequences pass), and the low tier never draws ahead.

The crawl gate has the press in its fast set (tools/uiqa/crawl/sequences.py,
kitchen and phone): `mm-press-open`, `mm-press-scroll`, `mm-press-cancel`,
`mm-drag-early`, `mm-scroll-then-tap`, `mm-quick-tap`, each judged in the page
(one screen, shown whole, opaque and reachable; or nothing left at all), and a
new invariant, PREPARED-LEFT: a screen built ahead still parked at a settle.

#### Frames that never reached the glass (2026-11-29, branch fade-fidelity on shore-up f615093a)

The owner, on the kitchen: "some of the fades — the black isn't smooth, we still
have some blinking, like on the X". Chromium was smooth: traced, every open
and close presented a frame every 16.7 ms. The glass was not. Read from the
compositor (grim) and from the plane's own framebuffer (`ffmpeg -f kmsgrab`,
a CPU read of the scanout memory, so not a capture artefact):

- a finger held on a tile: the page set `is-pressed` at once; the glass never
  showed it (6 of 6 holds, sampled at 150, 270 and 390 ms);
- the More button, released under the House page 544 ms after the tap, stayed
  pressed on the glass for more than 8 s (glass 92 grey, page 39); a DevTools
  screenshot, which draws a fresh frame, put it right at once;
- tapping the X then drew frames again and the glass jumped through what it
  had kept: the More button beside the X blinked, the X's own press showed
  ~200 ms late, mid-fade. That is the blink on the X;
- a fade stopped two frames short (an ease-in close sat at a quarter of its
  scrim) and jumped when anything else drew: "the black isn't smooth". The
  ghost of 2026-11-27 (the menu left at ~40 %) is the same thing.

The cause: on the Pi 5 (Chromium 156, ANGLE GLES on Mesa 23.2.1 v3d, labwc
scanning Chromium's LINEAR buffers out directly: every presentation feedback
carries ZERO_COPY) a frame's pixels land in its buffer only once two more
frames are drawn after it. WAYLAND_DEBUG shows the press committed (attach,
damage at the tile's rectangle, presented); the buffer simply does not hold it
yet. Any two later frames put it there, wherever they draw: two frames of a
2x2 px change in a corner showed the press as well as a full-screen redraw
did; one did not. It is not stale buffers (the swapchain story in
core/motion.js and core/settle.js): it is the GPU work of the last frames
waiting for the next.

Tried at the platform, each in a second Chromium on the kitchen's display
(temporary profile in /dev/shm, the kiosk's session, production untouched):
`--ui-disable-partial-swap`, `--rely_on_implicit_sync_for_swap_buffers=0`
(the workaround confirmed gone from the driver-bug list) and ANGLE's
`flushOnFramebufferChange` changed nothing. `V3D_DEBUG=always_flush` cured it
and halved every open (House 17 → 8 frames, a Recipes push's first frame
55 → 166 ms). labwc's damage and renderer settings cannot touch it: the
buffer is scanned out directly. A newer Mesa is the platform fix (below).

The fix (core/glass.js, at the shared mechanism, every board):

- `watchGlass` (installed at boot by runtime/boot-saver.js, and by the crawl
  harness): every DOM mutation anywhere (class, style, text, nodes), the end
  of a transition, animation or scroll, a touch going down or up, a picture or
  font loading, asks for a tail: a 2x2 px dot in the corner, under one level
  of 8-bit colour, a different opacity on each of the next 4 frames, stepped
  from requestAnimationFrame. A compositor (Web Animations) tail was tried
  first: on Find music its frames left the press off the glass (0 of 3), the
  main-thread one put it on. Asked again while it runs, the tail gets longer.
- `refreshGlass` (a layer leaving: core/layer.js and the callers that remove
  by hand) keeps its full-screen layer for 5 frames, then the tail. The 2 px
  tail alone after a Back brought the page it left back for a frame (5 of 15
  Backs; 0 of 12 with the full-screen frames, as in production).
- Not on the low tier (software compositing: nothing held back).

Measured on the kitchen, production (f615093a) against the branch injected
(CDP Fetch, production restored after every run):

| Check | Production | Branch |
|---|---|---|
| Held press shown on the glass by +150 ms | 0 of 6 | 6 of 6 |
| More released under House: glass right | after > 8 s | by 0.6 s |
| fidelity.py, 34 ways in and out (X, Back, scrim; House, every House entry, every tile) | 45 failures: 28 of 32 presses unseen, 16 STALE, 1 BLINK | 2: 1 BLINK (1.5 %, recipes-x, the same as production's 1.6 %), 1 LATE-END (658 ms, grim-slowed) |
| Backs repeated (Recipes, Meals, Find music, x3-4) | 0 blinks, every press unseen | 0 blinks, 0 unseen |
| House open, 8 each (trace, frames displayed) | motion from 105 ms after the click, every motion frame 17 ms | the open's first frame 91 ms after the click (the tail has the compositor awake), then every frame 17 ms |
| Recipes push over House | motion from 74 ms, 17 ms frames | 73 ms, 17 ms frames |
| Close by X, 2 rounds x 10 | fade from 51-54 ms, 17 ms frames | fade from 53 ms, 17 ms frames; 3-4 in 10 have one 34 ms interval at ~20 ms, a tail frame held by the click's own work, before the fade starts |

The 2 px tail costs no motion frame. The leave's full-screen frames are
production's own (refreshGlass, unchanged).

##### The platform fix: Mesa 24.2.8 on the Pi 5 walls (2026-11-29)

Mesa 24.2.8 (the Raspberry Pi bookworm repository's own candidate) flushes
the frames itself. Tried first without installing anything: a second
Chromium on the kitchen, the 24.2.8 libraries loaded from /dev/shm. Then
installed on the kitchen and the bedroom with the owner's OK: the nine Mesa
packages only (`libgl1-mesa-dri libegl-mesa0 libgbm1 libglapi-mesa
libglx-mesa0 mesa-vulkan-drivers mesa-vdpau-drivers libgl1-mesa-dev
mesa-libgallium`), `-o Acquire::ForceIPv4=true` (apt hung on IPv6 to the
archive), one reboot each. Rollback: the 23.2.1 debs, sha-verified, in
`/var/backups/hadash-mesa-23.2.1/` on each wall (`ROLLBACK.txt` there).
agent/install.sh does the same on any Pi 5 below 24.2 (Mesa packages only).

Verified on both walls: Chromium's GPU is "Mesa 24.2.8", the agent and kiosk
up, the touch device found by the agent, `wlopm` off and on (kitchen
HDMI-A-1, bedroom HDMI-A-2), grim frames, the board at the high tier.

| Kitchen, after Mesa 24.2.8 | Production (no tail) | Branch (tail on) |
|---|---|---|
| Held press on the glass by +150 ms | 2 of 2 | – |
| More released under House: glass right | by 0.6 s | – |
| fidelity.py, 34 paths + 15 repeats (Backs, Find music X, House X) | 2 failures, both a 1.0-1.2 % BLINK on Find music's X | 0 failures |
| House open: motion start / frames in motion | 106 ms / all 17 ms | the same motion frames; the tail's frames before it |
| Recipes push | 65 ms / 17 ms | 71 ms / 17 ms |
| Close by X (10) | fade from 58 ms, 17 ms | fade at the same time, 17 ms; a tail frame held by the click before it |
| GPU-thread time in a transition | 24-30 ms (was 44-55 on 23.2.1) | 22-40 ms |

The bedroom (production, no tail, Mesa 24.2.8), fidelity.py over House, its
entries and two tiles: 0 failures in 7 paths, every press on the glass.

With the platform fixed the tail is kept: it costs no motion frame, and it
covers any wall still on an older Mesa (a new Pi before install.sh has run).

#### The transition fidelity probe (tools/uiqa/fidelity.py)

What the glass shows, not what Chromium thinks: grim on the panel, as the
wall's user, through `tools/uiqa/panelsh.sh` (the jump host, the panel's key
and the panel in `PANEL_JUMP`, `PANEL_KEY`, `PANEL`). For each way into a
sheet or page and each way out (the X, Back, a tap on the scrim):

- PRESS-UNSEEN: the control held 350 ms; its box on the glass must change by
  +150 ms (single grabs, so the capture does not slow the page);
- BLINK: through the release, a grim burst (~20 frames/s): a frame unlike both
  its neighbours in more than 1 % of the glass's cells, live cells masked;
- LATE-END: the glass at its final picture later than 800 ms after the release;
- STALE: 1.2 s later, nothing moving: the glass, a DevTools screenshot, the
  glass again; cells a fresh frame put right are cells the glass had kept.

```
PANEL_JUMP=user@jump PANEL_KEY='~/.ssh/key-on-jump' PANEL=user@panel \
  python3 -m tools.uiqa.fidelity --target wall-panel [--paths all|house-x,recipes-back] [--reps 3] \
  [--guard-cmd 'occupancy check that exits non-zero when someone is there'] [--out DIR]
```

Silent and navigation only: it stops on any touch that was not its own (and on
`--guard-cmd`), ends every path on the board, and writes nothing on the panel
(one python3 process, numpy from Pi OS, sends grey thumbnails back). A failing
burst's frames are kept under `--out`. The grim burst halves the page's frame
rate while it runs: it judges what is shown, never smoothness (the traces do
that). About 4 minutes for all 34 paths on the kitchen.

In CI (emulation cannot see the GPU, so the page's half of the contract): the
crawl gate fails TAIL when a press draws no tail (frontend counter
`__homeframeGlass.asked()`), and invariants GLASS-UNWATCHED (the watcher not
installed on a tier that needs it) and GLASS-TAIL-STUCK (a tail still running
a second after the last change).
