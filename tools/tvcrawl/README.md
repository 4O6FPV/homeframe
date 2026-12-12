# tvcrawl: the TV app's D-pad regression gate

Drives Homeframe for TV on a real TV over adb with the D-pad alone and checks what
[docs/UI-STANDARDS.md](../../docs/UI-STANDARDS.md) §4 asks of it: exactly one
highlight (DPAD-2), an arrow and its opposite undo each other and rows remember
their place (DPAD-5, DPAD-8), Back goes one level and lands where you were
(DPAD-7), keys answer in time (RESP-1). Run it before every TV release, on a
Shield and on a Streamer. It complements [tools/uiqa](../uiqa/README.md), which
judges frames (flashes, blanks, jumps) rather than focus.

Needs Python 3.10+, nothing installed on the TV. Run from the repository root.

    python3 -m tools.tvcrawl targets
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/home.json --target bedroom-tv
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/home.json --target office-tv --only walk
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/music-mode-fake.json --target bedroom-tv   # QA build only
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/states.json --target bedroom-tv --only walk # end states, bursts
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/apps.json --target office-tv     # leave for YouTube/Plex, come back
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/sofabaton.json --target bedroom-tv  # the living room's remote, replayed
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/alerts.json --target office-tv   # test chips (needs tv_id + command_cmd)
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/pseudo.json --target office-tv     # en-XA: strings.xml vs words in code (debug/qa build, Android 13+)
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/pages.json --target tv-emulator     # calendar + lists pages, on the demo house
    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/pages-guest.json --target tv-emulator # the same as a Guest TV: no lists
    python3 -m tools.tvcrawl soak --target garage-tv --minutes 120                          # random D-pad monkey + checks + memory

The pages scenarios put the app in its demo house (no server or Home Assistant needed) and
take it out at the finish, so they suit an Android TV emulator: a debug build installed, the
target's serial `emulator-5554`. Their `shot` steps leave PNGs beside `result.json` to look at.

Targets are uiqa's (`--targets FILE`, `$UIQA_TARGETS`, or
`~/.config/uiqa/targets.json`); an Android target is
`{"surface": "android", "serial": "IP:5555", "adb": ["docker", "exec", "screens", "adb"]}`
(plus `"tv_id"` and `"command_cmd"` for test chips). The activity check reads both Android 11's
`mResumedActivity` (Shield) and 12+'s `topResumedActivity` (Google TV Streamer).

A `uiautomator dump` suppresses accessibility services while it runs, so Homeframe's key service
logs "key filter on" after every focus read during a crawl: an artifact of the tool, not a rebind
the TV does by itself. Keys sent with `input keyevent` skip the key service (injected events
are not filtered); the Sofabaton steps go through a real input device and do reach it.
Each run writes `result.json` (and the latency trace) to `--out` (default
`tvcrawl-runs/<time>-<scenario>-<target>/`) and exits 1 when any part is over
budget, naming each failure.

## What a scenario holds

- `start` / `finish`: keys (`HOME`) and waits that put the TV in a known place
  before each part and leave it as found; `{"demo": true}` (or `"guest"`, the demo
  as a Guest TV sees it; `false` ends it) the app's demo house; `{"music_fake": true}` opens a QA
  build's pretend music mode session (`HF_MUSIC_FAKE=1`, see docs/MUSIC-MODE.md).
