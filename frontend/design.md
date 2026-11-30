# Design — Homeframe

A locked design system for the whole product: the four panel boards (desk,
kitchen, bedroom, tablet), the phone boards, and the admin that builds them.
Every page redesign reads this file before emitting code. Do not regenerate
per page — extend or amend this file when the system needs to grow.

This file does not replace `../DESIGN-LANGUAGE.md`. That document is the
**panel's** authority — the approved artifact's numbers and the recorded
deviations — and where the two disagree about the glass, DESIGN-LANGUAGE.md
wins. This file is the layer above it: the one identity both products share,
and the rules the **admin** follows so it reads as the same product as the
wall it configures. The admin changes density, never identity.

## Genre

**modern-minimal**, house-flavoured. The panel is a utilitarian touch
instrument; the admin is the bench it is built on. Confident sans, generous
whitespace, one warm accent on cool paper, no chromatic floods, no ornament.
Editorial hairlines and serif display are out; so are glass, glow, and
gradient text.

## Macrostructure family

- **Panel boards (glass):** the artifact's own grammar — a status strip, a
  pill tab row, a packed grid of compact icon-top tiles, one-tap acts, hold
  opens depth. Three states of one surface (rest · overview · detail). Not a
  Hallmark macrostructure; it is the product. Its rules live in
  DESIGN-LANGUAGE.md.
- **Admin app pages (Dashboards, Panels, the board editor):** *Workbench* —
  the glass is the primary content and the admin is the bench around it. The
  editor canvas renders the board **exactly as the panel will**, at the
  profile's own viewport, rows stretched the way the runtime stretches them.
  Lists are rows with the live thing beside them (which panel, whether it is
  awake, when it was last seen), never a card with a title and two buttons.
- **Admin settings pages (Alerts, Rules, People & rooms, Appearance,
  Connections, Pictures, Photo frame, Hidden entities, Backup, Account):**
  *Long Document* voice — one column, stacked sections with inline heads and
  hairline rules between them. **No card-in-card**: a section is a heading,
  a one-line hint, and its controls. Tables are tables. Forms are
  label-above fields in a single column, two columns only when the pair is a
  pair (address + token).

## Theme — two faces, one chosen

The house can wear one of two **faces** (`Appearance → Face`, house-wide,
`data-face` on the root of every panel and of the admin). Both are complete
token sets in `runtime.css`; the admin aliases whichever is on.

**Bloom — chosen 2026-08-19, the face the house wears.** Hallmark catalog,
genre atmospheric. Plum-black paper all day (no light drop), one soft rose
signal, Geist (vendored, 100–900) at light weights for display figures,
generous radii, one faint bloom on the canvas ground and nowhere else. The
night screen is unchanged; the evening ember mix layers on top.

- `--hd-bg` `#0d070e` · `--hd-surface` `#19101b` · `--hd-surface-2` `#251b28`
- `--hd-text` `#f2ecf3` · `--hd-text-dim` `#a799aa` · `--hd-border` rgba(242,236,243,.11)
- `--hd-accent` `#ee95d1` (accent-ink `#1c0a18`) · `--hd-ok` `#6fd3a3` · `--hd-alert` `#ff8a7a`
- hues: light `#f5b844` · cover `#ad87ed` · presence `#3ad0a8` · camera `#ff7a6b` · climate `#ff8c5a` · media `#ee95d1`
- radii 22/20/16/14/12 · font Geist / Geist Mono
- every contrast pin in `design-rules.test.js` runs for Bloom too (`BLOOM`)

**Artifact — the approved design language, still selectable.** Custom
(studied from the approved artifact). Paper is cool; the accent is warm
amber; Plus Jakarta Sans. The artifact's values verbatim — see
DESIGN-LANGUAGE.md § Palette for the hex and the measured contrast pins. The
token list below is this face's; the admin's `tokens.css` aliases `--hd-*`,
so it follows whichever face is on.

Light:

- `--color-paper`   oklch(94.8% 0.005 258)  · `#eceef1`
- `--color-paper-2` oklch(99.1% 0.002 248)  · `#fbfcfd` (card)
- `--color-paper-3` oklch(90.0% 0.006 255)  · pressed / inset ground
- `--color-ink`     oklch(19.8% 0.014 253)  · `#11161c`
- `--color-ink-2`   oklch(52.6% 0.023 251)  · `#616c78` (dim)
- `--color-rule`    rgba(17,22,28,.12)
- `--color-accent`  oklch(65.0% 0.142 65)   · `#c97a10`
- `--color-accent-ink` `#16110a`             · ink on an accent fill (8.8:1)
- `--color-accent-text` oklch(49.2% 0.107 65) · `#8a5209` — accent **as 14px text** on light (the raw accent is 3.26:1 on card)
- `--color-focus`   the accent
- `--color-ok`      oklch(53.2% 0.094 162)  · `#2f7d5b`
- `--color-alert`   oklch(53.1% 0.155 32)   · `#b4402c`
- `--color-warn`    `#8c4a1f`                · a step short of alert, never amber (amber means "act")

