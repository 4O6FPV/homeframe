# UI standards

Checkable rules for every Homeframe surface. Part 1 of the
[UI quality program](UI-QUALITY.md); [USE-CASES.md](USE-CASES.md) cites these
ids in its acceptance criteria. A rule is met only with the evidence its
**Test** column names, on the real device class.

**Surfaces:** WALL (Chromium kiosk, Pi 5 high tier / Pi 3 low tier, touch,
1920x1080 and 1280x720), TAB (Android tablet WebView), PHONE (web, 390x844
class), TV (native Compose app, D-pad, 1920x1080 = 960x540 dp), EINK
(server-drawn picture). WEB = WALL + TAB + PHONE.

**Evidence** (see UI-QUALITY §3): *cast* = DevTools screencast frames,
*trace* = DevTools performance trace, *rec* = `adb screenrecord` with injected
keys/taps, frames extracted, *pw* = Playwright script at each supported
viewport, *macro* = Macrobenchmark `FrameTimingMetric` / JankStats, *grep* =
a source check in CI, *manual* = a person on the device, result noted.

**Sources** are keyed in [the last section](#sources). "Project" marks a
threshold Homeframe sets itself where the literature gives a principle but no
number; the principle's source follows it. Numbers were read from the cited
pages in November 2026.

## 1. Response and feedback

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| RESP-1 | Every tap, key press and focus move produces a visible change (pressed state, focus highlight, toggle). | Input to first changed frame ≤ 100 ms (p95) | cast / rec: frame count from injected input to first differing frame, all surfaces | NN-RT (0.1 s feels instantaneous); RAIL (respond within 100 ms) |
| RESP-2 | Web interactions paint promptly. | INP ≤ 200 ms at p75; never > 500 ms | WEB: `PerformanceObserver` event timing over each use case; trace on Pi 3 | INP |
| RESP-3 | A sheet, popup or screen is complete quickly and its layer never appears before its content. | Open complete ≤ 300 ms; content present in the layer's first visible frame | cast / rec: frames between input and settled frame; no frame with an empty layer | Project; NN-RT (1 s keeps flow), M3-MOT (medium 250–400 ms) |
| RESP-4 | Waits are explained. | > 1 s: busy indicator on the control or module; > 10 s: percent-done, time estimate or a statement of what is happening, plus cancel | pw with throttled API at 1.5 s and 12 s; rec on TV | NN-RT; NN-PI (spinner 2–10 s, percent-done above 10 s) |
| RESP-5 | Controls show the intended state at once, then the real one. | Intended state ≤ 100 ms; reconciled with the house ≤ 2 s; an in-between state ("closing…") for slow devices | pw with delayed state push; manual on a slow device | Project; NN-H1 (visibility of system status), HIG-FB |
| RESP-6 | One input, one action. A repeat of the same input on a non-repeatable control is ignored while the first is in flight. | Second identical input within 300 ms, or before the first is answered, sends nothing | pw / rec: double tap and double OK on every action; count requests | Project; NN-H5 (error prevention) |
| RESP-7 | No blank, flashed or half-drawn frame between two states. | No frame that is > 80 % background colour, and no frame-to-frame mean luminance jump > 30 % that is not the final state | cast / rec frame diff on every transition, wake and popup | Project (UI-QUALITY §1) |
| RESP-8 | Input during a transition is never lost and never lands on something that was not visible when pressed; a late answer never replaces a newer one. | 0 misdirected inputs; newest request wins | pw / rec: input at 25/50/75 % of each transition; out-of-order search responses | Project; NN-H3 (user control) |
| RESP-9 | Shared state agrees on every screen. | Change on one screen visible on all others ≤ 1 s | two devices recorded with a common clock; music, alerts, chores, scenes | MUSIC-MODE; NN-RT (1 s) |
| RESP-10 | The UI thread stays free during interaction. | Web: no task > 50 ms in an interaction window. Android: no frame > 700 ms, no ANR | trace (long tasks); macro; `adb shell dumpsys gfxinfo` | LONG; AV-RENDER; AV-ANR (5 s) |
| RESP-11 | Screens start and wake fast. | Wall wake to drawn board ≤ 500 ms (Pi 5), ≤ 1 s (Pi 3); TV app cold start < 5 s, warm < 2 s, hot < 1 s; web board interactive ≤ 5 s cold, ≤ 2 s repeat | cast from wake signal; `adb shell am start -W`; trace | Project; AV-START; RAIL (load) |
| RESP-12 | Costly actions are confirmed, everything else can be undone. | Unlock, open, end session, clear, delete: a confirm that names the action and defaults to the safe choice. Others: undo for ≥ 5 s | manual + pw on every destructive control | NN-H3, NN-H5; HIG-FB; TV-NAV (show Cancel on confirming/destructive screens) |
| RESP-13 | A finished significant action says so. | Completion shown in place within RESP-9's limit; no silent success for scenes, requests, saves | pw / rec | HIG-FB ("confirm that a significant action or task has completed") |

## 2. Motion and rendering

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| MOT-1 | Animate only `transform` and `opacity` (web); on TV animate in the draw/layer phase (`graphicsLayer`), not layout. | 0 animations or transitions on layout or paint properties | grep of CSS transitions/keyframes; trace shows no Layout/Paint per animation frame | ANIM |
| MOT-2 | Transitions and scrolling hold the frame rate on the weakest device of each class. | 60 fps: each frame ≤ 16 ms (web: ≤ 10 ms of script+style); ≤ 5 % slow frames per transition, 0 gaps > 50 ms | trace on Pi 3 and Pi 5; macro `frameOverrunMs` P95 ≤ 0 on the oldest TV | AV-RENDER; RAIL; Project (5 %) |
| MOT-3 | Durations come from one token scale and match the distance travelled. | Press/state 50–200 ms; sheet, popup, focus 250–400 ms; full-screen 450–600 ms; nothing a user waits on > 600 ms; exits no longer than enters | grep: durations only from tokens; cast timing | M3-MOT |
| MOT-4 | Easing comes from tokens; spatial movement is never linear. | Standard `cubic-bezier(.2,0,0,1)`; entering `(.05,.7,.1,1)`; leaving `(.3,0,.8,.15)`; linear only for opacity and progress | grep | M3-MOT |
| MOT-5 | Motion can be reduced. | With `prefers-reduced-motion` or on the low tier: no movement, zoom or parallax; cross-fades ≤ 200 ms or none | pw with reduced motion emulated; Pi 3 cast | WCAG 2.3.3 (AAA, adopted); HIG-A11Y; RM |
| MOT-6 | Nothing flashes. | No more than 3 flashes in any 1 s, on any surface, including alerts and wake | cast / rec luminance series | WCAG 2.3.1 |
| MOT-7 | Movement that starts by itself and runs beside other content can be stopped or is essential. | Any auto motion > 5 s (drift, tickers, slideshow over a board) pauses on interaction. Burn-in care changes content, never position: no pan, zoom, drift or pixel shift of backgrounds or text on the TV; photos rotate by cross-fade, idle screens cross-fade to an ambient view whose layout swaps by cross-fade (Project, 2026-11-26) | manual; cast over 10 min | WCAG 2.2.2; MUSIC-MODE-QA |
| MOT-8 | No forced synchronous layout; a tick (clock, progress, countdown) never causes layout. | 0 "forced reflow" warnings; tick frames show no Layout event outside the changed text node's own box | trace on now playing, timers, clocks | LAYOUT |
| MOT-9 | Images never pop in or shift things. | Every image has `width`/`height` or `aspect-ratio`; decoded before it is shown or faded (`img.decode()`); requested at ≤ 2x its drawn size; off-screen images `loading="lazy"`, on-screen ones not | grep; pw (CLS, natural vs drawn size); cast of slideshow | CLS-OPT; LAZY; Project (decode before show) |
| MOT-10 | Long lists cost only what is visible. | Lists > 50 rows: `content-visibility: auto` with `contain-intrinsic-size`, or windowed. Compose lazy lists: stable `key` and `contentType` | trace scrolling 200 rows; code review of lazy lists | CV; COMPOSE-PERF |
| MOT-11 | Layers are deliberate. | `will-change` only on elements that are about to animate, removed after; composited layer count stable across 50 open/close cycles | trace Layers panel; memory after soak | ANIM ("use will-change sparingly") |
| MOT-12 | Touch and wheel listeners do not block scrolling. | All `touchstart`/`touchmove`/`wheel` listeners `{passive: true}` unless they must cancel | grep; Lighthouse audit | PASSIVE |
| MOT-13 | Animations are interruptible. | A new input reverses or retargets a running transition from its current position; never waits for it to finish, never jumps | cast / rec with input at 50 % | Project; NN-H3 |
| MOT-14 | The TV app ships a Baseline Profile and is built with R8. | Profile present in the release build | build check | TV-Q (TV-BP); COMPOSE-PERF |

## 3. Layout and fit

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| FIT-1 | Nothing is cut off, overlapping or stretched at any supported size. | 0 clipped or intersecting text/controls at 1920x1080, 1280x720, 1280x800, 800x1280, 390x844, 360x640 | pw: bounding-box overlap and `scrollHeight > clientHeight` checks per board and sheet; contact sheet review | Project; TV-Q (TV-OV) |
| FIT-2 | No sideways scrolling; no two-dimensional scrolling. | `scrollWidth ≤ clientWidth` on every page; content reflows at 320 CSS px wide | pw at 320 px and each viewport | WCAG 1.4.10 |
| FIT-3 | TV content stays inside the safe area; backgrounds fill the screen. | Text and controls ≥ 48 dp from left/right and ≥ 27 dp from top/bottom (5 %); the 12-column grid uses 58 dp side margins; background is opaque and full-bleed | rec screenshot with a 5 % mask overlaid, every TV screen | TV-LAY; TV-Q (TV-OV, TV-TR, TV-LO) |
| FIT-4 | The layout is stable. | CLS ≤ 0.1 per page life; a state push, tick or late image moves no element the user did not act on | pw `layout-shift` entries; cast diff around pushes | CLS |
| FIT-5 | Text can grow. | Phone and tablet: no loss of content or function at 200 % text size and with WCAG text spacing. TV: correct at `font_scale` 1.2 | pw with zoomed text and spacing overrides; `adb shell settings put system font_scale 1.2` | WCAG 1.4.4, 1.4.12; TV-A11Y |
| FIT-6 | An on-screen keyboard never covers the field in use, its first results or its submit control, and closing it closes nothing else. | Focused field and ≥ 1 result row fully visible with the keyboard up | manual + cast on WALL keyboard, TAB and PHONE IMEs; rec on TV | Project (MUSIC-MODE-QA) |
| FIT-7 | Phone content respects the device's safe areas. | No control under a notch, rounded corner or home indicator (`env(safe-area-inset-*)`) | pw device emulation; real-phone spot check | HIG-LAY |
| FIT-8 | Phones and tablets work in both orientations and keep their state when rotated. | No lost input, closed sheet or reload on rotate | pw viewport swap mid-task; manual | WCAG 1.3.4 |
| FIT-9 | Every list and card fits no data, one item and a great deal. | Correct with 0, 1 and 200 items; a 90-character name; a missing image | pw with fixtures | Project; NN-H5 |
| FIT-10 | An e-ink picture is drawn for its panel. | Native pixel size and grey levels; no text under 16 px, no grey text on grey; shows when it was drawn | server render test comparing image size/palette; manual on the board | Project; WCAG 1.4.3 |
| FIT-11 | Rows divide the space that exists; a board cannot overflow. | No fixed pixel row heights on boards | grep; FIT-1 run | DESIGN-LANGUAGE |

## 4. Remote and D-pad (TV)

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| DPAD-1 | Everything works with the five-way D-pad and OK alone. | 100 % of interactive elements reachable and operable by arrows + OK on every screen | rec: scripted focus walk compared with the screen's list of focusables | TV-Q (TV-DP); TV-NAV |
| DPAD-2 | Exactly one element has focus, always, and it is visible and enabled. | 0 frames with no focus or two focus highlights; focus never on a hidden, disabled or off-screen element | rec frame analysis; `adb shell uiautomator dump` focused-node check after every key | TV-FOCUS |
| DPAD-3 | The focus indicator is unmistakable at 3 m. | At least two cues (scale 1.025–1.1x, border/outline, glow, colour); border ≥ 2 dp; focused vs unfocused contrast ≥ 3:1; padding so the highlight is not clipped | screenshot pairs, contrast measured | TV-FOCUS; TV-NAV2; WCAG 2.4.7, 1.4.11, 2.4.13 (AAA, adopted) |
| DPAD-4 | Each screen opens with focus on its obvious primary element. | Focus set by the first drawn frame (`requestFocus()` in a `LaunchedEffect`, never in composition) | rec: first frame of every screen | COMPOSE-FOCUS |
| DPAD-5 | Coming back restores focus and scroll position. | Returning from a child screen, overlay or sleep lands on the element left from (`focusRestorer()` on containers) | rec: enter and Back on every item type | COMPOSE-FOCUS |
| DPAD-6 | No focus traps. | From any element, arrows alone reach every other region; a text field releases Up/Down and opens its keyboard only on OK | rec: walk from each element in four directions | WCAG 2.1.2; MUSIC-MODE-QA |
| DPAD-7 | Back goes to the previous destination, one level per press, and is never gated, looped or a toggle. | Overlay/keyboard closes first; then one level; repeated Back always reaches the app's Home and stops there (it is the launcher); no exit confirmation | rec: Back spam from every screen | TV-NAV; TV-CTRL; TV-Q (TV-DB) |
| DPAD-8 | Focus moves where the arrow points. | Target is the nearest element in that direction; no jumps across the screen, no wrap-around unless visible | rec: walk and compare with element geometry | TV-NAV ("straightforward and predictable") |
| DPAD-9 | Arrows only navigate. They never change volume, seek, skip or toggle unless OK has put a control into a visible adjusting state, which OK or Back leaves. | 0 value changes from arrows outside adjust state | rec + API log during a focus walk | MUSIC-MODE-QA |
| DPAD-10 | Media and volume keys do what they say on every screen. | Play/pause, next, previous, rewind/forward act on what is playing; volume keys on the room's audio | rec with key injection + API log | Project; MUSIC-MODE-QA |
| DPAD-11 | Nothing depends on a Menu key, long press or touch. | Each has a focusable on-screen equivalent | rec with only arrows/OK/Back | TV-Q (TV-DM) |
| DPAD-12 | Holding a direction scrolls smoothly and stops where expected. | Meets MOT-2 while repeating; at most one item of overshoot after release | rec with key held 3 s on long rows | Project; AV-RENDER |
| DPAD-13 | The focused element is fully in view and not covered. | Focused bounds inside the safe area and not under any overlay | rec frame + bounds check | WCAG 2.4.11; TV-LAY |
| DPAD-14 | An overlay over another app takes focus only when a key is meant for it, and gives it back. | Dismiss returns focus to exactly where it was | rec over a playing app | Project; WCAG 4.1.3 |

## 5. Touch

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| TCH-1 | Touch targets are big enough for the hand and the distance. | Never < 24x24 CSS px. Phone/tablet ≥ 44x44 CSS px (48 dp in native). Wall ≥ 9 mm of glass. Urgent or eyes-off controls (stop alarm, answer, night light) ≥ 14 mm | pw: bounding boxes of all clickable elements, converted with the profile's physical size | WCAG 2.5.8; HIG-A11Y (44 pt); M3-TT (48 dp); DESIGN-LANGUAGE (9 mm); Project (14 mm) |
| TCH-2 | Targets are separated. | ≥ 8 CSS px between adjacent targets; ≥ 16 px between a destructive action and its neighbour | pw geometry | Project; WCAG 2.5.8 (spacing), HIG-A11Y ("spacing … as important as size") |
| TCH-3 | Touch-down shows a pressed state. | State layer or equivalent on pointer down, per RESP-1; same strength everywhere (press 10 %, drag 16 %, disabled 38 %) | cast; grep tokens | M3-STATE |
| TCH-4 | Nothing needs hover, and every gesture has a visible control that does the same. | 0 functions reachable only by hover, long press, swipe or multi-touch | pw with touch only; manual | WCAG 2.5.1, 1.4.13 |
| TCH-5 | Dragging is never the only way. | Sliders accept a tap on the track; reorder has up/down buttons; pickers work by taps | pw without drag events | WCAG 2.5.7 |
| TCH-6 | Actions fire on release and can be abandoned by sliding off; a resting palm does nothing. | No action on pointer down (except sliders, keys); a touch that moves > 10 px is a scroll, not a tap | pw pointer sequences; manual | WCAG 2.5.2 |
| TCH-7 | Nothing moves, opens or closes under a finger that did not ask for it. | Pushes, popups and board switches never reposition, cover or dismiss the control being touched or the sheet in use; they wait | cast with pushes injected mid-touch | Project; CLS |
| TCH-8 | A control being held belongs to the hand. | While a slider or seek bar is held, incoming state does not move it; on release the user's value is sent, then reconciled | pw with pushes during a drag | Project; NN-H3 |
| TCH-9 | A touch that wakes a screen only wakes it. | 0 activations from the waking touch, including fast repeats | cast + API log, 50 wakes | Project (screen agent) |
| TCH-10 | Slider commands are rate-limited and the last value always arrives. | ≤ 1 command per 250 ms during a drag; final value sent on release | API log | Project |

## 6. Text and contrast

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| TXT-1 | Text contrasts with what is behind it, in every phase (day, evening, night) and over pictures. | ≥ 4.5:1; ≥ 3:1 for large text (≥ 24 px, or ≥ 18.7 px bold) | pw contrast audit per theme; screenshot sampling over photos | WCAG 1.4.3; HIG-A11Y |
| TXT-2 | Controls, their states, focus and meaningful icons contrast with their surroundings. | ≥ 3:1 | pw / screenshot sampling | WCAG 1.4.11 |
| TXT-3 | TV text follows the TV type scale. | Body ≥ 14 sp, primary body 16 sp; labels ≥ 12 sp; nothing below 11 sp; titles ≥ 22 sp | grep of text styles; screenshot review at 3 m | TV-TYPE (androidx.tv tokens); Project (floor) |
| TXT-4 | Wall text is sized for where it is read from. | Glance line (time, alert, timer) cap height ≥ 1/200 of the viewing distance (15 mm at 3 m); body text readable at 1.5 m: ≥ 4 mm cap height | computed from profile physical size; manual doorway check | Project (DESIGN-LANGUAGE: sizes are physical) |
| TXT-5 | Night is dim. | Night face: no pixel above about 70 % luminance, no camera feeds, no photos; every frame of a night wake stays under the cap. Exception (owner's decision, 2026-11-27): a board's camera tile keeps its still at night, dimmed to 45 % brightness (`.hd-win.is-night .hd-win__tile--camera`), never at full brightness and never live | cast: max luminance per frame through a night wake | DESIGN-LANGUAGE |
| TXT-6 | TV and wall themes are built dark-first. | No full-screen light backgrounds on TV; large areas ≤ 20 % luminance at night | screenshot histogram | TV-COLOR; Project |
| TXT-7 | Colour is never the only signal. | State, severity and selection also differ by text, icon or shape | greyscale screenshot review | WCAG 1.4.1 |
| TXT-8 | Changing numbers do not jiggle. | Clocks, countdowns, progress, volumes use tabular figures in fixed-width boxes | grep `tabular-nums`; cast diff | MUSIC-MODE-QA |
| TXT-9 | Phone inputs do not trigger page zoom and respect the user's text size. | Input text ≥ 16 CSS px; sizes in relative units | pw on mobile emulation | Project; WCAG 1.4.4 |
| TXT-10 | Long text truncates cleanly. | Ellipsis at a word or glyph boundary, never clipped mid-glyph; full text available in detail | pw with 90-character fixtures | Project |
| TXT-11 | Words are the household's, not the system's. | No entity ids, internal codes, raw states (`unavailable`, `on`) or stack traces in any UI text | grep of rendered text in pw runs | NN-H2 (match the real world) |

## 7. Consistency and components

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| CMP-1 | One component set: a sheet, list, button, slider, chip, confirm and toast is the same component wherever it appears on a surface. | 0 one-off re-implementations | code review; grep for duplicate component styles | NN-H4; UI-QUALITY |
| CMP-2 | The same thing is in the same place with the same name and icon on every board and surface. | Navigation order, close position, labels identical across screens | contact-sheet comparison | WCAG 3.2.3, 3.2.4; NN-H4, NN-H6 |
| CMP-3 | State layers and motion use shared tokens. | No hard-coded colours, opacities, durations or easings outside the token files | grep in CI | M3-STATE; M3-MOT |
| CMP-4 | Every sheet and popup closes the same ways and only one layer at a time. | Close control, scrim tap, swipe down (touch), Back/Esc; each closes the top layer only | pw / rec per sheet | NN-H3, NN-H4 |
| CMP-5 | Confirms look and behave alike. | Title states the action and its object; buttons are verbs ("End music", "Cancel"), not "OK/Yes"; safe choice focused by default and in the same position | pw / rec per confirm | NN-H5; TV-NAV |
| CMP-6 | Every control has a name. | A text label, or an icon with an accessible name and a label in its detail view; no bare icons for uncommon actions | pw accessibility tree; hallway test | NN-H6; WCAG 4.1.2 |
| CMP-7 | Each surface follows its platform. | TV: no on-screen back button, focus not selection; web: standard scrolling and text selection off only on controls | review | TV-NAV; HIG-FOCUS; NN-H4 |
| CMP-8 | A first-time user succeeds without instruction. | 5 of 5 hallway testers complete the guest tasks (UC-22) in ≤ 15 s each | manual | NN-H6 |
| CMP-9 | Focused, selected, pressed, playing, disabled and unavailable are six visibly different states. | Distinguishable in a greyscale screenshot | screenshot matrix per component | TV-FOCUS; M3-STATE; WCAG 1.4.1 |

## 8. Errors, empty and loading states

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| ERR-1 | An error says what happened, to what, and what to do next, in plain words, beside the thing it concerns. | Present for every failing API call the UI can make | pw with each error code injected | NN-H9; WCAG 3.3.1; HIG-FB |
| ERR-2 | Loading is never blank and placeholders never take input. | Full-page loads: skeleton in the final layout; a module: spinner after 1 s; TV focus never lands on a placeholder | pw / rec with throttling | NN-SK; NN-PI |
| ERR-3 | Empty states explain themselves and offer the next step; a disabled control says why. | Every list and search has one | pw with empty fixtures | NN-H1; HIG-FB |
| ERR-4 | A disconnected screen says so, keeps showing what it knew marked as stale, and recovers by itself. | Indicator ≤ 5 s after the link drops; cleared ≤ 5 s after it returns; no reload needed | pw offline toggle; pull the network on devices | NN-H1; Project |
| ERR-5 | Nothing spins forever. | Any wait resolves to content or an error with Retry within 10 s (cameras, search, actions) | pw with hung requests | NN-RT (10 s) |
| ERR-6 | A failed action undoes its optimistic state and says so. Actions are never silently queued for later. | Reverted and explained ≤ 2 s after the failure is known | pw with 5xx and offline | NN-H1, NN-H9 |
| ERR-7 | Status messages do not steal focus or cover the control in use, and are announced to assistive tech. | Toasts/banners outside the active control; `role="status"` on web; TV focus unchanged | pw; rec | WCAG 4.1.3; HIG-FB |
| ERR-8 | Timed things give enough time. | Popups and toasts with an action stay ≥ 10 s and while touched or focused; alarms and critical alerts stay until acknowledged; idle rest never closes a sheet in use | cast / rec with timers | WCAG 2.2.1 |
| ERR-9 | One unavailable device never fails the whole action, and unknown is shown as unknown. | Per-device state "unavailable" with its age; never 0, off or closed as a stand-in | pw with fixtures; scene with one dead device | MUSIC-MODE; NN-H1 |
| ERR-10 | Every screen survives a server restart, an address change and its own reboot unattended. | Back on the right board and state with no touch; active alerts and alarms still right | restart server during each P1 use case | Project |
| ERR-11 | No raw errors on screen. | 0 status codes, exception names, JSON or stack traces visible to a household member | pw text scan under injected failures | NN-H9 |

## 9. Voice

| Id | Rule | Threshold | Test | Source |
|---|---|---|---|---|
| VOX-1 | A microphone opens only on a wake word or an explicit press, and an open microphone is always shown. | 0 listens without a trigger; indicator on the listening device (and the pressing screen) for the whole time | pipeline event log vs UI recording | Project (INTERCOM, UI-QUALITY §5) |
| VOX-2 | Listening is acknowledged at once, on screen and by sound. | "Listening" state and chime ≤ 300 ms after the press or wake (pipeline `stt-start`) | rec with audio; event timestamps | NN-RT; HA-PIPE; Project (300 ms) |
| VOX-3 | The answer follows speech promptly. | Recognised text on screen ≤ 2 s after speech ends (`stt-vad-end` → `stt-end`); action or reply begins ≤ 3 s; a busy state covers anything longer; never > 8 s | event timestamps over 20 utterances, p90 | Project; NN-RT; ALEXA (about 8 s to respond) |
| VOX-4 | What was heard is shown and can be corrected. | Recognised text placed in the field, editable, before or as results load | cast | NN-H1, NN-H3 |
| VOX-5 | Silence ends listening. | No speech for 8 s: listening stops, the microphone closes, a short message says so | event log; rec | Project; HA-PIPE (timeouts) |
| VOX-6 | Listening can be cancelled instantly. | Second press, Back, or leaving the sheet stops it ≤ 300 ms and discards the audio | event log | NN-H3 |
| VOX-7 | Voice and screens are one system. | A voice action shows on every relevant screen within RESP-9; everything voice can do, a screen can do | rec of screen during voice commands | NN-H4; MUSIC-MODE |
| VOX-8 | Not understood is said, not guessed. | Empty or low-confidence result: a spoken and visible "didn't catch that", nothing played or changed, typed text kept | scripted noise/garbled input | NN-H9 |
| VOX-9 | Audio ducks while listening and comes back. | Playing media in the room lowered within 300 ms of listening, restored ≤ 1 s after it ends | audio recording levels | Project |
| VOX-10 | Voice never performs a sensitive action without the same confirmation the screen requires. | Unlock/open/disarm by voice: confirmed or refused | scripted commands | RESP-12; NN-H5 |

## Sources

| Key | Source |
|---|---|
| NN-RT | Nielsen Norman Group, *Response Times: The 3 Important Limits* — nngroup.com/articles/response-times-3-important-limits |
| NN-PI | NN/g, *Progress Indicators Make a Slow System Less Insufferable* — nngroup.com/articles/progress-indicators |
| NN-SK | NN/g, *Skeleton Screens 101* — nngroup.com/articles/skeleton-screens |
| NN-Hn | NN/g, *10 Usability Heuristics* (H1 visibility of system status, H2 match with the real world, H3 user control and freedom, H4 consistency and standards, H5 error prevention, H6 recognition rather than recall, H9 recognise, diagnose and recover from errors) — nngroup.com/articles/ten-usability-heuristics |
| RAIL | web.dev, *Measure performance with the RAIL model* — web.dev/articles/rail |
| INP / CLS | web.dev/articles/inp, web.dev/articles/cls |
| LONG | web.dev/articles/optimize-long-tasks (a long task is > 50 ms) |
| ANIM | web.dev/articles/animations-guide |
| LAYOUT | web.dev/articles/avoid-large-complex-layouts-and-layout-thrashing |
| CV | web.dev/articles/content-visibility |
| CLS-OPT / LAZY | web.dev/articles/optimize-cls, web.dev/articles/browser-level-image-lazy-loading |
| PASSIVE | developer.chrome.com/docs/lighthouse/best-practices/uses-passive-event-listeners |
| RM | web.dev/articles/prefers-reduced-motion |
| WCAG n.n.n | W3C, *Web Content Accessibility Guidelines 2.2* — w3.org/TR/WCAG22 (AA unless marked) |
| TV-Q | Android, *TV app quality* (TV-DP, TV-DB, TV-DM, TV-OV, TV-TR, TV-LO, TV-BP) — developer.android.com/docs/quality-guidelines/tv-app-quality |
| TV-NAV | Android TV design, *Navigation* — developer.android.com/design/ui/tv/guides/foundations/navigation-on-tv |
| TV-NAV2 / TV-CTRL | developer.android.com/training/tv/start/navigation, …/training/tv/start/controllers |
| TV-FOCUS | Android TV design, *Focus system* — developer.android.com/design/ui/tv/guides/styles/focus-system |
| TV-LAY | Android TV design, *Layouts* (960x540 dp canvas, 5 % overscan, 58 dp grid margins) — developer.android.com/design/ui/tv/guides/styles/layouts |
| TV-TYPE / TV-COLOR | developer.android.com/design/ui/tv/guides/styles/typography (sizes from the `androidx.tv.material3` type tokens), …/styles/color-system |
| TV-A11Y | developer.android.com/training/tv/accessibility |
| COMPOSE-FOCUS | developer.android.com/develop/ui/compose/touch-input/focus/change-focus-behavior |
| COMPOSE-PERF | developer.android.com/develop/ui/compose/performance/bestpractices |
| AV-RENDER / AV-ANR / AV-START | Android vitals: developer.android.com/topic/performance/vitals/render, …/vitals/anr; startup thresholds from support.google.com/googleplay/android-developer/answer/9844486 |
| M3-MOT / M3-STATE | Material 3 motion and state-layer tokens, as shipped in `androidx.compose.material3.tokens` (`MotionTokens`, `StateLayerTokens`) |
| M3-TT | developer.android.com/develop/ui/compose/accessibility/api-defaults (48 dp minimum) |
| HIG-A11Y / HIG-FB / HIG-LAY / HIG-FOCUS | Apple Human Interface Guidelines: Accessibility, Feedback, Layout, Focus and selection — developer.apple.com/design/human-interface-guidelines |
| HA-PIPE | Home Assistant developer docs, *Assist pipelines* (stages and events) — developer.home-assistant.io/docs/voice/pipelines |
| ALEXA | Alexa Skills Kit, *Send the user a progressive response* — developer.amazon.com/en-US/docs/alexa/custom-skills/send-the-user-a-progressive-response.html |
| MUSIC-MODE, MUSIC-MODE-QA, DESIGN-LANGUAGE, INTERCOM, UI-QUALITY | this repository |

Notes on the research: the current Android TV pages give no minimum text size,
no "avoid pure white" rule and no outline width, so TXT-3's floor, TXT-6 and
DPAD-3's 2 dp are project choices built on the cited token scale and WCAG
2.4.13. Material's 8 dp target spacing could not be confirmed from a primary
page; TCH-2 rests on WCAG 2.5.8 instead. No primary source gives a listening
timeout or a voice latency number; VOX-2, 3 and 5 are project thresholds.
