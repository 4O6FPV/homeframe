# The approved design language

Extracted from the artifact *"A home panel, from scratch"*
(`ab2db98a-b85a-48dc-959a-bc704fe269d1`), which the user has confirmed is the
approved design language for every dashboard. The board prototype in
`docs/north-star/v2-prototype.html` is the closest published copy.

This file exists because a URL is not greppable from the code that has to obey
it. Where the running panel and this document disagree, this document is right
and the panel is a bug.

## The one rule that changes the architecture

```css
.board          { display: grid; gap: 10px; flex: 1; min-height: 0; }
.board--wall    { grid-template-columns: repeat(8, 1fr); grid-auto-rows: 1fr; }
.board--mid     { grid-template-columns: repeat(5, 1fr); grid-auto-rows: 1fr; }
.board--small   { grid-template-columns: repeat(3, 1fr); grid-auto-rows: 1fr; }
```

**`grid-auto-rows: 1fr`.** Rows divide the height that is actually there, so a
board *cannot* overflow — the fit is a property of the layout rather than a
number someone computed.

Homeframe does the opposite: `GridSpec.row_height` is a fixed pixel value (44 on the
desk), and `rowsAvailable()` divides the viewport by it to guess how many rows
fit. When that guess is one row optimistic the board runs off the bottom, which
is exactly the 64px overflow on the desk and, almost certainly, the kitchen and
bedroom scrollbars. No amount of tuning `row_height` fixes the class of bug; the
rows have to become fractional.

## Touch targets are physical, not pixel

> "44px on a 15″ 1080p panel and 44px on a 5″ 800×480 are wildly different
> objects. The unit is millimetres of glass: **~9mm minimum**, resolved per panel
> from its declared physical size."

> "A screen profile carries resolution, **physical size**, orientation and
> performance tier."

`DeviceProfile` carries three of those four. There is no physical size, so the
9mm rule cannot be computed, and `scale` is a hand-tuned multiplier standing in
for it — the desk's `2.2` was picked by eye. Add a diagonal (or mm dimensions),
derive PPI, and resolve touch minimums from it.

This matters most exactly where it is missing: the desk is 1920×1080 on a **7in**
panel, about 315 PPI, where 9mm is ~112px and a 44px control is 3.5mm.

## The profile ladder

| Panel | Resolution | Columns | Priority bands |
|---|---|---|---|
| 15″ wall | 1920×1080 | 8 | 1–3 |
| mid | 1024×600 | 5 | 1–2 |
| small | 800×480 | 3 | 1 |
| portrait | 800×1280 | 3 | 1–2 |

**Decided (2026-07-29):** the ladder is keyed to *viewing distance*, which
resolution and diagonal are both stand-ins for. The wall profiles follow it
exactly — `pi-15in-1080p` is 8 columns, `small-5in` is 3, the TV is 8 (across a
room it is the wall case writ large), phone 3, tablet 5. The desk's 7in profile
is the one deliberate exception and **keeps 12 columns**: at arm's length it
subtends the visual angle of a much larger screen, and its touch floor is
already physical (`touch_min_px` gives it 112px controls). Putting it at the
`small` rung because of its diagonal would waste a 1080p panel the user sits
next to. If a 7in panel is ever *wall-mounted*, give it its own profile at 3
columns — the profile describes the installation, not the glass.

Priority bands are a *cap*, not a hint: a small panel renders band 1 only.
Enforced as `DeviceProfile.max_band` (wall/TV 3, phone/tablet 2, small 1),
applied by `resolvePageLayout` before packing on `auto` pages, with the cut
reported as `beyond-band` — distinct from `no-room`, because a rule and a
circumstance deserve different messages. `fixed` pages are exempt: they render
exactly what was authored and removing a card would leave its hole.

## Palette

Light:

```
--paper #eceef1   --card #fbfcfd   --ink #11161c   --dim #616c78
--accent #c97a10  --alert #b4402c  --ok #2f7d5b
--line rgba(17,22,28,.12)
--scr-bg #dde1e6  --scr-card #fff  --scr-ink #11161c  --scr-dim #6a7480
--field .2
```

Dark:

```
--paper #0b0e13   --card #131920   --ink #eaeef4   --dim #8e9aa8
--accent #eda63f  --alert #e58272  --ok #58c295
--line rgba(234,238,244,.11)
--scr-bg #0f172a  --scr-card #1e293b  --scr-ink #f7fafc  --scr-dim #94a3b8
--field 1
```

`--field` scales the ambient background field: barely there in light, full in
dark. Cards tint per domain through a `--hue` custom property, composed as a
`radial-gradient(130% 95% at 12% 0%, hsl(var(--hue) / .22), transparent 74%)`
over a `color-mix` of `--scr-card` — so the domain colour is a wash across the
card, not a coloured border.

## Components, with numbers

```
.c-ic     54x54, border-radius 50%, background hsl(var(--hue) / .15)
.pri      78x78, background var(--accent), color #16110a
.lvl      height 10, radius 5      — level bar
.seg      height 10, gap 4         — one segment per group member
.track    height 60, radius 16     — scrubber / large control
.frame    radius 14, 1px var(--line), var(--shadow)
.cap      12px / 750 / .14em / uppercase — section label
.c-t      line-height 1.25, margin-top auto — card title block sits at the bottom
```

Card padding tightens with the panel, and only the padding and radius change —
not the composition:

```
wall            (default)
mid, portrait   padding 14px 15px; border-radius 18px; gap 8px
small           padding 13px 14px; border-radius 16px; gap 7px
```

Radii in use: 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 24, 999.
Weights in use: 150, 200, 250, 300, 400, 500, 600, 650, 700, 750, 800 — a
variable face (the artifact embeds "Jak", 200–800, as a data URI).

## Three states, not three pages

> "Not three pages — three states of one surface, and the entire depth of the
> thing. Anything further than two touches from rest is somewhere nobody goes."

- **Rest** — 95% of the time. Time, weather, who is home, what is next, and
  nothing else unless something is wrong. Drifts slowly to spare the panel.
  `.scr--rest { justify-content: center; padding: 64px 72px; }`
- **Overview** — one touch away. The room you are standing in, cards packed by
  priority, exception strip and scenes above them. Wakes on presence.
- **Detail** — one touch further. One thing, or one group, with all its controls
  and nothing else.

## Day, evening, night

> "A light/dark toggle is not enough for something that lives in a kitchen."

Three phases. Day is full contrast and full content. Evening warms and dims but
keeps everything. Night is **a different screen**: a large soft clock, *no whites
above about 70% luminance*, no camera feeds, and only the handful of controls
anybody touches at 2am — plus whatever is wrong.

Phase comes from the clock **and the ambient light sensor together**, "because a
dark kitchen at 4pm in December is still daytime." Homeframe decides on the clock
alone.

The night clock, concretely:

```css
.nightbig      { font-size: 190px; font-weight: 150; letter-spacing: -.06em;
                 line-height: .85; color: #b9ab95; }
.nightbig span { font-size: 22px; color: var(--scr-dim); }
.scr--night .c-ic { filter: saturate(.5); }
```

`#b9ab95` is the "no whites" rule made concrete: a warm grey at ~70% luminance,
not white. Icons desaturate rather than dim.

## Tiers are designs, not degradations

> "Every tier is a deliberate design, not a degraded one."