- `walk`: steps in order. `{"key": "RIGHT", "repeat": 20, "gap_ms": 150}`;
  `{"ok": "Search"}` presses OK **only** when the highlight's label starts with
  that text (nothing is pressed otherwise, and the step fails); `{"save": "name"}`
  or `"save_as"` remembers where the highlight is; `"expect"` checks the
  highlight after the step: `label` (a prefix), `same_as` / `not_same_as` a saved
  place, `activity`, `shows` / `hides` (texts or descriptions on screen, as prefixes:
  a button with only a mark is found by its spoken name). The first failed step ends the walk.
  More step kinds: `{"keys": [...]}` sends keys in quick succession (about
  half a second apart on a Shield); `{"burst": ["OK", "BACK"], "ok_on": "Search"}`
  sends them back to back in one `input` call (a few ms apart: a press during the
  transition the previous one started), OK only when the highlight is on `ok_on`;
  `{"screen": "settings"}` opens one of Homeframe's screens the way a server
  command does (settings, weather, search, apps, music, night, morning, calendar, lists);
  `{"shot": "name"}` saves the screen as `name.png` in the run's folder;
  `{"music_fake": true}` as in `start`; `{"locale": "en-XA"}` sets the app's own language (Android 13+
  per-app locales, `""` back to the system's; also in `start`/`finish`); `{"pseudo_check": true}` records
  which on-screen words came from `strings.xml` under the pseudo-locale and which are plain English in
  code (`"required"` fails the walk when nothing on screen is pseudo-localized); `{"sofabaton": ["DOWN", "OK"], "ok_on": "Search"}` presses
  them on a replayed Sofabaton X1S (a virtual Bluetooth HID remote through Android's `hid` tool,
  with the reports its hub sends: arrows as keyboard keys, OK as consumer Menu Pick, Back/Home as
  AC Back/AC Home, `PLAY_PAUSE`, `PLAY`, `FF`, `REW`; any of OK and the media keys only on `ok_on`);
  `{"back_out": 8, "ok_exit": ["Yes, Exit"]}` presses Back one at a time until Homeframe is in
  front again (an app's own exit dialog answered with OK only on a named button);
  `{"test_chip": {"kind": "info", "seconds": 120}}` (or `{"clear": true}`) asks the server for a
  TEST chip on this TV through the admin's test trigger (`POST /api/admin/test/tv`), run by the
  target's `command_cmd` (argv, given the target's `tv_id` and the request as JSON; it signs in
  as an admin). More expectations: `"settled": true` (or
  `{"max_frames": N, "window_ms": 1500}`): at rest, gfxinfo counts at most N frames
  drawn in the window and two looks 0.7 s apart are the same (nothing still
  fading or animating); `"looks_like": "name"` with a step's `"save_look": "name"`:
  the screen looks as it did then (a 96x54 thumbnail; a layer left half faded or
  a dialog left up shows), and every expectation also checks that exactly one
  element has the highlight, on screen, with a size (`"focus": false` skips the
  focus checks where another window is in front). A settle or look failure is
  recorded and the walk carries on; a focus failure ends it.
- `graph`: a crawl from where `start` leaves it. From every element reached it
  presses each arrow, notes where the highlight lands, presses the opposite arrow
  and notes whether it came back. `budget` caps each anomaly kind:
  `not_reversible`, `no_or_multi_focus`, `lost` (the crawl could not find its way
  back to an element: usually a preview or panel that comes and goes), and any
  `left_app` aborts. It never presses OK. About 7 s per element on a Shield
  (a `uiautomator dump` takes 2 s).
- `latency`: keys sent a second apart under `atrace`; per press, key down to
  the app's next frame drawn, on the TV's clock. A press that draws nothing for
  800 ms is counted as `no_change` (the end of a row) and kept out of the
  figures; `budget` sets `median_ms`, `p95_ms`, `max_no_change`.

## Soak

`soak --minutes 120 --seed N` sends random bursts of arrows, Back and now and then Home (never OK)
for that long, from a seeded generator (a failure replays with the same seed). Every
`--check-every` seconds (300) it stops and checks: Homeframe still in front and awake, exactly one
highlight on screen, nothing drawing at rest; and notes `dumpsys meminfo` (PSS, heaps, views). At
the end the median PSS of the last third against the first third: a steady climb over 30 MB fails
as a leak.

## Safety

The tool sends only arrows, Back and Home (`Device.key` refuses anything else)
and OK only on a named element. Never write a step that OKs a light, a scene, a
lock, the garage, a poster or a playlist (that plays), or a camera (full screen
has sound). Volume and mute are never sent. Do not send a HID consumer "Menu"
(0x40) to a Shield: it opens the system power menu ("Sleep now"). The TV's own
sound can't be turned down over adb on a Shield that passes Dolby through
(`setStreamVolume` is refused): run it where a sound would not matter, or use
the music mode scenario, whose session never reaches a speaker.

## Tests

    python3 -m unittest tools.tvcrawl.tests.test_tvcrawl
