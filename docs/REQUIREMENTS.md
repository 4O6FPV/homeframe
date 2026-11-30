> Historical design record: when this was written the project was called **hadash**; it is now **Homeframe**. Names below are left as they were.

# Dashboard System — Requirements & Acceptance Criteria

The original requirements list. Every requirement has a stable ID and a
**pass/fail acceptance criterion** that is objectively verifiable (by an
automated test where possible). "MUST" = release-blocking; "SHOULD" =
expected; "MAY" = optional/backlog. Test names and comments that cite an ID
(`FR-…`, `NFR-…`) point here.

Legend — **Priority**: P0 (MVP/blocking), P1 (needed for parity), P2 (flourish).

---

## A. Home Assistant integration

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-HA-1 | P0 | MUST connect to HA via URL + long-lived token, stored **encrypted server-side**. | Given a valid URL+token, "Test connection" returns success and the token is never present in any browser payload (verified by inspecting network traffic). Invalid token → clear error, no crash. |
| FR-HA-2 | P0 | MUST maintain **one** upstream HA WebSocket shared across all panels, with auto-reconnect + backoff. | Kill and restore HA; backend reconnects within 30s without restart; with N panels connected, exactly one upstream HA WS exists (verified via HA connection count / logs). |
| FR-HA-3 | P0 | MUST stream live state via `subscribeEntities` and update only affected widgets. | Change a light in HA; the bound widget updates < 500ms; widgets for unrelated entities do not re-render (instrumented). |
| FR-HA-4 | P0 | MUST call HA services (`call_service`) with optimistic UI + reconcile. | Tap toggle → UI flips immediately; if the service fails, UI reverts and shows an error toast. |
| FR-HA-5 | P0 | MUST sync entity, device, and **area** registries. | Entity picker shows friendly names, units, `device_class` icons, and area membership for every registry entity (a few thousand in a typical home). |
| FR-HA-6 | P0 | MUST subscribe **only** to entities present on the loaded dashboard. | A dashboard with 12 entities results in a subscription of exactly those 12 (instrumented), not all entities. |
| FR-HA-7 | P1 | SHOULD support server-side `render_template`. | A template widget renders `{{ states('sensor.x') }}` correctly and re-renders on change; output is sanitized (see FR-SEC-6). |
| FR-HA-8 | P1 | SHOULD auto-discover the HA instance via mDNS with manual fallback. | On a network with HA, discovery pre-fills the URL; manual entry always available. |
| FR-HA-9 | P0 | MUST handle unavailable/unknown/renamed/removed entities gracefully. | Entity set to `unavailable` → widget shows an unavailable state, not a crash/blank; removed entity → broken-widget placeholder + surfaced in "validate dashboard". |

## B. Widgets

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-W-1 | P0 | Every widget MUST implement the §5.3 contract and render identically in runtime and builder-preview. | Contract conformance test passes for each widget; visual snapshot of a widget matches between modes. |
| FR-W-2 | P0 | Tier-1 widgets MUST exist: Toggle, Light (incl. drag-to-dim + color/temp), Sensor, Button, Cover (drag position), Thermostat, Media, Camera. | Each controls its real HA entity end-to-end against a mock HA; drag-to-dim sets brightness with debounce (no service spam — ≤1 call/150ms). |
| FR-W-3 | P0 | **Generic fallback widget** MUST render any entity of any domain with state + `more-info`. | For a randomly chosen entity of each domain present in HA, the fallback renders name+state and opens more-info. No domain is unrenderable. |
| FR-W-4 | P0 | **Rich more-info dialog** MUST show history, attributes, and logbook, with domain controls. | Opening more-info on a light shows brightness/color controls, an attribute list, a history graph, and recent logbook entries. |
| FR-W-5 | P1 | Actions MUST support tap/hold/double-tap → toggle / more-info / call-service / navigate / url / none, with optional confirmation. | Each action type fires the correct behavior; a `confirm` action shows a dialog and only proceeds on confirm. |
| FR-W-6 | P1 | Conditional visibility MUST hide/show a widget by entity state. | Widget with "visible when `X=on`" appears/disappears as X changes. |
| FR-W-7 | P1 | Rich **Calendar** widget MUST show agenda/day/week/month across multiple calendars. | Renders events from ≥2 `calendar.*` entities, color-coded, all-day handled, tap→detail. |
| FR-W-8 | P1 | **To-do/Shopping** widget MUST list, check/uncheck, and add items. | Checking an item calls `todo.update_item`; adding calls `todo.add_item`; reflected in HA. |
| FR-W-9 | P1 | **Traffic/commute** widget MUST render HA travel-time sensors. | Given a `*_travel_time` sensor, shows duration + delta; absent integration → graceful "not configured". |
| FR-W-10 | P1 | **Weather** widget MUST show current + hourly + daily from `weather.*`. | Uses `weather.get_forecasts`; renders current + forecast; updates on change. |
| FR-W-11 | P1 | **Picture-elements/floorplan** widget MUST place tappable/state overlays on an image. | Overlays are absolutely positioned in its editor; each overlay reflects state and fires its action. |
| FR-W-12 | P1 | **Auto-populating** widget MUST render a live-filtered entity list. | "lights on" list updates as lights change; filters by domain/area/device_class/state. |
| FR-W-13 | P1 | Additional widgets: Binary chip, Slider, Select, Gauge, History graph, Map, Logbook, Lock, Fan, Vacuum, Timer, Datetime, Text, Media browser. | Each renders and controls (where applicable) its domain against mock HA. |
| FR-W-14 | P2 | Statistics graph (long-term). | (Backlog) renders long-term statistics; not release-blocking. |
| FR-W-15 | P0 | System widgets MUST exist: Header/Title, Divider, Spacer, Text/Markdown, Clock/Date, Image, Group, Tab/Page, iFrame, Navigation. | Each places and renders; iFrame `src` is allowlisted (FR-SEC-6). |
| FR-W-16 | P1 | **Widget SDK/plugin API** MUST allow adding a widget without modifying core. | A sample third-party widget dropped into the plugins dir appears in the palette and works. |