Low tier: "No transitions, no field, no translucency, no tweened numbers. Solid
cards, instant state, one camera at a time as MJPEG. It should look deliberate at
this tier, not broken."

> "The tier is measured at boot, not declared — a panel that cannot hold its
> frame rate steps down."

The desk is tier `low`, so this is the tier that actually ships here.

## The 2am screen — what it is, and how it is built

The user's words: *"Like media control or the TV and volume, a link to see camera
etc."* Actionable, not informational. Somebody awake at 2am wants to change
something, not read a summary. The artifact calls it *"warm, dim, and almost
empty"*, and all three words carry weight.

**It is the same board, nearly empty.** Not a second layout. Each card says which
phases it appears in (`WidgetInstance.phases`), and a card that says nothing appears
in every phase *except* night. That default is the point: a screen whose purpose is
to be nearly empty cannot start full and be whittled down, because every card added
later would reappear on it.

**A page nobody marked is not a night screen.** If filtering a page for night would
leave only chrome, the page is shown whole (`widgetsForPhase`). At 2am you tap
Cameras *because* you heard something, and four blank cells is the worst available
answer. This also means a page somebody builds next year does not silently stop
appearing at night.

**Chrome always survives.** The tab strip is how you leave the night screen — and
it is the "link to see camera" the user asked for. The status line is where
"whatever is wrong" appears.

**The bedroom's set, as shipped:** clock, alerts, lights, fan, media. Hidden: the
thermostat (the fan covers the same need in one tap), the weather forecast (nothing
to decide at 2am), and the scene buttons (three more targets on a screen meant to be
sparse).

**Warm, and measured.** Night ink is `--hd-night-ink`, the house's own setting, at
`#b9ab95`. It was written to the document by `applyHousePalette` and read by no rule
for as long as it existed, so night ran at 72% cool white — a dimmed day screen
rather than a different one. `e2e/night-ink.mjs` checks the ink is warm *and* still
passes AA on black, because those pull against each other.

**Nothing outshines the ink.** The now-playing dock is chrome, not a tile, so the
per-tile night rules never touched it: a saturated magenta transport button with a
white glyph sat across the bottom of the dimmest screen in the house.
`e2e/night-dock.mjs` measures every painted surface against the text and fails on
anything brighter.

**Deep night comes from the panel, not a second setting.** The window is the panel's
own `screen.night_start`/`night_end`, so the phase resolver and the agent's screen
schedule cannot disagree about when 2am is. It is cached with the board: a bedroom
panel that reboots during an outage at 3am used to come up as the full daytime board,
because the phase needs the window and the window arrives over the socket.

**Recorded deviations (decided 2026-07-30).** This file wins where it and the
panel disagree — so where the panel deliberately stays different, it is written
here or it is a bug:

- **The domain hue washes only an active tile.** The artifact tints every card
  by its domain permanently; the shipped panel keeps resting surfaces neutral
  and spends the hue on state (`.hd-tile.is-on`, the same
  radial-gradient-over-color-mix composition the artifact specifies). A page of
  amber-beside-violet-beside-cyan at equal strength gives the eye nowhere to
  go; six lit tiles should read as six things that are *on*. Every product in
  this category makes the same call.
- **`--hd-field` is retired (superseded 2026-07-30, v2 token wave).** The v2
  artifact's cards are opaque paper on a flat `--paper` ground; the ambient
  colour field, the glass-tile opacity ramp and the drop-shadow tokens went
  with it. The one survivor is `--hd-tile-glass`, scoped to the photograph
  background feature (`[data-background]`), where translucency *is* the
  feature.
- **`stretchToFill` caps at 1.6×** where the artifact's `1fr` rows always fill.
  A two-card page grows to the cap and then *ends* rather than stretching one
  chip across a 15-inch panel. The artifact never renders a two-card board, so
  it never had to make this call.
- **The night clock renders at weight 200,** not the artifact's 150 — Plus
  Jakarta Sans's variable axis stops at 200. Size still follows
  `min(190px, 72cqh, 24cqw)`: the artifact's 190px as a cap, never a clip.

