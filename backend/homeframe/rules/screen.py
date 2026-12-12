"""Per-panel screen scheduling — FR-P-2/FR-P-3, driven by ScreenPolicy.

Separate from the context-rule engine on purpose. A rule answers "when X
happens, do Y on some panel"; this answers "what should this panel's screen be
doing right now", which is a *state* question with exactly one right answer at
any moment. Expressing it as rules is possible and was the original plan, but it
turns a per-room preference into an authoring exercise and makes two rules able
to disagree about whether the bedroom is asleep.

The desired state is recomputed from scratch each time rather than tracked as
transitions. Transitions drift: a missed "night started" edge leaves a panel lit
until morning, and a missed wake leaves it dark with someone standing in front
of it. Recomputing means the worst case is one tick of lateness.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.panel import APP_PLATFORMS, Panel, ScreenPolicy
from homeframe.rules import brightness, okwake

log = get_logger(__name__)

# What the panel should be doing. "awake" is the dashboard; the rest map onto
# the screensaver directive and, for "off", the screen switch as well.
AWAKE = "awake"

# How many consecutive `touch_ok=false` reports it takes before a panel is
# held awake as unwakeable. One report is a blip: the kitchen's first
# post-reboot heartbeat lands while its USB touchscreen is still enumerating,
# and reading that as "dead" lit the board for ten minutes every 04:30.
WAKE_HEALTH_MISSES = 2

# A wake this soon after a rest is a bounce — the panel went dark and came
# straight back, which is either a sensor chattering or a person the rest
# caught mid-errand. Said at INFO with the reason, so the log can tell which.
BOUNCE_WINDOW_SECONDS = 30.0

# A screen restarted on waking (`Panel.screen_restart_on_wake`) is restarted
# at most this often: a sensor chattering between rest and awake would
# otherwise flicker the monitor's power with it.
SCREEN_RESTART_MIN_SECONDS = 120.0

# ...and only after a rest at least this long. The desk's hang follows a real
# rest (night's black to the morning clock, the idle clock to a touch); a rest
# of a few seconds is a presence sensor or a person the idle timer caught
# mid-errand. On 2026-11-28 a wake every three minutes with 5-20 s of black in
# between cut the monitor's power 28 times before dawn, and the cure was turned
# off rather than fixed, so the next hang (2026-12-01) stayed gray until
# someone pulled the cable. A short rest still gets the admin's Restart screen.
SCREEN_RESTART_MIN_REST_SECONDS = 60.0

# The faces a screen rests on. Leaving one for anything else is a wake.
RESTING = frozenset({"off", "black", "ambient", "clock", "night", "photos"})

# A person turning a screen on during its night window (the HA screen switch,
# the admin's Turn on) holds it on this long, or until the window closes,
# whichever comes first (#104). Without it the next tick read "night" and the
# Frame went dark again three seconds after somebody asked for it.
MANUAL_HOLD_SECONDS = 3600.0
# How long the household read for a child's ok-to-wake clock (#136) is reused.
PEOPLE_FRESH_SECONDS = 5.0

# The `force` sources that are a person asking, not an automation: only these
# start a hold. A rule, a photo or an alarm waking the screen keeps the
# night's ordinary grace (`night_idle_seconds`).
MANUAL_SOURCES = frozenset({"mqtt", "admin"})


def local_now() -> datetime:
    """Aware local time — the wall clock the night window is written against.

    Aware rather than a bare `datetime.now()`: the idle arithmetic subtracts
    two of these, and naive local subtraction is wrong by an hour across a DST
    boundary — on the fall-back night an idle panel's clock reads an hour
    short, and `is_night` sees 01:00–02:00 twice. An aware instant carries its
    UTC offset, so subtraction is absolute time, while `.time()` still reads
    the local wall clock the household typed into `night_start`.
    """
    return datetime.now(UTC).astimezone()


class ScreenScheduler:
    def __init__(
        self,
        panels,
        states,
        directives,
        *,
        service_caller: Any = None,
        clock: Callable[[], datetime] = local_now,
    ) -> None:
        self._panels = panels
        self._states = states
        self._directives = directives
        self._services = service_caller
        self._clock = clock
        # Last time each panel saw a human. Seeded at construction so a panel
        # does not blank the instant the server starts.
        self._last_activity: dict[str, datetime] = {}
        self._applied: dict[str, str] = {}
        # Panels whose AWAKE is only the first tick's guess ("never seen" read
        # as just-active), with no word from the panel or a person yet. A
        # guess is never *sent*: after a server restart the first ticks ran
        # before the panels reconnected, the guess waited in `_applied` (or
        # was retried into the empty bus), and the reconnecting kitchen got
        # `screensaver off` and lit up at night (2026-11-26). The panel's own
        # first report (`note_shown`) or a person settles it.
        self._guessed: set[str] = set()
        # panel_id -> when its screen was last restarted on waking.
        self._screen_restarted: dict[str, datetime] = {}
        # panel_id -> when its current rest began (unlike `_rested_at`, not
        # moved by a change of face within the rest); gone while awake.
        self._rest_began: dict[str, datetime] = {}
        # panel_id -> the target whose delivery could not be confirmed, so the
        # warning fires once per episode rather than once per retry tick.
        self._undelivered: dict[str, str] = {}
        # panel_id -> (target, was_night) forced from outside the schedule —
        # the HA MQTT switch. Held until a person or the night boundary says
        # otherwise, because without it the 5s tick undoes the automation's
        # screen-off before anyone sees it.
        self._override: dict[str, tuple[str, bool]] = {}
        # panel_id -> until when a person's "on" holds it awake through its
        # night window (#104). Ended by the deadline, the window closing, a
        # person's "off", or End now; a tap does not end it.
        self._hold: dict[str, datetime] = {}
        # panel_id -> (its night entity, when it last read a night state):
        # a wake state ends the night only after the entity was asleep in
        # this night's window (#105).
        self._asleep_seen: dict[str, tuple[str, datetime]] = {}
        # panel_id -> the last time its night entity ended a night early:
        # {at, entity, state, opened}, for the admin's "Woke at 3:00: sleep
        # state went awake" (#105).
        self._night_wake: dict[str, dict[str, Any]] = {}
        # panel_id -> can a tap still wake it. Absent means "no agent has said",
        # which is treated as healthy: a panel with no agent at all is driven
        # from HA and is not our business to keep awake.
        self._wake_ok: dict[str, bool] = {}
        # panel_id -> consecutive `touch_ok=false` reports. The guard trips
        # at WAKE_HEALTH_MISSES, not on the first, and a true report resets it.
        self._wake_misses: dict[str, int] = {}
        # The wake entities this scheduler has actually acquired, so a
        # refresh releases only what *it* holds — `release()` is refcounted,
        # and recomputing "previous" from the store instead would release
        # entities some other holder acquired. Same bookkeeping, for the same
        # reason, as the rule engine's `_subscribed`.
        self._watched: set[str] = set()
        # entity_id -> the last state this scheduler saw for it, so a wake is
        # a *rising edge* (anything -> "on") and not "an update arrived while
        # the sensor reads on". Home Assistant re-delivers the whole snapshot
        # on every resubscribe, and the kitchen's presence sensor has read
        # `on` for a day at a time: every browser reconnect re-scoped the
        # subscription, the snapshot came back with the sensor still `on`,
        # and the board lit at 04:30 for ten minutes.
        self._seen: dict[str, str | None] = {}
        # Entities whose first sight is a baseline, not an edge: the snapshot
        # that answers `acquire()` says where the sensor *is*, not that it
        # just moved. Seeded before the acquire, settled after it.
        self._baselining: set[str] = set()
        # panel_id -> why the last `desired_state` answered as it did, and
        # what the last `note_activity` was evidence of — so the transition
        # line can say `reason=activity:agent_touched` rather than nothing.
        self._reason: dict[str, str] = {}
        self._activity_source: dict[str, str] = {}
        # panel_id -> when a resting target was last applied, for the bounce
        # line: a wake within BOUNCE_WINDOW_SECONDS of a rest is worth a word.
        self._rested_at: dict[str, datetime] = {}
        # panel_id -> the backlight state the *agent* was last told: "on",
        # "off" or "dim". Recorded only when an agent was attached at send
        # time, so a browser-only delivery does not clear a debt the agent
        # still owes. A page mode is sent with a power-on ahead of it only
        # when this is not already "on" — awake→ambient is one directive,
        # off→ambient is power-then-page.
        self._backlight: dict[str, str] = {}
        # panel_id -> (the level last sent from its `brightness_follows`
        # entity, when): a new one goes out only once it has moved
        # (rules/brightness.py), and the day level comes back when the
        # setting is cleared.
        self._followed: dict[str, tuple[int, datetime]] = {}
        # panel_id -> the level last sent to a tablet Frame that has a dimmer
        # window (`_follow_dimmer`): the window's edges reach a lit screen.
        self._dimmer_sent: dict[str, int] = {}
        # The ok-to-wake clock (#136, rules/okwake.py). panel_id -> the stage
        # the last `desired_state` rested it for; absent when the clock has
        # no say, or something outranks it (a person, an override).
        self._okwake_stage: dict[str, str] = {}
        # panel_id -> what its page was last told of the clock (the schedule
        # and the backlight level): a change in either is sent again, though
        # the target, the black page under the picture, is the same.
        self._okwake_sent: dict[str, tuple] = {}
        # panel_id -> the stage its light was last set for (None: none). A
        # light changes only on a stage this process saw begin: the first
        # sight after a start is a baseline, so a restart at 2 AM does not
        # turn a lamp back on that somebody turned off.
        self._okwake_light: dict[str, str | None] = {}
        self._light_tasks: set[asyncio.Task] = set()
        #: The household (`PeopleStore.list`), for a child's own clock (#136):
        #: a screen in their room shows it. None: only screens' own clocks.
        self.people: Callable[[], list[Any]] | None = None
        self._people_read: tuple[float, list[Any]] | None = None
        # The loop `start()` ran on, so the synchronous panel CRUD handlers —
        # which run in the threadpool, where there is no running loop — can
        # still schedule a subscription refresh onto it.
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._unlisten: Callable[[], None] | None = None
        #: Told every applied target — (panel_id, target, night, reason) — so
        #: Home Assistant reads the mode this scheduler decided instead of
        #: deciding night again itself (the MQTT bridge's screen-mode sensor).
        self.on_target: Callable[[str, str, bool, str], None] | None = None
        #: Told when a hold starts or ends — (panel_id, until or None) — so the
        #: HA screen switch's attributes say "on until 1:30 AM" (#104).
        self.on_hold: Callable[[str, datetime | None], None] | None = None

    # --- running ----------------------------------------------------------

    async def start(self, *, interval: float = 5.0) -> None:
        """Subscribe to wake entities and start recomputing on a timer.

        Nothing called this for the first several months of the project's life,
        and everything downstream of it is unit-tested and passes — which is
        precisely why nobody noticed. `desired_state` is correct, `_apply`
        sends the right directives, and the whole of `idle_seconds`,
        `night_start`/`night_end` and `wake_on` had never once run on a real
        panel, because the object was constructed and then left alone.

        The lesson is in the test that now guards it: asserting a scheduler
        does the right thing when you tick it proves nothing about whether
        anything ticks it.
        """
        if self._unlisten is None:
            self._unlisten = self._states.listen(self._on_states)
        watched = self.watched_entities()
        # Before the acquire: the snapshot it brings arrives through the
        # listener above, and must be read as "where the sensor is", not as
        # the sensor moving.
        self._baselining.update(watched)
        if watched:
            await self._states.acquire(watched)
        self._watched = watched
        self._settle_baseline()
        self._event_loop = asyncio.get_running_loop()
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._loop(interval))

    @property
    def running(self) -> bool:
        """Whether anything is actually driving this.

        Exposed because that is the fact worth asserting: every test below the
        scheduler passed while nothing ticked it.
        """
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        # Refreshes stop being schedulable first, so a panel edit racing
        # shutdown cannot post work onto a loop that is about to close.
        self._event_loop = None
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - one bad panel must not stop the rest
                log.exception("screen_tick_failed")

    def _on_states(self, changed: dict[str, Any]) -> None:
        try:
            self.on_state_change(changed)
        except Exception:  # noqa: BLE001
            log.exception("screen_wake_failed")

    # --- inputs -----------------------------------------------------------

    def watched_entities(self) -> set[str]:
        """Entities whose changes can wake a panel: every panel's `wake_on`.

        The panel's own touch sensor is deliberately *not* here. It used to
        be — `binary_sensor.<slug>_touch`, guessed from the panel id — and
        that id never matched anything: Home Assistant composes the entity
        from the *device* name the MQTT discovery config carries, so the
        kitchen's sensor is `binary_sensor.kitchen_panel_touch` and the desk
        has none at all. The subscription was dead fleet-wide, and it never
        needed to exist: a tap reaches the scheduler through the agent's own
        report (`POST /api/agent/report touched=true` → `note_activity`)
        before HA has even published the MQTT state. One path, no round trip.
        """
        watched: set[str] = set()
        for panel in self._panels.list():
            watched.update(panel.screen.wake_on)
            if panel.screen.night_follows:
                watched.add(panel.screen.night_follows)
            if panel.screen.brightness_follows:
                watched.add(panel.screen.brightness_follows)
        return watched

    async def refresh_watched(self) -> None:
        """Re-derive the wake/touch entity set after the fleet changes.

        `start()` acquired the set exactly once, which held until the first
        edit: a panel created afterwards, or `wake_on` pointed at a fresh
        sensor, was never acquired — and under FR-HA-6's scoped subscriptions
        an unacquired entity never streams a change, so presence-wake for that
        panel simply never fired until the next server restart.
        """
        if self._states is None:
            return
        wanted = self.watched_entities()
        added = wanted - self._watched
        # A freshly acquired sensor's snapshot is a baseline, exactly as at
        # `start()`: pointing `wake_on` at a sensor that already reads `on`
        # must not wake the panel the moment the record is saved.
        self._baselining.update(added)
        if added:
            await self._states.acquire(added)
        if self._watched - wanted:
            await self._states.release(self._watched - wanted)
        self._watched = wanted
        self._settle_baseline()
        for entity_id in list(self._seen):
            if entity_id not in wanted:
                del self._seen[entity_id]
        self._baselining &= wanted

    def _settle_baseline(self) -> None:
        """Record where every still-baselining entity stands, without waking.

        `acquire()` waits for HA's snapshot, so by the time it returns the
        listener has usually baselined the entity already. Anything left —
        HA down, a sensor that does not exist, a snapshot that timed out —
        is read from the store, and `None` if the store has nothing. That
        last case still wakes once on first sight (prev `None`, new `on`),
        which is today's behavior and the right one: a server that booted
        with HA down learns the sensor reads `on` when HA connects, and that
        is the one snapshot that is news.
        """
        if self._states is None:
            return
        for entity_id in list(self._baselining):
            state = self._states.get(entity_id)
            self._seen[entity_id] = (state or {}).get("state")
            self._baselining.discard(entity_id)

    def refresh_watched_soon(self) -> None:
        """Schedule `refresh_watched` from sync code — the panel CRUD handlers.

        They run in the threadpool, where `get_running_loop()` finds nothing,
        so the coroutine is posted across the thread boundary to the loop
        `start()` captured. Before `start()` there is nothing to do: `start()`
        itself acquires whatever the store holds by then.
        """
        loop = self._event_loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(
            lambda: loop.create_task(self._refresh_watched_guarded())
        )

    async def _refresh_watched_guarded(self) -> None:
        try:
            await self.refresh_watched()
        except Exception:  # noqa: BLE001 - a failed refresh must not become a 500
            log.exception("screen_watch_refresh_failed")

    def note_activity(self, panel_id: str, *, source: str = "unknown") -> None:
        """Somebody was at this panel. `source` says who noticed.

        Not logged here — this is called on every runtime `activity` message,
        every service call and every touched heartbeat, which on a panel in
        use is a line per tap and none of them a wake. The source is kept and
        said once, on the transition, by `_apply`.
        """
        self._last_activity[panel_id] = self._clock()
        self._activity_source[panel_id] = source
        # A person settles a first-tick guess: AWAKE is now the truth, and it
        # has never been sent, so forget it and let the next tick send it.
        if panel_id in self._guessed:
            self._guessed.discard(panel_id)
            if self._applied.get(panel_id) == AWAKE:
                self._applied.pop(panel_id, None)
        # A person is evidence enough to end an external override: the HA
        # switch turned the screen off, and now somebody is standing at it.
        # Without this, tap-to-wake would lose to the override on the very
        # next tick.
        self._override.pop(panel_id, None)

    def note_shown(self, panel_id: str, report: dict[str, Any]) -> None:
        """The page's own account of itself (its heartbeat), for a guessed panel.

        A server that has just started knows nothing about a panel, and its
        first tick guessed "just used, awake" (kept, never sent). The page
        knows: how long since anybody touched it (`idle_ms`) and what it is
        showing. The idle clock is seeded from that, and when what it shows
        is already what the policy wants, the target is recorded as applied
        without a directive, so a restart neither wakes a resting panel nor
        rests an awake one. Only the first report after a guess does
        anything; every later one is the ordinary heartbeat.
        """
        # A guess to settle, or a panel heard from before the first tick (the
        # kitchen reconnected a second before it, 2026-11-27): either way the
        # page's word is the first evidence this process has.
        if panel_id not in self._guessed and panel_id in self._last_activity:
            return
        self._guessed.discard(panel_id)
        if self._applied.get(panel_id) == AWAKE:
            self._applied.pop(panel_id, None)
        panel = self._panels.get(panel_id)
        if panel is None:
            return
        now = self._clock()
        idle_ms = report.get("idle_ms")
        if report.get("active"):
            self._last_activity[panel_id] = now
        elif isinstance(idle_ms, (int, float)) and not isinstance(idle_ms, bool):
            self._last_activity[panel_id] = now - timedelta(milliseconds=float(idle_ms))
        target = self.desired_state(panel, now)
        # `desired_state` may have guessed again (no clock at all): still a guess.
        if panel_id in self._guessed:
            return
        shown = report.get("screensaver")
        if isinstance(shown, str) and _shows(target, shown):
            self._applied[panel_id] = target
            if target != AWAKE:
                self._rested_at.setdefault(panel_id, now)
            if target in RESTING:
                self._rest_began.setdefault(panel_id, now)
            log.info("panel_screen_adopted", panel=panel_id, target=target, shown=shown)

    def seconds_since_activity(self, panel_id: str) -> float | None:
        """How long since somebody was last at this panel; `None` for never
        (this process). For the tablet app's update-when-idle
        (panels/android.py), which must not restart the app under a hand."""
        last = self._last_activity.get(panel_id)
        if last is None:
            return None
        return (self._clock() - last).total_seconds()

    def _present(self, panel: Panel) -> bool:
        """Is one of this panel's presence sensors reading `on` right now?

        Asked of current state rather than of the change stream, because that
        is the whole difference: a sensor that went `on` and stayed `on` emits
        nothing further, and somebody standing still is exactly the case where
        no change arrives.

        Night defers to `wake_on_during_night` for the same reason waking does
        — a bedroom at 3am should go dark with somebody asleep in it, and a
        sleeper is the most present a person ever is.
        """
        policy = panel.screen
        # No sensors, or no state stream at all (a panel driven purely from
        # Home Assistant, and every construction that passes `states=None`).
        # Absent evidence of presence is not evidence of presence: fall through
        # to the ordinary idle clock rather than pinning the screen on.
        if not policy.wake_on or self._states is None:
            return False
        if self.is_night(panel) and not policy.wake_on_during_night:
            return False
        states = self._states.get_many(policy.wake_on)
        return any(
            (states.get(entity_id) or {}).get("state") == "on"
            for entity_id in policy.wake_on
        )

    def set_wake_health(self, panel_id: str, ok: bool) -> None:
        """Record whether a tap can still wake this panel.

        Reported by the agent, which is the only thing that knows: it holds the
        evdev device, and a touchscreen that has disconnected takes the browser
        down with it — no evdev event *and* no pointer event.
        """
        was = self._wake_ok.get(panel_id)
        if ok:
            self._wake_misses[panel_id] = 0
            self._wake_ok[panel_id] = True
            if was is False:
                log.warning("panel_wake_health_changed", panel=panel_id, can_wake=True)
                # Its touchscreen came back; let it idle again from *now*.
                # Only when the guard had actually tripped: a resting panel
                # whose agent says "still fine" every 30s must stay resting.
                self.note_activity(panel_id, source="wake_health")
            return
        # Debounced: the kitchen's first post-reboot report arrives while its
        # USB touchscreen is still enumerating, and one false reading used to
        # light the board for ten minutes. A genuinely dead touchscreen trips
        # the guard one report later; `idle_seconds` is far longer than that.
        misses = self._wake_misses.get(panel_id, 0) + 1
        self._wake_misses[panel_id] = misses
        if misses >= WAKE_HEALTH_MISSES and was is not False:
            self._wake_ok[panel_id] = False
            log.warning(
                "panel_wake_health_changed", panel=panel_id, can_wake=False, misses=misses
            )

    def on_state_change(self, changed: dict[str, dict]) -> int:
        """A wake entity moved. Wake whatever it belongs to — on the edge.

        Only a *rising* edge counts: the sensor was not `on` and now is. An
        update that leaves the state `on` (an attribute delta, or the whole
        snapshot re-delivered on a resubscribe) is not somebody arriving.
        Entities in their baseline window are recorded and nothing more.
        """
        self._note_asleep(changed)
        rising: set[str] = set()
        for entity_id, state in changed.items():
            new = (state or {}).get("state")
            prev = self._seen.get(entity_id)
            self._seen[entity_id] = new
            if entity_id in self._baselining:
                self._baselining.discard(entity_id)
                continue
            if new == "on" and prev != "on":
                rising.add(entity_id)
        if not rising:
            return 0

        acted = 0
        for panel in self._panels.list():
            try:
                acted += self._wake_on_edge(panel, rising)
            except Exception:  # noqa: BLE001 - one bad panel must not stop the rest
                log.exception("screen_panel_failed", panel=panel.id)
        return acted

    def _note_asleep(self, changed: dict[str, dict]) -> None:
        """A night entity reading a night state, between ticks too: a short
        `asleep` that the 5 s tick could miss still counts as asleep first."""
        now = None
        for panel in self._panels.list():
            try:
                entity = panel.screen.night_follows
                if entity and entity in changed and (
                    (changed[entity] or {}).get("state") in panel.screen.night_states
                ):
                    now = now or self._clock()
                    self._asleep_seen[panel.id] = (entity, now)
            except Exception:  # noqa: BLE001 - one bad panel must not stop the rest
                log.debug("screen_asleep_unread", panel=getattr(panel, "id", None))

    def _wake_on_edge(self, panel: Panel, rising: set[str]) -> int:
        policy = panel.screen
        for entity_id in policy.wake_on:
            if entity_id not in rising:
                continue
            if self.is_night(panel) and not policy.wake_on_during_night:
                # Motion at 3am must not light up a bedroom. This is the
                # whole reason presence-wake is per-window rather than
                # global.
                log.debug("presence_wake_suppressed_at_night", panel=panel.id)
                continue
            reason = f"wake_on:{entity_id}"
            self.note_activity(panel.id, source=reason)
            return self._apply(panel, AWAKE, reason=reason)
        return 0

    # --- the decision -----------------------------------------------------

    def is_night(self, panel: Panel, now: datetime | None = None) -> bool:
        """Is it night for this panel — the one place that decides.

        The clock window alone, unless the panel follows a household entity
        (`night_follows`, the bedroom's `input_select.sleep_state`): then a
        state in `night_states` is night whatever the clock says, and a state
        in `wake_states` is day *if it changed after the window opened* —
        somebody got up. Everything else is the window's call: a wake state
        that has not moved since before the window (the sleep detector missed
        bedtime), an in-between state like `watching`, and an entity HA does
        not know or cannot read.
        """
        now = now or self._clock()
        policy = panel.screen
        window = policy.is_night(now.time())
        if not policy.night_follows or self._states is None:
            return window
        state = self._states.get(policy.night_follows) or {}
        value = state.get("state")
        if value in (None, "unknown", "unavailable"):
            return window
        if value in policy.night_states:
            self._asleep_seen[panel.id] = (policy.night_follows, now)
            return True
        if not window:
            return False
        if value not in policy.wake_states:
            return True
        opened = policy.window_opened(now)
        changed = _instant(state.get("last_changed"))
        if changed is None or opened is None:
            return True
        # A naive clock is local wall time (the tests' clocks are naive).
        opened = _aware(opened)
        if changed < opened:
            return True
        # Somebody got up — or the entity is flapping (#105): `awake` <->
        # `watching` twenty times between 11 PM and 3 AM woke the Frame each
        # time. A wake counts only after a night state this night, and only
        # once it has held for `wake_hold_minutes`.
        asleep = self._asleep_seen.get(panel.id)
        if asleep is None or asleep[0] != policy.night_follows or _aware(asleep[1]) < opened:
            return True
        if (_aware(now) - changed).total_seconds() < policy.wake_hold_minutes * 60:
            return True
        self._note_night_wake(panel, str(value), now, opened)
        return False

    def _note_night_wake(self, panel: Panel, value: str, now: datetime, opened: datetime) -> None:
        """Remember (once a night) that the night entity ended this night."""
        last = self._night_wake.get(panel.id)
        if last is not None and last["opened"] == opened:
            return
        self._night_wake[panel.id] = {
            "at": now, "entity": panel.screen.night_follows, "state": value, "opened": opened,
        }
        log.info("panel_night_wake", panel=panel.id, entity=panel.screen.night_follows,
                 state=value)

    def night_wake(self, panel_id: str) -> dict[str, Any] | None:
        """Why this screen woke inside its night window, the last time it did:
        `{at, entity, state}` — for the admin, while it is the latest night's."""
        last = self._night_wake.get(panel_id)
        if last is None:
            return None
        if (_aware(self._clock()) - _aware(last["at"])).total_seconds() > 18 * 3600:
            return None
        return {"at": last["at"], "entity": last["entity"], "state": last["state"]}


    def desired_state(self, panel: Panel, now: datetime | None = None) -> str:
        now = now or self._clock()
        policy = panel.screen
        self._okwake_stage.pop(panel.id, None)

        # A panel that cannot be woken must not be put to sleep.
        #
        # The kitchen touchscreen disconnected and never came back. The panel
        # slept on schedule with nothing left that could wake it: no evdev
        # event, and no pointer event either, because the browser was reading
        # the same dead device. It took a power cut to recover, which is a
        # worse outcome than a panel that simply stays lit — a lit panel is a
        # nuisance, a dark unresponsive one is broken.
        #
        # Above the night branch on purpose. It used to sit below, argued as
        # "at 3am nobody is trying to wake it" — which defeated the guard for
        # nine hours a day, and night is exactly when a wedged touchscreen is
        # discovered by someone tapping a dark panel that cannot answer. The
        # power cut it takes to recover costs the same at 3am as at 3pm.
        #
        # Absent means no agent has ever said, which is not the same as broken:
        # a panel driven only from Home Assistant has no agent to ask.
        if self._wake_ok.get(panel.id) is False:
            return self._decide(panel, AWAKE, "cannot_wake")

        # A person turned it on at night (#104): it stays on until the hold's
        # deadline or the morning, whichever comes first. Only night needs it —
        # by day the "on" restarted the idle clock like a tap does.
        held = self._hold.get(panel.id)
        if held is not None:
            if now < held and self.is_night(panel, now):
                return self._decide(panel, AWAKE, "hold")
            self._end_hold(panel.id, why="expired" if now >= held else "morning")

        # An external override (`force`) wins until a person or the night
        # boundary ends it. Below the wake guard on purpose: an automation
        # must not be able to sleep a panel that nothing can wake.
        override = self._override.get(panel.id)
        if override is not None:
            target, was_night = override
            if self.is_night(panel, now) == was_night:
                return self._decide(panel, target, f"override:{target}")
            # The schedule crossed a boundary the override predates; the
            # household's own night policy takes back over.
            self._override.pop(panel.id, None)

        # Night changes how fast the panel sleeps, not whether it can be used.
        #
        # It used to return `night_mode` unconditionally — "a bedroom panel at
        # 2am should be dark whether or not someone touched it a minute ago".
        # True at 2am and wrong at 11pm: the desk went to its idle screen while
        # it was being used, because a tap woke the panel and the very next
        # tick read "night" and put the sleeping face back over their hand.
        # `night_idle_seconds` existed on the model for exactly this and had no
        # consumer here; only the Pi agent's local backlight policy read it.
        #
        # The ok-to-wake clock (#136) rests the screen the same way, on its
        # picture instead of the night's face, from its own start to the end
        # of its OK time: a tap still gets the board for `night_idle_seconds`.
        night = self.is_night(panel, now)
        wake_stage = self.okwake_stage(panel, now, night=night)
        if night or wake_stage is not None:
            if policy.night_idle_seconds > 0:
                last = self._last_activity.get(panel.id)
                if last is None:
                    # Same reading as the day branch below: "never seen" is
                    # just-active, not infinitely idle, so a server restarting
                    # at night does not blank a panel out from under a user.
                    # A guess, kept but never sent (`_guessed`).
                    self._last_activity[panel.id] = now
                    self._guessed.add(panel.id)
                    return self._decide(panel, AWAKE, "first_tick")
                if (now - last).total_seconds() < policy.night_idle_seconds:
                    return self._decide(panel, AWAKE, "night_grace")
            if wake_stage is not None:
                # A lit black page; the page draws the picture over it
                # (`_apply` says so in the directive). `black` and not a mode
                # of its own, so an agent or an older page that has never
                # heard of the clock rests dark, and nothing else.
                self._okwake_stage[panel.id] = wake_stage
                return self._decide(panel, "black", f"ok_to_wake:{wake_stage}")
            return self._decide(panel, policy.night_mode, "night")

        # Somebody is standing there, so the clock does not run.
        #
        # USER-REPORTED: "we don't want tablets to sleep if there is motion."
        # Presence-wake is edge-triggered — it fires when a sensor goes `on`
        # and never again — so standing still in front of a panel emits no
        # change, refreshes no activity clock, and the screen idles out from
        # under you. Walking about keeps it lit only because walking about
        # keeps re-triggering the sensor.
        #
        # The activity clock is refreshed on every held tick, so that when the
        # room empties the normal `idle_seconds` countdown starts from the
        # moment they left. It used to count from the last presence *edge*
        # instead: stand still for twenty minutes and the moment the sensor
        # cleared, the clock read twenty minutes idle and the panel rested
        # under the person walking away from it.
        if policy.stay_awake_while_present and self._present(panel):
            self._last_activity[panel.id] = now
            return self._decide(panel, AWAKE, "present")

        if policy.idle_seconds > 0:
            last = self._last_activity.get(panel.id)
            if last is None:
                # First tick: treat "never seen" as just-active rather than
                # infinitely idle, or every panel blanks on server restart.
                # Nor does it wake one: the guess is kept, never sent.
                self._last_activity[panel.id] = now
                self._guessed.add(panel.id)
                return self._decide(panel, AWAKE, "first_tick")
            if (now - last).total_seconds() >= policy.idle_seconds:
                return self._decide(panel, policy.idle_mode, "idle")

        return self._decide(panel, AWAKE, "activity")

    # --- the ok-to-wake clock (#136) ---------------------------------------

    def okwake_policy(self, panel: Panel) -> ScreenPolicy:
        """The screen's policy with the clock it shows: its own, or that of the
        child whose room it is in (#136, rules/okwake.py `policy_for`)."""
        if panel.screen.ok_to_wake.enabled or self.people is None:
            return panel.screen
        # Read at most every few seconds: every screen asks on every tick.
        at = time.monotonic()
        if self._people_read is None or at - self._people_read[0] > PEOPLE_FRESH_SECONDS:
            try:
                self._people_read = (at, list(self.people()))
            except Exception:  # noqa: BLE001 - a screen without the child's clock is still a screen
                log.exception("ok_to_wake_people_unread")
                return panel.screen
        return okwake.policy_for(panel.screen, panel.room_id, self._people_read[1])

    def okwake_stage(
        self, panel: Panel, now: datetime | None = None, *, night: bool | None = None
    ) -> str | None:
        """The clock's stage for this screen now (rules/okwake.py), or None."""
        policy = self.okwake_policy(panel)
        if not policy.ok_to_wake.enabled:
            return None
        now = now or self._clock()
        if night is None:
            night = self.is_night(panel, now)
        return okwake.stage(policy, now, asleep=night)

    def _okwake_face(self, panel: Panel, target: str) -> tuple[dict[str, Any], int] | None:
        """What the page is told with the black page it rests on, and the
        backlight under it; None when this rest is not the clock's."""
        at = self._okwake_stage.get(panel.id)
        if target != "black" or at is None:
            return None
        policy = self.okwake_policy(panel)
        if at == okwake.OK:
            # Time to get up: the level the screen wears at this hour.
            night = self.is_night(panel)
            level = panel.screen.night_brightness if night else self._day_level(panel)
        else:
            level = okwake.face_level(policy)
        return {**okwake.schedule(policy), "stage": at}, level

    def _okwake_follow_light(self, panel: Panel) -> None:
        """Set the clock's light on a stage this process saw begin."""
        config = self.okwake_policy(panel).ok_to_wake
        if not config.enabled or not config.light:
            self._okwake_light.pop(panel.id, None)
            return
        at = self.okwake_stage(panel)
        if panel.id not in self._okwake_light:
            self._okwake_light[panel.id] = at
            return
        if self._okwake_light[panel.id] == at:
            return
        self._okwake_light[panel.id] = at
        call = okwake.light_call(config, at)
        if call is None or self._services is None:
            return
        service, data = call
        caller = f"{okwake.CALLER_PREFIX}{panel.id}"

        async def send() -> None:
            try:
                await self._services.call(
                    "light", service, service_data=data,
                    target={"entity_id": config.light}, caller=caller,
                )
            except Exception as exc:  # noqa: BLE001 - the picture turns either way
                log.warning("ok_to_wake_light_failed", panel=panel.id, error=str(exc))

        log.info("ok_to_wake_light", panel=panel.id, stage=at or "done", service=service)
        coro = send()
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()  # no loop (a synchronous caller): nothing could be called
            return
        self._light_tasks.add(task)
        task.add_done_callback(self._light_tasks.discard)

    def _decide(self, panel: Panel, target: str, reason: str) -> str:
        """Record why, so the transition line can say it."""
        self._reason[panel.id] = reason
        return target

    def tick(self) -> int:
        """Recompute every panel. Returns how many changed."""
        changed = 0
        for panel in self._panels.list():
            try:
                changed += self._apply(panel, self.desired_state(panel))
                if panel.id not in self._okwake_sent:
                    # Under the ok-to-wake picture the level is the clock's.
                    self._follow_brightness(panel)
                    self._follow_dimmer(panel)
                self._okwake_follow_light(panel)
            except Exception:  # noqa: BLE001 - one bad panel must not stop the rest
                log.exception("screen_panel_failed", panel=panel.id)
        return changed

    # --- brightness from a Home Assistant entity (#85) ----------------------

    @staticmethod
    def _follows(panel: Panel) -> bool:
        """Whether this screen's day brightness comes from an entity: only a
        screen an agent drives (a Pi, the tablet app) takes the level."""
        return panel.kind == "agent" and bool(panel.screen.brightness_follows)

    def followed_level(self, panel: Panel) -> int | None:
        """The level this screen's `brightness_follows` entity asks for now,
        `None` when it follows nothing or the entity has nothing to say."""
        policy = panel.screen
        if not self._follows(panel) or self._states is None:
            return None
        return brightness.level(
            policy.brightness_follows,
            self._states.get(policy.brightness_follows),
            policy.brightness_min,
            policy.brightness_max,
        )

    def _day_level(self, panel: Panel) -> int:
        """The level a lit screen wears outside its night: its entity's, the
        last one that entity gave while it cannot be read, else the day level."""
        level = self.followed_level(panel)
        if level is not None:
            self._followed[panel.id] = (level, self._clock())
            return level
        if self._follows(panel) and panel.id in self._followed:
            return self._followed[panel.id][0]
        day = panel.screen.day_brightness or 100
        frame = getattr(panel, "frame", None)
        if frame is not None:
            # A Frame's dimmer stretch of the day (#217).
            return frame.lit_level(self._clock().time(), day)
        return day

    @staticmethod
    def _windowed(panel: Panel) -> bool:
        """Whether this screen is a Frame with a dimmer window."""
        frame = getattr(panel, "frame", None)
        return frame is not None and bool(frame.dim_start and frame.dim_end)

    def _follow_dimmer(self, panel: Panel) -> None:
        """Between targets: a tablet Frame's dimmer window opens or closes.

        The tablet app keeps no schedule of its own, so the level for the hour
        is sent when it changes, to a lit screen outside its night. Only a
        Frame with a window (and once more when the window is taken away); a
        Pi's agent keeps the window itself, and a level that follows an entity
        is that entity's.
        """
        windowed = self._windowed(panel)
        if panel.platform not in APP_PLATFORMS or self._follows(panel) or (
            not windowed and panel.id not in self._dimmer_sent
        ):
            self._dimmer_sent.pop(panel.id, None)
            return
        if not self._lit(panel) or self.is_night(panel):
            # Forgotten: the first lit tick after the night sends the level
            # for the hour again, over the night's.
            self._dimmer_sent.pop(panel.id, None)
            return
        level = self._day_level(panel)
        if self._dimmer_sent.get(panel.id) == level:
            return
        if self._directives.brightness(panel.id, level):
            if windowed:
                self._dimmer_sent[panel.id] = level
            else:
                self._dimmer_sent.pop(panel.id, None)

    def _follow_brightness(self, panel: Panel) -> None:
        """Between targets: send the entity's level when it has moved.

        Every tick, so it is the tick that limits how chatty a jittery lux
        sensor can make a screen: a level goes out when it moved `STEP` points
        and `MIN_SECONDS` passed, or unchanged every `RESEND_SECONDS`. Nothing
        is sent to a screen that is off, dimmed or inside its night: night's
        own level stands until the night ends.
        """
        sent = self._followed.get(panel.id)
        if not self._follows(panel):
            if sent is not None:
                # The setting was cleared: back to the day level, once.
                del self._followed[panel.id]
                if self._lit(panel) and not self.is_night(panel):
                    self._directives.brightness(panel.id, panel.screen.day_brightness or 100)
            return
        if not self._lit(panel):
            return
        if self.is_night(panel):
            # Night began on a lit screen: a tablet gets its night level now
            # rather than at its next change of face (a Pi's night is its
            # agent's). Forgotten, so the first tick after night sends the
            # entity's level again.
            if sent is not None:
                del self._followed[panel.id]
                if panel.platform in APP_PLATFORMS:
                    self._directives.brightness(panel.id, panel.screen.night_brightness)
            return
        level = self.followed_level(panel)
        if level is None:
            return
        now = self._clock()
        if sent is not None:
            age = (now - sent[1]).total_seconds()
            moved = abs(level - sent[0]) >= brightness.STEP
            if not (moved and age >= brightness.MIN_SECONDS) and age < brightness.RESEND_SECONDS:
                return
        # A change from the level it already wears is walked to (the screen
        # ramps; one that cannot jumps). The first level, and the same level
        # said again, are at once: a Pi that woke at full is put right now.
        ramp = brightness.RAMP_MS if sent is not None and level != sent[0] else 0
        if self._directives.brightness(panel.id, level, ramp_ms=ramp):
            self._followed[panel.id] = (level, now)

    def _lit(self, panel: Panel) -> bool:
        """Whether the last target sent leaves the backlight at a day level."""
        if panel.id in self._guessed:
            return False
        return self._applied.get(panel.id) not in (None, "off", "dim")

    # --- output -----------------------------------------------------------

    def applied(self, panel_id: str) -> str | None:
        """The last target actually asserted to this panel, `None` before any.

        Public because two other surfaces need the answer: the agent's
        heartbeat reply (so a screen change lands even with a dead socket, the
        same way `dashboard_id` rides it) and the runtime's `shown` echo.
        """
        if panel_id in self._guessed:
            # A guess is no opinion: the agent keeps its backlight as it is.
            return None
        return self._applied.get(panel_id)

    def shown_matches(self, panel_id: str, shown: str) -> bool | None:
        """Does the runtime's declared screensaver mode agree with the target?

        `shown` is the mode string exactly as the runtime's screensaver module
        names it; `None` means there is no applied target to disagree with.
        The mapping mirrors `_apply`: `awake` and `dim` leave the page on the
        dashboard (the runtime calls that face `off` or `awake`), `off` sends
        the black face, and every other target is the mode itself.
        """
        if panel_id in self._guessed:
            return None
        target = self._applied.get(panel_id)
        if target is None:
            return None
        return _shows(target, shown)

    def force(self, panel_id: str, target: str, *, source: str = "external") -> None:
        """An external screen command — the HA MQTT switch, a rule — through
        the scheduler rather than around it.

        Around it was the bug: the bridge pushed `screensaver on` and
        `screen_power off` directly on the bus, `_applied` still read `awake`,
        so the next tick saw nothing to do and a *touch* short-circuited on
        "no change" — the panel was dark with the server believing it awake,
        and the one gesture that should always work emitted nothing.

        `awake` reads as a person's decision: it clears any override and
        restarts the idle clock, exactly like a tap. Anything else is recorded
        as an override that `desired_state` honors until a person or the
        night boundary ends it — without that, the 5s tick would revert a
        legitimate automation's screen-off before anyone saw it.
        """
        panel = self._panels.get(panel_id)
        if panel is None:
            return
        if target == AWAKE:
            self.note_activity(panel_id, source=source)
            if source in MANUAL_SOURCES:
                self._start_hold(panel)
        elif self._wake_ok.get(panel_id) is False:
            # A panel that cannot be woken must not be put to sleep, whoever
            # is asking. Refused outright rather than applied-then-reverted,
            # which would blink the screen for a tick.
            log.warning("screen_override_refused", panel=panel_id, target=target,
                        reason="panel cannot be woken")
            return
        else:
            # A person's "off" ends their own "on" hold; it then holds as an
            # override until the next night boundary (by day: the night, and
            # with it the next scheduled "on" in the morning).
            self._end_hold(panel_id, why=f"force:{source}")
            self._override[panel_id] = (
                target, self.is_night(panel)
            )
        # Forget first, so `_apply` re-asserts even an unchanged target — an
        # external command deserves a fresh directive, not a short-circuit.
        self._okwake_stage.pop(panel_id, None)
        self._applied.pop(panel_id, None)
        self._apply(panel, target, reason=f"force:{source}")

    # --- a person's "on" at night (#104) ----------------------------------

    def _start_hold(self, panel: Panel) -> None:
        """Hold a manual "on" through the night window, for MANUAL_HOLD_SECONDS
        or until the window closes, whichever comes first. Nothing by day."""
        now = self._clock()
        if not self.is_night(panel, now):
            self._end_hold(panel.id, why="day")
            return
        until = now + timedelta(seconds=MANUAL_HOLD_SECONDS)
        closes = panel.screen.window_closes(now)
        if closes is not None:
            until = min(until, closes)
        self._hold[panel.id] = until
        log.info("panel_screen_hold", panel=panel.id, until=until.isoformat())
        self._report_hold(panel.id, until)

    def _end_hold(self, panel_id: str, *, why: str) -> bool:
        if self._hold.pop(panel_id, None) is None:
            return False
        log.info("panel_screen_hold_ended", panel=panel_id, reason=why)
        self._report_hold(panel_id, None)
        return True

    def _report_hold(self, panel_id: str, until: datetime | None) -> None:
        if self.on_hold is None:
            return
        try:
            self.on_hold(panel_id, until)
        except Exception:  # noqa: BLE001 - reporting must not undo the hold
            log.exception("screen_hold_report_failed", panel=panel_id)

    def hold(self, panel_id: str) -> datetime | None:
        """Until when a person's "on" holds this panel awake, or None."""
        until = self._hold.get(panel_id)
        if until is None or self._clock() >= until:
            return None
        return until

    def end_hold(self, panel_id: str, *, source: str = "admin") -> bool:
        """End now: the schedule takes the panel back at once. False when
        there was no hold to end."""
        if not self._end_hold(panel_id, why=f"ended:{source}"):
            return False
        panel = self._panels.get(panel_id)
        if panel is not None:
            now = self._clock()
            if self.is_night(panel, now):
                # Now, not after the night's grace: the "on" restarted the
                # activity clock, and End now means the night face at once.
                self._last_activity[panel_id] = now - timedelta(
                    seconds=panel.screen.night_idle_seconds
                )
            self._apply(panel, self.desired_state(panel, now))
        return True

    def resend(self, panel_id: str) -> None:
        """Re-send the current screen state to a panel that has just connected.

        Directives are only sent when the target *changes*, which is right for
        a panel that has been listening the whole time and wrong for one that
        has just arrived. A browser connecting after the change — a reboot, a
        kiosk restart, a reconnect — never learned that the house was in its
        night state, and showed the full dashboard until the next transition
        hours later.

        Found on the bedroom panel: the scheduler logged `target=night` once at
        startup, and every browser that connected afterwards sat on the day
        dashboard behind an 8% backlight.
        """
        target = self._applied.get(panel_id)
        if target is None or panel_id in self._guessed:
            # Nothing decided, or only the first tick's guess: the panel
            # arriving is about to say what it shows (`note_shown`), and a
            # guess pushed onto it now is what woke the resting kitchen on
            # every server restart.
            return
        panel = self._panels.get(panel_id)
        if panel is None:
            return
        # Forget first, so `_apply` does not short-circuit on "no change".
        self._applied.pop(panel_id, None)
        self._apply(panel, target, reason="resend")

    def _apply(self, panel: Panel, target: str, *, reason: str | None = None) -> int:
        previous = self._applied.get(panel.id)
        # The ok-to-wake picture rides on the black page (#136): a rest that
        # becomes the clock's, stops being it, or whose schedule or level
        # changed is a new instruction though the target reads the same.
        face = self._okwake_face(panel, target)
        told = (face[0], face[1]) if face is not None else None
        had_face = panel.id in self._okwake_sent
        if previous == target and told == self._okwake_sent.get(panel.id):
            return 0
        if panel.id in self._guessed:
            if target == AWAKE:
                # Kept, not sent (`_guessed`): nothing has said the panel is
                # in use, and sending it would wake a panel resting since
                # before the restart.
                self._applied[panel.id] = AWAKE
                return 0
            # The guess ran its course (the idle window passed with no
            # word): the schedule's own target is a decision, sent as usual.
            self._guessed.discard(panel.id)
        # An undelivered *episode* is keyed by panel, not by target: a dead
        # tablet flips between awake and its resting face on the schedule
        # all week, and one warning per outage is the point.
        retrying = panel.id in self._undelivered

        if target == AWAKE:
            delivered = self._directives.screensaver(panel.id, "off")
            self._screen_switch(panel, on=True)
        elif target == "off":
            # Both halves: the page stops rendering *and* the backlight goes.
            # Either alone leaves half the cost, and a lit backlight over a
            # black page is the wallpanel behavior FR-P-2 replaces.
            delivered = self._directives.screensaver(panel.id, "on", mode="black")
            self._screen_switch(panel, on=False)
        elif target == "dim":
            # The one mode that must not touch the page. `dim` means "this
            # dashboard, quieter" — the agent drops the backlight and the
            # runtime keeps rendering, so a glance shows the real thing and a
            # tap lands on the control you were looking at.
            #
            # It went through the branch below first, which sent
            # `screensaver on mode=dim`; the runtime does not know that mode
            # and fell back to a black page. The panel went genuinely dark,
            # which is exactly what `dim` exists not to do.
            delivered = self._directives.screensaver(panel.id, "off", dimmed=True)
            self._screen_switch(panel, on=True)
            # The number itself, and after the power-on: this branch used to
            # promise "the agent drops the backlight" while no message ever
            # said so, and the power-on above makes the agent restore full day
            # brightness — so `dim` was day brightness with extra steps.
            # Ordered after `screen_power` because the agent's power-on restore
            # would otherwise overwrite the level we just asked for.
            self._directives.brightness(panel.id, panel.screen.night_brightness)
            self._remember_backlight(panel, "dim")
        else:
            # A page mode: the runtime paints a resting face and the backlight
            # stays lit. Power is asserted *before* the page, and only when
            # the agent was last told off or dim (or never told at all) —
            # awake→ambient is one directive. It used to be the pair, page
            # then power, on every transition: the agent read the trailing
            # `screen_power on` as a person waking the panel, went to AWAKE,
            # reported `on`, and the HA screensaver switch said OFF for a
            # panel that was plainly resting.
            if self._backlight.get(panel.id) != "on":
                self._screen_switch(panel, on=True)
            delivered = self._directives.screensaver(
                panel.id,
                "on",
                mode=target,
                # The palette the resting screen wears — dark by default and by
                # direct instruction; `auto` follows the theme (the artifact's
                # per-theme rest tokens); `light` forces the light face.
                appearance=getattr(panel.screen, "idle_appearance", "dark"),
                # The clock's numbers and the server's time, so the page turns
                # the picture by itself (frontend runtime/okwake.js).
                okwake=(
                    {**face[0], "now": int(_aware(self._clock()).timestamp() * 1000)}
                    if face is not None else None
                ),
            )

        # The tablet app keeps no night of its own (the Pi agent dims itself on
        # its policy's window): it wears whatever level it was last sent, and
        # waking resets it to full. So a bedside's night face sat on a lit
        # backlight all night, a quarter of full under auto brightness, never
        # its `night_brightness` (owner, 2026-11-04). Every lit target carries
        # the level for the hour; a tap at 3 AM gets the night level back with
        # it, and the first one after night puts the day level back.
        #
        # A screen whose brightness follows an entity (#85) is sent that level
        # the same way, a Pi included: its agent puts its own full day level
        # back on waking. A Pi's night is still its agent's.
        if face is not None:
            # Every kind of screen, a Pi included: its agent's own night level
            # is the ceiling, and the clock's may be lower (`face_level`).
            self._directives.brightness(panel.id, face[1])
        elif target not in ("off", "dim"):
            if had_face and target != AWAKE and panel.platform not in APP_PLATFORMS:
                # Out of the clock's rest onto another face: the level for
                # the hour, which nothing else puts back on a Pi.
                self._directives.brightness(
                    panel.id,
                    panel.screen.night_brightness if self.is_night(panel)
                    else self._day_level(panel),
                )
            if panel.platform in APP_PLATFORMS:
                night = self.is_night(panel)
                if night:
                    # Night's level stands until morning, when the entity's
                    # is sent afresh (`_follow_brightness`).
                    self._followed.pop(panel.id, None)
                level = panel.screen.night_brightness if night else self._day_level(panel)
                self._directives.brightness(panel.id, level)
                if not night and self._windowed(panel):
                    # What `_follow_dimmer` compares the next ticks against.
                    self._dimmer_sent[panel.id] = level
            elif self._follows(panel) and not self.is_night(panel):
                self._directives.brightness(panel.id, self._day_level(panel))

        # Delivery is what makes a target *applied*. The desk went dark for a
        # day because `send()` returned 0 all afternoon and nothing looked:
        # the target was recorded as applied, so every later tick and touch
        # short-circuited on "no change" while the glass showed the old face.
        #
        # Two distinct failures, handled differently. Zero subscribers means
        # nobody heard: do not record the target, so the next tick retries
        # into the (cheap, empty) bus until something connects. An agent-kind
        # panel whose *agent* is missing still has a browser listening — the
        # page half landed — so the target is recorded to spare the browser a
        # re-send every tick, and the agent's own (re)connect re-asserts it.
        # A Fully tablet's "agent" is the bridge's in-process subscription,
        # which is always there; for a tablet, missing means offline.
        agent_missing = (
            panel.kind == "agent" and not self._directives.has_agent(panel.id)
        ) or (panel.kind in ("fully", "kiosk") and not panel.is_online)
        if delivered == 0:
            self._applied.pop(panel.id, None)
            self._okwake_sent.pop(panel.id, None)
        else:
            self._applied[panel.id] = target
            if told is not None:
                self._okwake_sent[panel.id] = told
            else:
                self._okwake_sent.pop(panel.id, None)

        if delivered == 0 or agent_missing:
            if not retrying:
                self._undelivered[panel.id] = target
                log.warning(
                    "panel_screen_target_undelivered",
                    panel=panel.id,
                    target=target,
                    delivered=delivered,
                    agent_connected=not agent_missing,
                )
            return 0 if retrying else 1

        self._undelivered.pop(panel.id, None)
        reason = reason or self._reason.get(panel.id, "resend")
        if target == AWAKE and reason in ("activity", "night_grace"):
            # The clock says "recently active"; the source says who.
            reason = f"activity:{self._activity_source.get(panel.id, 'unknown')}"
        now = self._clock()
        if target == AWAKE:
            rested_at = self._rested_at.pop(panel.id, None)
            if rested_at is not None:
                gap = (now - rested_at).total_seconds()
                if 0 <= gap <= BOUNCE_WINDOW_SECONDS:
                    log.info("panel_bounce", panel=panel.id, gap=round(gap, 1), reason=reason)
        else:
            self._rested_at[panel.id] = now
        log.info("panel_screen_target", panel=panel.id, target=target, reason=reason)
        if previous != target:
            # (The clock's picture changing over the same black page is no wake.)
            self._restart_screen_on_wake(panel, previous, target, now)
        if self.on_target is not None:
            try:
                self.on_target(panel.id, target, self.is_night(panel, now), reason)
            except Exception:  # noqa: BLE001 - reporting must not undo the apply
                log.exception("screen_target_report_failed", panel=panel.id)
        return 1

    def _restart_screen_on_wake(
        self, panel: Panel, previous: str | None, target: str, now: datetime
    ) -> None:
        """Power-cycle the screen as it comes out of rest, when the panel asks.

        The desk's 7" monitor hangs black on the way back from a resting face
        — from night's black to the morning clock, from the idle clock to a
        touch — with its USB port powered, its touch alive and the page
        drawing; nothing on the Pi can see it, and a power cut is the only
        cure. Doing that at every wake costs a few dark seconds at the moment
        the screen might have stuck, and a touch on a stuck screen is itself
        a wake, so the cure follows the finger.

        Only after a rest of SCREEN_RESTART_MIN_REST_SECONDS: a wake seconds
        after the screen rested is not where the hang happens, and cycling on
        it turned a chattering wake source into a flickering monitor. A rest
        whose start this process never saw (it restarted meanwhile) counts as
        long: the cure is the safe side of not knowing.
        """
        began = self._rest_began.get(panel.id)
        if target in RESTING:
            self._rest_began.setdefault(panel.id, now)
        else:
            self._rest_began.pop(panel.id, None)
        if not (panel.screen_restart_on_wake and panel.screen_usb_port):
            return
        # Out of rest to the board (or dim), or out of night's black onto a
        # lit face: both are the picture coming back.
        waking = target not in RESTING or (previous == "black" and target != "off")
        if previous not in RESTING or not waking:
            return
        rested = (now - began).total_seconds() if began is not None else None
        if rested is not None and rested < SCREEN_RESTART_MIN_REST_SECONDS:
            log.info("panel_screen_restart_skipped", panel=panel.id,
                     rested=round(rested, 1), reason="short rest")
            return
        last = self._screen_restarted.get(panel.id)
        if last is not None and (now - last).total_seconds() < SCREEN_RESTART_MIN_SECONDS:
            return
        if not self._directives.has_agent(panel.id):
            return
        self._screen_restarted[panel.id] = now
        self._directives.send(panel.id, {"type": "screen_cycle", "port": panel.screen_usb_port})
        log.info("panel_screen_restarted_on_wake", panel=panel.id, previous=previous, target=target)

    def _screen_switch(self, panel: Panel, *, on: bool) -> None:
        """Tell the agent directly. We are not a Home Assistant automation.

        This used to call `switch.<panel.id>_screen` through HA, which was
        wrong twice over. The entity id was a guess — Home Assistant composes
        it from the *device* name, so a panel named "Kitchen Panel" produces
        `switch.kitchen_panel_screen`, not `switch.kitchen_screen`, and the
        call silently hit nothing. More importantly the round trip was pointless
        theater: we hold the agent's socket, so going server → HA → broker →
        server → agent to reach a process we are already connected to adds three
        hops and two failure modes.

        The MQTT switch exists so *Home Assistant automations* can drive the
        panel. It is an inbound control surface, not our outbound path.
        """
        self._directives.screen_power(panel.id, on)
        self._remember_backlight(panel, "on" if on else "off")

    def _remember_backlight(self, panel: Panel, state: str) -> None:
        # Only what an attached agent actually heard. A browser-only delivery
        # must not clear the debt: the agent's reconnect resend still owes it
        # the power-on, exactly as before.
        if self._directives.has_agent(panel.id):
            self._backlight[panel.id] = state


def _shows(target: str, shown: str) -> bool:
    """Is a page showing `shown` (its screensaver module's mode) on `target`?

    `awake` and `dim` leave the page on the dashboard (the runtime calls that
    face `off` or `awake`), `off` is the black face, and every other target is
    the mode itself.
    """
    if target in (AWAKE, "dim"):
        return shown in ("off", AWAKE)
    if target == "off":
        return shown == "black"
    return shown == target


def _aware(value: datetime) -> datetime:
    """A naive datetime is local wall time (the tests' clocks are naive)."""
    return value if value.tzinfo else value.astimezone()


def _instant(value: Any) -> datetime | None:
    """HA's `last_changed`: an epoch float from the compressed stream, an ISO
    string from a REST snapshot."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None