## C. Layout, device profiles, builder

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-B-1 | P0 | Builder MUST provide grid drag/drop/resize/snap (Gridstack) with move, resize, multi-select, copy/paste, undo/redo, z-order. | Each operation works and serializes to dashboard JSON; undo reverts the last op. |
| FR-B-2 | P0 | Device profiles MUST define width/height/orientation/scale/grid/safe-area; ship presets (Pi 15" 1080p, 5" 800×480, 35" 4K, iPhone, iPad) + custom. | Selecting a profile resizes the canvas to exact pixels. |
| FR-B-3 | P0 | Builder MUST provide **1:1 preview** identical to on-device render. | A published dashboard rendered on a real panel matches the preview pixel-for-pixel (visual diff within tolerance) for the same profile. |
| FR-B-4 | P0 | Per-widget config form MUST be generated from `configSchema`, incl. an entity picker with search + filter by domain/area/device across the whole registry (a few thousand entities). | Picking an entity in the form updates the preview live; search returns correct matches < 300ms. |
| FR-B-5 | P0 | Dashboards MUST persist as versioned JSON with `schema_version`; import/export supported. | Save writes JSON; export→import round-trips identically; a v(n-1) file loads via migration. |
| FR-B-6 | P0 | **Draft/publish** workflow with version history + rollback. | Editing a draft does not change what panels show until Publish; rollback restores a prior version. |
| FR-B-7 | P1 | Per-dashboard **backgrounds** (solid/gradient/image/camera + blur/dim + night variant). | Each background type renders on device; night variant applies on schedule. |
| FR-B-8 | P1 | **Area auto-generation** of a starter dashboard. | "Generate from Kitchen area" produces a dashboard populated with Kitchen entities. |
| FR-B-9 | P2 | Lovelace import helper. | (Flourish) importing a bubble YAML produces a non-empty starter dashboard. |
| FR-B-10 | P1 | Cost telemetry + dashboard validation in builder. | Editor shows a "weight" (widget + stream count) and flags dead-entity references before publish. |

## D. Reactive / contextual engine

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-R-1 | P1 | Context rules MUST switch a panel's dashboard/page on entity/presence/time triggers. | Rule "bedroom→`bedroom-sam` when `person.sam=home`" switches the panel within 1s of the state change; reverts when away. |
| FR-R-2 | P1 | Widget/overlay reactions MUST pop up a widget (e.g. camera) on a trigger, with tap/timeout dismissal, or optionally show a button instead. | Motion → camera popup appears on the target panel, auto-dismisses after the configured duration and on tap; "button mode" shows a button instead of auto-popup. |
| FR-R-3 | P1 | `scope: occupied-room` MUST resolve the event to the correct panel via room + occupancy. | With two rooms occupied, the popup appears only on the occupied room's panel(s). |
| FR-R-4 | P1 | Rules MUST honor priority, cooldown, and **quiet hours** (with per-rule override). | A motion popup is suppressed during quiet hours; a doorbell popup (override) is not; rapid triggers respect cooldown (no flapping). |
| FR-R-5 | P0 | An overlay/context switch MUST NEVER trap the panel; dismissal and screensaver/backlight always win. | Adversarial: fire 100 overlapping overlays; the panel remains interactive and the screensaver still engages. |
| FR-R-6 | P0 | If the backend is unreachable, the panel MUST fall back to its assigned default dashboard. | Kill backend; panel shows cached default within its offline window; recovers on reconnect. |
| FR-R-7 | P1 | Rules MUST be authored in the admin (trigger/condition/action builder) and persisted. | A rule created in the UI persists, exports, and reloads. |

## E. Panel / screen control (Pi agent)

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-P-1 | P0 | Each panel MUST expose, via MQTT discovery, `switch.<panel>_screen`, `number.<panel>_brightness`, `switch.<panel>_screensaver`, `binary_sensor.<panel>_touch`. | Entities appear in HA and control the real backlight/brightness; a tap fires the touch entity. |
| FR-P-2 | P0 | `switch.<panel>_screen` off MUST cut the **actual backlight** (true black, low power), and tap MUST wake it. | Measured: panel backlight off (not a black div); a touch turns it back on < 500ms. |
| FR-P-3 | P0 | Bedroom night blackout MUST be drivable by the home's own HA automations (e.g. a `sleep_state` helper + sun) against `switch.bedroom_screen`. | At night per those automations, the bedroom panel goes truly dark and wakes on tap; no wallpanel involved. |
| FR-P-4 | P0 | Panel MUST boot to its room URL via Chromium kiosk (Pi OS Lite), no keyboard/mouse, GPU-accelerated. | Power-cycle → panel returns to its dashboard unattended. |
| FR-P-5 | P1 | Kiosk **watchdog** MUST auto-recover a crashed/hung browser or dead WS. | Kill Chromium / sever WS; it relaunches/reconnects automatically. |
| FR-P-6 | P1 | Panel registry MUST track assignment + heartbeat + remote reassignment. | Admin shows each panel online/offline and can reassign its dashboard without touching the Pi. |

## F. Security

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| FR-SEC-1 | P0 | Admin MUST require authentication (hashed pw, sessions, CSRF on mutations). | Unauthenticated access to `/admin` and mutating APIs is denied; CSRF token enforced. |
| FR-SEC-2 | P0 | Runtime MUST require a valid **per-panel device token** or admin session. | Hitting `/dashboards/kitchen` without a token/session is denied; tokens are per-panel and revocable. |
| FR-SEC-3 | P0 | HA/Frigate/MQTT credentials MUST stay server-side, encrypted, never in browser payloads or dashboard JSON. | Automated scan of all client payloads + stored dashboards finds no secrets. |
| FR-SEC-4 | P0 | TLS MUST be supported (reverse proxy or self-signed). | Panels can load over HTTPS. |
| FR-SEC-5 | P1 | Sensitive actions (unlock/garage/alarm) MUST support confirmation + optional server-verified PIN. | Action without correct PIN is refused server-side. |
| FR-SEC-6 | P0 | All HA-sourced strings, markdown, and template output MUST be sanitized/escaped; iframe `src` allowlisted; media/camera URLs validated. | XSS payload injected via a template/attribute/friendly-name does **not** execute (automated XSS test). |
| FR-SEC-7 | P1 | Auth + service-call endpoints MUST be rate-limited; admin changes + service calls audit-logged. | Exceeding the limit returns 429; audit log records who/what/when. |

## G. Non-functional requirements

| ID | Priority | Requirement | Pass/Fail acceptance criterion |
|---|---|---|---|
| NFR-1 | P0 | Runtime MUST run smoothly on a Pi 5 (and degrade gracefully on weaker devices). | On a Pi 5, a representative dashboard (20 widgets + 1 camera) holds ≥30 FPS on interaction and idles < ~350 MB browser RSS. |
| NFR-2 | P0 | Runtime JS payload budget. | Runtime bundle (excl. camera streams) ≤ a defined budget (target ≤ 300 KB gzip); builder assets are **not** shipped to runtime. |
| NFR-3 | P0 | Cameras MUST prefer hardware-decoded WebRTC/MSE (go2rtc); MJPEG only as fallback; concurrent streams capped; off-screen/screensaver streams paused. | With cameras present, CPU stays within budget on a Pi 5; scrolling a camera off-screen stops its stream. |
| NFR-4 | P0 | State-change to on-screen update latency < 500 ms (LAN). | Measured across Tier-1 widgets. |
| NFR-5 | P0 | Offline-first: panel boots to cached dashboard when server/HA is briefly down. | Documented offline window; panel recovers automatically. |
| NFR-6 | P0 | Data schema changes MUST be backward-compatible via migrations. | A prior-version dashboard/profile loads without manual edits. |
| NFR-7 | P1 | Backend MUST scale to the home's panel count without per-panel HA connections. | Load test with 10 simulated panels: one HA WS, stable memory, no dropped updates. |
| NFR-8 | P1 | Deploy via Docker/compose with volumes, env config, first-run setup wizard, `/healthz`, structured logs. | `docker compose up` yields a working system from a clean host; wizard completes setup. |
| NFR-9 | P1 | Light/dark + per-room/per-time theming; touch targets ≥ 44–64px; WCAG AA contrast; optional large-text. | Theme toggles; a11y audit (axe) passes AA on core screens. |
| NFR-10 | P1 | Backups: export/import of all dashboards/profiles/rules. | Full export restores on a fresh instance. |

---

## Explicitly out of scope (v1)

- Multi-home / multi-tenant / cloud sync.
- Replacing HA automations (HA remains the logic/source of truth).
- Native mobile app (runtime is web; phones open a URL).
- Energy dashboard and long-term statistics graphs (backlog, P2).
- ~~Per-HA-user dashboards (we do per-panel; per-user is a later nice-to-have).~~
  Done as #75: viewer accounts linked to `person.*` entities, per-dashboard
  presence rules resolved server-side, and a trusted-LAN guest fallback.
