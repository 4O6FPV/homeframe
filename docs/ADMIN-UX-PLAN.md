# Admin UX plan: audit and redesign

**Status:** approved (2026-11-29); §15 records the decisions. Design comps are in `docs/admin-ux/comps/`.

**Scope:** the admin at `/admin`. That is the first-run sign-up, the guided setup, adding and managing screens, boards, rooms, people, automations, connections and settings, and the new themes and templates system with sharing.

**Goal:** someone who has never seen the code can install Homeframe, create the first account, connect Home Assistant, add every kind of screen and run the house week to week. The admin should feel like one designed product, not a set of features added one after another.

**Evidence base:**
- A fresh install was walked end to end: the image built from `shore-up` f615093a, an empty data directory, no network, and the repo's mock Home Assistant (`backend/tests/doubles/mock_ha.py`) as the house. Screenshots are in `docs/admin-ux/`. Everything in them is demo data ("Alex", "Sam", "Mock Home"), with no household data.
- A code inventory covered every section, tab, form and API (`frontend/admin`, `backend/homeframe/api`).
- Daily-use flows were run for real on that instance: pairing a screen, opening its settings, moving it to another room, editing a board, deleting a room, and checking the phone layout.

**Skills applied:**
- `design:ux-copy`, `design:design-system`.
- `impeccable` in Operate mode: `operate.md`, `onboard.md`, `craft-floor.md`. It ran without its launcher, as its "launcher unavailable" fallback allows.
- `design:design-critique`, `design:accessibility-review` and `frontend-design` principles are applied in §6 to §10.
- The build process for these skills is in §14.

---

## Contents