Dark:

- `--color-paper`   oklch(16.3% 0.012 261)  · `#0b0e13`
- `--color-paper-2` oklch(21.1% 0.017 253)  · `#131920`
- `--color-paper-3` oklch(24.9% 0.020 255)  · `#1b222b`
- `--color-ink`     oklch(94.8% 0.009 258)  · `#eaeef4`
- `--color-ink-2`   oklch(68.1% 0.025 252)  · `#8e9aa8`
- `--color-rule`    rgba(234,238,244,.11)
- `--color-accent`  oklch(77.6% 0.142 72)   · `#eda63f`
- `--color-accent-ink` `#16110a`
- `--color-accent-text` the accent (8.4:1 on dark paper — no help needed)
- `--color-ok` `#58c295` · `--color-alert` `#e58272` · `--color-warn` `#e7a35f`

Domain hues (`--hue-light/-cover/-presence/-camera/-climate/-media`) are the
runtime's and are imported, not redeclared. The admin uses them only where
it shows the panel's own things (a tile preview, a member row).

**Accent discipline.** The accent is the selected tab, the primary button,
the focus ring, the one live dot. It covers well under 3% of any admin view.
Never a section background, never a gradient, never decoration.

## Typography

- Display **and** body: **Plus Jakarta Sans** (vendored variable face,
  200–800, `runtime/fonts/plus-jakarta-sans-latin.woff2`). One family, two
  registers: display weight 650–750 with `-0.02em` tracking; body 400.
  The 2+1 rule: the single family is the design — it is what the wall
  wears, and the admin wearing anything else is the "two products" drift.
- Outlier: **mono** — `ui-monospace, "SF Mono", "Cascadia Code", Menlo,
  Consolas, monospace` (the artifact's stack; an offline panel can promise
  no webfont). One role only: identifiers — entity ids, panel ids, widget
  types, build ids, addresses. Never prose, never labels.
- Scale, ratio 1.25 on a 16px body (`--text-*`): 12.8 · 16 · 20 · 25 ·
  31.25 · 39 · display `clamp(1.75rem, 1.2rem + 1.6vw, 2.4rem)` (the admin
  has no hero; its largest type is a page title).
- **Body floor 16px.** Secondary/meta 14px (`--text-sm` = 0.875rem, added
  below the 1.25 scale for table meta). Nothing under 12px. The panel's cap
  label — `12px / 750 / .14em / uppercase` — is the only 12px and it is a
  label, not copy.
- Tabular numbers on every table, every count, every clock:
  `font-variant-numeric: tabular-nums`.
- Headings roman, always. Emphasis by weight or accent, never italic.
- Curly quotes, real ellipsis, an en dash in ranges, an em dash in asides.

## Spacing

4-point named scale, `--space-3xs` (2px) through `--space-3xl` (96px); see
`admin/tokens.css`. Pages use named tokens, never raw values. Varied rhythm:
section gap `--space-2xl`, section head to first control `--space-lg`,
fields `--space-md`, inline pairs `--space-xs`. Page gutter `--space-xl`,
content column max `76rem`, left-aligned — never centred.

## Radii

The panel's tiers, reused: `--radius-lg` 18 · `--radius` 16 · `--radius-sm`
14 · `--radius-row` 12 · `--radius-chip` 10 · `--radius-pill` 999. Admin
controls sit at `--radius-chip`; tabs and status chips are pills; sections
have no radius because they have no box.

## Motion

- Easing: the artifact's `cubic-bezier(.2,.7,.3,1)` as `--ease-out`;
  `cubic-bezier(.7,0,.84,0)` as `--ease-in`; `cubic-bezier(.65,0,.35,1)` as
  `--ease-in-out`. Never `ease`, never overshoot.
- Durations: `--dur-micro` 120ms · `--dur-short` 220ms · `--dur-long` 420ms.
  Exits ≈ 75% of the enter.
- `transform` and `opacity` only. Focus rings appear instantly.
- Reveal pattern: **none.** The admin is composed; nothing fades in on load
  or scroll. The only motion is press (scale .98, `--dur-micro`), menu and
  dialog enter (`--dur-short`), and the runtime's own tile motion inside
  previews.
- `prefers-reduced-motion: reduce` collapses everything to ≤150ms opacity.

## Microinteractions stance

- **Silent success.** Save → the control settles and the row updates; a
  status line says "Saved" in dim ink and clears. No toast, no confetti, no
  green banner.
- **Optimistic where reversible**, with Undo in the status line. Confirm
  dialogs only for the destructive and irreversible: delete a dashboard,
  remove a panel, restore a backup, revoke a token.
- Tooltips: 800ms on hover, 0ms on focus.
- Every interactive control ships **all eight states** — default · hover ·
  `:focus-visible` · `:active` · disabled · loading · error · success. The
  loading state is the button's own label changing ("Saving…"), not a
  spinner beside it.

