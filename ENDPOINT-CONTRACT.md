# What may live on an endpoint

The rule, in the user's words:

> "The vast majority of our config should be done in the server side. We really
> want to have the endpoints be fairly agnostic. What we do want to do is
> configure endpoints to best support the most functionality and skills, but we
> have tiers right — so a Pi 5 can do everything, a Pi 3 maybe can do most. We do
> some automatic tweaks on device. But we don't want to make a change and then
> run around and update every endpoint."

So an endpoint holds **only what it cannot be told**, and everything else is
served. The test is a single question: *if I change this, do I have to touch a
device?* If yes, and the change is not about that device's hardware, it is in the
wrong place.

## The three categories

**1. Bootstrap — must be local.** Without it the machine cannot ask the server
anything. `server_url` and `device_token`, and that is the whole list. Discovery
(#94) shrinks even this: with mDNS the URL becomes a cached hint rather than a
setting.

**2. Hardware truth — belongs local, because only the device knows it.** Which
input device is the touchscreen, which command actually turns the backlight off,
which port DevTools is on. The agent already *discovers* most of this rather than
being told: touch devices by capability (INPUT_PROP_DIRECT, BTN_TOUCH), the DPMS
mechanism by trying xset then wlopm then vcgencmd and verifying each against the
kernel's DRM state. Discovery beats configuration here — a value somebody typed
is a value that goes stale when the hardware changes.

**3. Everything else — served.** What dashboard it shows, when the screen sleeps,
what the resting screen contains, the clock format, the palette, which entities
are ignored, how often to poll, what to log. All of it is policy about the
household, not a fact about the board.

## Where we stand — audited 2026-07-29

Served correctly today: the dashboard and its pages, the screen policy (idle,
night, brightness), the performance tier, the profile with its physical size and
derived touch minimum, the ignore list, house appearance, alert rules and their
per-dashboard scope. All reach the panel over the WebSocket `hello` or an
authenticated read, and all take effect without anyone opening a shell.

**Violations still standing:**

- **`poll_seconds` and `log_level`** are in `/etc/hadash-agent.toml`. Both are
  policy. Changing how often a panel reports currently means editing three files
  on three machines.
- **The kiosk URL is baked into `~/.xinitrc` on the desk.** Reassigning a
  dashboard from the admin works — the directive switches the page live — but the
  URL the browser boots to is on the device. So a panel that reboots returns to
  whatever was hardcoded, and the admin's reassignment is not durable there.
- **`kiosk_restart`** was added this session as a device-local setting. It is
  arguably topology (which is hardware truth), but the *decision* of how to
  recover a hung browser is policy and could be served. Left local for now
  because the server does not yet know a panel's topology; #78 changes that.
- **`kiosk_service` / `kiosk_user_service`** are the same shape.

## Tiers are how one change fits every board

The point of a tier is that the server sends one dashboard and each panel renders
it as well as it can. From the design language: *"Every tier is a deliberate
design, not a degraded one"* and *"the tier is measured at boot, not declared — a
panel that cannot hold its frame rate steps down."*

That is already true in outline: `performance_tier` resolves from `device_class`,
the panel measures its own frame rate after mounting and steps down if the
hardware disagrees, and the panel's own probed tier beats the profile's. The desk
is `low`, the kitchen `standard`, the bedroom `high` — from one board definition.

The rung above `high`, `max`, is the same rule taken literally (#234): the device
reports facts and the server decides. A mini PC's agent reports its logical
processors and what its kiosk browser actually accelerates (GPU compositing,
hardware video decoding and the codecs the decoder offered: agent `gpuaccel.py`),
and `provision/hardware.py` gives `max` only when every fact is there. `max` looks
exactly like `high`; what it adds are named capabilities in the served table
(`onscreen_video`, `camera_full_stream`, 12 live streams) that the page checks by
name (`core/capabilities.js`), never by comparing tiers.

What is missing is the *install* half (#78): the probe derives a tier and nothing
acts on it. Chromium flags, `gpu_mem`, zram on a 1GB board, and which widgets a
board should refuse — a live camera stream on a Pi 3 — are all still hand-set. A
fresh board of any class should end up configured without a shell, and that is the
acceptance test.

## When adding anything, ask

1. Can the device work this out for itself? Then discover it, do not configure it.
2. Would changing it mean visiting a machine? Then it belongs on the server.
3. Does it differ by hardware rather than by household? Then it is a tier, not a
   setting — and the tier is measured, not declared.

## Update — audited 2026-07-29 (late)

Progress on the standing violations:

- **`poll_seconds` and `log_level`** are now *served* in `/api/agent/config`'s
  `tuning` block, from the tier ladder in `models/tiers.py`. The `.toml` values
  remain as the offline fallback, which is the same shape as the cached screen
  policy — acceptable under the contract, since editing them is no longer the way
  anything is changed.
- **The kiosk boot URL** is `/panel` in both `config` and `report` replies, and
  the two agree (they briefly did not; the heartbeat won the race and undid
  reassignments). The desk's `~/.xinitrc` still bakes the old URL and needs one
  visit — after that, reassignment is durable across reboots everywhere.
- **Reassignment is now safe as well as live.** `PATCH /api/panels` refuses a
  dashboard that has never been published: the reassign directive navigates the
  panel's browser immediately, and an unpublished board answers with a closed
  socket, so accepting a draft turned a dropdown choice into a blank screen on a
  wall. The admin disables those options with the reason in the label; the API
  check is the guarantee for every other caller.

## Update — audited 2026-07-30

- **`poll_seconds` and `log_level` are now consumed, not just served.** The agent
  adopts both from the `tuning` block on sync, live — a served change lands on
  the next tick, not the next restart. The `.toml` values are the offline
  fallback only, and an absent `tuning` key changes nothing (heartbeat replies
  carry none, and "not mentioned" must not mean "back to the file"). While
  there: `poll_seconds` above the 10s tick cap had never actually changed the
  report cadence — every pass reported. Reports now go at `poll_seconds`,
  capped at 60s so they keep feeding the kiosk watchdog (90s hang threshold),
  with an immediate report when there is a touch to deliver.
- **The desk's `~/.xinitrc` boots `/panel`** — verified on the device. The one
  visit has been paid; reassignment is durable across reboots everywhere.
- Still open: serving the *recovery decision* (`kiosk_restart`,
  `kiosk_service` / `kiosk_user_service`), which waits on the server learning a
  panel's topology from the probe.

## Update — 2026-07-30, Fully Kiosk devices (#114)

Android tablets running Fully Kiosk joined the fleet under the same rule, taken
to its limit: the device holds **nothing of ours at all**. Its bootstrap pair
(`server_url` + `device_token`) exists only as the startURL the server itself
writes into Fully over the local REST API, and the server re-asserts it on every
heartbeat poll if the device reports having wandered — so even the one setting
that must live on the device is server-owned. The URL is `/panel`, never a
board's own path, for exactly the reason the Pis boot it: reassignment must
survive a reboot. Screen policy, brightness, and health flow through the same
`ScreenPolicy` / directive bus / heartbeat paths as the agents, with
`homeframe/fully/bridge.py` translating at the boundary; there is no second policy
system to keep in step.

## Update — 2026-08-15, delivery is part of the contract (#desk-black-screen)

The desk panel spent a day on its near-black night face while every health
signal stayed green: directives were fire-and-forget, and "websocket
connected" proves nothing about the glass. Three additions close the loop —
each optional on the wire, so an older endpoint keeps working unchanged:

- **The runtime's heartbeat to the panel WebSocket may carry `shown`:**
  `{"shown": {"screensaver": "<mode>", "dashboard_id": "<id>"}}`, where the
  mode string is exactly what the runtime's screensaver module calls the face
  it is showing (`night`, `ambient`, `awake`, `photos`, `off`, …). The server
  compares it against the scheduler's applied target; a mismatch persisting
  across two consecutive heartbeats logs `screen_target_diverged` and re-sends
  the screensaver directive — once per divergence episode, so a runtime that
  genuinely cannot comply is not hammered. Runtimes that omit the field lose
  nothing but the check.
- **The agent's directive socket now carries `{"type": "ping"}`** whenever no
  directive has gone out for ~25s, and the server runs a receive loop, so a
  dead agent is unsubscribed within about a minute instead of at the next
  screen transition hours later. Agents ignore directive types they do not
  know, so an old agent sees pings as no-ops.
- **`/api/agent/report` replies carry `screen_target`** — the scheduler's
  current applied target (`null` before it has asserted anything) — so a
  screen change pushed while the socket was down lands within one heartbeat,
  the same way `dashboard_id` already rides the reply. The socket also gets
  the current target re-sent on (re)connect, mirroring what the browser
  socket has always done. The 0.2.0 agent holds the reply key against its
  own paint probe's `screensaver_shown` and reloads the page after two
  consecutive misses — once per divergence episode, mirroring the server's
  resend rule — so a runtime that dropped the transition is healed from the
  panel's side even with every websocket down.
- **A screen's Rotation (models/rotation.py).** `/api/agent/config` and every
  `/api/agent/report` reply carry `rotation` for a Pi: one of wlroots' output
  transforms (`normal`, `90`, `180`, `270`, `flipped`, `flipped-90`,
  `flipped-180`, `flipped-270`), or `null` for "not set", which leaves the
  screen as it was installed. An absent key changes nothing. A change also
  goes out as a `{"type": "rotation", "transform": …}` directive to the agent.
  The 0.5.0 agent reports `display_transform` (as read back from the
  compositor), `rotate_ok`, `rotate_why_not` and `touch_follows`. A screen
  with no agent turns its page instead: hello's `rotation`, and a
  `{"type": "page_rotation", "transform": …}` directive to the browser.
- **The house's time zone and the discovery relay.** `/api/agent/config` and
  every `/api/agent/report` reply carry, for a Pi or a mini PC (never the
  tablet app): `timezone`, the house's zone by its tz-database name
  (`America/Chicago`), or `null` when nobody chose one, which leaves the
  screen's own; and `discovery: {"relay": true|false}`, whether the screen
  announces this server on its own network for new screens the server's
  announcement does not reach (on unless switched off under Settings, System,
  Wall screens). The 0.6.4 agent sets its clock, the browser's and
  (through root) the system's to `timezone`, and announces
  `_homeframe._tcp` with `relay=1` and `url=<the server's address>` while
  `relay` is true and the server answers it. An absent key changes nothing.
- **The agent's `POST /api/agent/report` may carry the device's vitals**
  (#123, for the admin's Device health page): `wifi_rssi_dbm` (int dBm),
  `network` (`wifi` | `ethernet`), `temp_c` (the processor's °C) and
  `uptime_s` (seconds since boot), from the Pi agent (`vitals.py`) and the
  tablet app. A value out of range (Android's -127 dBm "no signal", a
  sensor's 255 °C) or a network word the server does not know is stored as
  `null`, never a refused report; none is carried forward to a report that
  omits it. The TV app's heartbeat carries the same four and
  `storage_free_mb`, kept in the TV's `state`. The agent also takes a
  `{"type": "restart_browser"}` directive (Device health's Restart): it
  restarts the kiosk browser as its watchdog does (agent 0.6.0 on; the server
  refuses Restart for an older agent, which would ignore it).
- **The agent's `POST /api/agent/report` may carry two more optional
  fields**: `page_painting` (bool | null — the kiosk probe's verdict on
  whether the page's main thread answers a `Runtime.evaluate`; a wedged
  renderer hangs the evaluate, while a healthy-but-static resting face
  answers with a stalled frame counter and must read as alive. `null` means
  "could not be probed", never "broken") and `screensaver_shown` (str | null — the
  resting face the runtime says it is showing, same mode vocabulary as the
  runtime's `shown` heartbeat, `"awake"` when no resting face is up). The
  server persists both into panel health — `page_painting` deliberately not
  carried forward across reports that omit it, since a stale "painting" from
  before a freeze is the lie the field exists to end — and logs
  `page_not_painting` once on the transition to `False`. Any server-side
  consumer comparing `screensaver_shown` with a target must go through
  `ScreenScheduler.shown_matches`, not string equality: the agent says
  `"awake"` for the bare dashboard where the runtime says `"off"`.

While here: `capabilities_for()` strips known GPU-wedging browser flags
(`--use-angle*`, anything naming Vulkan) before serving. The tier table
self-heals onto every panel's kiosk env, so serving is the last gate — a bad
table edit must not be able to re-wedge the Pi 5 fleet.


## Update — 2026-08-15, liveness names its subject (#panels-dark-for-days)

Two panels sat dark for five and seven days while the admin pill stayed
green. `last_seen` was written by whoever called `record_heartbeat` — the
agent's report, the Fully bridge's poll, *and* the page's own heartbeat — so
any browser holding a panel token kept a dead panel looking alive. The
contract now distinguishes the subjects, and something finally acts on
staleness:

- **Liveness is the keeper's word.** `is_online` reads `agent_last_seen`,
  written only by `POST /api/agent/report` (Pi agents) and the Fully bridge's
  poll (which is a tablet's agent, run server-side) — one derivation, correct
  for both kinds. The page's `POST /panels/{id}/heartbeat` and the runtime
  WebSocket's ping write `browser_last_seen` instead, shown separately in the
  admin, and never touch the keeper's timestamps or the agent health record.
  Records from before the split fall back to the legacy `last_seen`, which is
  safe precisely because browsers no longer refresh it.
- **A reaper scans the fleet** (`homeframe/alerts/panel_watcher.py`, every 30s):
  crossing the 90s offline threshold logs `panel_offline` once, publishes
  retained MQTT availability `offline` for agent panels (the next real
  heartbeat's own publish flips it back; Fully tablets are skipped — their
  bridge owns that topic), and hours of silence earn one `panel_silent`
  escalation.
- **Panels are an alert source.** Each registered panel is evaluated as a
  pseudo-entity `panel.<id>` (state `online`/`offline`) through the ordinary
  alert engine, and the seeded `panel_offline` rule — domain `panel`, ten
  minute delay as the flap filter — puts "Bedroom Panel has stopped
  reporting" on the wall and in `/api/alerts/live` like any unlocked door.
  The rule is data: editable, excludable, deletable, and offered exactly once
  to stores seeded before it existed. Each alert on the wire carries
  `rule_id`, `entity_id`, `text`, `severity`, `seconds` and (2026-09-26)
  `name`, the entity's friendly name, so a panel can compose its own phrasing
  without parsing an editable sentence.


## Update — 2026-09-15, device tokens are digests; the agent's recoveries are kept

- **Panel token hashes are `sha256$<hex>`.** A device token is 32 random
  urlsafe bytes and needs no KDF; the Argon2 verify it used to get was a
  44 ms / 64 MiB cost the *server* paid per presented token per panel, on
  the event loop, for anyone who could reach the port with a junk token.
  `issue_token()` (panels and enrollment invites alike) now stores a plain
  SHA-256 digest, prefixed so the two forms are distinguishable on disk.
  Legacy `$argon2` records keep verifying and are rewritten in the digest
  form on their next *successful* verify — each panel's next heartbeat —
  so nothing is re-provisioned. Token auth is two passes: the digest
  compare for every presented token (all a migrated fleet ever runs), then
  the Argon2 pass only while some panel still holds a legacy hash and only
  under a per-client limiter (20/min). Boot logs `panel_tokens_on_legacy_hash`
  naming any panel still to migrate; `panel_token_hash_upgraded` marks each
  one crossing over. Every async path (agent report, agent socket, panel
  socket, MSE relay) runs the check on the threadpool. The enroll page
  `GET /enroll?code=` shares the redeem's per-IP budget.
- **`POST /api/agent/report` `display_recoveries` is persisted** into panel
  health (carried forward across reports that omit it, like `cdp_ok`) and
  `display_recovered_by_agent` is logged only when the running total grows.
  `kiosk_devtools_unreachable` is likewise said once per episode, on the
  transition to `cdp_ok: false`, not on every heartbeat of the same fact.


## Update — 2026-09-15, screen directives name their halves

The scheduler used to send the pair — `screensaver{state:on, mode}` then
`screen_power{on:true}` — on every resting transition. Agent 0.2.1 read the
trailing power-on as a person waking the panel, went to AWAKE, reported
`screen_state: "on"`, and the HA screensaver switch said OFF for a screen
that was plainly resting. The two directives now mean two different things:

- **`screensaver{state:on, mode}` alone means "the page rests, the backlight
  stays lit."** It is the whole of an awake→ambient (or clock, photos,
  night, black) transition when the agent was last told `on`.
- **`screen_power` is sent on backlight transitions** — `awake` and `dim`
  send `on`, `off` sends `off` — **and once before a page mode when the agent
  was last told `off` or `dim`, or has never been told at all.** The server
  remembers only what an *attached* agent heard; a browser-only delivery
  does not clear the debt, so the agent's reconnect resend still carries the
  power-on it is owed.
- **Order is power-then-page.** The backlight comes up, then the face is
  named. A bare resend of an unchanged page mode with the agent attached is
  the page directive only.
- **Agent ≥ 0.2.2 accepts page modes verbatim** (`ambient`, `clock`,
  `photos`, `night`, `black`) and reports `screen_state: "screensaver"` for
  every non-awake target, so the HA switch reads ON for the whole rest.
  0.2.1 in the field lands on its `black` override with the backlight lit
  and reports `screensaver` until its own idle timer re-derives the face.
- **`panel_screen_target` carries `reason=`.** `first_tick`, `idle`,
  `night`, `night_grace`, `present`, `cannot_wake`, `override:<mode>`,
  `resend`, `force:<source>` (`mqtt`, `rule`, `external`),
  `wake_on:<entity_id>` for a presence edge, and `activity:<source>`
  (`agent_touched`, `browser_activity`, `service_call`, `wake_health`)
  for a wake the activity clock explains. `note_activity` itself logs
  nothing — on a panel in use that is a line per tap. A wake within thirty
  seconds of a rest adds one `panel_bounce` line at INFO with the gap.
- **A wake is a rising edge.** `wake_on` entities wake a panel only on
  `anything → on`; the snapshot Home Assistant re-delivers on every
  resubscribe, and an attribute-only delta that leaves the state `on`, do
  not. The panel's own `binary_sensor.<id>_touch` is no longer subscribed:
  HA composes that entity from the *device* name, the guessed id never
  matched, and `POST /api/agent/report touched=true` has always been the
  path a tap actually takes.
- **`touch_ok: false` trips the wake guard after two consecutive reports**,
  not one — the first report after a reboot lands while the USB touchscreen
  is still enumerating. A single false report is a blip and changes nothing.
- **A Fully tablet's "agent" is the bridge's in-process subscription**, so
  for a tablet, `is_online` false counts as agent-missing: one
  `panel_screen_target_undelivered` per outage, keyed by panel, and no
  `panel_screen_target` lines for a screen nobody can see. The bridge still
  attempts every directive against an unreachable tablet (`navigate` and
  `reload` are never reconciled by the poll); the first failure of an
  outage is a warning, the rest are debug, and the first directive answered
  logs `fully_reachable_again via=directive` and ends the poll's backoff.
- **`AlertRule.notify` and `notify_service`.** A rule with `notify: true`
  is also raised in Home Assistant from the same evaluation that pushes the
  wall, so its enable, delay and exclusions govern both. `notify_service`
  is `persistent_notification` (default — `persistent_notification.create`
  with a stable `notification_id` of `hadash_<rule>_<entity>` while the
  alert is live, `.dismiss` when it clears; idempotent across a restart) or
  `notify.<target>` (one message with `title`/`message` on entry; nothing on
  exit, a phone message cannot be taken back). A create HA refused stays
  owed and is retried on the next push. `alert_notified` / `alert_notify_failed`
  name the rule, entity and action. A fresh install's seeded `panel_offline`
  rule ships with `notify: true`; an existing store keeps its record.


## Update — 2026-12-11, a third agent platform: `ios` (#92)

The iPad app (`ios-app/`, in development) joins as an endpoint under the same
rule: it holds its bootstrap pair (`server_url` in the app's defaults,
`device_token` in the keychain) and nothing else. Everything is additive, so
every existing endpoint keeps working unchanged:

- **`POST /api/agent/report` `platform` may be `"ios"`** beside `"android"`
  and `"pi"`. The iPad sends the keys of the Android app that an iPad can say
  truthfully: `screen_state`, `brightness`, `agent_version` (the app's),
  `touched`, `app_foreground`, `battery`, `plugged`, `charging`, `network`.
  Not `power_ok` or `lockdown` (iPadOS switches no backlight off for an app,
  and Guided Access is the iPad's own), nor free storage and uptime (Apple
  allows an app to read those only for uses that stay on the device). The
  server keeps them in the record the Android app's go in (`android`, with
  `platform: "ios"`), and `Panel.platform` answers `ios`.
- **A `platform` word the server does not know is "not said"**, never a
  refused report: the same rule as an out-of-range vital. Before this, a
  newer app's word answered 422 to every heartbeat and the screen read as
  offline while it was plainly on the wall.
- **`POST /api/pair/start` may carry `platform`** (`"ios"`) for `kind:
  "tablet"`, so the record is an iPad's from the adoption on, before its first
  report. Left out, or a word not known, is the Android app, as every app
  before said nothing.
- **What `ios` is served:** `kiosk_path`, `heartbeat_seconds`, `screen`,
  `exit_pin` in the config, and the scheduler's `screen_power`, `screensaver`
  and `brightness` directives with each level sent (as to the Android app:
  neither keeps a dimming schedule of its own). Never a Pi's keys (`rotation`,
  `timezone`, `discovery`, the agent's update) and never what only an Android
  tablet has (`display`, `voice`, `speaker`, `volume`, `camera`, anything over
  ADB). An iPad cannot be someone's own app yet: a claim or a change to
  `use: "personal"` is refused.

## Update — 2026-12-11, the iOS app on iPhone, and its two uses (#92)

The iOS app is now one app for iPhone and iPad, with the Android app's two
uses (#90). **No new field or route**: it uses the ones the Android app
already has, so the two apps and the admin share one model of "which mode is
this device in". This replaces the last sentence of the update above: an iOS
device can be someone's own app.

- **The mode is `use`: `"room"` or `"personal"`.** `room` is the kiosk mode
  (always on, full screen, the hidden exit and its PIN, night dimming,
  reports and the directive socket). `personal` is the viewer (the person's
  board, opened and left like any app; none of the above). The server holds
  it on the panel record (`use`, with `user_id` for whose), and the admin
  shows and changes it there.
  - the app says its first screen's answer in `POST /api/pair/start` `use`
    (a hint), the admin's claim decides, and the wait's answer carries `use`;
  - `GET /api/agent/config` carries `use`, `person` and `public_url`, and a
    change in the admin is pushed as the `{"type": "use", "use": …}` directive;
  - the app's own switch is `POST /api/agent/use {"use": …}`: 409 when nobody
    is chosen for a personal app yet;
  - a personal app checks in with `GET /api/agent/personal?form=phone|tablet`
    on every open (its `use`, `person`, `public_url`), and sends no reports.
- **The device is `platform` + `form`.** `platform: "ios"` with `form:
  "phone"` is an iPhone, with `form: "tablet"` an iPad; `form` is said at
  `POST /api/pair/start` and at each personal check-in. The admin words the
  device from these two, never from a model name.
- **`lockdown` may be `"guided_access"`** in an iOS report (beside the
  Android app's `device_owner`, `home_app`, `none`): iOS's Guided Access is
  holding the device to the app. iOS reports `guided_access` or `none`. The
  app can see this and cannot start it, so `none` on a room's screen means
  "always on and full screen, and anyone can leave it".
- **`POST /api/pair/start` `invite`** (the admin's QR code, #108) is sent by
  the iOS app as by the Android one.
- **Exit PIN:** as on Android, a room's screen with no `exit_pin` has no way
  into the app's settings; the app says so.

Where the Android app does not yet do something written here, it can adopt
the same field: nothing above is iOS-only except the `guided_access` word.


## Update — 2026-12-12, the iOS app's voice and remote view (#92)

Still **no new field or route**. A room's iPhone or iPad now takes two more
things an Android tablet or a Pi already had, which corrects "never what only
an Android tablet has" above for `voice`:

- **`voice` in `GET /api/agent/config`** is served to `platform: "ios"` in
  `use: "room"`, with the same fields and the same Kid and Guest rule
  (`held_by`, `held_why`). The app is the same ESPHome device a tablet is,
  started by a tap: it has no wake word, so the admin sends only `enabled`
  and `name`. Each report may carry `voice` (`state`, `connected`), as a
  tablet's does.
- **The `screenshot` and `remote_tap` directives** are honored, as by a Pi's
  agent: the picture goes to `POST /api/agent/screenshot` (`image/jpeg`, the
  device key), a tap is in CSS pixels of the page. The app shows a notice on
  the device each time. Someone's own app (`use: "personal"`) gets neither.

## Update — 2026-12-12, `ios` rings alarms and holds intercom calls (#92)

Nothing new on the wire: the iPhone and iPad app, as a room's screen, now
uses what the Android app uses, and the server lets it.

- **Alarms:** it reads the `alarms` block of the config and of every report's
  reply (`upcoming`, `ringing`, `rules`, `zone`, `covered_ms`), which was
  already served to every platform, answers a ring with
  `POST /api/agent/alarms/{id}/snooze|dismiss` and `{at}`, asks the page what
  it rings (`window.__homeframeAlarmRinging`, `__homeframeAlarmSnoozed`) and
  tells it what was answered (`__homeframeAlarmAnswered`). It fetches sounds
  from `/api/alarms/sounds/<id>/file`. The `alarms` directive makes it report
  at once.
- **Intercom:** its report carries `intercom` (true once iOS allows the
  microphone). **The one server change:** a screen whose `platform` is `ios`
  and that says `intercom` is an end like an Android tablet (`can_talk`,
  intercom/calls.py); before, only `android` was. Its call views say
  `audio: "native"`, and it uses `WS /api/intercom/ws?call=<id>` and
  `POST /api/intercom/calls/<id>/clip` with `X-Panel-Token`.
- **Not sent by `ios`:** `intercom_camera`, `call_volume`, `media_volume`.
  The device keeps the served alarms and its unsent presses in the app's
  defaults: operational state the server gave it, not configuration.

## Update — 2026-12-12, the iOS personal app's notifications, widgets and control (#92)

Again the Android app's own routes and fields, and one new route.

- **Notifications:** the `messages` of `GET /api/agent/personal`, asked on
  every open and in the background when iOS allows; **Got it** and a tap are
  `POST /api/messages/{id}/seen` with the device key and a CSRF pair the app
  makes up, as on Android. The app's own notification and one sent through
  Apple are named alike: category `HOMEFRAME_MESSAGE`, identifier (and
  `apns-collapse-id`) `homeframe-msg-<id>`, the id in `homeframe_message`.
- **Widgets:** `next_event`, and with `widgets=chores,household` the `chores`
  and `household` of the same call, asked by the widget extension itself with
  the device key; a chore's tick is `POST /api/agent/personal/do`
  `{kind: "chore", chore_id, done, client_id}`.
- **The control** (Android's quick-settings tile): `GET` and `POST
  /api/agent/tile`.
- **New, iOS only: `POST /api/agent/personal/push`**
  `{provider: "apns", token, environment: "development"|"production", topic}`:
  the app's Apple Push Notification token, given at each launch; the answer's
  `enabled` says whether this server has an APNs key (`HOMEFRAME_APNS_*`,
  off by default; backend messages/apns.py). A message sent that way is left
  out of that phone's `messages`. Unproven against Apple: no key exists yet.
- **On the device:** the server's address and the device key, as before. The
  key stays in the keychain (shared with the app's widget extension by a
  keychain group); the app group holds the server's addresses, the person's
  name, the control's scene and the widgets' last data, never the key.

## Update — 2026-12-14, the iOS app's wake word (#267)

Still **no new field or route**. A room's iPhone or iPad now runs the
tablet's wake word detector, which corrects "it has no wake word, so the
admin sends only `enabled` and `name`" above:

- **`voice` in `GET /api/agent/config`** is read as a tablet reads it:
  `wake_word` and `second_wake_word` are the words it listens for (its
  bundled models: `okay_nabu`, `hey_jarvis`, `hey_mycroft`, `alexa`), and the
  admin sends them for `platform: "ios"` as for a tablet, with the tablet's
  `sensitivity` (`less` | `more` | `most` | null, #275), which the app
  applies with the Pi agent's math as soon as `agent_config` has it read
  its config again.
- **On the device:** it listens only while the app is in front and Home
  Assistant is connected; nothing it hears leaves the device before the
  wake word.