0. [Summary: top 10 findings, proposed sitemap, P0 list](#0-summary)
1. [Today's admin: inventory and sitemap](#1-todays-admin-inventory-and-sitemap)
2. [Duplicates, legacy and debug-only controls](#2-duplicates-legacy-and-debug-only-controls)
3. [First-run walkthrough (fresh install)](#3-first-run-walkthrough-fresh-install)
4. [Daily-use walkthrough](#4-daily-use-walkthrough)
5. [How well-regarded products do it (benchmark)](#5-how-well-regarded-products-do-it)
6. [The redesign: one model, one IA](#6-the-redesign-one-model-one-ia)
7. [Flows](#7-flows): first run, add a screen, re-adopt, move, the week of tweaks
8. [Themes, templates and sharing](#8-themes-templates-and-sharing)
9. [Interaction design system](#9-interaction-design-system): pages, forms, save model, states, previews, apply status, motion
10. [Voice, copy and visual direction](#10-voice-copy-and-visual-direction), with before/after copy and layout sketches
11. [Accessibility](#11-accessibility)
12. [Priorities and effort](#12-priorities-and-effort)
13. [Phased build that keeps the house working](#13-phased-build-that-keeps-the-house-working)
14. [Automated checks and process](#14-automated-checks-and-process)
15. [Decisions](#15-decisions-2026-11-29)

---

## 0. Summary

### Top 10 findings

1. **A working screen is reported as broken.** A browser screen paired by code was live: it drew its board and the browser checked in 11 s earlier. Even so, the admin marks it **"Problem: Never seen. Check that the agent is installed and running."** The red flag shows on Home, on the Screens badge and in the band ([45](admin-ux/45-screens-list-one.png), [46](admin-ux/46-home-one-screen.png)). Cause: the health ladder treats the Pi agent as required for every screen. A new user's first success therefore reads as a failure.
2. **Every kind of device has its own "add" flow, and they share no model.**
   - `Screens → Add a screen` is one page 3,200 px tall that stacks seven flows: code, found on network, Pi guide, "browser by hand" with an *Id*, tablet-app guide, Fully, TV guide ([20](admin-ux/20-first-screen-opt1.png)).
   - E-ink displays are added on a different tab, with their own second code queue.
   - Phones are not screens at all; they are set up under *Rooms & people → Accounts*.
   - The guided setup's "First screen" step offers four links that **mark the step done when clicked and leave the guide**, even if no screen is ever added ([19](admin-ux/19-guide-first-screen.png)).
3. **Only TVs have a device page.** A wall or tablet is managed through inline drawers on its list row ("Settings", "Screen & history", "More…"). Nothing in the admin can rename a screen or a TV after it is added: name fields exist only in the add flows. E-ink displays live on their own tab and are left out of the Screens list, Home, the badge and search.
4. **One setting, many homes.** The inventory (§2) counts:

   | Setting | Places it is set |
   |---|---|
   | Which board a screen shows | 7 |
   | Cameras | 10 |
   | Accent color | 3 (house, TV, board theme) |
   | Night behavior | 5 (house, board, panel, TV, e-ink) |
   | Screensaver per screen | 3 |
   | The Overseerr form | 3 (Connections, Screens → Seasons, the guide) |

   On Plex the admin contradicts itself: the guide says *"Plex needs nothing here: it comes through Home Assistant"*, while Seasons asks for an X-Plex-Token. There are also four separate notions of "room": rooms, music-mode rooms, string-only TV rooms and the guide's areas.
5. **A board is edited in two places, and neither shows the board.**
   - Tiles, scenes and speakers are edited at *Rooms & people → Rooms → Window*.
   - Everything else is edited at *Boards → Open*, a long settings form with a device-size dropdown and **no rendering of the board** ([55](admin-ux/55-board-editor.png), [54](admin-ux/54-room-window.png)).
   - The board editor has no URL. Changing the hash or pressing Back leaves you in the editor; the crawl stayed there after navigating to `#/people/rooms`.
6. **Developer internals are on the normal path.** Examples:
   - Raw ids under every name.
   - Entity ids typed by hand, with this house's own entity ids as placeholders.
   - *"None configured. POST a list to /api/media/watch/targets"*.
   - An env-var name (`HOMEFRAME_TRUSTED_LOCAL_CIDRS`).
   - Raw event logs (`directive — type screen_power, delivered 1`).
   - An audit trail of `PUT /api/setup/progress`.
   - `CDP unknown`, "rungs", "tombstoned", KEYCODE_F1.
   - Device profiles with "bands / tier / touch floor" as a top-level tab ([30-screens-profiles](admin-ux/30-screens-profiles.png)).
7. **Connecting Home Assistant is a developer chore, done twice.**
   - First you paste a long-lived token into Homeframe.
   - Then you install a HACS integration in HA and paste a Homeframe API token back into it.
   - Then there are three more token kinds on Network → TVs (fallback HA token, bridge token, activity webhook id).
   - After that come six optional connection forms. Each asks for an address and an API key that Home Assistant usually already has: Frigate, Music Assistant, Plex, MQTT, Immich, Mealie.
8. **The guided setup does not feel like a setup.**
   - It runs inside the full admin, with the seven-section nav, a red **"HA disconnected"** pill before anything could have connected, a build hash in the footer, and "Start setup over" on step 1 ([03](admin-ux/03-after-signup-guide.png)).
   - Each connection step stacks the guide's heading over the Connections page's own heading, with two save actions (section *Save* and guide *Next*).
   - The People step lists "Alex" without matching the admin who just signed up as "Alex" ([11](admin-ux/11-guide-people.png)).
   - Starter boards are made silently for every room, Garage included.
   - The Done summary has an unlabelled row ("Skipped · Set up later" with no name).
9. **There is no single save model, and no feedback that a change reached the screen.**
   - Room and board selects on list rows save on change, silently ([53](admin-ux/53-screen-move-room.png)).
   - Drawers have Save/Cancel; Look has "Save appearance"; Music has "Save music mode".
   - Boards have Save **and** Publish **and** Validate; rooms' Window pages have "Publish changes".
   - Confirmation copy differs everywhere ("Saved.", "Saved and sent to the TV.", "Saved. The tablet picks it up at once.").
   - Counts disagree for 30 s after a change: the band said **"0 screens"** while Home said **"0 of 1 screens working"**.
10. **Help text explains internals, not tasks.**
    - Sentences like *"the status leads, and the rungs under a wall are what it reports itself"*, *"comes through this socket"* and *"Scene chips ride in the band — one touch from rest, costing the board no rows."*
    - Section headings repeat three times: page *Screens* → tab *Screens* → section *Screens* ([30-screens-main](admin-ux/30-screens-main.png)).
    - Empty states state a fact and offer no button: *"No screens yet. Add one under 'Add a screen'."*
    - Home with zero screens does not suggest adding one ([30-home-main](admin-ux/30-home-main.png)).

What already works and should be kept:
- **Pair by code** is excellent: 3 fields and 2 clicks, and the key never crosses the page ([42](admin-ux/42-admin-pair-form.png)).
- HA connection errors are written as sentences with a fix ([06](admin-ux/06-guide-ha-bad-address.png), [07](admin-ux/07-guide-ha-bad-token.png)).
- Setup progress resumes on the server.
- ⌘K exists.
- Confirm dialogs name the thing being deleted ([62](admin-ux/62-mobile-room-delete-confirm.png)).
- The admin tokens alias the screens' tokens: one palette, no drift.
- There is no horizontal overflow at 390 px.

### Proposed sitemap

```
Home                       status, "needs attention", "finish setting up" checklist, recent changes
Screens                    every device: walls, tablets, TVs, phones, e-ink, browsers
  └ <screen>               Overview · Shows · Look · When it rests · Device · Diagnostics (advanced)
  + Add a screen           one flow: pick the kind (or it is detected) → type-specific steps → name → room → what it shows
Rooms
  └ <room>                 its screens · what they show (the room's board, previewed) · sensors · cameras · speakers · blinds
People
  └ <person>               sign-in and phone · home/away boards · where they are · calendars · face · morning brief · kid & chores
Design
  Boards  └ <board>        one editor with a live, device-sized preview (tiles, scenes, look, night, who sees it)
  Templates                start a board from a template; import/share
  Themes   └ <theme>       token editor with live preview; import/share
  Pictures                 albums, screensavers (photos and timing)
Household                  Music · Alarms · Chores & rewards · Messages & notes · Seasons & watch · Trips
Features                   every feature: tier, on/off, what it needs (§16.2)
Automations                one list: alerts and rules (type is a filter), each with test and history
Settings
  Connections              Home Assistant (+ discovered services) · other services
  Network & sign-in        home networks, remote access & proxy sign-in, guest access
  Accounts & security      admins, PIN, sessions
  Backups                  backup/restore, activity log
  System                   updates (server, TV app, tablet app), about
  Advanced                 device profiles, hidden entities, HA script overrides, watch targets, raw logs
⌘K                         everything above, by name, including each screen, room, person, board, setting
```

Rail order on desktop: Home, Screens, Rooms, People, Design, Household, Features (§16.2), Automations, Settings. On phones a bottom bar shows Home, Screens, Rooms, People and More.

### P0: confusing or blocking for a new user

| # | Item | Effort |
|---|---|---|
| P0-1 | Health verdict per device kind: a browser or app screen that checks in is **Working**, and the agent's absence is not a fault. Home, the badge, the band and the list all read one shared status endpoint. | M |
| P0-2 | One **Add a screen** flow for every kind: code, found-on-network, Pi, tablet app, Fully, TV, e-ink, phone, plain browser. It ends on the new screen's page with its live preview and "Identify". The guide's "First screen" step embeds it and completes only when a screen exists. | L |
| P0-3 | A **device page for every screen** (not only TVs): rename, move room, what it shows, look, rest/night, device care, remove/replace. List rows link to it; inline row drawers go. | L |
| P0-4 | **Setup is its own focused full-screen flow.** No nav rail and no red pill. It confirms "This is you" against HA people. The People step matches the signed-up name. It closes on a real "First screen working" moment. | M |
| P0-5 | **Sign in with Home Assistant** (HA's OAuth2 authorize flow, with the token stored by the server) instead of pasting a long-lived token, keeping the token field as an *Advanced* fallback. After connecting, show **services found in Home Assistant** (Frigate, Music Assistant, Plex, MQTT, Mealie, Immich config entries) for one-tap adoption. | L |
| P0-6 | Strip developer internals from the normal path: raw ids, typed entity ids (use pickers), env-var names, API instructions, event JSON, rungs/CDP, build hash. Move them to **Diagnostics** (per device) or **Settings → Advanced**. Remove house-specific example ids and copy from the product (no-PII rule). | M |
| P0-7 | Remove contradictions and duplicate forms: one Overseerr form, one Plex answer, one place per setting (§6.4 merge list). | M |
| P0-8 | **Empty states that act:** Home with no screens shows "Add your first screen"; every empty list has its primary action and one line of why. | S |
| P0-9 | **One save model**, consistent everywhere, with an **applied-to-device status line** ("Applied on Kitchen panel ✓ · Office TV is off; it gets this when it's back"). | L |

---

## 1. Today's admin: inventory and sitemap

Routing lives in `components/Shell.tsx` (`SECTIONS`), `components/Settings.tsx` and `components/Screens.tsx`. The board editor is React state in `App.tsx` and has no hash route. The band polls `/api/panels`, `/api/tv-hub/tvs` and `/healthz` every 30 s.

```
Home            #/home                  needs-attention list, 3 stats
Screens         #/screens               one table: panels + TVs; row drawers: Settings, Screen & history, install, token, remove
                #/screens/tv/<id>       TV page (the only device page): look, apps, info lines, controls & cameras, one-press
                                         buttons, background, screensaver, morning/night, extras, ADB install & manage
                #/screens/add           code · found on network · Pi guide · browser by hand · tablet-app guide · Fully · TV guide
                #/screens/messages      announce; TV notes
                #/screens/tv-app        TV app updates, APK upload, app icons
                #/screens/seasons       Plex address+token, Overseerr (again), "on the TVs" preview, seasons list
                #/screens/health        Device health (#123): every screen, Diagnose; the TVs' check-in
                #/screens/profiles      device profiles (px, grid, bands, tier, touch floor)
                #/screens/eink          e-ink list, add TRMNL, add ESPHome, config YAML, preview
Boards          #/boards                board list (+ "View as panel"), who sees what; editor (no URL)
Pictures        #/pictures              albums, Immich linking
                #/pictures/screensavers screensaver profiles
Rooms & people  #/people                people (+ Frigate face, calendars, sensors), groups (of lights), HA group suggestions
                #/people/rooms          rooms (name, board, sensors, window drawer), blinds' travel limits
                #/people/where          where-is-everyone set-up and timeline
                #/people/chores         chores, routines, rewards, ledger
                #/people/alarms         alarms, defaults, sounds (page is 6,000 px tall)
                #/people/music          music-mode rooms (own list), leader, whole-house settings
                #/people/accounts       accounts + phone boards, guest access
Automation      #/automation            alerts (live + rules)
                #/automation/rules      rules engine
Setup           #/setup                 run setup again, HA, HA integration tokens, HA script hooks (12 pickers), Frigate,
                                         Overseerr, Immich, Mealie, Music Assistant, watch targets, MQTT (page is 4,900 px)
                #/setup/network         home networks, hosts, proxy, embeds, scan networks, sessions; proxy sign-in; TV link tokens
                #/setup/look            face, clock, accent, night, sleep entity, calendar filter, trips
                #/setup/hidden          hidden entities
                #/setup/backup          backup/restore, single-dashboard JSON, audit trail
                #/setup/guide           guided setup
Account         #/account               name, password, sessions, PIN, sign out
```

Counts: 7 rail sections, 29 tabs, 1 drill-down, and an unrouted editor. Six pages are taller than 2,500 px at 1440 px wide:

| Page | Height |
|---|---|
| Alarms | 6,023 px |
| Connections | 4,919 px |
| Add a screen | 3,217 px |
| E-ink | 3,140 px |
| Look | 2,765 px |
| Network | 2,665 px |

API mapping, per tab: see the module key in the inventory notes. Every section's API module is under `backend/homeframe/api/*`. TVs go through `tv/admin.py` and e-ink through `eink/admin.py`.

**Roles:** `admin` and `viewer`. The admin SPA is admin-only, and viewers only ever see boards. Nothing inside the admin varies by role. **Search (⌘K)** covers sections, tabs, boards and walls. It does not cover TVs, e-ink, rooms, people, rules, albums, connections or settings fields. Picking a wall only opens the Screens list.

## 2. Duplicates, legacy and debug-only controls

### 2.1 Same setting, several places

| Setting | Where today | Keep in one place |
|---|---|---|
| Which board a screen shows | Screens row "Shows"; Rooms "board for room"; Room Window "make it this room's board"; Pair-by-code; Accounts home/away/guest; board "Who sees this board" rules; e-ink board select | The **screen page → Shows**. It defaults to "the room's board", set on the **room page**. People's phone boards stay on the **person page**. Presence rules stay on the board as a clearly labeled "Show a different board when…". "Who sees what" becomes a read-only view on Boards. |
| Cameras | Frigate connection + camera names; TV camera choice & pop-up; rules' camera triggers; room "cameras that see into it" (typed); wall face camera (typed); person face name; Where face score; tablet-as-camera; hide-at-night; window camera tiles | Cameras are named once in **Settings → Connections → Cameras**. A room's cameras live on the **room page**. Each screen picks from its room's cameras. Face recognition lives on the **person page**. |
| Night / rest | House Look (night ink, sleep entity, hide cameras); board day/night, phases, after-dark; panel night window, "night follows", night states, wake sensors; TV night screen, wind-down, warm color; e-ink follows sleep | House default: **the theme** (night palette) plus **Settings → Household → Bedtime** (the sleep entity). Per-screen override: **screen page → When it rests**. Board: only which stages it has. |
| Accent / color | House Look; TV Look; board theme | **Themes.** A screen can choose a theme, and the board inherits it. |
| Screensaver | Screens row column; TV row; TV page; Pictures → Screensavers | **Screen page → When it rests** (choose one); edited in **Design → Pictures**. |
| Background photos | TV page; board Appearance; screensaver | One "photos" binding per screen (the screensaver's albums), as the board already says. |
| Overseerr / Plex | Connections; Seasons; guide | **Settings → Connections** only. Seasons reads it. Plex is either "from Home Assistant" or a token in Connections, never both. |
| Rooms | Rooms; music-mode rooms (own ids); TV rooms as strings; guide areas | **Rooms**, one list with a stable id. Music mode, TVs, e-ink and walls reference it. A migration maps music-mode rooms to room ids. |
| Calendar filters | House Look filter; per-TV filter; per-TV calendars; per-person calendars | Household calendar filter in **Household → Calendar**; per-person calendars on the person; a screen shows "its room's people's calendars" unless overridden. |
| Notes and messages | Announce; TV notes; TV morning/night notes; e-ink notes | **Household → Messages & notes**: one note list with targets (rooms, screens, morning/night). |
| HA → Homeframe tokens | API tokens (integration); bridge token; fallback HA token; per-TV HA connection | The integration's sign-in replaces the bridge token (one token, scoped). The fallback token goes to Advanced. |
| App updates | TV app tab; tablet update per device + APK in guide; Pi agent reinstall per row | **Settings → System → Updates**: one table for server, TV app, tablet app and Pi agent, with "update when idle" for all. |
| Entity lists | `/api/ha/entities` and `/api/tv-hub/ha/entities` | One picker, one endpoint. |
| Guided setup | "Run setup again" section on Connections + Guide tab | One "Finish setting up" checklist on Home; a "Run setup again" link in Settings → System. |
| People / kids / accounts | People (Kid tick), Chores "add a kid profile", Accounts (person link), guide People, Where (devices), PersonBrief sleep vs Where sleep | **Person page**, with sections Sign-in, Phone, Presence, Calendars, Face, Brief and Chores. |
| Alert visibility | Automations alerts; board "Alerts"; TV pop-ups; e-ink wake | Alert rules say **where** they show, defaulting to all. Screens can opt out on their own page ("Interruptions"). |
| Groups (of lights) | Under *People* | **Rooms** (a room's controls) or Advanced. |

### 2.2 Same object listed twice

- Walls and TVs share the Screens list, but e-ink is only on its own tab, and phones are only under Accounts.
- "Found on your network" repeats set-up devices as "set up".
- The Pi "Install agent" drawer repeats the add guide.
- Boards show "on which panels", Screens show "shows which board", and "Who sees what" shows both. Keep the first two as cross-links and make the third a filter on Boards.

### 2.3 Legacy and dead code

- Retired grid boards are still listed and deletable, and their grid fields are still on Device profiles. **Action:** a migration offers "Convert or delete". Remove the grid fields from the profile form.
- Fully Kiosk is labeled "(compatibility)": keep it, but as a kind inside Add a screen, not a separate section.
- Unused client methods: `getRule`, `listPlugins`, `serverKey`, `login`.
- Endpoints with no UI:
  - Developer-only: `/api/admin/test/*`, `/api/music/mode/log`, `/api/eink/displays/{id}/log`, `/api/export`, `/api/ha/devices`. These belong under **Diagnostics**.
  - **No UI at all, though users want it:** bedroom presence / sleep (`/api/sleep*`) and the alarm voice bridge.

### 2.4 Debug-only controls shown to normal users

Move every item below to **Diagnostics** on the device page, or to **Settings → Advanced**. Advanced is collapsed by default and searchable.
- Build hash in the footer (move it to *System → About*).
- Raw ids under names.
- The health "rungs" (Agent/Browser/CDP/power/painting/face).
- Event JSON.
- Screenshot tap-through.
- Safe mode / GPU ladder.
- USB port power.
- RTSP address.
- ADB install/rollback buttons, KEYCODE fields, LG webOS IP.
- APK uploads.
- Typed entity ids anywhere.
- Device profiles.
- Hidden entities.
- HA script overrides (12 hooks).
- Watch targets ("POST to /api…").
- MQTT topic prefix.
- go2rtc RTSP login.
- Proxy header/CIDRs.
- Session cookie flags.
- Audit trail (rename it **Activity**, written as sentences).
- Single-dashboard JSON (replaced by Share, §8).

## 3. First-run walkthrough (fresh install)

**Setup:** an empty data dir and the mock HA with 3 areas, 2 people and 29 entities. Measured at 1440×900; clicks are counted for the happy path.

| # | Step | What happens | Clicks / fields | Issues |
|---|---|---|---|---|
| 1 | Open `http://server:8080/` | Lands on `/admin` and the **Welcome** form ([01](admin-ux/01-first-run-welcome.png)). | — | Good: no dead "/". No product name or one-line "what this is". |
| 2 | Create the first account | Username, name, password ×2; live hints ("12 more to go"). | 4 fields, 1 click | "Username" plus "Your name" are two names for one person. Mono font on the username. "it can change everything" is vague. A 12-character minimum is fine. |
| 3 | Guided setup opens | Inside the full admin: 7 nav pills, ⌘K, a red **HA disconnected** pill, "0 screens", the footer build hash. "Start setup over" shows on step 1 ([03](admin-ux/03-after-signup-guide.png)). | 1 (Start) | Not a focused wizard. The alarm-red pill appears before anything could have connected. A welcome page that lists the steps is padding. |
| 4 | Home Assistant | Address + long-lived token; "Find it" (mDNS); Test; Save; Next. Step heading "Home Assistant", then section heading "Home Assistant" again. | 2 fields, 4 clicks + a trip into HA to make a token | Token creation is the hardest step for a non-developer. Three buttons (Test, Save, Next) for one decision. A bare `homeassistant:8123` is not normalized. Errors are good ([06](admin-ux/06-guide-ha-bad-address.png), [07](admin-ux/07-guide-ha-bad-token.png)). After saving, the pill still says *HA disconnected* until the next 30 s poll. The mandatory step offers "Set up later", which goes to Home. |
| 5 | Rooms | HA areas ticked by default; untick unwanted. | 1 click | Good. Floors and occupancy sensors are not offered here though HA knows them. No preview of what a "room" means for a screen. |
| 6 | People | "This is me" / "Give X a sign-in" per HA person ([11](admin-ux/11-guide-people.png)). | 1 click (can be 0) | The signed-up "Alex" is not matched to `person.alex`; Next works without choosing. "Give Alex a sign-in" is offered for the admin themself. |
| 7–12 | Connections ×6 | Frigate, Immich, Plex & Overseerr, Music Assistant, MQTT, Mealie: a full form each, Skip each ([12](admin-ux/12-guide-frigate.png)). | 6 clicks to skip | Six screens of "address + API key" for services HA usually already knows. "go2rtc RTSP username", "password (set)", "Topic prefix", "media center widget", "seasonal rows". The Plex step contradicts Seasons. |
| 13 | Pictures | The whole Pictures page embedded. | 1 | "Built-in · 0 photos". Fine to skip; better to offer Immich/Google Photos/upload as one choice. |
| 14 | First screen | "Made a starter board for Bedroom, Garage, Kitchen", then 4 link cards ([19](admin-ux/19-guide-first-screen.png)). | 1 | Boards are made silently (Garage included). "Any screen with a browser, by its code" and "A tablet or a browser" overlap. **No phone option.** Clicking a card **marks the step done and leaves the guide** for the 3,200 px Add page ([20](admin-ux/20-first-screen-opt1.png)). |
| 15 | Done | A summary list; Pictures' row has **no label** ([21](admin-ux/21-guide-done.png)). | 1 | No "it worked" moment: no screen preview, no next step beyond "Go to Home". |
| 16 | Home | "0 of 0 screens working", "7 optional steps skipped" ([30-home-main](admin-ux/30-home-main.png)). | — | No "Add your first screen". The to-do row does not look clickable. |
| 17 | Add a screen by code | Open `/pair` on the device; a code shows; type it; name, room, board; Pair ([42](admin-ux/42-admin-pair-form.png)). Screen draws its board in ~2 s. | 3 fields, 2 clicks | **The best flow in the admin.** But then the new screen shows **Problem: Never seen** ([45](admin-ux/45-screens-list-one.png)), and the band said "0 screens" for another 30 s. |

**Totals to a working first screen:** 16 screens, ~25 clicks, 9 typed fields, and one trip to HA's profile page. About 8 minutes for someone who knows HA, and a likely drop-off at the token step for someone who does not. The redesign target is ≤8 screens, ≤12 clicks and no trip to HA, using OAuth.

## 4. Daily-use walkthrough

All of these were run on the fresh instance, plus code reading for the paths that need real hardware.

| Task | Today | Friction |
|---|---|---|
| Rename a screen or TV | **Not possible** after adding | Names are only on add forms. A replaced or renamed device means remove and re-add. |
| Move a screen to another room | Room select on the list row saves on change ([53](admin-ux/53-screen-move-room.png)) | Silent. No "Saved", no "the screen now shows Bedroom's board", no undo. |
| Change what a screen shows | "Shows" select on the row (autosave), or Rooms, Window, Accounts, or rules | Seven places (§2.1); no preview. |
| Change night behavior of one wall | Row → Settings drawer: time pickers, mode, typed entity ids, Save ([50](admin-ux/50-screen-settings-inline.png)) | Placeholders are this house's entity ids. Unclear relation to the board's day/night and the house's sleep entity. |
| Look at a wall / check it | Row → Screen & history ([51](admin-ux/51-screen-console.png)) | Opening it on a browser screen shows a red *"The panel's agent is not connected"*. The event log is raw. "Set up Restart screen" is a label bug. |
| Edit a board's tiles | Rooms & people → Rooms → **Window** → chips + "Publish changes" ([54](admin-ux/54-room-window.png)) | Not under Boards. No preview. "Window", "What is this screen for?", "+ Heat". |
| Edit a board's look / night | Boards → Open → long form; Save / Publish / Validate / History ([55](admin-ux/55-board-editor.png)) | No board rendering. Device dropdown "iPad · 1024×1366" on a house with no iPad. Back-button and hash navigation do not leave the editor. |
| Delete a room | Delete → confirm "Rules that target it stop matching" ([62](admin-ux/62-mobile-room-delete-confirm.png)) | Good wording. Does not say its board and screens are affected; focus lands on the destructive button; no undo. |
| Replace a broken tablet | Pair by code → "Replace a screen" | Good, but you have to know it lives under *Add*. Re-adopting belongs on the device page ("Replace this device"). |
| Add a phone | Rooms & people → Accounts → Add a person → invite QR | Not discoverable from Screens; mixes "account" and "phone". |
| Turn off an alert on the bedroom wall | Board → Appearance → Alerts ticks (per board, not per screen) | Hidden three levels deep; screens sharing a board cannot differ. |
| Update the TV app | Screens → TV app tab; tablets per device; Pi agent per row | Three places. |
| Undo a mistake | Board editor only (undo/redo, versions) | Nowhere else. |

**A normal week of tweaks**, as the redesign should support it:
- Monday: move the kitchen tablet to the office.
- Wednesday: hide the camera tile at night in the bedroom.
- Thursday: a new speaker in the living room.
- Saturday: guests arrive, so use the guest board and the guest theme in the spare room.
- Sunday: the TV app update, and a tablet replaced.

Each of these should be **one page, two or three controls, visible confirmation on the device, and an undo**. §7.4 walks them through the new IA.

## 5. How well-regarded products do it

The patterns below are cited by the product they come from, from product knowledge and public docs. Each says which part of Homeframe it applies to.

### 5.1 Navigation and information architecture
- **Home Assistant, Settings:** a small number of task-named areas. *Devices & services* (tabs: Integrations / Devices / Entities / Helpers), *Automations & scenes*, *Areas, labels & zones*, *People*, *System*. Each device has its own page with its controls, sensors, configuration, diagnostics and "related" links. **Copy:** a device page per screen; Diagnostics as a named section; "Related" cross-links (room, board, rules that mention it).
- **UniFi Network / Protect:** the left rail holds a few top-level areas (Dashboard, Devices, Clients, Settings). Devices is one list across all kinds, with a type filter, and a detail **side panel** opens without leaving the list. **Copy:** one Screens list across walls, tablets, TVs, phones and e-ink, with a kind filter; detail as a page on narrow screens and a side panel on wide ones.
- **Synology DSM:** Control Panel groups settings by task, with *Basic / Advanced mode* (DSM's control panel used to hide advanced items until toggled). **Copy:** Settings grouped by task, with an Advanced area that is collapsed.
- **Apple Home / Google Home:** the primary objects are **rooms** and **devices**. Settings for the house are behind one "Home settings" entry. **Copy:** Rooms as a first-class top-level area that collects its screens, sensors and speakers.
- **Search:** HA's command palette (`c`/`e` quick bar) and macOS System Settings' search, which **highlights the matching setting in place**. **Copy:** ⌘K across every object and every setting, scrolling to and highlighting the field.

### 5.2 Progressive disclosure
- **Ecobee and Nest:** the thermostat page shows a few headline settings; installer-level options sit behind "Installation settings" / "Equipment" with a warning.
- **Sonos:** room settings show name, volume and Trueplay; "Advanced audio" is one more tap.
- **Home Assistant:** *Advanced mode* is a per-user toggle that reveals YAML-level options.
- **Copy:** every page shows *Basic* first. Each device page has a closed "Advanced" section and a separate **Diagnostics** tab. Developer options stay behind a per-user "Show advanced settings" toggle in Account, as in HA.

### 5.3 Setup wizards and checklists
- **Home Assistant onboarding:** 4 short steps (user → home location/units → analytics → discovered integrations). It ends on the dashboard with **discovered devices waiting**.
- **eero / Google Wifi / Nest:** a full-screen, phone-first wizard. Each step has one decision, a progress indicator, a clear success screen, and the app then lands on the working network.
- **Plex Media Server:** first-run wizard with name → libraries → finish. Afterwards a **"Finish setting up"**-style prompt stays until done.
- **Ubiquiti UniFi:** setup checklist cards, plus "Recommended" banners on the dashboard.
- **Copy:** a full-screen wizard with no nav. 4 required steps (account, Home Assistant, rooms & people, first screen). Optional services come *after*, as a **"Finish setting up" checklist card on Home** that each item ticks itself off when done.

### 5.4 Device adoption (discover → adopt → name → room)
- **UniFi:** new devices appear as *Pending adoption* in the device list with one **Adopt** button. Adoption shows progress (Adopting → Provisioning → Online).
- **HomeKit / Matter (Apple Home, Google Home):** "Add accessory" → scan code or pick from nearby → name → room → done, with a confirmation that the accessory responds ("identify" blinks it).
- **Sonos:** the app finds a new speaker → "Set up" → choose room → Trueplay → done.
- **Copy:**
  - Discovered screens sit at the top of the Screens list as **"Waiting to be set up"**.
  - One *Add a screen* flow: choose how (code / found / guide per kind) → device-specific steps → name → room → what it shows → **Identify** (the screen flashes its name) → done, landing on the device page with its live preview.
  - "Replace this device" lives on each device page, as Sonos and UniFi have it.

### 5.5 Health and status
- **UniFi:** a status dot plus words (Online / Offline / Updating / Adopting) and a **Dashboard** of only what is wrong.
- **Home Assistant:** *Repairs* gives one list of fixable issues, each with a "Fix" flow, plus a *Settings* badge count.
- **Synology:** the "System health" widget gives one word ("Good") with a reason when not.
- **Copy:** Home is **Repairs-style**. Each issue has a cause in plain words and a **Fix** button that opens the flow, not just a page. One status vocabulary everywhere: *Working · Asleep · Off · Offline · Needs attention · Setting up · Updating*. One source of truth for the counts.

### 5.6 Roles and permissions
- **Google Home:** *Members* vs *Guests*.
- **UniFi:** Super Admin, Admin, View-only, or per-app roles.
- **Home Assistant:** Administrator vs user; "Can only log in from local network".
- **Synology:** groups.
- **Copy:** keep *Admin* and *Member* (today's viewer). Add **Manager**, who can run the household tabs (notes, chores, alarms, music) but not connections, network, accounts or devices. Add a **"local network only"** flag per account, as HA has.

### 5.7 Empty states
- **Plex:** an empty library page explains, then gives **Add Library**.
- **HA:** an empty Automations page has **Create automation** plus "Learn more".
- **Copy:** every list's empty state is *what goes here + why + one primary button* (and "Start from a template" where one exists).

### 5.8 Inline help
- **HA:** short helper text under fields, and a "?" that opens the doc section.
- **UniFi:** tooltips on terms.
- **Ecobee:** "What's this?" sheets.
- **Copy:** helper text ≤ 1 line, about the task. A "Learn more" link opens a side sheet from `docs/`. No essays in the hint slot.

### 5.9 Destructive confirmations and undo
- **Gmail / Google Photos:** act immediately, then *Undo* in a snackbar for reversible deletes.
- **GitHub:** typing the name for irreversible deletes.
- **macOS:** the default button is the safe one.
- **UniFi:** "Forget device" explains consequences.
- **Copy:**
  - Reversible actions (move, rename, change what a screen shows, delete a rule, delete a board that has versions) commit with an **Undo toast** (10 s), backed by soft-delete.
  - Irreversible actions (forget a device and revoke its key, reset, restore a backup) get a dialog that names consequences. Its default focus is on **Cancel**. Restore requires typing the house name.

### 5.10 Mobile admin
- **UniFi, Sonos, Google Home, eero:** the admin *is* the phone app. A bottom tab bar, list → detail push, full-width forms and sheets.
- **HA:** the companion app's settings are the same responsive web UI.
- **Copy:** the admin is designed phone-first for daily tasks (Home, Screens, Rooms, People) with a bottom bar. Wide layouts add a rail and a side detail panel. Board and theme editing keep the device preview at the top on phones.

## 6. The redesign: one model, one IA

### 6.1 Principles
1. **One noun per thing.**
   - **Screen** means any device that shows Homeframe. Never "panel", "wall" (as a type), "kiosk", "dashboard" or "window" in the UI.
   - **Board** means what a screen shows.
   - **Theme** means how it looks.
   - **Room** means where it is.
   - **Person**: an account is a person's sign-in, not a separate object.
2. **Every object has a page.** Lists link to pages, and pages have the same anatomy (§9.1).
3. **One place per setting.** Inherit downwards: house → room → screen, house theme → screen theme. Show where a value comes from ("From the room: Kitchen board · Change for this screen").
4. **Show, don't describe.** Any change to what a screen shows or how it looks has a live preview of that device, using the house's real data.
5. **Changes reach devices visibly.** Each save says which devices took it.
6. **Basic first.** Advanced settings exist, folded and searchable. Developer tools live in Diagnostics.
7. **Words for the task.** Help says what a setting does for the household, in one line.

### 6.2 The mental model

```
House ── Rooms ── Screens (wall · tablet · TV · phone · e-ink · browser)
  │         │         └─ shows a Board (the room's by default), wears a Theme (the house's by default)
  │         └─ has sensors, cameras, speakers, blinds (from Home Assistant areas)
  ├─ People ── their sign-in, phone(s), presence, calendars, face, brief, chores
  ├─ Design ── Boards (made from Templates) · Themes · Pictures
  ├─ Household features ── Music · Alarms · Chores · Messages · Seasons · Trips
  ├─ Automations ── alerts and rules (what interrupts, what screens do on their own)
  └─ Settings ── Connections · Network & sign-in · Accounts & security · Backups · System · Advanced
```

A phone is a screen that belongs to a person. Its board follows the person (home/away). The Screens list shows it with the person's avatar, and its settings link to the person page.

### 6.3 New sitemap with page contents

See §0 for the tree. Page contents:

- **Home**
  - A status header ("Everything's working" / "2 things need attention") with one-line facts: screens working, HA connected, last backup.
  - **Needs attention:** Repairs-style rows, each with a **Fix** button.
  - **Finish setting up:** a checklist card that hides itself when complete.
  - **Recently changed:** the last 10 changes, with who did them and **Undo** where possible.
  - **Waiting to be set up:** discovered devices with an **Add** button.
- **Screens**
  - A list with filters (All · Walls · Tablets · TVs · Phones · E-ink), grouped by room. Each row shows name, kind icon, room, status word, what it shows (board thumbnail) and its theme.
  - **Add a screen** (primary button).
  - Selecting a row opens the screen page. On wide screens it opens as a side panel.
- **Screen page** (tabs; device-kind-specific sections appear only for that kind)
  - *Overview*: live preview (screenshot or rendered board), status, room, quick actions (Identify, Wake, Sleep, Restart app, Show a message).
  - *Shows*: board, with an "inherited from room" note and override, plus presence/away behavior for phones.
  - *Look*: theme, text size, accent override.
  - *When it rests*: screensaver, night (inherit/override), wake sensors (picker), interruptions (alerts, camera pop-ups).
  - *Device*: kind-specific settings. TV: apps, remote buttons, info lines, background. Tablet: battery care, voice, intercom, exit PIN, camera. Pi: screen power, display care. E-ink: refresh, grays. Phone: the person, home/away.
  - *Diagnostics*: health ladder, event log, screenshots, logs, ADB / agent tools, token, versions.
  - The foot holds **Replace this device**, **Remove**.
- **Room page**
  - Screens in the room.
  - **Board** for the room, as a live preview with Edit / Change template.
  - Sensors (occupancy), cameras, speakers (music mode membership), blinds limits, floor, and the alarms that ring here.
- **Person page**
  - Sign-in (account, role, invite QR, local-only), phone(s) with home/away boards, presence (devices, sleep), calendars, face name, morning brief, kid & chores profile.
- **Design**
  - *Boards*: list with thumbnails and the screens using each. Board editor at `#/design/boards/<id>`.
  - *Templates*, *Themes*, *Pictures*.
- **Household**
  - Music (whole-house music mode: leader order, end after; rooms come from Rooms), Alarms, Chores & rewards, Messages & notes, Seasons & watch, Trips & calendar filters, Bedtime (the house's sleep signal, used as the default for night).
- **Automations**
  - One list. Type filter: Alerts / Rules / Camera rules. Each item has a page with *When*, *Then*, *Where it shows*, *Test*, *History*. "New automation" starts from presets.
- **Settings**
  - *Connections*: HA first, with status and "Found in Home Assistant" adoptables, then the other services.
  - *Network & sign-in*, *Accounts & security*, *Backups*, *System* (updates, about, run setup again), *Advanced*.

### 6.4 Merge and removal list

| Today | Action |
|---|---|
| Screens tabs: Messages, TV app, Seasons, TV health, Device profiles, E-ink | Messages and Seasons go to **Household**. TV app goes to **System → Updates**. TV health becomes part of **Home** (needs attention) plus each TV's Diagnostics. Device profiles go to **Advanced**, with profiles assigned automatically from the device's reported size. E-ink joins the Screens list. |
| Add a screen (7 stacked flows) + E-ink add + Accounts → phone invite + guide First screen | **One** Add a screen flow (§7.2). |
| Row drawers: Settings, Screen & history, install, token | **Screen page** tabs. |
| TV page (TvEditor) | Becomes the TV variant of the screen page. Its sections map to the tabs above. |
| Boards → Open (settings form) + Rooms → Window (tiles) | **One board editor** with a live preview and a URL. Window becomes the editor's "Tiles & scenes" panel. |
| Rooms list rows (inline name edit, Window/Sensors drawers) | **Room page**. |
| Travel limits (blinds) under Rooms | Room page → Blinds (house default in Advanced). |
| Groups (of lights) under People | Room page → Controls, or Advanced. |
| People, Accounts, Where, Chores kid profiles | **Person page**. Where's house-wide settings (stairs, face score) go to Settings → Advanced → Presence. |
| Music tab's own rooms | Music settings reference Rooms; per-room speaker on the room page. |
| Setup → Look | Splits into **Design → Themes** (face, accent, night ink, clock format as theme tokens), Household → Bedtime (sleep entity) and Household → Calendar (filter, trips). |
| Setup → Hidden entities | Advanced. |
| Setup → Connections: HA script hooks, Watch targets, API tokens | Advanced (hooks, watch targets). HA integration: one "Connect Home Assistant's Homeframe integration" card with its sign-in. |
| Setup → Network → TVs (bridge token, fallback token, webhook id) | Automatic where possible (the server knows its own address; the integration supplies the rest); Advanced otherwise. |
| Backup → single-dashboard JSON | Replaced by **Share…** on boards and themes (§8). |
| Backup → Audit trail | **Activity**, in sentences ("Alex moved Hall screen to Bedroom"), with Undo where possible. Raw rows go in Diagnostics. |
| "Run setup again" section + Guide tab | Home checklist + System → Run setup again. |
| "View as panel" (Boards) | Board editor preview's device picker. |
| Footer build hash | System → About. |
| Retired grid boards | A one-time migration notice: convert or delete. |

## 7. Flows

### 7.1 First-run wizard (full screen, no nav, about 6 screens)

```
┌──────────────────────────────────────────────────────────────┐
│ Homeframe                                       Step 2 of 4  │
│                                                              │
│ Connect Home Assistant                                       │
│ Homeframe shows and controls what Home Assistant knows.      │
│                                                              │
│  ● Home Assistant at http://homeassistant.local:8123  (found)│
│  ○ Another address  [                                  ]     │
│                                                              │
│  [ Sign in with Home Assistant ]                             │
│  Use a long-lived token instead ›                            │
│                                                              │
│                                          Back      Continue  │
└──────────────────────────────────────────────────────────────┘
```

1. **Create your account.** Name, username (prefilled from the name), password with a strength meter. One line on what it is: "This account can change everything here, including locks and cameras."
2. **Connect Home Assistant.** Found instances are pre-selected.
   - **Sign in with Home Assistant** runs HA's OAuth2 authorize/token flow (`/auth/authorize`, `client_id` = this server's URL, redirect back). The server keeps a refresh token.
   - The token field is the advanced fallback.
   - Success shows the home's name and counts ("Mock Home · 3 areas · 2 people").
   - As the HA add-on, this step is skipped automatically.
3. **Your home.**
   - Rooms from HA areas, ticked, with floors.
   - People from HA, with **"You are: Alex"** preselected by name match.
   - Others get "Invite later".
   - Nothing is created silently. Starter boards are made per room *when a screen goes there*.
4. **Your first screen.** The Add a screen flow embedded (§7.2), at its chooser. "I'll do this later" is allowed, and Home's checklist then leads with it.
5. **It's working.** A live preview of the first screen (a screenshot from the device, or the rendered board), "Identify" (the device flashes), and next steps as three buttons: *Add another screen*, *Connect cameras, music and photos*, *Go to Home*.

The optional services move to **Home → Finish setting up**:
- "Cameras (Frigate found in Home Assistant) · Add".
- "Music Assistant found · Add".
- "Photos: choose Immich albums or upload".
- "Invite Sam to their phone".
- "Back up your setup".

Each row ticks itself off when its record exists (state from the server, as today's progress store).

### 7.2 One "Add a screen" flow, per device kind

```
Add a screen
 ├ Waiting nearby (discovered): Living room TV (Android TV) [Add] · Pi "homeframe-3" [Add] · Tablet (Wireless debugging) [Add]
 ├ Or choose what it is:
 │   [Wall screen (Raspberry Pi)] [Tablet] [TV] [Phone] [E-ink display] [Any browser]
 └ Or type the code shown on the screen: [ ___-___ ] (works for every kind that shows a code)
```

Every path ends with the same last three steps, **Name → Room → What it shows**, plus **Identify** and the landing on the screen page. The kind-specific middle steps:

| Kind | Middle steps |
|---|---|
| Any browser / Fully / Pi kiosk with `/pair` | Open `<server>/pair` on it → code appears → type code (2 steps). |
| Raspberry Pi | Flash card (Imager settings shown, with copy buttons) → plug in → found automatically (mDNS/subnet scan) → sign in once → install (progress) → screen check (screenshot). |
| Tablet (Homeframe app) | Turn on Wireless debugging (illustrated) → pair (code from the tablet) → install app (progress) → app shows the code → claim (automatic). |
| Tablet (Fully Kiosk) | Address + remote admin password → test. Shown under "Already using Fully Kiosk?". |
| TV | Pick from found TVs → Developer options (illustrated per brand) → allow debugging prompt → install (progress) → TV shows the code → claim (automatic). |
| Phone | Choose the person (or "a new person") → show a QR to scan → their phone signs in → home/away boards chosen. |
| E-ink | TRMNL: type the device code. ESPHome: download config with key → flash → it checks in. |

Rules:
- No "Id" field anywhere. The id is derived from the name and shown only in Diagnostics.
- The room defaults to the one chosen from the device page or room page the flow started from.
- "What it shows" defaults to the room's board. If the room has none, the template chooser shows **live previews** of each template applied to this room's real entities.
- Every step can be left and resumed, from the screen page's "Finish setting up this screen".

**Re-adopt or replace.** The device page's **Replace this device** starts the same flow with "Replace: Kitchen tablet" fixed. The old key is revoked when the new device checks in, not before. Settings carry over.

### 7.3 Moving, renaming and removing

- **Rename:** inline on the screen page header (click the name). Autosaves, with an Undo toast.
- **Move room:** the Overview → Room picker. The toast says "Hall screen is in Bedroom now and shows Bedroom's board. Undo". The apply line confirms the device switched.
- **Remove:** the Diagnostics foot shows "Remove Hall screen", with consequences ("its key stops working; it will show the pairing code"). The default focus is Cancel. Removal is a 7-day soft delete that can be restored from Activity.

### 7.4 The week of tweaks in the new IA

| Tweak | Path | Controls |
|---|---|---|
| Move kitchen tablet to the office | Screens → Kitchen tablet → Room: Office | 1 select, Undo toast, "Applied ✓" |
| No camera tile at night in the bedroom | Rooms → Bedroom → Board preview → tap the camera tile → "Hide at night" | 1 toggle, preview flips to night to show it |
| New living-room speaker | Rooms → Living room → Speakers → "Sonos Era (new in Home Assistant)" Add | 1 button; music mode picks it up |
| Guests in the spare room | Screens → Spare room wall → Shows: Guest board; Look: Calm theme | 2 selects, preview, Apply |
| TV app update + replace a tablet | Home → "Update ready for 3 TVs" → Update when idle; Screens → Office tablet → Replace this device | 2 flows, both with progress |

## 8. Themes, templates and sharing

### 8.1 Concepts

- **Theme:** how screens look, as tokens only. A theme is a value set for the existing runtime token layer (`frontend/runtime/css/tokens/*.css`, `--hd-*`), which the admin already aliases (`frontend/admin/tokens.css`). That keeps the system DRY: a theme never adds CSS, it only fills tokens.
- **Stages** (*day · evening · night · resting/ambient · screensaver*) stay structural. The existing faces (`runtime/css/faces/*`) consume the tokens. A theme supplies a palette **per stage**, so night stays a different screen, not a dimmer one.
- **Device-class variants** (wall · tablet · phone · TV · e-ink) adjust density, type scale and touch floor within the theme. E-ink maps the palette to its gray levels.
- **Template:** a board recipe. It extends today's `core/board_templates.py`: tile *kinds* in order, scenes by word, window settings, and night states, expressed as **roles** ("main light of this room", "front door camera", "this room's speaker"), never as entity ids.
- **Board:** a template applied to a room, with role bindings resolved to entities. It stays editable and published as today (draft → publish → versions).
- **Inheritance:** a house theme; a screen can wear another (guest room "Calm", kids' room "Bright"). A board can pin a theme, but the screen's choice wins. That one rule replaces today's three accent settings and five night settings.

### 8.2 Theme structure (`homeframe-theme/v1`)

```json
{
  "$schema": "https://homeframe.dev/schema/homeframe-theme/v1.json",
  "kind": "homeframe-theme",
  "version": 1,
  "id": "calm",
  "name": "Calm",
  "description": "Soft paper, slate ink, a sage accent.",
  "author": "",
  "license": "CC-BY-4.0",
  "min_homeframe": "1.0.0",
  "tokens": {
    "type":    { "family": "plus-jakarta-sans", "scale": 1.2, "weight_body": 450 },
    "density": "comfortable",
    "radius":  { "scale": "soft" },
    "motion":  { "speed": 1.0 },
    "stages": {
      "day":     { "paper": "oklch(97% 0.01 95)", "ink": "oklch(25% 0.02 260)", "accent": "oklch(62% 0.09 150)" },
      "evening": { "paper": "oklch(88% 0.02 70)", "ink": "oklch(22% 0.02 260)", "accent": "oklch(58% 0.09 150)" },
      "night":   { "paper": "oklch(12% 0.01 260)", "ink": "oklch(70% 0.02 80)",  "accent": "oklch(55% 0.07 150)" }
    }
  },
  "variants": {
    "tv":   { "type": { "scale": 1.25 }, "density": "spacious" },
    "eink": { "greys": 4 }
  }
}
```

Constraints that keep themes legible and safe:
- Colors are **OKLCH values only**; no CSS strings. Derived tokens (surfaces, rules, dim text, state colors) are computed by the server from paper, ink and accent, so a theme cannot break the scale.
- `family` comes from a **bundled font list**, or an imported font asset with a license field.
- `density`, `radius.scale` and `motion.speed` are enums or clamped numbers.
- **Contrast is checked on save and import.** Ink on paper ≥ 7:1 day / ≥ 4.5:1 night; accent-as-text ≥ 4.5:1; night ink brightness ≤ 70 % L. A failure offers **"Fix contrast"**, which nudges lightness and shows the before and after.
- The editor (§8.4) only writes valid values. Themes can also be generated with the design skills, since they are just this JSON.

### 8.3 Template and board structure (`homeframe-board/v1`)

```json
{
  "kind": "homeframe-board",
  "version": 1,
  "id": "kitchen-morning",
  "name": "Kitchen, mornings first",
  "min_homeframe": "1.0.0",
  "device_classes": ["wall", "tablet"],
  "roles": {
    "main_light":  { "domain": ["light"], "describe": "The room's main light", "pick": "room" },
    "timer":       { "domain": ["timer"], "optional": true },
    "speaker":     { "domain": ["media_player"], "feature": "music", "optional": true },
    "door_camera": { "domain": ["camera"], "describe": "A camera at the front door", "pick": "house", "optional": true }
  },
  "layout": {
    "tiles":  [ { "widget": "light",  "bind": "main_light" },
                { "widget": "timer",  "bind": "timer" },
                { "widget": "music",  "bind": "speaker" },
                { "widget": "camera", "bind": "door_camera", "stages": ["day", "evening"] } ],
    "scenes": ["Morning", "Cooking", "Dinner"],
    "band":   { "clock": true, "now_playing": "while_playing" },
    "rest":   { "show": "photos", "brief": "morning" }
  },
  "theme": null
}
```

- **Bindings are roles**, resolved at install time against the importer's house. The board on disk stores `bindings: {role: entity_id}` **outside** the shareable payload. Export therefore leaves out every entity id, room, name, URL and token by construction, not by scrubbing.
- **Widgets come from a whitelist** with declared props. An unknown widget shows as "Needs a newer Homeframe" and keeps its slot.
- Today's `BoardTemplate` dataclass becomes this schema's in-code form. The built-in templates (kitchen, bedroom, bedside, hallway, kids, guest) ship as `homeframe-board` files.

### 8.4 Admin UX for themes and templates

- **Design → Themes:** cards with a live mini-preview (day/night split). Actions per card: *Use for the house*, *Edit*, *Duplicate*, *Share…*, *Delete*.
- **Theme editor:** left, a short form (palette pickers constrained in OKLCH, type, density, radius, motion). Right, a **device-sized live preview of a real board with the house's data**. Device class tabs (Wall / Tablet / Phone / TV / E-ink) and a stage switcher (Day / Evening / Night / Resting) sit above it. A contrast panel lists each pair with ✓ or "Fix".
  - **Apply:** to the house, or to chosen screens. One click.
  - **Revert:** the previous theme stays one click away for 30 days ("Revert to Artifact").
- **Design → Templates:** a gallery of built-in and imported templates, each previewed applied to a room you choose. Actions: *Use for a room* (opens the binding step), *Share…*.
- **Switching a screen's theme or board:** on the screen page, the picker shows previews on that device's own size. "Apply" pushes it; "Undo" reverts it.

### 8.5 Sharing format and import

- **Format: JSON with a published JSON Schema.**
  - The browser and Python parse it natively.
  - Strict schemas with `additionalProperties: false`.
  - No YAML ambiguities: no type coercion, no anchors/aliases (billion-laughs), no tags.
  - It is diff-friendly when pretty-printed.
  - YAML is not accepted on import.
- **Package:** a single `.homeframe` file.
  - Either plain JSON (no assets), or a zip with `manifest.json` (`kind`, `version`, files with sha256, licenses) plus `theme.json` / `board.json` and `assets/` (fonts woff2, images webp/jpeg/png).
  - Limits: 5 MB per package, 25 files, 2 MB per image, 500 KB per font.
- **Share… (export):**
  - A **privacy preview** lists exactly what is included: tokens, layout, role names, asset files.
  - It states what is never included: entity ids, rooms, names, addresses, tokens, photos of the house. Bound photos are never exported; only bundled art with a license is.
  - Then it downloads the file.
- **Import:**
  1. Choose file.
  2. Validate (schema, size, types, sha256, min version, migrations).
  3. **Preview**: the theme on your device classes, or the template applied to a room you choose.
  4. For templates, the **binding wizard**: each role is auto-suggested from the room's entities, confirmed or changed, and optional roles may be left empty.
  5. **"What this will change"**: "Adds theme 'Calm'. Changes nothing until you apply it."
  6. Install side by side. Same-id conflicts prompt "Keep both / Replace" and never overwrite silently.
  - Every install can be uninstalled or reverted, and an installed package keeps its origin and version.
- **Safety rules:**
  - No executable content: no CSS/JS/HTML strings and no URLs that load at runtime.
  - Strings are sanitized (length caps, no control characters, rendered as text only).
  - Assets are checked by magic bytes, re-encoded server-side, fonts subset-checked.
  - The contrast and crawl invariants run against the imported theme in preview before Apply is enabled.
- **Compatibility:**
  - `kind` + `version` with server-side migrations (v1→v2 functions).
  - `min_homeframe` refuses with a clear message.
  - Unknown widgets degrade (§8.3).
  - Unknown tokens are ignored with a note.
- **Future gallery:** the format has `id`, `author`, `license`, `description`, preview images and a sha256, so a community index can list packages later. It is not built now.

## 9. Interaction design system

The admin already has primitives (`components/ui/ad.tsx`: Button, Field, Input, Select, Check, Chip, Segmented, Status, Note, Empty, Table; `styles/primitives.css`; `tokens.css`). The redesign keeps them and adds the missing pattern layer. Nothing gets a parallel implementation.

### 9.1 Page anatomy (every object page)

```
┌ header: ← Back · Object name (editable) · status word · primary action ─────────┐
│ tabs (≤6)                                                                         │
├───────────────────────────────────────────────┬───────────────────────────────────┤
│ form groups (label left on wide, top on phone)│ live preview of the device/board  │
│  - each group: title, 1-line purpose          │ (sticky on wide; top on phone)    │
│  - inherited values show their source         │ apply status under it             │
│  - Advanced ▸ (closed)                        │                                   │
└───────────────────────────────────────────────┴───────────────────────────────────┘
```

Patterns, each written once as a component:
- `ObjectPage`, `ObjectList` (filter chips, grouping, row = name + kind + status + 2 facts + chevron), `SidePanel` (wide-screen detail).
- `Wizard` (full-screen, steps, resumable).
- `EmptyState` (what + why + primary + template).
- `InheritedValue` ("From room: Kitchen board · Override").
- `EntityPicker` (the only way to choose an entity; filtered by role/domain/room; shows friendly names; ids only in tooltip).
- `DevicePreview`, `ApplyStatus`, `UndoToast`, `ConfirmDialog` (safe default).
- `StatusWord`, `Skeleton`.

### 9.2 One form grammar

- **Label:** a noun phrase, sentence case, no colon.
- **Help:** one line under the field, about the outcome ("Wakes the screen when someone walks in").
- **Error:** under its own field, saying what happened and how to fix it.
- **Inherited values:** shown grayed, with their source.
- **Required fields:** none, ideally. Defaults are sensible; where a field really is required, mark the optional ones rather than the required ones.
- **No placeholder-as-example** with real-looking ids. Placeholders only show format ("hh:mm").
- **Secrets:** write-only, with "Replace", never displayed.

### 9.3 Save model: one rule, everywhere

| Kind of change | Model | Feedback |
|---|---|---|
| A single setting on an object (toggle, select, name, slider) | **Autosave** on change (debounced 400 ms for text) | Inline "Saved" tick beside the field, then the **apply status** for affected devices; **Undo** toast for 10 s |
| Credentials and connections (HA, services, network, proxy) | **Explicit**: *Connect* / *Save*, which tests then saves in one action | The status chip on the card flips to *Connected*; errors under fields |
| Boards and themes (design work) | **Draft → Apply/Publish** with a live preview; draft autosaves | A "Draft · not on any screen yet" chip; *Publish* shows which screens will change; versions with Restore |
| Destructive / irreversible | Confirm dialog, safe default | Activity entry; Restore for 7 days where soft-deleted |

One unsaved-changes guard covers explicit forms and drafts: leaving asks, and Back works everywhere because every page, including editors, has a URL.

### 9.4 Previews and "show on device"

- **Live preview:** the board editor, theme editor, template chooser, screen page "Shows" and "Look", and the import preview all render the **real runtime** in an iframe at the device's CSS size. This reuses `ViewAs` / the panel runtime with a preview token, read-only, using live house data. A stage switcher (Day / Evening / Night / Resting) and a device switcher sit above it.
- **Identify:** the device shows a full-screen card with its name and room for 5 s (walls, tablets and TVs over their existing socket; e-ink on next refresh).
- **Preview on this device:** temporarily show a draft on one real screen for 5 minutes, then revert, for checking legibility at distance.

### 9.5 Changes reaching devices: apply status

- The server already counts directive deliveries (`delivered 1` in the event log). The plan surfaces that as an **ApplyStatus** under every save that affects devices:
  - "Applied on Kitchen panel ✓, Hall screen ✓"
  - "Office TV is off: it gets this when it's back"
  - "E-ink entryway: next refresh in 12 min · Refresh now"
- Backend: each device-affecting write returns `{affected: [ids]}`. The device acknowledges the config revision it rendered (panels already report a revision; TVs and e-ink add one). The admin subscribes to acks over one admin event stream, which replaces the 30 s polls.
- The same stream feeds the band, the Screens badge and Home, so **counts never disagree**.

### 9.6 States

Every list, page and control has: default, hover, focus-visible, active, disabled (with the reason in a tooltip), loading (skeleton rows, not "Loading…"), empty (EmptyState), error (inline with Retry), success (inline tick, then quiet). The primitives already specify most control states (`primitives.css` header). The work is making pages use them consistently.

### 9.7 Motion

The admin's motion follows the screens' motion language:
- The artifact easing.
- Transform and opacity only.
- 150–250 ms.
- Instant focus ring.
- `prefers-reduced-motion` respected (base.css already handles it).

Motion happens only on these events, each answering the user:
- Press feedback on controls (<100 ms).
- The side panel slides in, and list → detail pushes on phones.
- A saved tick fades in.
- The undo toast rises.
- The preview cross-fades between stages or devices.
- A status word changes color when a device acks.

Nothing animates on page load, nothing reveals on scroll, and nothing moves without cause.

## 10. Voice, copy and visual direction

### 10.1 Voice and tone

- **Plain, calm and specific.** The admin talks like a careful friend who set up the house: short sentences, the household's words (rooms, screens, people), never the code's.
- **Say what happens, not how it works.** "Wakes the screen when someone walks in", not "presence entity ids, comma-separated".
- **Errors:** what happened, then what to do. Never blame the user, never show exception text.
- **Success:** quiet and factual ("Saved. Kitchen panel shows it now."). No exclamation marks, no celebration copy.
- **Banned:** "seamlessly", "powerful", "effortless", "unlock", "simply", "just", emoji, and marketing adjectives.
- **One fact, one wording,** everywhere: *screen* (not panel/wall/kiosk), *board* (not dashboard/window), *Home Assistant* (not HA, except in tight chips).

### 10.2 Before / after (real current strings)

| Where | Before | After |
|---|---|---|
| Screens hint | "Every wall, tablet and TV. Each has its own revocable token; the status leads, and the rungs under a wall are what it reports itself." | "Every screen in the house and how it's doing." |
| Screens empty | "No screens yet. Add one under 'Add a screen'." | "No screens yet. Any tablet, TV, phone or spare monitor can be one. **[Add a screen]**" |
| Health on a working browser | "Never seen · agent never · CDP unknown · This panel has never reported. Check that the agent is installed and running." | "Working · checked in a moment ago" |
| Band before HA connected | "HA disconnected" | (hidden during setup) · later: "Home Assistant: not connected" |
| HA section hint | "The house itself — every entity, area and state a panel shows comes through this socket." | "Homeframe shows and controls what Home Assistant knows." |
| HA token hint | "Profile → Security → Long-lived access tokens." | Primary path: **Sign in with Home Assistant**. Fallback: "Create a long-lived token in Home Assistant: your profile → Security → Create token. **Show me how**" |
| Watch targets | "None configured. POST a list to /api/media/watch/targets to add one." | (moved to Advanced) "Start a film from a screen: set up which player each room uses. **[Add a room]**" |
| Guest access | "The server has no trusted network set (HOMEFRAME_TRUSTED_LOCAL_CIDRS), so it cannot tell…" | "Set your home network first, so Homeframe can tell a guest at home from someone on the internet. **[Set home network]**" |
| Frigate RTSP | "go2rtc RTSP username · Only if go2rtc's RTSP server asks for a password (go2rtc → rtsp → username/password in Frigate's config)." | Advanced ▸ "Camera stream sign-in (only if your camera streams ask for one)" |
| Board top band | "Scene chips ride in the band — one touch from rest, costing the board no rows." | "Scene buttons in the top bar" (help: "One tap from the resting screen.") |
| Device profiles | "A profile is a named physical screen: its pixels, its grid, how deep the priority ladder goes…" | (Advanced) "Screen sizes. Homeframe detects these; change one only if a screen looks wrong." |
| Rooms hint | "A room is a name, the board its screens show unless one picks its own, and the sensors that mean somebody is in it — so a rule can say…" | "Rooms from Home Assistant. Each room's screens show the room's board unless you pick another." |
| Delete room | "Delete room 'Garage'? Rules that target it stop matching." | "Delete Garage? Its screens move to No room and its board is kept. Rules about Garage stop working. **[Cancel] [Delete room]**" (focus on Cancel) |
| Pair done | "Hall screen is paired." + "Hall screen is paired. The screen is opening its board now." | "Hall screen is set up and showing Kitchen's board. **[Open Hall screen]** **[Identify]**" |
| Wake sensors placeholder | a real entity id from this house | Picker: "Choose motion or presence sensors in this room" |
| Night follows | "A Home Assistant entity that knows when the house is asleep. Its night states put the panel down whatever the clock says…" | "Goes dark when the house is asleep (from Household → Bedtime). **Use a different signal for this screen ›**" |
| Setup Done row | "Skipped · Set up later" (no label) | "Photos · not set up · **Add photos**" |
| Look → Clock help | "'Each device's language' is what Homeframe did before this setting existed — which is how one panel came to show 16:32 while another showed 3:17 PM." | "12-hour or 24-hour, the same on every screen." |
| Look → Trips example | a real destination from the developer's own calendar | "'Lisbon in 4 days'" (a neutral example, under the no-PII rule) |

### 10.3 Visual direction

**Operate mode.** The world lends type, palette, density and one signature move. Navigation and controls stay standard.
- **Keep the house identity:** the "Artifact" paper/ink palette and the amber signal, shared with the screens through token aliases, in Plus Jakarta Sans.
- **Fix the shell:**
  - A left **rail** on wide screens, with a slightly warmer second neutral, replaces the pill row that wraps at 8 items.
  - Content max-width with a sticky preview column.
  - Pills become real tabs, with an underline indicator, ≤6 per page.
  - Headings appear once per level: page title, then groups. No section repeating the page or tab title.
  - Ids and mono text appear only in Diagnostics.
- **Signature move: the device frame.** Every place that shows "what a screen shows" uses the same true-to-size device silhouette with the live board inside: list thumbnails, the screen page, the editors and the import preview. A stage strip under it (Day · Evening · Night · Resting) reads like the house's day.
- **Status as words with a dot**, using the screens' state colors: ok, warn, alert, idle. Red is only for something broken now.
- **Density:** comfortable on phones (44 px targets), compact tables on wide screens (34 px rows, as `Input size="sm"` already supports).

**Layout sketches**

Home (wide):
```
┌rail┐ Home
│Home│ Everything's working · 6 screens · Home Assistant connected · Backed up yesterday
│Scr │ ┌ Needs attention ───────────────────────────────────────────────┐
│Room│ │ ● Office TV offline since 9:40   Unplugged or off?     [Fix]  │
│Ppl │ └─────────────────────────────────────────────────────────────────┘
│Dsgn│ ┌ Finish setting up (3 left) ─────────────┐ ┌ Waiting to be set up ┐
│Hhld│ │ ☐ Cameras: Frigate found        [Add]   │ │ TV "Bedroom" [Add]  │
│Auto│ │ ☐ Invite Sam to their phone     [Invite]│ └─────────────────────┘
│Sett│ │ ☐ Back up your setup            [Back up]│
└────┘ └─────────────────────────────────────────┘
       Recently changed: Alex moved Hall screen to Bedroom · 2 min ago [Undo]
```

Screen page (wide):
```
← Screens   Hall screen ✎   ● Working          [Identify] [⋯]
Overview · Shows · Look · When it rests · Device · Diagnostics
┌ Room  [Bedroom ▾]                         ┐ ┌ device frame ──────────┐
│ Shows [Bedroom's board (from room) ▾]     │ │  live board            │
│ Theme [House theme: Artifact ▾]           │ │                        │
│ Rests [Screensaver: Family ▾] Night [Like │ └────────────────────────┘
│        the house ▾]                       │  Day · Evening · Night · Resting
└───────────────────────────────────────────┘  Applied ✓ 2 s ago
```

Phone: a bottom bar (Home · Screens · Rooms · People · More); list → push detail; the preview at the top of detail pages, collapsible.

### 10.4 Anti-slop and craft checklist (the build must pass it)

Items marked **[auto]** become admin crawl checks (§14).

- [auto] Buttons are verb + object ("Add screen", "Save changes", "Delete room"). Never "Submit", "OK" or "Yes" alone.
- [auto] Headings name things. Heading levels are in order, and no heading repeats its parent's text.
- [auto] No banned words (seamless, powerful, effortless, unlock, simply), no exclamation marks, no emoji.
- [auto] One fact, one wording: a glossary check flags "panel", "dashboard", "kiosk", "window" (as a noun for a board), "HA" in body copy, and "entity" outside Advanced and Diagnostics.
- [auto] Tap targets ≥ 44 px on phone widths, with ≥ 8 px gaps.
- [auto] Every control has a visible label or accessible name, and a visible focus ring. Tab order follows the DOM, with no positive tabindex.
- [auto] Nothing overflows at 320 px. No horizontal page scroll.
- [auto] Box nesting ≤ 2. One radius scale, one card style, one primary/secondary button pair, one link style (computed-style census per page).
- [auto] No placeholder that looks like data (`binary_sensor.*`, `calendar.*`, IPs, names); no lorem ipsum; no invented sample content.
- [auto] Errors render next to their field (`aria-describedby`). A success message appears only after a 2xx.
- [auto] No decorative gradients, no gradient text, no side-stripe borders.
- [auto] `prefers-reduced-motion` disables non-essential transitions. No scroll-reveal animations, and no animation on load.
- [auto] Every list has a designed empty state with an action.
- [auto] No raw ids, HTTP verbs, env-var names, JSON or stack traces outside Diagnostics and Advanced.
- [review] Every element earns its place: delete what doesn't change a decision.
- [review] Motion answers the user (press, open, save, ack). Nothing moves without cause.
- [review] It reads as one product: same patterns screen to screen, and it would not read as AI-built (§10.1 voice, §10.3 world).

## 11. Accessibility

Target: **WCAG 2.2 AA**.
- Text contrast is ≥ 4.5:1 (body), and placeholder and secondary text are ≥ 4.5:1. Today's light accent-as-text is 3.3:1 on the card (shown on Look), so accent never carries text without the deepened token.
- Focus is always visible (2 px ring, already instant).
- The skip link goes to main content.
- Landmarks: nav, main, aside for the preview.
- Status changes are announced (`role=status`, already on `Status`). The undo toast is `aria-live=polite` and keeps focus.
- Dialogs trap focus, close on Esc, and return focus.
- Wizards move focus to the step heading (already done in SetupGuide).
- Color never stands alone: status is a word plus a dot.
- Targets are ≥ 44 px on touch (24 px minimum per 2.5.8).
- No timeouts on forms.
- Reduced motion is respected.
- Drag-and-drop in the board editor has a keyboard alternative (move up and down).
- The device preview iframe has a title and is `aria-hidden` when decorative. The live "Identify" uses the device, not the page.

## 12. Priorities and effort

Effort: **S** ≤ 1 day · **M** 2–4 days · **L** 1–2 weeks · **XL** 3+ weeks (one developer, tests included).

### P0: confusing or blocking for a new user
P0-1 to P0-9 are in §0.

### P1: daily use and consistency

| # | Item | Effort |
|---|---|---|
| P1-1 | New IA: rail and bottom bar, the eight top-level areas, URL for every page (including editors), `MOVED` redirects for old hashes | L |
| P1-2 | One board editor with live device preview + URL; Window merged in; unsaved guard; Back works | XL |
| P1-3 | Room page and person page (merge People, Accounts, Where per person, kid profile) | L |
| P1-4 | Undo toasts and soft delete (screens, rooms, rules, boards, people links) + Activity in sentences | L |
| P1-5 | Admin event stream: apply acks, live counts; remove 30 s polls | M |
| P1-6 | ⌘K over every object and setting, landing on and highlighting the field | M |
| P1-7 | Automations as one list with Test and History | M |
| P1-8 | Updates in one place (server, TV app, tablet app, Pi agent) | M |
| P1-9 | Copy pass to the voice guide; glossary rename (panel/dashboard/window → screen/board) | M |
| P1-10 | Settings regrouped; Advanced folded; per-user "Show advanced settings" | M |
| P1-11 | Single EntityPicker everywhere (role/room-filtered), removing typed ids | M |
| P1-12 | Rename and Replace this device on every screen page | S |

### P2: depth and delight

| # | Item | Effort |
|---|---|---|
| P2-1 | Themes: schema, server-side derivation and contrast checks, theme editor with live preview, apply/revert | XL |
| P2-2 | Templates as `homeframe-board/v1` with roles; binding wizard; template gallery with previews | L |
| P2-3 | Share/import `.homeframe` packages with privacy preview, validation and migrations | L |
| P2-4 | Manager role and local-only accounts | M |
| P2-5 | "Preview on this device" (temporary draft on a real screen) | M |
| P2-6 | Inline "Learn more" side sheets from docs | S |
| P2-7 | Discovered-device adoption from HA (Cast/Android TV integrations) and the subnet scan, merged into "Waiting to be set up" | M |
| P2-8 | Sleep / bedroom presence UI for the existing `/api/sleep` endpoints | M |

## 13. Phased build that keeps the house working

Every phase ships behind no flag the household notices. Settings migrate forward and are never dropped. The old hash routes redirect.

| Phase | What lands | Migrations and safety |
|---|---|---|
| **A. Truth and words** (P0-1, P0-6, P0-7, P0-8, P1-9 partial) | Per-kind health verdict; shared status endpoint; empty states; dev internals behind Diagnostics/Advanced; duplicate forms removed; contradiction fixed; copy pass on the top 50 strings; house-specific examples removed | No data changes. The health verdict ships with fixtures for each kind (Pi, tablet app, Fully, browser, TV, e-ink, phone) so prod walls do not flip state. |
| **B. Object pages** (P0-3, P1-3, P1-12, P1-1 partial) | Screen page for every kind (TV page becomes its variant); room page; person page; list rows link to pages; rename/replace | Music-mode rooms → room ids (a migration with a dry-run report; unmatched rooms kept as "Music-only room" until mapped). String TV rooms → room ids. Accounts ↔ persons linked by existing `person` field. |
| **C. One add flow + setup** (P0-2, P0-4, P0-5) | Add a screen chooser + per-kind steps (reusing PairByCode, PiSetup, TabletSetup, TvSetup, Eink claim, invite); focused wizard; HA OAuth; "found in HA" services; Home checklist | Existing long-lived tokens keep working; OAuth is offered as "Switch to sign-in" on Connections. Setup progress store reused (step ids mapped). |
| **D. Save model + feedback** (P0-9, P1-4, P1-5) | Autosave/explicit/draft rules; ApplyStatus; admin event stream; Undo + soft delete; Activity | Device acks are additive (old TV/tablet apps without acks show "Sent" instead of "Applied"). |
| **E. IA and editor** (P1-1, P1-2, P1-6, P1-7, P1-8, P1-10, P1-11) | Rail/bottom bar, Design/Household/Settings regrouping, one board editor with preview, ⌘K everywhere, Automations list, Updates | Board drafts/versions untouched; Window settings move into the board record (migration writes the same fields, keeps a backup snapshot under `/data/migrations/`). |
| **F. Themes, templates, sharing** (P2-1, P2-2, P2-3, §16.4) | Theme tokens and runtime variants; the launch catalog (comps first, then built); editor; templates with roles; .homeframe import/export | The current house look is exported as theme "Artifact" (and "Bloom") on upgrade; per-TV accents and per-board themes become screen theme overrides only where they differ from the house. Today's six templates converted to files. |
| **G. Depth** (P2-4 … P2-8) | Roles, device preview on real screen, help sheets, discovery merge, sleep UI | — |
| **H. Dependencies and help** (§16.2) | Registry, `DependencyBadge`, Connections by dependency, Needs attention rows, `docs/help/` with search | Detection only reads (config entries, platforms, Frigate config); nothing is installed. Built early: from phase C on, every new page uses the badge. |
| **I. Morning brief** (§16.1) | Brief model and editor with live and spoken preview, "Run it now", one HA service and blueprint | Settings imported from the current setup; one week in shadow mode; then the HA automations are disabled, not deleted. |
| **H2. Features catalog** (§16.2) | Features area, opt-in switches, enable walk-through, gates in runtime + nav + ⌘K | Existing installs: every feature in use today is switched on by the migration (detected from what is configured), so nothing disappears on upgrade. |
| **J. Pi set-up and updates** (§16.3) | Adoption mode and pairing in the agent, the Imager image, the served install line, OTA A/B updates with health-checked rollback, OS updates with "safe to restart" | Built with phase C (one Add a screen flow). Existing Pis update to the new agent through the guide once, then over the air. |

| **K. README and docs for GitHub** (once the product is coherent) | README with screenshots (demo data), quick start, feature tour, hardware guide, FAQ, contributing | Screenshots come from the admin crawl's seeded demo house, so they stay current. |

Every phase is deployed to **a staging copy first**. The admin crawl and screen crawls must be green, and the owner does a 10-minute walkthrough before prod. A backup is taken automatically before each migration (the Backup feature already writes one file).

## 14. Automated checks and process

### 14.1 New admin crawl invariants (CI, like the UI crawls)

A Playwright crawl (in the style of `tools/uiqa` / `e2e/admin-*.mjs`) runs against a **seeded fresh instance plus the mock HA**, exactly as this audit did. It visits every route at 1440, 768, 390 and 320 px, in light and dark, with these checks:

1. Every route renders without console errors or failed requests (other than expected 401s before sign-in).
2. No horizontal overflow at any width. Nothing is clipped at 320 px.
3. Each item marked [auto] in §10.4 holds: verb-object buttons, banned words, glossary, target sizes, accessible names, heading order, no repeated heading text, nesting depth, radius and button census, no data-like placeholders, no ids/JSON/HTTP verbs/env names outside Diagnostics and Advanced.
4. axe-core: no serious or critical violations. Contrast checks run on computed colors, in both themes.
5. Every list route in its empty state has an EmptyState with one primary button.
6. **One place per setting.** A registry (`admin/settings-registry.ts`) lists every setting key with its one owning route. The crawl fails if a form field's `name` for that key appears on another route, which catches duplicates as they are added.
7. **Counts agree.** The band, badge, Home and Screens list report the same totals within one event tick.
8. **Health truth.** Fixture devices of every kind in every state yield the expected status word. A browser screen that checked in must never be "Needs attention".
9. **Flows end to end:**
   - first run → HA (mock, token path and OAuth stub) → rooms → people → add screen by code (headless `/pair` page) → Identify → screen page shows *Working*;
   - rename, move room (apply status shows), undo;
   - delete with undo;
   - board edit → publish → screen receives the revision;
   - Back/forward returns to the previous page from every editor.
10. **Save model:** autosave fields show "Saved" only after a 2xx. Explicit forms block navigation when dirty. A failed save keeps the input and shows the error under its field.
11. **Themes:** every theme × device class (wall, tablet, phone, TV, e-ink) × stage (day, evening, night, resting) passes the screens' existing crawl invariants and the contrast thresholds in §8.2.
12. **Sharing:**
    - export → import round-trip equality (canonical JSON);
    - a PII-strip test: a board bound in a seeded house exports with no entity id, room, name, URL or token matching the seed's deny-list (reusing `scripts/check-private.sh`'s word list mechanism);
    - malicious files: oversize, zip bomb, path traversal, wrong magic bytes, CSS/JS strings, unknown kinds, future versions, schema violations — each refused with a sentence;
    - migrations v1→vN are idempotent.
13. **Performance:** an admin page's interactive time is < 1 s on the staging box. Preview iframes load lazily.

These checks run in the existing CI (`ci.sh`) as an `admin-crawl` stage. Per the house testing rules, only the targeted stage runs on admin-only changes.

### 14.2 Process for the build

- **Plan each phase:** `superpowers:brainstorming` → `superpowers:writing-plans`. Write each page's build spec (tokens, states, interactions, breakpoints, motion) with `design:design-handoff`.
- **Build:** `superpowers:test-driven-development` (crawl invariant or unit test first); `superpowers:subagent-driven-development` for independent pages, at most 4 agents on the server; `frontend-design` and `impeccable` (operate, layout, typeset, clarify, harden, polish, animate, craft-floor) per page.
- **Review:** `superpowers:requesting-code-review` / `code-review`, `simplify`, `design:design-critique` on screenshots, `design:accessibility-review`, `design:ux-copy` on all new strings.
- **Done means:** `superpowers:verification-before-completion`. The crawl is green, screenshots are attached, the staging walkthrough is recorded, and DESIGN.md is updated (`impeccable document`).

## 15. Decisions (2026-11-29)

The owner approved the plan and settled the open questions:

1. **Home Assistant sign-in:** "Sign in with Home Assistant" (OAuth) is the default. The long-lived token stays as the fallback, under "Use a long-lived token instead".
2. **Roles:** the Manager role comes later (it stays in P2-4). For now there are Admin and Member.
3. **Household** stays a top-level area.
4. **Starter boards** are made only when a screen goes into a room, never for every room at setup.
5. **Soft-delete retention:** screens, rooms and rules are kept for 7 days; themes and boards for 30 days.
6. **Package extension:** `.homeframe`. No schema URL host is reserved yet.

## 16. Additions (2026-11-29)

Three features were added to the plan after approval. Each is designed below and placed in §13's phases.

### 16.1 The morning brief, one model for screens and voice

**Today there are three briefs that do not know about each other.**
- **Homeframe's data brief** (`brief/assemble.py`, `brief/service.py`, `GET /api/brief/here`): weather, events, leave-by, sleep, notes. Walls show it in their own window (05:00–10:00, `window-day.js`), TVs on the `show_morning` command, phones always. The only per-person settings are travel time, sleep sensor, "everywhere" and own calendars (`PersonBrief.tsx`).
- **An automatic spoken brief in Home Assistant** (a voice package): one on/off toggle per person; triggered by leaving the bedroom, a watch going on its charger, or a sleep sensor going to awake; gated by 05:00–11:00, home, workday, not on vacation or guest mode, once a day. It asks the conversation agent for 2–3 sentences, picks the speaking room from presence, speaks with an override of quiet hours, and then offers the car pre-heat.
- **A "good morning" voice command** in Home Assistant: a fixed template (weather, rain, open doors, car battery, bins, work day and leave-by, a sports match, events, commutes, reminders), spoken on the satellite that heard it and pushed to phones. It also marks the automatic brief as done.
- A bedroom TV automation turns the TV on and sends `show_morning` (200 minutes) at 06:00 on workdays or at the first shower, and a second one turns it off.

The same facts are computed three times (Homeframe, the prompt, the template), the morning window is set in four places (05:00–10:00 twice, 05:00–11:00, 06:00–11:00), leave-by and calendars in four, the on/off switch only in Home Assistant, and the vacation and guest guards only in Home Assistant.

**The model: a Brief is a Homeframe object, and Home Assistant only triggers it.**

```
Brief "Weekday mornings"
  for:        Alex, Sam                     (or "whoever is up")
  says:       [weather] [first events] [leave by] [open doors] [car] [bins] [reminders] [sleep]   (order, on/off each)
  speaks:     on | off, voice: short (2–3 sentences, written by the assistant) | full (the fixed template)
  when:       05:00–11:00, workdays (from the calendar or a "works today" signal), once a day
              starts on: leaving the bedroom · watch or phone off the charger · sleep sensor says awake · first motion in a room · a time
              never when: away, vacation, guests, asleep
  where:      screens in the room the person is in (wall, tablet, TV: TV turns on, stays 120 min)
              speakers: the room the person is in, else a default speaker
              phones: a notification
```

- Sections are a whitelist, each with an "is there anything to say" rule: rain only at ≥40 %, car only when its battery is low and it is unplugged, open doors only when one is open. That keeps the brief short.
- The spoken text and the screen come from **one assembled brief** (`brief/assemble.py`, extended with doors, car, bins and reminders). The "short" voice gives the assembled facts to the conversation agent with a fixed instruction; "full" uses a server-side template. Both are previewed.
- **Admin:** Household → Morning brief.
  - A list of briefs, each with its people and when.
  - The editor has the four groups above. The right column shows the device-frame preview of the brief on the chosen screen (the wall face, the TV morning screen or the phone) and, under it, **the words it would say now**, for real, with the house's data.
  - "Run it now on Kitchen screen" (and on a speaker) tests it.
  - Its dependencies show as badges (§16.2): sleep sensor, travel-time sensor, calendars, car, speakers.
- **Home Assistant's part shrinks to one call.** The Homeframe integration exposes `homeframe.morning_brief` (person, room) and the trigger sensors. The voice "good morning" intent calls the same service with `speak_here`. The integration's automation blueprint replaces the three YAML automations.
- **Migration, with no change in behavior:**
  1. Import the current settings into one Brief per person: the toggles, the 05:00–11:00 window, the workday rule, the triggers, the speaking-room rule, the bedroom TV's 06:00 workday start and its 200-minute stay, and the off rules.
  2. Run it in **shadow mode** for a week. Homeframe decides and logs "would brief Alex in the kitchen at 06:42" while Home Assistant keeps speaking. Compare the two logs.
  3. When they match, switch: Homeframe speaks, and the YAML automations are disabled (not deleted; deleting HA config needs the owner's OK).
  - The car pre-heat offer becomes a Brief "afterwards" action, or stays in Home Assistant, triggered by a `homeframe_brief_done` event.

### 16.2 Dependencies and help

**Today nothing knows which features need what.** Each directly connected service keeps its own record with a `verified` flag set only when somebody pressed Save (Frigate, Overseerr, Music Assistant, Mealie, MQTT, Immich; Plex's lives in Seasons). Only Home Assistant, Immich and MQTT are checked live. Dependencies that come through Home Assistant (Music Assistant's players, Bermuda, mmWave and bed sensors, the car, Frigate face recognition) are never checked at all, and when one is missing the feature is usually **silent**: no greetings, no room placement, no camera rule firing, an empty forecast.

**One registry**, the single source of truth for the admin, the status endpoint and feature gates. Its data (features, tiers, dependencies, detect methods, schema) is `backend/homeframe/features/registry.yaml` with `docs/FEATURES.md`, `docs/help/*.md` and `docs/INSTALL-PATHS.md`, written on its own branch (`feature-deps`). This plan builds the **consumer**: the loader and detectors' runtime, the status, the gates and the admin UI, against that schema, without a second copy of the data.

```
Dependency  id, name, help article, how to detect it, how to check it is working
Feature     id, name, needs: [dependency ids] (all required) and wants: [...] (optional, improves it)

state per dependency:  missing · found, not set up · set up, not working (with the reason) · working
state per feature:     ready · limited (a "wants" is missing: says what it loses) · unavailable (a "needs" is missing)
```

- **Detection** reuses what exists and adds what is missing:
  - The service records (configured, then a live check on a slow timer, not on page load). Plex moves into Connections.
  - Home Assistant's **config entries and entity platforms** (`EntityInfo.platform` is already synced): `music_assistant`, `frigate`, `bermuda`, the car platforms in `VEHICLE_PLATFORMS`, `assist_satellite` entities, `remote.*` for TV power, and Homeframe's own integration. This also gives "Found in Home Assistant: Music Assistant · Add" (§7.1) for free.
  - **Frigate face recognition:** Frigate's config reports whether face recognition is on, and its faces endpoint lists enrolled names. "Working" means at least one enrolled face is matched to a person.
  - **Sensors by role:** room presence is "working" when at least one person has an area sensor, sleep when a room has a bed or mmWave sensor.
- **Features declared once**, for example:

  | Feature | Needs | Wants |
  |---|---|---|
  | Cameras on screens | Frigate | go2rtc streams |
  | Who's at the door | Frigate, MQTT events | Face recognition (skip known faces), LLM Vision |
  | Greeting by name | Frigate face recognition | |
  | Whole-house music | Music Assistant | Sonos grouping |
  | Seasons on the TV | Plex | Overseerr (requests) |
  | Room presence | Bermuda or phone/watch area sensors | mmWave sensors |
  | Sleep detection | bed or mmWave sensor in the bedroom | Frigate (left the room) |
  | Car on the brief | a car integration | |
  | Morning brief | Home Assistant | calendars, travel-time sensor, car, speakers |
  | Photos (resting screens, photo frames, memories) | none | Immich (your own photos) |

- **The admin uses it everywhere, with one component** (`DependencyBadge`):
  - On each feature's page and in its settings: "Needs Frigate face recognition: enroll faces in Frigate, then come back. **How face recognition works**". An unavailable feature's controls are disabled with that sentence, never an error and never silent.
  - **Settings → Connections** lists every dependency with its state and the features it unlocks ("Music Assistant · working · used by Whole-house music, TV music card").
  - **Home → Needs attention** gets a row when a dependency that a feature in use relies on breaks: "Who's at the door has stopped: Frigate is not answering. **Fix**".
  - The status endpoint carries the dependency states, so Home and the band read them from the same place as the screens.
- **Help articles** live in the repo as `docs/help/*.md`: short, task-focused, in the §10.1 voice, no PII. The admin renders them in a side sheet with search, and every badge links to its article. The first set:
  - "What Music Assistant adds and how to connect it"
  - "Using Frigate with Homeframe"
  - "Face recognition: what it does and where to set it up"
  - "Room presence with Bermuda and Bluetooth proxies"
  - "Sleep and occupancy sensors"
  - "Plex and Seasons"
  - "Connecting Home Assistant"
  - "Show your photos with Immich"

- **Photos without Immich:** photo features still work, with a bundled set of sample photos.
  - The set is royalty-free (CC0 or an Unsplash-style license), with a license record per file in the repo (`frontend/runtime/sample-photos/LICENSES.json`: source, author, license, URL).
  - The photos are calm neutral landscapes and textures, a few per theme. They show no people and no brands, and the whole set is a few MB at most.
  - They are labeled "Sample photos. Connect Immich to show your own." wherever they appear in the admin, and the label links to the help article.

  The articles explain and link. Homeframe does not install or configure Frigate or Music Assistant, and does not train faces.
- **Tests:** every feature in the registry, with each of its needs missing, renders its explanation and help link, not an error (a parametrized backend test over the registry plus an admin crawl gate on a house with nothing connected).

**Features are opt-in. Only the core is required.** Homeframe is for a large install base of non-technical households: rich, but nothing beyond the core switched on until somebody asks for it.
- **Features** becomes a top-level area (rail: after Household; on phones under More). It is a catalog of every feature, each with:
  - its tier: Core (always on), Recommended (offered in Finish setting up) or Optional;
  - an on/off switch;
  - **What you need**: each dependency's state (missing, not set up, working) with its plain sentence and help link.
- **Turning a feature on walks through only its dependencies**, using the same connection forms as Settings → Connections, embedded. It finishes on "Whole-house music is on. Try it: Music on the Kitchen screen".
- **Turning a feature off removes it cleanly** from the screens and the admin: no dead tiles, menu items or nav entries. Boards keep their tile definitions and hide them, so turning the feature back on restores them. The same gate serves the runtime, the admin nav and ⌘K.
- **Home → Finish setting up** lists the Recommended features that are not on yet.

### 16.3 Raspberry Pi screens: setting up and updating from the admin

**Today:** one guided path. The user flashes Pi OS with Raspberry Pi Imager (hostname, user, password, Wi-Fi, SSH on), then the admin finds the Pi (mDNS, then the bare name, then port 22), signs in once with the password (never stored), installs the server's own key, adds passwordless sudo if needed, checks the hardware, and runs the agent's installer over SSH with progress. Pi model sets the performance tier (Pi 5 high, Pi 4 standard, Pi 3/Zero 2 low). What is missing:
- no update path: updating the agent or kiosk is a full reinstall, and stale agents are only logged;
- no OS updates at all;
- no health-checked rollback;
- the agent cannot pair by code, and nothing advertises `_homeframe-screen._tcp`, so a fresh Pi is found only as "a computer with SSH";
- the installer's advertised `curl …/agent/install.sh | sudo bash` has no route serving it;
- unsupported hardware and OS (32-bit, old releases) are not checked at all.

**The one path** (it replaces the guide's steps, the manual install, the dead one-liner and the hand-run scripts; the agent and `install.sh` stay the installer):

1. **Flash** with Raspberry Pi Imager. This step cannot be avoided. The help article shows each Imager screen: choose the device, choose **Homeframe** under "Other specific-purpose OS" (an Imager repository entry pointing at a Homeframe Pi OS Lite image with the agent pre-installed), and in OS customization set Wi-Fi and the hostname. No SSH or password is needed on this path.
2. **Boot** it beside the screen. The agent starts in **adoption mode**: it advertises `_homeframe-screen._tcp` with its model and a pairing code, and draws that code on the screen ("Set up this screen: K7P 4QX").
3. **Adopt** in the admin: it appears under **Waiting to be set up** ("Raspberry Pi 5 in the hall, showing code K7P 4QX"). Adopt checks the code shown on the screen (the same pairing-code security as today, so a neighbor's Pi cannot be claimed), then name → room → board. The token is delivered over the pairing channel, never typed.
   - Without Wi-Fi in Imager, the image's first boot starts a captive "Homeframe-setup" hotspot for choosing the network. This is the one extra step that cannot be avoided.

**Fallback for a Pi that already runs Pi OS:**
- **Copy and paste:** Add a screen → Raspberry Pi → "It already has Raspberry Pi OS" shows one line, `curl -fsSL http://<server>/agent/install.sh | sudo bash -s -- --pair`. It is served by the user's own server, signed with the server's key and checked by a small bootstrap. After installing, the Pi shows a pairing code and goes through step 3.
- **Or adopt over SSH**, as today: host and password once, the server's key installed, the password never stored. "How to turn on SSH" and "How to find the Pi's address" help articles are linked from the form.

**Updates from the admin** (Settings → System → Updates, and on each screen's Device tab):
- **Agent and kiosk config, over the air.** The server ships the agent version it expects. Each Pi downloads it from the server and installs it side by side (A/B directories), then restarts. A health check must pass (agent reporting, browser attached, page painting) within 3 minutes, or it rolls back automatically and the admin says "Kept 0.3.2: the new version did not start". Staged: one screen first, then the rest; "Update all screens" does the staging itself.
- **OS packages:** offered as "System updates available (14)" with a schedule (default: nightly at 03:30). Before restarting, the Pi checks it is **safe to restart now**: the screen is resting or asleep, nobody touched it in 10 minutes, and no alarm or call is due. If not, it waits.
- Versions are visible on each screen's Device tab and in one Updates table (server, TV app, tablet app, Pi agent), as P1-8 already plans.

**Hardware and OS:** the probe's facts become an explicit support table with plain answers, never a failure:
- "Raspberry Pi 3B: works in the light tier (no live camera video, simpler motion)."
- "32-bit Raspberry Pi OS: not supported. Reflash with the 64-bit image."
- "Pi OS Bullseye: too old. Reflash with the current release."

The dependency registry (§16.2) shows these on the screen's page.

### 16.4 Themes are whole visual worlds (expands §8)

A theme is a whole visual world for the **screens** (walls, tablets, TVs, phones, e-ink), not a palette swap. It stays declarative and safe: packages carry no CSS or JavaScript. It is made of:

- **Tokens:**
  - a palette per stage (day, evening, night, resting);
  - a type pairing and scale;
  - density and radius.
- **Structural choices from closed sets of variants**, each implemented **once** in the runtime and composed by themes, so a new theme needs no code:

  | Axis | Variants |
  |---|---|
  | Tile and card chrome | flat, outlined, raised, glass, paper, borderless |
  | Surface and background | solid, gradient field, texture, photo-led, ambient art |
  | Iconography | line, filled, duotone; light, regular or bold weight |
  | Clock and header face | several designs (numeric, editorial, analog, instrument, minimal) |
  | Data-viz style | bars, rings, sparklines off/on, numeric-first |
  | Status and accent language | dot, pill, underline, color-field |
  | Motion personality | calm, snappy, minimal (all within the Pi budgets) |
  | Night and resting faces | dimmed board, clock-only, photo, ambient art |
  | Layout preset | grid rhythm, hero vs dense, tile size ratios |
  | Device-class adaptation | TV 10-foot, e-ink mono, phone |

- **Low-tier fallbacks are automatic.** A Pi 3B gets glass → solid, texture → solid, photo-led → solid with photo on rest only, and motion → minimal. A theme never has to say so.
- **The launch catalog** has 10–12 genuinely distinct worlds, each with its own signature move, and each legible at wall distance. Each is authored with impeccable (new-work-world, Operate mode: a world lends type, palette, density and one signature move), frontend-design and design:design-system:
  - **Artifact:** today's paper and amber.
  - **Bloom:** today's plum and rose.
  - **Paper:** calm and editorial.
  - **Cinema:** dark and TV-first.
  - **Clear:** high contrast and accessible.
  - **Mono:** minimal monochrome, e-ink-friendly.
  - **Linen:** warm Scandinavian wood and linen.
  - **Playroom:** playful, for family and kids.
  - **Seasons:** nature, shifting with the year.
  - **Instrument:** retro analog.
  - **Night Hotel:** luxe, at night.
- **Gates:** every theme × device class (wall day/evening/night/resting, tablet, TV, phone, e-ink) passes:
  - the screens' crawl invariants;
  - AA contrast;
  - the glass-fidelity rules;
  - the Pi performance budgets.
- **Comps come first:** each theme on a wall, a TV and a phone, for the owner to approve before any are built.
- **Admin:** the gallery shows each theme in device frames with the house's real data and live stage switching. A theme applies to the house, a room or a screen. Revert is one click.
- **Shipped themes are finished and read-only.** Customizing one (colors, type, and wording where a theme has any) forks it: "Artifact (custom)", with "Revert to original" and "Compare with original". An update to the shipped theme never overwrites a fork, and it says when the original changed.
- **Themes theme everything on the screens**, not only boards:
  - music mode (stage, queue, controls, how now-playing art is treated);
  - every widget and tile type;
  - alerts, chips and banners;
  - camera pop-ups;
  - sheets and overlays (House menu, rooms, light and speaker sliders);
  - the keyboard;
  - intercom and call screens;
  - the morning brief;
  - night, resting and screensaver faces, and clock faces;
  - phone layouts and e-ink;
  - the TV app: its Compose theme maps the same tokens and variants, served to the TV with its config.

  An audit lists every hard-coded color, font, radius or shadow outside the token and variant system, and each one is routed through it.
- **The crawl enforces it:** each screen surface renders under two contrasting themes, and the check fails on any element whose computed color, font or radius does not change where its token says it should (an "un-themed surface"), with a small reviewed allowlist (ink over camera frames, `--hd-on-media`).
- **Coordination:** the variants live in the runtime. The screens' transition work owns `core/layer.js`, `core/glass.js` and the screens' motion tokens, so the variant layer is built beside them, not inside them, and is reviewed with that work.