## Component voice (admin, `ad-*` namespace)

The admin's own classes are prefixed `ad-` so they can never collide with
the runtime's `hd-*` rules (the builder imports `runtime.css` wholesale so
widget previews are the real widgets — `admin/styles.collision.test.js`).

- **Shell** — a top band, not a side rail. Wordmark left (Plus Jakarta 750,
  "Homeframe" + a cap "admin"), a jump pill in the middle (`⌘K` · sections,
  dashboards, panels), the house's vitals right (HA connected · N panels ·
  attention count). Beneath it, the **section tabs**: the panel's own pill
  tab grammar — the selected tab is the accent-filled pill with accent ink,
  idle tabs are card surface with a hairline. Groups ("The house", "Setup",
  "This account") are separated by a gap and a dim cap label, never boxes.
  Archetype: **N13 inline ⌘K pill** over a tab row; footer **Ft2** — one
  dim line with the bundle build id and the backend's version, which is
  true content, not a sitemap.
- **Page head** — `h1` display, one-line hint in `--color-ink-2`, and at
  most one primary action on the right.
- **Section** (`ad-section`) — `h2` 20px/650, optional hint, controls.
  Separated from the next by `--space-2xl` and a hairline. Not a card.
- **Button** (`ad-btn`) — 40px, `--radius-chip`, 15px/600. Primary: accent
  fill + accent ink. Default: card surface + hairline. Quiet: no border,
  ink-2, hover to paper-3. Danger: alert text, alert hairline on hover;
  fills solid alert only while confirming. `--tiny`: 30px for row actions.
- **Field** (`ad-field`) — label above (14px/600 ink-2), input 40px on
  `--color-paper-3` with hairline, focus ring `0 0 0 2px var(--color-focus)`
  instant, error text below in alert with the field's border following.
- **Chip** (`ad-chip`) — pill, 28px, 13px/600, state dot at the left: dim
  when idle, `--color-ok` when live, `--color-alert` when it needs somebody,
  accent when it is the selected/filtered one. The member-row grammar from
  the wall.
- **Table** (`ad-table`) — cap heads (12px/750/.08em, ink-2), 48px rows,
  hairline between rows, hover to paper-3, numbers tabular and right-aligned,
  identifiers mono. Empty state is one dim sentence, not an illustration.
- **Status line** (`ad-status`) — the one place feedback lands: dim ink,
  alert when it failed, with an Undo link when there is one.
- **Dialog** — card surface, `--radius-lg`, hairline, no shadow (the panel
  has none; `design-rules.test.js` pins it), scrim `--hd-scrim`. Title, one
  sentence, two buttons, the destructive one on the left in danger voice.

## Copy voice

The house's own: plain, declarative, specific. Name the thing ("Kitchen
panel has not been seen for 3 hours", not "Device offline"). Sentence case
everywhere, including buttons. Verbs on buttons ("Publish", "Rotate token",
"Forget this panel"). Hints are one sentence and say what the screen is
for, not what a screen is. No exclamation marks. No "Oops". No invented
numbers anywhere — a metric the backend does not report is shown as "—".

## Anti-patterns, in addition to Hallmark's list

- A side rail with a group-headed link list and a badge. It is what the
  admin had, and it is the first thing anybody generates.
- `system-ui` on the admin body while the wall wears Plus Jakarta Sans.
- Card-in-card: a bordered section inside a bordered page inside a bordered
  main. One box at most, and usually none.
- Two colour layers for one product (`--ui-*` beside `--hd-*` with different
  values). The admin's tokens alias the panel's.
- `!important` as a way to beat the runtime's rules. Use a class the runtime
  does not style.
- Spinners. The control's own label says what is happening.
- A preview that is not the glass: a builder canvas at grid-row height when
  the wall stretches rows to fill is a lie with a ruler.

## Exports

`admin/tokens.css` is the source of truth for the admin layer. It aliases
the runtime's `--hd-*` tokens where the value is the panel's (palette,
radii, easing, font) and adds the Hallmark-named layer (`--color-*`,
`--font-*`, `--text-*`, `--space-*`, `--dur-*`, `--ease-*`, `--radius-*`,
`--z-*`) that every `ad-*` rule references. The Tailwind `@theme inline`
block in `admin/styles.css` maps shadcn's semantic names onto the same
tokens. No hex appears outside `tokens.css` and `runtime.css`.

## Stamp

Every admin stylesheet opens with:

```css
/* Hallmark · genre: modern-minimal · macrostructure: Workbench / Long Document · theme: House (custom, studied from the approved artifact) · nav: N13 inline ⌘K pill over section tabs · footer: Ft2 inline single line · design-system: design.md · designed-as-app */
```

`designed-as-app` tells a future Hallmark run to read this file, not to
invent a new system. Diversification is inverted for this project: pages
must share the system, not differ from each other.