Added by the 2026-07-30 full-surface audit (#60), which found these live on
glass but unrecorded — recorded now with their rationale, or fixed:

- **The active tab now follows the artifact** (card surface + ink text, accent
  in the border and lift). The accent-filled pill it replaced was itself an
  unrecorded deviation, and it could not promise AA: the accent is
  user-themable, so no fixed ink color survives every theme. Not a deviation
  any more — noted so the pill does not quietly come back.
- **Card headers sit at the top of the tile,** where the artifact's `.c-t`
  carries `margin-top: auto` (title block at the bottom). Panel-wide and
  deliberate: on a touch wall the name is what you aim by, and it reads
  first at the top when scanning rows from across a room. The artifact's
  bottom-anchored titles serve its mouse-hover density, not glass.
- **Board rhythm, tile metrics and the page palette converged onto the v2
  artifact (2026-07-30 token wave)** — the 12px gap, 22px radius, 20px pad,
  #dfe3e8 ground and #5a6472 dim that were recorded here as deviations are
  gone: `--hd-gap` 10px, radius tiers 18/16/14/12/10 (`--hd-radius-lg/-radius/
  -sm/-row/-chip`), `--hd-tile-pad` 14px, ground `#eceef1`/`#0b0e13`, card
  `#fbfcfd`/`#131920`, ink `#11161c`/`#eaeef4`, dim `#616c78`/`#8e9aa8`,
  line `.12`/`.11`. All artifact-verbatim; the scale system still multiplies
  the geometry for the dense 7in desk.
- **The resting screen is dark by default in every phase — user-directed
  (2026-07-30, overruling the #134 fix on sight):** "our idle screen should
  prob be black no matter what … idle seems like always darker makes sense."
  The artifact's per-theme rest tokens were briefly live and were reverted the
  same day; they survive as the `auto` option of the per-panel
  `idle_appearance` setting (Always dark / Follow the theme / Always light in
  the screen settings), so the artifact's treatment is one select away rather
  than deleted. The dark rest ground stays `#05070c` (deeper than the
  artifact's `#0f172a`) — a resting panel earns the darkest ground the glass
  can do.

**Known gaps (#99 residue, tracked in #60).** The bedroom's night media card
points at a Plex player that is usually unavailable.

## The v2 token wave (2026-07-30) — decisions and recorded deviations

The token layer now speaks the v2 artifact verbatim: six themed `--hue-*`
domain tokens per theme, `--hd-ok`/`--hd-alert` semantic pairs, the amber
accent as the stylesheet's own resting default (`applyHousePalette` is an
override, not a rescue), `--hd-accent-soft` derived from the accent by
`color-mix`, opaque paper cards on a flat ground, no drop shadows (pinned in
`design-rules.test.js` — every surviving `box-shadow` is an inset or a hard
ring), the artifact's easing `cubic-bezier(.2,.7,.3,1)` and press scales, and
the clockchrome card with its date/weather context span. Where the shipped
panel deliberately still differs, it is written here:

- **Extension hue mapping.** The artifact names six domain hues; the panel has
  more domains. Folded, not invented: switch/input_boolean → `--hd-ok`;
  lock/alarm → the alert/ok pair (red secured, green open — the icon-first
  doctrine above, now on semantic tokens rather than the camera's red);
  binary_sensor and person → `--hue-presence` (the artifact's own "Doors &
  locks" strip is authored hue-presence); fan and the drying action →
  `--hue-climate`; the cooling action → `--hue-media`; vacuum → `--hue-cover`;
  scene/script/button → the accent (scenes are chrome's voice); energy →
  `--hue-light`; the sensor graph line → `--hue-media`; plain sensor and
  weather cards → neutral `--hd-text-dim`, matching the artifact's unhued
  cards. `--hd-active`, the parallel third amber, is retired.
- **Contrast-floor nudges (doctrine: the 4.5:1 floor beats a spec value).**
  Night `--scr-dim` is `#707a86`, not the artifact's `#6a7480` — the spec
  value measures 4.24:1 on the `#05070c` night ground; this is the nearest
  passing step. The exception chip's ink is 92% alert toward the text — the
  raw light `--alert` measures 4.49:1 on its own 14% wash. The pressed room
  chip's ink is 45% ok toward the text — the raw light `--ok` measures
  3.87:1 on its 10% wash (border and wash keep the full ok green). All three
  are computed pins in `design-rules.test.js`.
- **Critical alerts fill solid.** The artifact has one alert tone; the house
  keeps a second *loudness* (not a second colour): `is-critical` chips fill
  solid `--hd-alert` with a per-theme `--hd-alert-ink` (#fff on the deep
  light red, #16110a on the pale dark one — white fails AA there at 2.6:1).
- **The dock play glyph is `#16110a` on the accent,** artifact-verbatim —
  measured because it matters: white on the amber is 3.35:1 and fails.
- **The strip clock stays 44px (artifact: 34) and its chips 19px/650 in 52px
  pills** — the 3-metre readability upsizes, kept deliberately; the strip
  now wears the artifact's card chrome and context span around them.
- **Plus Jakarta Sans stays,** vs the artifact's `--sans` system stack: the
  vendored variable face is what an offline panel can promise (NFR-5), and it
  carries the 200–800 axis the artifact's 250-weight clock needs. `--hd-mono`
  now carries the artifact's mono stack. Body converged to 16px/1.55, tile
  name/value to 13.5px/12.5px.

## Text scales within widgets; controls never overlay (2026-07-30)

Recorded from the desk House/Office pass, direct instruction: "we should
always try to scale text within the widgets and not overlay text on icons or
buttons or text on text."

- **Display numbers are sized by their container, not the type scale alone.**
  The sensor's big value caps at `min(--hd-font-xl, 26cqh, 16cqw)` against its
  tile; the thermostat's setpoint caps against its *readout dial*
  (`hd-thermo-readout` container), because the dial is what flex squeezes. A
  number that keeps its 88px while its box shrinks ends up worn across the arc
  like a sash.
- **Tile names get two lines, then ellipsis** (`-webkit-line-clamp: 2`) — the
  second line was sitting there empty while "Garage Door L…" made people
  guess. Short cards (`@container hd-tile (max-height: 9em)`) drop to a
  34px-unit icon, and *only* a card whose body shows a real control row also
  drops to one line — that is the card that crowded (Lock/Unlock stamped
  across "Locked"). Refined 2026-07-30 (v2): the blanket short-card one-line
  clamp was rendering "Gara…" over empty card space on the desk safety row; a
  press card or a plain sensor keeps both lines because nothing below wants
  the room.
- **`[hidden] { display: none !important }`.** Any `display: flex` on a class
  silently defeats the attribute; the cover strip, select chips and media
  chips were each bitten before the rule was made global.

## Icon-first state controls (2026-07-30)

Direct instruction: "icons are easier to read than text… red for locked green
for unlocked… press to open or press to close, change the icon to reflect."

- **A lock is a press card.** No Lock|Unlock button pair: tap toggles (the
  tile grammar), the padlock glyph opens with the state, and the hue answers
  first — red locked, green unlocked (`data-state` on the tile carries it).
  `unlocked` is an active state, so an unsecured door also lights its card.
- **A garage or gate is a press card.** A cover with no real position — by
  SET_POSITION feature, or authored `press_card: true` where the integration
  lies (this garage claims features 15 and no device_class) — drops the
  open/stop/close strip; tap toggles and the garage glyph rises with the door.
  Positional blinds keep the strip and the drag surface.
- **The state lives in the glyph** (`iconForEntity`): door/doorOpen,
  garage/garageOpen, lock/lockOpen, switch on/off. Text repeats the icon only
  as the quiet value line.
- **Fan and vacuum buttons are icon-first with state colour** (#135, the last
  stragglers of this pass): fan On/Off carry the fan and standby glyphs with
  primary on the action you would take; the vacuum's Start/Pause/Dock carry
  play/pause/home, Pause primary while `cleaning`, Dock primary while
  `returning`. The more-info dialog's generic toggle got the same glyph
  treatment, and vacuum/valve/alarm each got real controls with real service
  names — an unknown domain now falls through to `homeassistant.turn_on/off`,
  never to a guessed `<domain>.turn_on`.
- **Pale hues are never small-text ink.** `--tile-hue-ink` (the domain hue
  mixed 45% toward the theme's text colour) is the ink for 12px value/status/
  title text — the wash and the icon halo keep the pale hue. Mixing toward
  the text colour moves toward AA in both themes by construction.

## The v2 grammar wave (2026-07-30) — decisions and recorded deviations

The interaction and structural contracts of the approved artifact, landed as
one wave: icon-top anatomy, one-gesture-one-meaning, a live Level 0 tap,
keyboard operability, colour/effect exclusion, the accent-filled tab, the
evening phase, the member-row grammar, and the camera arrival re-announce.

- **The resting tile is an icon-top column** (glyph above name above value,
  8px gap), both densities: the tall container query keeps the promoted
  composition as *more room in the same column*. Two structural exceptions,
  on purpose: the camera header stays a one-line scrim band across the
  footage (the camera tile has its own grammar), and the cover group's
  Open·Stop·Close cluster pins to the card's top-right corner rather than
  stacking under the labels. The 54px icon stays (artifact: 44) — it is a
  touch target where the icon toggles, and 44 sits below the touch floor.
- **One boundary between tap and drag.** `DRAG_THRESHOLD_PX` (8) is the slop
  for *both* gesture layers; `>=` is a drag everywhere, and the tap layer
  remembers the gesture's peak excursion, so no pointer distance exists where
  a dim also toggles. Holds arm at the artifact's 450ms.
- **A group tile's whole surface is Level 0.** Tap toggles the members
  (covers via their travel-limit calls), the icon circle stays as a bonus
  target, hold still opens the member sheet.
- **Enter/Space act on every role=button activator** — the gesture layer
  answers the keys for div activators; native buttons keep their own
  synthetic click so nothing double-fires.
- **Colour and effect are mutually exclusive.** The effects grid leads with a
  None chip speaking the light's own idle spelling (`idleEffect`: Solid on
  WLED, None/Off elsewhere; firmware idle entries fold into it); every
  swatch or wheel pick carries the effect stop in the same service call.
- **The selected tab is the accent-filled pill** with `--hd-accent-ink`
  (#16110a), the same pair the dock play holds — computed in both themes in
  design-rules, with a floor on fill-vs-idle-surface distinctness so the
  invisible-tab class (#79) cannot return on any tier.
- **Evening is a modifier on dark, like night:** ground mixed 88% toward the
  ember #d95f2b, tiles saturate(.85) brightness(.92), scoped on
  `data-phase='evening'` alone. Cameras keep their true colour (the night
  doctrine), which also keeps the expanded camera out of a filtered ancestor.
- **Member rows carry the artifact's grammar:** 12px state dot (hue when on),
  "hold" hint pill only where a deeper screen exists, and states that lead
  with the word — "On · 70%", never a bare percentage. Covers keep their
  direction words; the icon circle stays alongside the dot (house idiom).
- **Escalation re-announces the camera ring.** motion→person drops and
  re-stamps `data-activity` with a forced reflow so the one-shot arrival
  runs again; de-escalation recolours quietly.

## Hollow cards and a tablet that did not fit (2026-08-19, the Hallmark pass)

A tile census across every live board page at its own profile viewport
(`frontend/e2e/_audit-tmp.mjs`-style: each tile's size, how much of its
height its visible content spans, where the name sits) found four things the
screenshots had been showing for weeks and no probe had named. Recorded here
with their fixes, because each is a place the glass now deliberately differs
from what it did.

- **A tablet on a wall is not held, whatever its device class says.** The
  living-room tablet's Home tab overflowed by two rows (Locks, Doors, the TV
  below 1200px) while its eight authored rows fit with room to spare. Cause:
  `device_class: tablet` put the board in `scroll` fit, whose surface has an
  *indefinite* height — and a `1fr` row in an indefinitely-tall grid is sized
  to its content, so one tall tile (the thermostat's dial) inflated every row
  to 148px. Now a `grid` page on a held profile whose declared rows fit the
  glass at the floor row height takes `screen` fit — the definite height
  where `1fr` divides the glass by construction ("the one rule" above) —
  decided by measuring the canvas and the chrome strips as rendered
  (`renderer._gridFitsAtFloor`), re-checked a frame after the strips mount.
  Phones never take it: the 1.6× capped stretch is their fix for the opposite
  failure, and a phone is held. A grid that does not fit still scrolls.
- **An empty body stands down.** A press card (the lock, since the icon-first
  pass) rendered its `.hd-domain` wrapper with no control row, and `flex: 1`
  on an empty box took half of every lock card: the header sat in the top
  half with the name at 35%, the bottom half a hollow — four in a row on the
  kitchen's House tab beside an entity tile wearing the proper tall column.
  `.hd-domain:empty { display: none }`. The sensor body had the same hollow by
  a different route — not `:empty` (the big value, companion and sparkline
  nodes are there, all hidden) but empty — and stands down with
  `:not(:has(> :not([hidden])))`. Both pinned in `design-rules.test.js`. With
  the body gone the header takes the tall composition (icon top, name and
  state at the foot) every other press card on the wall wears, so a row of
  lock, garage and door tiles at one height now shares one grammar.
- **A tall glance is a row of press cards, not a strip stretched thin.** The
  glance is authored as a strip (the artifact's "Doors & locks · glance
  strip", one or two rows of eight) and its items are flex rows stretched to
  the strip's height. Given three rows of a 1080p wall (the bedroom's House
  tab: Locks and Doors at 460px) each item became a narrow column with a 34px
  glyph and two words floating mid-height. Past 12em of tile height
  (`@container hd-glance-tile`) the items take the press-card composition:
  the artifact's 54px icon circle at the top, name and state at the foot, the
  whole item the touch target it already was. The short-card ladder
  (`data-shed`) is untouched. The artifact never renders a tall glance; this
  is the call it would make — it is the composition its own press cards wear.
- **Board authoring the census pointed at, left to the house:** the Bedroom
  and Living Room media cards idle as the empty-art glyph because no favorites
  are authored (the artifact's idle face is favorites — "Sleep sounds ·
  Morning"; three or four per card would fill them honestly); the kitchen and
  bedroom House tabs' garage cover still shows the Open·Stop·Close strip
  because `press_card: true` is authored only on the desk (the rule above
  says a garage is a press card); the weather and calendar cards look empty
  only in the harness, which has no forecast or calendar data. None of these
  is a stylesheet's to invent.

## The Bloom face (chosen 2026-08-19)

After the Hallmark pass the user was shown three re-themes rendered by the
real runtime on the real boards (Lumen, Cobalt, Bloom) beside today's glass,
and chose **Bloom**. It ships as a second *face* of the house — `data-face`
on the root, set from the house-wide Appearance so every panel (and the
admin) changes at once — not as a replacement for this language: the
artifact face stays selectable and is still the stylesheet's resting state,
and everything in this document about grammar, tiles, phases, the night
screen, touch floors and the recorded deviations is face-independent.

What Bloom changes, and only this: paper (plum-black all day, both palette
variants resolve to it), the six domain hues, the semantic pair, the accent
(rose `#ee95d1` with `#1c0a18` ink, still the house-setting knob), the face
(Geist, vendored like Plus Jakarta Sans), the radii tiers (22/20/16/14/12),
light-weight display figures, and one radial bloom on the canvas ground.
Values in `frontend/design.md` and `runtime.css` (`:root[data-face='bloom']`);
contrast pins in `design-rules.test.js` run for it as a third theme. Hallmark:
genre atmospheric, catalog theme Bloom; the bloom is the one place a radial
gradient is allowed — never a tile, never text.

## The component pass (2026-08-19) — one composition per density, and the sheets grow up

Direct instruction: "some of the widgets just don't seem to have the polish…
same with the long-press menus… the widgets a lot of time don't seem to use
space well or cramp things or don't have good alignment." A render-driven
pass over every widget type (the Widget gallery at 470×228 on the wall, the
live boards, compact/mid/tall, the desk at 1.47×) and every hold sheet, in
both faces. The grammar did not change; its execution did. Recorded:

- **Header at the top, action or value at the foot, the middle is honest
  negative space.** A tile never floats its control mid-card. Select, text,
  datetime, number, timer chips, template/traffic stats, the media tile's
  idle chips/turn-on, navigation — all anchor to the foot on the same
  baseline as a press card's name and state. The button and navigation
  tiles are press cards (icon top-left, label at the foot), not centred
  compositions. The prominent sensor is the artifact's stat tile: label
  top-left, figure at the foot-left.
- **Foot-anchoring is an auto margin on the first visible child** (`> :not
  ([hidden]) { margin-top: auto }`), never `justify-content: flex-end`: a body
  squeezed to nothing by its header lays a flex-end column out *above* its
  box, where `scrollHeight` cannot see it and the fit pass reads "nothing laid
  out" — the short Power card lost its figure. Auto margin collapses under
  pressure and overflow runs downward, so the ladder measures it.
- **Display figures on the foot carry `padding-bottom: 0.16em`**: Geist's
  content area is 1.31em and Plus Jakarta's 1.26em, so a 1.0–1.05 line box
  overhangs by ~0.15em, and on a measured body's bottom edge that was 2–5px of
  "overflow" that folded a 232px card to its minimal row.
- **The media tile's idle face is a sentence** ("Nothing playing" under the
  name), not the empty-art glyph (supersedes the earlier note); authored
  favorites/app chips take the foot.
- **The compact sensor's hollow** was a node emptied but never `[hidden]`,
  so the body's stand-down rule never matched — fixed in the widget, and the
  `has-spark` rule is qualified with `:has(> :not([hidden]))`.
- **Lists are top-anchored with their counter at the foot** — the entity
  group roster (was centred, gate 230px → 200px content-box; the 230 counted
  padding a size query never sees), people (the artifact's `.who` pills, side
  by side on a wide-short card), map (wears the people grammar), auto-list,
  the calendar agenda (dense rung before shedding; an empty range is one
  sentence on the foot line).
- **Forecast columns** at 12/14/12px with a 20px glyph and a 40px track
  (artifact 11/12.5/11 · 18 · 34): the 12px×scale floor and doorway
  legibility; the dense rung returns near the artifact's sizes; the plan
  sheds days before it shrinks the reading.
- **Glance hues**: `--hue-ok`/`--hue-alert` named nothing — locks drew bare
  glyphs. Mapped to `--hd-ok`/`--hd-alert`/`--hue-presence`; lock, door and
  garage items agree. And the glance's lock reading now says what the lock
  tile says — **red locked, green unlocked**, the house's own instruction
  (§ Icon-first) — where its old rule (settled lock green, unlocked red) had
  contradicted the tile beside it, unseen while the hue resolved to nothing.
  Doors and covers keep open = alert, closed = ok.
- **Eight states on every control**: `trackPress()`/`settle()` stamp
  `aria-busy` for the life of a service call and `data-result=ok|error` for a
  beat after; hover only under `(hover: hover)`; focus rings instant.
- **The hold sheets share one frame**: header (Back · name · state chip ·
  close) at the touch floor; on glass ≥1100px that is not a held phone, two
  columns (6fr/5fr, ~1500px×scale centred) — *the thing* left (the
  thermostat's setpoint at display size between two 78px `.pri` ± buttons
  with hold-to-repeat; 60px `.track` sliders each labelled with a live figure;
  the cover's verbs at touch size; a sensor's big figure) and *context* right
  (History with state words on the bands, a legend and five time ticks;
  Logbook with a tabular time column; Details as a real key/value list with
  its count, hidden when empty); one column, thing first, on a held phone.
  Weather, person, tracker, sun, zone, event, calendar and image sheets are
  read-only (no "Turn on" on a forecast). Recorded deviations: the light sheet
  keeps the ring for brightness, its rim now track-sized (11%); member and room
  rows put the state word in its own right column (the artifact stacks it);
  the first focus is the Back pill ("the way out, not the dimmer"); a
  wall-mounted tablet (`data-held='tablet'`) keeps two columns.

## The D grammar (2026-08-19) — the approved rebuild, on the real runtime

The mock the owner approved (grammar exploration D, artifact 6813e9e2) is now
the runtime's widget grammar. The alignment table in that mock is the
contract; this section records how it landed and where it deviates.

**The instrument.** A group card is a name, a count, one big average figure
(`.hd-inst__big`), a chunky track and a "hold for each" hint — nothing
per-member on the face (owner: "too busy"). Three gestures, no chrome: tap
toggles all; **drag moves the average and carries every member relatively**
(0% and 100% at avg 50 dragged to 60 → 10% and 100%; the owner's own example
is a pinned test); hold opens the members screen. One arithmetic in
`core/levels.js`: an off light counts as 0, covers read through their travel
limits, the card and the master dial can never disagree. Relative fan-outs
commit on release only — streamed per-member calls would burn the panel's
60/min service budget. The cover group's Open · Stop · Close moved behind the
hold as `.hd-detail__travel`, Stop between the travel verbs with the alert
ring.

**Climate is two instruments because it is two systems.** Central heat: the
thermostat's arc is now draggable (the detail ring's angle mapping: 270°
sweep, dead zone at six, 8px engagement so tap stays tap), −/+ step with
one commit per gesture, header says intent · fact · room ("Heat · idle ·
now 78°"). The window AC is the same widget wearing `show_power`: ⏻ starts
it in its configured mode, accent-filled while running. The fan speaks the
same vocabulary: speed large, −/+ through one model for preset and
percentage fans, power toggle, sheet behind the hold.

**The compact rungs.** Short cards yield the figure to the header (the count
gains the percentage back), and a one-row group card drops its track *by
geometry* (`hd-inst-tile (max-height: 200px)`) — the ladder's timing once
painted a meter across the card's own state line.

**Chips.** Glance chips are horizontal icon-chips (circle left, name over
state), red locked / green unlocked as ever; people are photo chips (photo →
entity_picture → initials) with tap-and-hold into their detail; the status
strip carries person face chips at its tail — after the category chips,
because the fold eats from the tail and a face must fold before an alert.

**Media.** The Music Assistant face gets filter chips with per-kind counts
(the `kinds` param, wired at last), a per-row ⋯ whose options bar takes the
foot — never a popover over the rows — and one relative group-volume slider
(same `relativeTargets` arithmetic as the lights). The now-playing bar
carries its rooms as ✓/+ chips (join on the leader, unjoin the member), a
relative volume slider instead of ± steps, and a dismissal that returns when
the room joins a group but survives track changes.

**Recorded deviations from the mock.** The thermostat keeps its flanked-dial
composition (readout centred between −/+) rather than the mock's corner
pieces — the flanked layout already survives every card size and the mock's
corner layout was drawn for one. ⏻/⏸ appear only as SVG icons, never as
text: the panels' font renders those codepoints as tofu (photographed).
Person face chips sit right of the category chips, not left as drawn —
fold-order consequence beats reading order.


## The tile contract (2026-09-25) — five mechanisms, as they land

Seventeen mechanisms decided how a tile composed itself, and no two widgets
used the same ones. The contract is the list cut down to five, each with one
implementation, published so the matrix can check it. This section records
what landed in the two commits that open it (C2 A1, A2) and what each of the
mechanisms is still waiting for; a batch that migrates a widget strikes lines
off **What each later batch deletes** below and adds nothing here.

**(1) Box authority.** Unchanged in A1: the grid still hands a tile its cell
and the tile still fits itself into it with `keepFitted`. What changed is that
the pass now takes exactly ONE measurement of the box (`contentBoxOf` in
`core/fit.js`) and hands it to the plan, so the rung the tile stamps and the
ladder the fit runs describe the same box, read at the same instant, on the
observer path and on a hand-called `reflow()` alike.

**(2) Density algebra.** The runtime publishes `data-pad` on the canvas:
`wall` by default, `mid` for the desk's tight tokens (`tile/tight.css`),
`small` for the phone's held ones (`tile/held.css`); a mounted tablet is a
wall. The builder derives the same word the same way, so the canvas the owner
edits carries the tier the panel will. It is `data-pad` and NOT `data-tier`:
`data-tier` is already the PERFORMANCE tier on the document element
(`core/tier.js`, high|standard|low) with sixty-one references in the
stylesheet, including the blanket `[data-tier='low'] *` motion kill — two
vocabularies under one attribute name would make "no widget rule selects on
the pad tier" unwritable. A one-token rename in three files if the owner
would rather have the word back. No CSS rule reads `[data-pad]` yet;
`data-tight` is kept until the last selector that reads it is re-cut, which
is batch 4's job, not the job of the commit that publishes the word.

**(3) Reservation.** D1, below.

**D1 — the band (2026-09-25).** There is no permanent band: the bar takes its
room only while music plays. What changed is how the board gives it. The
reservation is two registered custom properties — `@property --hd-dock-h` and
`--hd-dock-gap`, both `<length>`, both inheriting — written on `.hd-canvas` by
the one owner (`createDockReserve` in `runtime/index.js`) and read by the four
surface rules that subtract them. Registered means they interpolate, so the
board glides into its new height over `--hd-motion-base` with `--hd-ease`
instead of stepping; the wall's `has-dock-reserve` padding is in the same
transition list, because it flips instantly and would otherwise jump one
gutter at t=0 before the glide started. The keyboard lift keeps its own 220 ms
`cubic-bezier(0.16, 1, 0.3, 1)` on the same element. Motion is off where the
panel says so: instant on `[data-tier='low']`, 0.01 ms under
`prefers-reduced-motion` (both by blankets that already existed), and stilled
outright under the saver — which also closes a hole, because the saver's gate
was `.hd-canvas *` and the canvas's own transition had always escaped it. A
deliberate Hide gives the room back at once (through the glide); only silence
lingers three seconds, so a pause does not reshape the board. The dismissed
bar has no pill floating over the last row — a target over live controls was
measured closing six covers — and its way back is the status strip's playing
chip, which wears `data-dock="folded"` and turns its chevron up while the bar
is down. Held phones and tablets are unchanged: overlay plus canvas padding,
`--hd-dock-reserve`, neither registered nor animated. The builder animates the
same two properties on its own canvas, so the preview cannot lie about the
motion.

What D1 does NOT yet do is stop the band flipping a rung. The band glides, and
the settled boxes are the same ones as before it — but on two wall pages a
tile still crosses a cliff when music starts: `desk/cameras`, where all six
camera tiles sit at 8.61em and cross 9em, and `kitchen/away`, where four group
cards sit at 15.44em and cross 16em. The matrix records both as V19 composition
reds in `EXPECTED_RED`, named with their em heights. They are latent today
because nothing consumes `--hd-tile-foot` yet; the first migrating batch that
does turns them into a visible reshape on every play and pause, so those ten
tiles have to be re-cut (or their cliffs moved) before D3, and that is the debt
these two entries hold open. "Makes room without changing face" is true of the
`face` the matrix measures and of every settled box; it is not yet true of the
composition rung.

And the D6 transition census lands with the band: every rule outside the board
that transitions must be silenced by a saver rule, judged over the parsed
sheet, with the chrome-root list the census depends on named in the test — a
new chrome root has to be added there or it is invisible. The gate is
`body:has(.hd-root[data-saver])`, not `.hd-root[data-saver]`: the saver writes
its attribute on the mount point, and the detail screen and the keyboard are
appended to `document.body` as siblings of it, so a descendant selector rooted
at the board reaches neither. The census's second half proves that rather than
assuming it — it builds each host at the line that mounts it and fails any gate
selector that matches nothing, because a selector comparison alone reads a dead
rule as coverage.

**(4) The composition switch.** Every `createTile` root is a size container,
named `hd-tile` in the stylesheet and typed `container-type: size` from JS.
The split is deliberate and is pinned: an inline `container-name` would beat
the prominent sensor's runtime name swap, and a `.hd-tile { container-type }`
in the sheet would reach the five hand-rolled roots that never came through
`createTile` — where a newly contained box resolves its `cqw` caps against a
different container and contributes nothing to a `minmax()` row that is only
`min-height` tall. The four legacy `@container hd-tile (…)` queries were
renamed `hd-tile-v1`, because the universal name has to mean "any tile" and
those four rules mean "the hero header composition". On top of the container,
each tile stamps `data-rung` (strip | card | tall | hero at 9 / 16 / 24em),
`data-width` (narrow | wide at 20em) and `data-shape` (squat when w/h ≥ 2) —
measured on the CONTENT box in em of the tile's OWN font, which is what makes
one partition answer a 15px wall and a 33px desk. `core/rung.js` is the one
implementation; `e2e/invariants.mjs` imports it rather than restating it, so a
stamp and a rule can never become two partitions. A tile that cannot be
measured, and a tile that has left the grid (the expanded camera is
`position: fixed`), keep the last honest stamp — "I cannot measure" must never
read as a rung. V19b holds every live tile at least 0.75em clear of a cliff in
both dock states, because a dynamic band that takes 6–10% of a row must never
be able to flip a card's face. The proof that this moved no pixel is the matrix
diff over the twenty-five live pages — 344 widgets, 0 box differences — and its
denominator is worth saying plainly: those pages instantiate twenty-three of the
thirty-two `createTile` call sites. The rest (graph, button, cover, number,
chip, traffic, template, picture-elements, fallback and the chrome widgets)
become size containers with no before-and-after box behind them. The argument
that they are safe is structural, not measured: every `@container` query in the
sheet is NAMED, so no composition can newly fire, and `.hd-tile` already
declared `position: relative; overflow: hidden; isolation: isolate`, so
containment introduces no new containing block or stacking context. Intrinsic
sizing is the residual risk, and the first board that puts one of those types on
the glass is what closes it.

**(5) The escape hatch.** Two vocabularies, kept apart on purpose.
`data-shed` / `.hd-shed` is LOSS — the ladder giving something up because the
card overflowed — which the matrix counts and which a later batch must drive
to zero. `data-fold=N` is a COUNT: this many whole items fit, that is the
expected answer, and V19 asserts it is the same number with the bar up and
gone. `foldToFit` (`core/fit.js`) is the one way to produce it, and it hides
with `[hidden]`, never with `.hd-shed`. `[hidden]` is the widget's intent and
`.hd-shed` is the fit's outcome; a selector that anchors a foot or stands a
container down must name both (`:not([hidden]):not(.hd-shed)`) or a card the
fit pass touched loses its anchoring — which is how the media idle face came
unstuck. The seven selectors that today name only one of the two are held in
an explicit ratchet list in `design-rules.test.js`: each is commented with the
batch that retires it, a fixed one must be struck off, and a new offender
fails. The foot slot (`refs.foot`, `.hd-tile__foot`, `--hd-tile-foot` per
rung) is the place a widget's last line goes so siblings align by
construction; it is built on first read, because an empty child appended to
every tile is a flex item that costs a gap in all of them. Its four heights
are provisional and nothing consumes them yet.

### What each later batch deletes

The contract carries its own exit. Each batch below removes what it names;
when the list is empty the contract is the only mechanism left.

- **1b — media (D3).** `media.css:104-107`'s four anchors leave the ratchet;
  the `@container hd-media-tile` rules become `[data-rung]` / `[data-width]`;
  the `hd-media-tile` name goes.
- **2 — the hand-rolled roots.** Navigation, energy, media-center, music and
  recipes move onto `createTile`; `hd-nav-tile` goes; the "no widget builds a
  tile outside `createTile`" pin arrives.
- **3 — instruments.** *Landed 2026-09-26, in part — see "The instruments on
  the contract" below.* Gone: `hd-inst-tile` and its two px gates, the
  thermostat's `max-height` gate, the pin that held the 240px gate,
  `timer.css:15` and `timer-idle.css:54-55` off the ratchet, the thermostat's
  private ResizeObserver, and the group's and fan's `_fitPlan`. Still
  standing, with their reasons recorded: `hd-group-tile (max-height: 10em)`
  (`widgets/domain.css:270`, batch 4 — it sets `.hd-tile__icon`'s width
  directly and outranks `--hd-tile-icon`), `hd-thermostat`'s
  `min-aspect-ratio` rule and the `hd-thermostat-aside` query (no safe em
  substitute; a sub-box), and the thermostat caption's `cqh` cap (reverted by
  its stop rule — it clips).
- **4 — press cards, glance, people, sensor, weather, calendar, map, logbook,
  camera.** The four `hd-tile-v1` queries become `[data-rung]`;
  `hd-people-tile`, `hd-weather-tile`, `hd-sensor-prominent`,
  `hd-glance-tile` and `hd-map-tile` go; `sensor.css:49-50`/`:56`,
  `inputs.css:50-55` and `domain.css:79` leave the ratchet;
  `tile/tight.css:26-39` becomes `[data-pad='mid']` and `tile/held.css:22-31`
  becomes `[data-pad='small']`, and then `data-tight` itself goes.
- **5 — chrome.** The status chips fold with `foldToFit`; `hd-summary` and
  `hd-scene`'s px queries become em; the dock becomes a container; D2's scoped
  chip replaces the house-wide count.
- **last.** `container-name` disappears from the sheet entirely, and
  `data-shed` is asserted absent on every page.

## The instruments on the contract (2026-09-26, C3 batch 3)

The four D instruments — entity-group, thermostat, fan, timer — are re-cut
onto the tile contract. What follows is what changed, what deliberately did
not, and what it cost.

**Composition is the stamp, and the stamp is a ratio.** Three container
queries in viewport pixels became three selectors on `data-rung`:

| was | is |
|---|---|
| `@container hd-inst-tile (min-height: 240px)` → the 84px figure | `.hd-tile:is([data-rung='tall'],[data-rung='hero']) .hd-inst__big` |
| `@container hd-inst-tile (max-height: 200px)` → no track | `.hd-tile[data-rung='strip'] .hd-group__track` |
| `@container hd-thermostat (max-height: 280px) and (max-width: 460px)` | `.hd-tile--thermostat:is([data-rung='strip'],[data-rung='card'])` |

The translation is a change of unit, not of subject: a container query on a
`container-type: size` box resolves against that box's content box, which is
exactly what `rungOf` partitions and what `createTile` stamps. The recorded
reason for keeping 240px in pixels — "the packer's cards are viewport pixels
that never grow with `--hd-scale`" — was true of the card and false of the
question. The thing being gated grows with the scale too (52px·s rising to
84px·s), so the honest question is a ratio; and because the partition
measures the **content** box, the scale-multiplied padding is out of the
comparison entirely, which is the specific way the old em gate became
uncrossable. 240px is 15.00em on a wall, 10.23em at the desk and 10.00em on
the tablet — a full rung apart. That is drift, not protection.

The thermostat's **width** half was dropped rather than translated. 460px was
a proxy for "no room beside the dial", and at `WIDE_EM = 20` the proxy cuts
the estate in the wrong place: `p_stat` on the phone is 203×351px = 12.69em ×
21.94em, i.e. `wide`, so translating both halves would have taken the rule
OFF a 203px card and handed it back its humidity line. `hd-inst-tile` now
names nothing and is struck from both `container-name` lists.

**Two queries could not translate, and the reasons are in the files.**
`@container hd-thermostat (min-width: 420px) and (min-aspect-ratio: 3 / 2)`
has no safe em substitute: `data-shape` is `w/h ≥ 2`, a different predicate,
and `[data-width='wide']` would take the layout off `t_stat` (424px =
17.67em, `narrow`) while handing it to `p_stat` (21.94em) on a phone card.
That rule still flips `t_stat`'s face across the dock edge — 424×275 (ratio
1.542) satisfies it and 424×319 (1.329) does not — and V19 cannot see it,
because it changes `flex-direction` and not `[hidden]`.
`@container hd-thermostat-aside (min-width: 240px)` asks about a **sub-box**,
and `rungOf` answers about the tile root or about nothing.

**`data-shape` is not dock-invariant, and no widget rule may select on it.**
Measured over the run: seventeen live tiles change shape when the music
stops — bedroom/bedroom's five cards 2.064→1.871 and 2.136→1.921,
desk/house's `dh_stat` 2.026→1.544, desk/cameras' six 2.054→1.609,
livingroom/cameras' four 2.208→1.940, livingroom/home's `t_camera`
2.221→1.950. Composition keyed on the shape bit is a face flip by
construction. Contract §4 names it for people, map and thermostat; the
thermostat's rung here is keyed on the **height** rung instead, and whoever
adopts the shape bit next owes a shape-margin invariant first. Landed as a
guard beside "no widget rule selects on the pad tier" — and both guards read
`/css/widgets/` **and** `/css/detail/`, comment-stripped, because the fan's
rules, the timer's foot and the thermostat's all live in `detail/`: censused
on `widgets/` alone the guard examined 33 of 100 segments and excluded three
of the four instruments it is about. It matches the partition's own values
(`squat`, `square`) rather than the bare attribute, so the `Level` part's
unrelated `[data-shape='track']` cannot make it lie in either direction.

**A composition a widget can declare at a rung must never be a measured shed
step**, because a measurement moves with the band. The bedroom's Blinds card
was the proof: `strip` in both dock states, identical body in both, and yet
`minimal` with the bar up (84px) and `tight` with it gone (96px) — because at
84px the ladder ran far enough to turn the header from a column into a row,
and `minimal` already renders inside 84px. So the strip rung declares what
`minimal` discovered: a row header, `--hd-tile-icon: var(--hd-touch-min)`,
no figure, no track. Measured after: the row header is 52.0px in an 84px box,
32px of margin, and `data-shed` is absent in both states. The icon
declaration is **inert today and says so**: `@container hd-group-tile
(max-height: 10em)` (`widgets/domain.css`) sets `.hd-tile__icon`'s `width`
and `height` directly, at the same (0,1,0) and later in source order, so the
circle measures 44×44 against a 52px token and `V5 touch-floor
bedroom/bedroom` still records it. The declaration is right and it sizes the
circle the day that query goes, in batch 4. Nothing here raised a control to
the floor. The fan's figure yields the
same way. The hold hint stands down at `strip` on all three instruments,
which was the whole matrix's V4 part-overlaps list — 99×4px on `b_blinds`,
50×3px on `b_fan`.

With the compositions declared, the **fan's** `_fitPlan` is deleted — its
one step was the figure, `b_fan` is the only live fan on the strip rung, and
the declaration covers it. `stampRung` gains one hook, `root._onRung`, fired
on a rung change only, because the header's **text** still moves with the
rung — the group puts its percentage in the state line at `strip` — and text
is not CSS's to write.

The **group's** plan was deleted too, and put back. Declaring the strip face
is not the same as covering every card that overflows: the tablet's
`t_lights` and `t_blinds` are `card` in both dock states and still do not fit
their figure, so with no step of their own the base ladder's only move was
`onMinimal`, which hides the body. With the music playing both cards were a
name and a state line over nothing, and drew everything again when it
stopped — a worse face flip than the one this batch set out to remove, and
invisible to the map because the page was already red. The figure yields
first and the track second, as before, and the apply reads
`shed || rung === 'strip'` so the ladder's restore can never take the
percentage back off a strip card's only line. The rung wins; the ladder may
only add.

**The foot slot's heights are the control ladder.** 20/26/30/36 were
text-line heights, and the first thing anyone put in the slot is a control
row: the kitchen timer's duration chips when idle, its `+5` and pause/resume
when running. So `--hd-tile-foot` is `--hd-control-sm|md|lg` per rung, each
of which is `max(var(--hd-touch-min), …)`. The consequence to state plainly:
the foot is now **never below `--hd-touch-min`** at any rung on any profile,
which is what makes "the last row aligns by construction" true of a row
containing a finger target. A 52px chip does not fit in a 26px box; a text
line sits inside a 52px box centred. The next batch to adopt the slot
inherits a floor, not a ceiling.

**A floor is not a promise that the control fits, and the timer proved it.**
`--hd-control-md` is 52px on a wall; the instrument primaries the timer puts
in that slot are `max(--hd-touch-min, 64px * s)`, 64px on the same wall. A
running timer therefore overflowed its own foot by 6px on every pass, and
because `onMinimal` hides the BODY and never the foot the pass could not
converge: the card stood at `minimal` with its countdown measuring 0×0. No
dump could see it — every timer on all 25 matrix pages is idle. So the rule
has a second half: **a widget that puts a control in the slot sizes the slot
from that control.** `.hd-tile--timer` sets `--hd-tile-foot` to the
primaries' own expression, and `design-rules.test.js` holds the two equal so
they cannot drift.

Only the timer adopts the slot in this batch, and the reasons the other three
abstain are part of the record: the **fan's** foot is a figure *beside* its
primaries, so a fixed slot would stack them and take its height from a type
metric; the **group** has no control row at all, and the slot costs a
`--hd-tile-gap` to any tile that asks; the **thermostat's** foot is an
auto-fit mode grid whose row count is itself the answer to a fold, which a
fixed slot either clips or turns content-shaped. The unlock for the fan and
the group is a `Figure` part that does not exist yet.

**A count, not a loss.** The timer's presets stop being a shed ladder over a
wrapping row and become an inline `foldToFit`: `available` is the row's
width, `pitch` is the widest chip. A wrapped row's height is
content-determined and therefore band-sensitive; a single row in a
fixed-height foot is not, so `data-fold` is equal across the dock edge by
construction rather than by margin. "More…" is first in the candidate list
because the fold hides the tail, so the card that keeps one chip keeps a way
into the sheet.

Two things about a fold that a wrapping row never had to answer. **It must be
computed on the face the card is about to show:** `updateTile` ends in
`reflow()`, so a face written after that call is written to a card the fold
has already counted — a timer going running → idle unhid four chips into a
row measured at width 0, and on a one-unit card the last chip ended 178px
outside the tile while a fresh load of the same board folded to 1. The row is
one row with no clip and `overflowOf` reads height only, so no ladder can see
a sideways spill: the fold is the only thing between that row and a sliced
chip. **And the pitch is a property of the list, not of the last pass:** a
hidden element measures 0, so a pitch read before `foldToFit`'s own restore
is the widest *standing* chip and the count becomes a function of its own
history — inert only while the widest chip is one the fold never hides.

**And one dead rule that was doing nothing.** `timer-idle.css` promised the
idle em-dash "comes back the moment the presets go". Neither of its two
sibling selectors could ever match — the body was `[countdown, cap, quick,
pris]`, so `cap` sat between them — and every idle timer in the house was
drawing an em-dash above its chips. The hiding moved to its one owner, the
widget's `update()`, as `[hidden]`.

**The thermostat measures once.** The mode strip's fit ran in a
`requestAnimationFrame` and re-entered the pass through an `onSettled`
callback; it is now a synchronous `applyModeLabels` called at the **head** of
`_fitPlan`, which `installFit` invokes once per pass after `stampRung` and
before the ladder measures — which is what the frame was reaching for, one
frame late. The private `ResizeObserver` on the aside is gone: the tile's own
observer already watches the root, and the aside's width is a function of the
tile's. The mode chips stay a **shed** and not a fold, on the spec's own
argument: a mode you cannot see is a mode you cannot reach, and that is loss.
`attachRingDrag`'s per-`pointermove` rect stays too — it is a gesture, not a
layout measurement.

**What it cost, measured rather than assumed.** Three expected-red entries
were retired by measurement and deleted: `V19 chrome-invariance
bedroom/bedroom`, `V4 part-overlaps bedroom/bedroom`, `V4 part-overlaps
phone-home/bedroom` — V4 leaves the report entirely. `V19 chrome-invariance
kitchen/home` now names only `k_locks`, and `V12 row-foot-baseline
kitchen/home` lost the `k_people`/`k_timer` pair to the foot slot. Against
that, one page is worse and it is named in the map: `V19 chrome-invariance
livingroom/home` goes 10 → 14 failures. With the group's step restored,
`V5 touch-floor` and `V12 row-foot-baseline` on that page are back to their
pre-batch text to the tenth of a pixel — 2 failures, 93.0px and 29.7px — but
`t_lights` and `t_blinds` now stand `tight` with the bar up and normal with
it gone, shedding one part in one state and none in the other. The cause is
this batch's own translation: the figure fell from 84px to 52px at the
`card` rung, so 363px fits what 319px does not. Both boxes are `card`
(13.29em against 15.13em) and the partition has no word for that boundary,
so the yield is a measured step and the band walks the card across it.
Declaring the stand-down at `card` would take the figure off the three phone
lights cards as well (12.69em, `card`, and they fit), which §6b forbids. The
`Figure` part is the unlock. Unowned.

**One live composition change the six-key dump diff could not see.** The
diff every "moved nothing" claim in this batch rests on compares `box`,
`shed`, `rung`, `face`, `comp` and `folds`, and `face` is built from
`[hidden]` — so a rule that composes by `display`/`clip-path` is invisible to
it. Commit 1's own §1c predicted one: `dh_stat` (desk/house) is 485.8px wide,
so the retired `max-width: 460px` half never reached it while
`[data-rung='card']` does. Read off the dump's `textNodes` rather than off
the six keys, it happened — the desk's House thermostat drops its
`__action` line in **both** dock states (18.33px) and its `__value` block
falls 85.45 → 67.13px with the bar up and 129.7 → 111.38px with it gone. It
is V19-neutral, it is what `widgets/thermostat.css` already recorded should
happen on that card, and it was measured rather than assumed only after the
fact. A neutrality claim is worth exactly its denominator.

The same pass found the change this batch most wanted and could not prove:
`t_stat` (livingroom/home) drew its `__action` line with the band gone and
not with it up — a composition flip across the dock edge, in `display`, which
V19 is blind to by construction. Under the height rung the rule reaches both
boxes and the line is away in both. The tablet's thermostat stopped flipping,
and the only instrument that could say so was a diff of the text nodes.

**Not landed, and why.** The thermostat caption's `12cqh` cap was removed to
clear three V14 text-floor failures — "target" at 4.16px on the phone, 12.38px
at the desk, 16.22px on the tablet — and the change was **reverted by its own
stop rule**: the caption at `--hd-font-sm` clips on the phone, `V1 clipping
phone-home/living — "— target" is cut by 2px at div.hd-thermostat__readout`.
A clip is not a way to win a text floor. The caption goes to the thermostat's
V16 pass with that number. The parts adoption (`Ring`, `Level`,
`IconButton`) is deferred with it: `src/parts/` still has no consumers, and
`src/parts/level.js`'s four dead `--hd-level` writers are still armed.
