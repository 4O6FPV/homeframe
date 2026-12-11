"""Per-panel screen policy — the kitchen and the bedroom from one code path.

The two panels are the test: same hardware, same agent, opposite behavior, and
the only difference is a record in the panel store.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from homeframe.app import create_app
from homeframe.core.directives import DirectiveBus
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.rules.screen import (
    AWAKE,
    SCREEN_RESTART_MIN_REST_SECONDS,
    SCREEN_RESTART_MIN_SECONDS,
    ScreenScheduler,
)
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from tests.doubles.recording_log import RecordingLog


class RecordingBus(DirectiveBus):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def for_panel(self, panel_id):
        return [d for target, d in self.sent if target == panel_id]

    def attach_agent(self, panel_id):
        """Stand an agent on the bus, so `has_agent` answers as it would with
        a Pi connected — the scheduler's backlight memory only records what
        an attached agent actually heard."""
        return self.subscribe(panel_id, lambda directive: None, kind="agent")


def recording_log(monkeypatch) -> RecordingLog:
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.rules.screen.log", recorder)
    return recorder


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    async def call(self, domain, service, *, target=None, service_data=None, caller=None):
        self.calls.append((domain, service, (target or {}).get("entity_id", "")))
        return {}


KITCHEN = ScreenPolicy(
    idle_seconds=900,
    idle_mode="clock",
    wake_on=["binary_sensor.kitchen_mmwave"],
)
BEDROOM = ScreenPolicy(
    idle_seconds=600,
    idle_mode="black",
    night_start="22:00",
    night_end="07:00",
    night_mode="off",
)


@pytest.fixture
def panels(tmp_path) -> PanelStore:
    store = PanelStore(JsonStore(tmp_path / "store"))
    store.save(Panel(id="kitchen", name="Kitchen", screen=KITCHEN))
    store.save(Panel(id="bedroom", name="Bedroom", screen=BEDROOM))
    return store


class Clock:
    def __init__(self, at: datetime) -> None:
        self.now = at

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        from datetime import timedelta

        self.now += timedelta(seconds=seconds)


def scheduler(panels, at="2026-07-26 12:00:00"):
    clock = Clock(datetime.fromisoformat(at))
    bus = RecordingBus()
    services = Services()
    return (
        ScreenScheduler(panels, None, bus, service_caller=services, clock=clock),
        bus,
        services,
        clock,
    )


def saver(bus, panel_id):
    """The last screensaver directive — the scheduler now sends two per change
    (page and backlight), so "the last one" is no longer the interesting one."""
    return [d for d in bus.for_panel(panel_id) if d["type"] == "screensaver"][-1]


# --- the two panels ---------------------------------------------------------


def test_a_panel_is_awake_on_the_first_tick(panels) -> None:
    """"Never seen activity" must not mean "infinitely idle", or every panel
    blanks the moment the server restarts."""
    sched, _bus, _services, _clock = scheduler(panels)
    assert sched.desired_state(panels.get("kitchen")) == AWAKE


# --- a server restart changes nothing on the glass (2026-11-26) ---------------


def test_a_restart_does_not_wake_a_resting_panel(panels) -> None:
    """The server restarted at night and the resting kitchen lit up: the first
    tick guessed "just used, awake", and the reconnecting panel was sent it.
    The guess is kept, never sent; the panel's first heartbeat says what it
    shows and how long it has been idle, and that is adopted as it stands."""
    sched, bus, _services, _clock = scheduler(panels)
    bus.attach_agent("kitchen")
    sched.tick()
    sched.resend("kitchen")  # the browser and the agent reconnecting
    assert bus.for_panel("kitchen") == []
    assert sched.applied("kitchen") is None, "a guess is no opinion for the agent"
    assert sched.shown_matches("kitchen", "clock") is None

    sched.note_shown("kitchen", {"screensaver": "clock", "active": False, "idle_ms": 86_400_000})
    for _ in range(3):
        sched.tick()
    assert bus.for_panel("kitchen") == []
    assert sched.applied("kitchen") == "clock"
    assert sched.shown_matches("kitchen", "clock") is True


def test_a_panel_heard_before_the_first_tick_is_adopted_too(panels) -> None:
    """The kitchen reconnected a second before the restarted scheduler's first
    tick (01:25:57 vs 01:25:58, 2026-11-27): its report comes first."""
    sched, bus, _services, _clock = scheduler(panels)
    sched.note_shown("kitchen", {"screensaver": "clock", "active": False, "idle_ms": 86_400_000})
    sched.tick()
    sched.resend("kitchen")
    # The connect's resend re-asserts the face it is already on (the runtime
    # takes that as an acknowledgment); nothing ever says "wake".
    savers = [d for d in bus.for_panel("kitchen") if d["type"] == "screensaver"]
    assert all(d["state"] == "on" and d["mode"] == "clock" for d in savers), savers
    assert sched.applied("kitchen") == "clock"


def test_a_restart_at_night_leaves_the_dark_bedroom_dark(panels) -> None:
    sched, bus, _services, _clock = scheduler(panels, at="2026-07-26 02:00:00")
    sched.tick()
    sched.resend("bedroom")
    assert bus.for_panel("bedroom") == []
    sched.note_shown("bedroom", {"screensaver": "black", "active": False, "idle_ms": 86_400_000})
    sched.tick()
    assert bus.for_panel("bedroom") == []
    assert sched.applied("bedroom") == "off"


def test_a_restart_does_not_rest_a_panel_in_use_either(panels) -> None:
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    sched.note_shown("kitchen", {"screensaver": "off", "active": True, "idle_ms": 0})
    sched.tick()
    assert bus.for_panel("kitchen") == []
    assert sched.applied("kitchen") == AWAKE
    # And its own idle clock carries on from there.
    clock.advance(901)
    sched.tick()
    assert saver(bus, "kitchen")["mode"] == "clock"


def test_the_idle_the_panel_reports_seeds_the_clock(panels) -> None:
    """Awake, untouched for ten minutes before the restart: five more and it rests."""
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    sched.note_shown("kitchen", {"screensaver": "off", "active": False, "idle_ms": 600_000})
    sched.tick()
    assert bus.for_panel("kitchen") == []
    clock.advance(301)
    sched.tick()
    assert saver(bus, "kitchen")["mode"] == "clock"


def test_a_panel_resting_on_another_face_is_sent_the_policy_once(panels) -> None:
    sched, bus, _services, _clock = scheduler(panels)
    sched.tick()
    sched.note_shown("kitchen", {"screensaver": "photos", "active": False, "idle_ms": 86_400_000})
    sched.tick()
    sched.tick()
    savers = [d for d in bus.for_panel("kitchen") if d["type"] == "screensaver"]
    assert [d.get("mode") for d in savers] == ["clock"]


def test_a_guessed_panel_that_never_reports_still_rests_on_schedule(panels) -> None:
    """A panel with no runtime heartbeat (an HA-driven tablet) keeps the old
    reading: "never seen" is just-active, and it rests when the window passes."""
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(901)
    sched.tick()
    assert saver(bus, "kitchen")["mode"] == "clock"


def test_a_person_settles_the_guess_and_the_wake_is_sent(panels) -> None:
    sched, bus, _services, _clock = scheduler(panels)
    sched.tick()
    sched.note_activity("kitchen", source="browser_activity")
    sched.tick()
    assert saver(bus, "kitchen")["state"] == "off"
    assert sched.applied("kitchen") == AWAKE


def test_kitchen_shows_a_clock_after_its_idle_window(panels) -> None:
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(901)
    sched.tick()
    directive = saver(bus, "kitchen")
    assert directive["state"] == "on"
    assert directive["mode"] == "clock"


def test_kitchen_stays_lit_while_the_screen_is_on_for_the_clock(panels) -> None:
    """A clock screensaver still needs the backlight — and the backlight is
    already lit, because the wake a person made asserted it.

    The transition used to send the pair, page then power, every time. Agent
    0.2.1 read the trailing `screen_power on` as a person waking the panel,
    went to AWAKE, reported `on`, and the HA screensaver switch said OFF for a
    panel that was plainly resting. With the agent attached and last told
    "on", awake→clock is one directive: the page.
    """
    sched, bus, _services, clock = scheduler(panels)
    drop = bus.attach_agent("kitchen")
    try:
        sched.tick()
        assert bus.for_panel("kitchen") == [], "the first tick's guess is never sent"
        sched.note_activity("kitchen", source="agent_touched")
        sched.tick()
        powers = [d for d in bus.for_panel("kitchen") if d["type"] == "screen_power"]
        assert powers[-1]["on"] is True, "a person's AWAKE lights the backlight"

        before = len(bus.for_panel("kitchen"))
        clock.advance(901)
        sched.tick()
        sent = bus.for_panel("kitchen")[before:]
        assert [d["type"] for d in sent] == ["screensaver"], sent
        assert sent[0]["mode"] == "clock"
    finally:
        drop()


def test_bedroom_goes_truly_dark_at_night(panels) -> None:
    """FR-P-3: the backlight, not a black div.

    The scheduler tells the agent directly rather than routing through Home
    Assistant. Going server -> HA -> broker -> server -> agent to reach a
    process we already hold a socket to is three extra hops and two extra
    failure modes, and the entity id it would have to name is composed by HA
    from the device name — so it was a guess that silently hit nothing.
    """
    sched, bus, _services, _clock = scheduler(panels, at="2026-07-26 23:30:00")
    # Idle since long before the window opened — the settled night state, not
    # the `night_idle_seconds` grace a fresh touch (or a fresh server) buys.
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    sched.tick()
    kinds = {d["type"]: d for d in bus.for_panel("bedroom")}
    assert kinds["screensaver"]["mode"] == "black"
    assert kinds["screen_power"]["on"] is False


def test_a_touch_at_night_holds_the_dashboard_then_lets_it_sleep(panels) -> None:
    """Night changes how fast the panel sleeps, not whether it can be used.

    USER-REPORTED, from the desk: the panel went to its idle screen while it
    was being used. Night used to outrank activity outright, so a tap at 23:00
    woke the panel and the very next tick read "night" and put the sleeping
    face back over their hand. `night_idle_seconds` had said otherwise on the
    model all along; nothing on the server consulted it.
    """
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 23:00:00")
    sched.note_activity("bedroom")
    assert sched.desired_state(panels.get("bedroom")) == AWAKE

    # Still in use ten seconds later; still the dashboard.
    clock.advance(10)
    assert sched.desired_state(panels.get("bedroom")) == AWAKE

    # The night idle window (60s default) runs out, and only then the face.
    clock.advance(60)
    assert sched.desired_state(panels.get("bedroom")) == "off"


def test_day_idle_is_unchanged_by_the_night_clock(panels) -> None:
    # The bedroom's daytime countdown is still `idle_seconds` (600), not the
    # much shorter night one.
    sched, _bus, _services, clock = scheduler(panels)
    sched.note_activity("bedroom")
    clock.advance(599)
    assert sched.desired_state(panels.get("bedroom")) == AWAKE
    clock.advance(2)
    assert sched.desired_state(panels.get("bedroom")) == "black"


def test_the_night_window_wraps_midnight(panels) -> None:
    for at, expected in (
        ("2026-07-26 21:59:00", AWAKE),
        ("2026-07-26 22:01:00", "off"),
        ("2026-07-26 03:00:00", "off"),
        ("2026-07-26 07:01:00", AWAKE),
    ):
        sched, _bus, _services, clock = scheduler(panels, at=at)
        # The same history at every probe: a touch five minutes back — recent
        # enough to hold the day's 600s idle window, long past night's 60s.
        sched._last_activity["bedroom"] = clock.now - timedelta(seconds=300)
        assert sched.desired_state(panels.get("bedroom")) == expected, at


def test_kitchen_has_no_night_window_so_never_blanks_for_the_clock(panels) -> None:
    sched, _bus, _services, _clock = scheduler(panels, at="2026-07-26 03:00:00")
    assert sched.desired_state(panels.get("kitchen")) == AWAKE


# --- waking -----------------------------------------------------------------


def test_mmwave_presence_wakes_the_kitchen(panels) -> None:
    """An mmWave sensor sees someone walk in before they reach the glass, which
    is the difference between a panel that is useful on arrival and one you
    have to prod."""
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(901)
    sched.tick()
    assert saver(bus, "kitchen")["state"] == "on"

    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    assert saver(bus, "kitchen")["state"] == "off"


def test_presence_does_not_wake_a_bedroom_at_night(panels) -> None:
    """Rolling over at 3am must not light the room up. This is why
    presence-wake is per-window rather than global."""
    panels.save(
        Panel(
            id="bedroom",
            name="Bedroom",
            screen=BEDROOM.model_copy(update={"wake_on": ["binary_sensor.bedroom_mmwave"]}),
        )
    )
    sched, bus, _services, _clock = scheduler(panels, at="2026-07-26 03:00:00")
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    sched.tick()
    assert saver(bus, "bedroom")["state"] == "on"

    sched.on_state_change({"binary_sensor.bedroom_mmwave": {"state": "on"}})
    assert saver(bus, "bedroom")["state"] == "on", "presence must not wake it"


def test_a_deliberate_tap_wakes_it_even_at_night(panels) -> None:
    """The one signal that is unambiguously a person choosing to use the panel.

    A tap reaches the scheduler through the agent's own report
    (`touched=true` → `note_activity`), not through a Home Assistant entity:
    the `binary_sensor.<id>_touch` the scheduler used to watch never existed
    under that name, so the report path is the only one there has ever been.
    """
    sched, bus, _services, _clock = scheduler(panels, at="2026-07-26 03:00:00")
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    sched.tick()
    sched.note_activity("bedroom", source="agent_touched")
    sched.tick()
    sent = bus.for_panel("bedroom")
    assert [d for d in sent if d["type"] == "screensaver"][-1]["state"] == "off"
    assert [d for d in sent if d["type"] == "screen_power"][-1]["on"] is True

    # And the wake *sticks*: the next tick sees the touch on the activity
    # clock and keeps the dashboard up, rather than reading "night" and putting
    # the sleeping face back over the hand that just tapped — the desk bug.
    assert sched.desired_state(panels.get("bedroom")) == AWAKE


def test_an_entity_turning_off_does_not_wake_anything(panels) -> None:
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(901)
    sched.tick()
    before = len(bus.for_panel("kitchen"))
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "off"}})
    assert len(bus.for_panel("kitchen")) == before


# --- chattiness -------------------------------------------------------------


def test_repeated_ticks_do_not_republish(panels) -> None:
    """The scheduler runs on a timer; re-sending the same directive every tick
    would make the server the noisiest thing on the panel's socket."""
    sched, bus, _services, _clock = scheduler(panels)
    sched.tick()
    first = len(bus.sent)
    for _ in range(10):
        sched.tick()
    assert len(bus.sent) == first


def test_watched_entities_are_the_wake_sensors_and_nothing_else(panels) -> None:
    """The panel's own touch sensor is not subscribed. The id the scheduler
    guessed (`binary_sensor.<id>_touch`) never matched the one Home Assistant
    composes from the device name (`binary_sensor.kitchen_panel_touch`), so
    the subscription was dead fleet-wide — and a tap already reaches the
    scheduler through the agent's report before HA has published anything."""
    sched, _bus, _services, _clock = scheduler(panels)
    watched = sched.watched_entities()
    assert watched == {"binary_sensor.kitchen_mmwave"}


# --- the wiring, as against the scheduler ------------------------------------


def test_the_app_lifespan_starts_the_scheduler(settings) -> None:
    """The wiring, asserted directly.

    Everything below this line in this file was already tested and none of it
    ran: `desired_state` is correct, `_apply` sends the right directives, every
    case passes — and `tick()` had no caller anywhere in the codebase. So
    `idle_seconds`, `night_start`/`night_end` and `wake_on` had never once
    fired on a real panel, for months, with a green suite.

    A test that ticks a scheduler proves the scheduler. Only booting the app
    proves that anything ticks it.
    """
    from fastapi.testclient import TestClient

    app = create_app(settings)
    ctx = app.state.ctx
    assert ctx.screens.running is False

    with TestClient(app):
        assert ctx.screens.running is True

    # And released on shutdown: a background task that outlives the app keeps a
    # reference to the whole context alive.
    assert ctx.screens.running is False


@pytest.mark.asyncio
async def test_an_idle_panel_reaches_its_idle_mode(settings) -> None:
    """And the behavior, on a fast interval so the test is a second."""
    app = create_app(settings)
    ctx = app.state.ctx

    panel = Panel(
        id="hall",
        name="Hall",
        screen=ScreenPolicy(idle_seconds=1, idle_mode="ambient"),
    )
    ctx.panels.save(panel)

    received: list[dict] = []
    ctx.directives.subscribe("hall", received.append)

    # A fast tick so the test is a second rather than a minute; the interval is
    # the only thing being shortened, not the logic.
    await ctx.screens.start(interval=0.05)
    try:
        await asyncio.sleep(1.4)
    finally:
        await ctx.screens.stop()

    modes = [entry.get("mode") for entry in received if entry.get("type") == "screensaver"]
    assert "ambient" in modes, received


@pytest.mark.asyncio
async def test_stopping_the_scheduler_ends_its_loop(settings) -> None:
    app = create_app(settings)
    ctx = app.state.ctx
    ctx.panels.save(Panel(id="hall", name="Hall", screen=ScreenPolicy(idle_seconds=1)))

    await ctx.screens.start(interval=0.05)
    await ctx.screens.stop()

    received: list[dict] = []
    ctx.directives.subscribe("hall", received.append)
    await asyncio.sleep(0.4)

    # A background task surviving shutdown keeps a reference to the whole app
    # context alive, which in a test suite means every case after it shares it.
    assert received == []


@pytest.mark.asyncio
async def test_a_wake_entity_moving_wakes_the_panel_through_the_state_stream(
    settings,
) -> None:
    """The other half of the wiring: `on_state_change` had no subscriber."""
    app = create_app(settings)
    ctx = app.state.ctx
    ctx.panels.save(
        Panel(
            id="hall",
            name="Hall",
            screen=ScreenPolicy(
                idle_seconds=1,
                idle_mode="ambient",
                wake_on=["binary_sensor.hall_motion"],
            ),
        )
    )

    received: list[dict] = []
    ctx.directives.subscribe("hall", received.append)

    await ctx.screens.start(interval=0.05)
    try:
        await asyncio.sleep(1.4)
        assert any(entry.get("mode") == "ambient" for entry in received)

        received.clear()
        # Delivered the way HA delivers it, through the state store's listeners.
        ctx.states._emit(
            {"binary_sensor.hall_motion": {"entity_id": "binary_sensor.hall_motion",
                                           "state": "on", "attributes": {}}}
        )
        await asyncio.sleep(0.2)
    finally:
        await ctx.screens.stop()

    assert any(entry.get("state") == "off" for entry in received), received


# --- the watch list follows the fleet ----------------------------------------
#
# `start()` acquired the wake/touch entities exactly once, which held until the
# first edit: a panel created afterwards, or `wake_on` pointed at a fresh
# sensor, was never acquired — and under scoped subscriptions an unacquired
# entity never streams a change, so presence-wake for that panel simply never
# fired until the next server restart.


class LedgerStates:
    """Acquire/release ledger — the scheduler's side of the refcounted stream."""

    def __init__(self) -> None:
        self.acquired: list[set[str]] = []
        self.released: list[set[str]] = []

    def listen(self, _listener):
        return lambda: None

    async def acquire(self, entity_ids, **_kwargs) -> None:
        self.acquired.append(set(entity_ids))

    async def release(self, entity_ids) -> None:
        self.released.append(set(entity_ids))

    def get(self, _entity_id):
        return None

    def get_many(self, _entity_ids):
        return {}


@pytest.mark.asyncio
async def test_refresh_acquires_additions_and_releases_only_what_it_held(
    panels,
) -> None:
    """`release()` is refcounted, so the scheduler must track the set *it*
    acquired: recomputing "previous" from the store after two edits would
    release entities it never held, stealing them from another holder."""
    states = LedgerStates()
    sched = ScreenScheduler(panels, states, RecordingBus())
    await sched.start(interval=3600)
    try:
        assert states.acquired[-1] == sched.watched_entities()

        panels.save(
            Panel(
                id="hall",
                name="Hall",
                screen=ScreenPolicy(wake_on=["binary_sensor.hall_motion"]),
            )
        )
        await sched.refresh_watched()
        # Only the additions, not the whole set over again.
        assert states.acquired[-1] == {"binary_sensor.hall_motion"}

        panels.delete("hall")
        await sched.refresh_watched()
        # And only the removals on the way out.
        assert states.released[-1] == {"binary_sensor.hall_motion"}

        # A refresh with nothing changed touches the stream not at all.
        counts = (len(states.acquired), len(states.released))
        await sched.refresh_watched()
        assert (len(states.acquired), len(states.released)) == counts
    finally:
        await sched.stop()


def test_panel_crud_refreshes_the_watch_list_without_a_restart(
    admin_client, app
) -> None:
    """Through the real endpoints. They are synchronous, so the refresh has to
    be *scheduled* onto the scheduler's loop rather than awaited — this waits
    for the effect rather than trusting the call was made."""
    import time as time_

    ctx = app.state.ctx

    admin_client.post(
        "/api/panels",
        json={
            "id": "hall",
            "name": "Hall",
            "screen": {"wake_on": ["binary_sensor.hall_motion"]},
        },
    )
    deadline = time_.time() + 2.0
    while time_.time() < deadline and (
        "binary_sensor.hall_motion" not in ctx.screens._watched
    ):
        time_.sleep(0.01)
    assert "binary_sensor.hall_motion" in ctx.screens._watched

    # A `wake_on` edit follows too — the case that cost a restart per sensor.
    admin_client.patch(
        "/api/panels/hall",
        json={"screen": {"wake_on": ["binary_sensor.hall_mmwave"]}},
    )
    while time_.time() < deadline and (
        "binary_sensor.hall_mmwave" not in ctx.screens._watched
    ):
        time_.sleep(0.01)
    assert "binary_sensor.hall_mmwave" in ctx.screens._watched
    assert "binary_sensor.hall_motion" not in ctx.screens._watched

    # And a deleted panel's entities are let go, not subscribed forever.
    admin_client.delete("/api/panels/hall")
    while time_.time() < deadline and (
        "binary_sensor.hall_mmwave" in ctx.screens._watched
    ):
        time_.sleep(0.01)
    assert "binary_sensor.hall_mmwave" not in ctx.screens._watched


# --- a panel that cannot be woken must not be put to sleep -------------------
#
# From the kitchen panel, for real: its USB touchscreen disconnected and never
# came back. The panel slept on schedule with nothing left that could wake it —
# no evdev event, and no pointer event either, because the browser was reading
# the same dead device. It took unplugging the Pi.
#
# A lit panel is a nuisance. A dark unresponsive one is broken.


def test_a_panel_with_no_working_wake_source_stays_awake(panels) -> None:
    screens, _bus, _services, _clock = scheduler(panels)
    panel = panels.get("kitchen")
    screens._last_activity["kitchen"] = datetime(2020, 1, 1)
    assert screens.desired_state(panel) != AWAKE

    # Two consecutive reports: one is a blip (see the test below).
    screens.set_wake_health("kitchen", False)
    screens.set_wake_health("kitchen", False)
    assert screens.desired_state(panel) == AWAKE


def test_a_touchscreen_coming_back_lets_the_panel_idle_again(panels) -> None:
    screens, _bus, _services, _clock = scheduler(panels)
    panel = panels.get("kitchen")
    screens._last_activity["kitchen"] = datetime(2020, 1, 1)
    screens.set_wake_health("kitchen", False)
    screens.set_wake_health("kitchen", False)
    assert screens.desired_state(panel) == AWAKE

    screens.set_wake_health("kitchen", True)
    # And idle counted from *now*, not from whenever it was last touched —
    # otherwise the panel blanks the instant its screen is repaired, while
    # somebody is standing in front of it having just fixed it.
    assert screens.desired_state(panel) == AWAKE
    screens._last_activity["kitchen"] = datetime(2020, 1, 1)
    assert screens.desired_state(panel) != AWAKE


def test_one_false_touch_report_is_a_blip(panels, monkeypatch) -> None:
    """The kitchen's first heartbeat after its 04:30 reboot arrives while the
    USB touchscreen is still enumerating: `touch_ok=false` once, then true
    for the rest of the day. That single report used to trip the guard and
    light the board for ten minutes every night. A blip is not a dead
    touchscreen; two reports in a row are.
    """
    recorder = recording_log(monkeypatch)
    screens, _bus, _services, _clock = scheduler(panels)
    panel = panels.get("kitchen")
    screens._last_activity["kitchen"] = datetime(2020, 1, 1)
    last_activity = screens._last_activity["kitchen"]

    screens.set_wake_health("kitchen", False)
    assert screens.desired_state(panel) != AWAKE, "one report must not trip the guard"
    screens.set_wake_health("kitchen", True)
    assert screens.desired_state(panel) != AWAKE
    # Nothing tripped, so nothing recovered: the activity clock is untouched
    # and a resting panel stays resting.
    assert screens._last_activity["kitchen"] == last_activity
    assert recorder.count("panel_wake_health_changed") == 0

    screens.set_wake_health("kitchen", False)
    screens.set_wake_health("kitchen", False)
    assert screens.desired_state(panel) == AWAKE
    assert recorder.events("panel_wake_health_changed") == [
        {"panel": "kitchen", "can_wake": False, "misses": 2}
    ]


def test_a_panel_no_agent_has_reported_on_is_treated_as_healthy(panels) -> None:
    # A panel driven only from Home Assistant has no agent to ask, and refusing
    # to ever idle it would be the wrong reading of silence.
    screens, _bus, _services, _clock = scheduler(panels)
    panel = panels.get("kitchen")
    screens._last_activity["kitchen"] = datetime(2020, 1, 1)
    assert screens.desired_state(panel) != AWAKE


def test_a_broken_touchscreen_keeps_the_panel_awake_even_at_night(panels) -> None:
    """The wake-health guard sits above the night branch, deliberately.

    It used to be the other way, argued as "at 3am nobody is trying to wake
    it" — which quietly turned the guard off for nine hours a day. But night is
    when a wedged touchscreen gets *found*: somebody taps a dark panel and
    nothing answers, and undoing that state takes a power cut. Now that a tap
    is also night's own wake path (`night_idle_seconds`), a panel that cannot
    take a tap must not be put where only a tap can reach it.
    """
    screens, _bus, _services, _clock = scheduler(panels)
    bedroom = panels.get("bedroom")
    screens._last_activity["bedroom"] = datetime(2020, 1, 1)
    screens.set_wake_health("bedroom", False)
    screens.set_wake_health("bedroom", False)
    assert screens.desired_state(bedroom, datetime(2026, 1, 1, 3, 0)) == AWAKE

    # And with the touchscreen back, night applies again.
    screens.set_wake_health("bedroom", True)
    screens._last_activity["bedroom"] = datetime(2020, 1, 1)
    assert screens.desired_state(bedroom, datetime(2026, 1, 1, 3, 0)) == "off"


def test_dim_leaves_the_page_alone(panels) -> None:
    """`dim` is "this dashboard, quieter" — not a screensaver.

    It first went through the generic branch, which sends
    `screensaver on mode=<target>`; the runtime does not know a `dim` mode and
    fell back to a black page, so the panel went genuinely dark. Which is the
    one thing `dim` exists not to do — at three in the morning you want to see
    the dashboard and press the thing you are looking at, not wake a black
    screen first and be blinded by it.

    Found on the bedroom panel: the screenshot was pure black on a screen that
    was supposed to be showing a dimmed dashboard.
    """
    panels.save(
        Panel(
            id="dimmed",
            name="Dimmed",
            screen=ScreenPolicy(
                idle_seconds=60, idle_mode="dim", night_mode="dim",
                night_start="22:00", night_end="07:00", night_brightness=8,
            ),
        )
    )
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(120)
    sched.tick()

    directive = saver(bus, "dimmed")
    # Off, not on-with-a-mode-nobody-implements.
    assert directive["state"] == "off"
    # And told the glass is only dimmed: the page makes the first tap brighten it.
    assert directive["dimmed"] is True

    powers = [d for d in bus.for_panel("dimmed") if d["type"] == "screen_power"]
    assert powers[-1]["on"] is True, "dim keeps the backlight on; the agent lowers it"


def test_dim_says_how_dim(panels) -> None:
    """The brightness directive itself, and after the power-on.

    "The agent drops the backlight" was a promise no message ever carried:
    the dim branch sent screensaver-off and screen-power-on, and the power-on
    makes the agent restore full day brightness — so `dim` *was* day
    brightness. The number has to be said, and said after the power-on, or the
    restore overwrites it.
    """
    panels.save(
        Panel(
            id="dimmed",
            name="Dimmed",
            screen=ScreenPolicy(
                idle_seconds=60, idle_mode="dim", night_brightness=8,
            ),
        )
    )
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(120)
    sched.tick()

    sent = bus.for_panel("dimmed")
    kinds = [d["type"] for d in sent]
    assert "brightness" in kinds
    assert [d for d in sent if d["type"] == "brightness"][-1]["percent"] == 8
    # After the *last* power-on — the dim transition's own — not merely after
    # some earlier one, or the restore would still win.
    last_power = max(i for i, kind in enumerate(kinds) if kind == "screen_power")
    assert kinds.index("brightness") > last_power


def test_the_tablet_app_is_told_the_night_level_and_given_the_day_back(panels) -> None:
    """The tablet app has no night of its own: it wears the last level it was
    sent. The bedside's night face sat on a lit backlight all night (owner,
    2026-11-04) because a page mode never said a level."""
    panels.save(
        Panel(
            id="bedside",
            name="Bedside",
            kind="agent",
            android={"platform": "android"},
            screen=ScreenPolicy(
                idle_seconds=600, idle_mode="ambient", night_mode="night",
                night_start="22:00", night_end="07:00", night_brightness=5,
            ),
        )
    )
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 21:59:00")
    sched.tick()
    clock.advance(120)
    sched.tick()
    levels = [d["percent"] for d in bus.for_panel("bedside") if d["type"] == "brightness"]
    assert levels[-1] == 5

    # Morning: the first lit target after night restores the day level.
    clock.advance(9 * 3600)
    sched.tick()
    levels = [d["percent"] for d in bus.for_panel("bedside") if d["type"] == "brightness"]
    assert levels[-1] == 100

    # A Pi dims itself; it is not sent a level for a resting face.
    sched.tick()
    assert not [d for d in bus.for_panel("bedroom") if d["type"] == "brightness"]


class TestTheClockTheWindowIsMeasuredAgainst:
    """A night window is a wall-clock time, so it needs a wall clock.

    Every test in this file injects a clock, which is what makes them
    deterministic — and is also why nobody ever exercised the default. The default
    is `datetime.now()`, the local time of whatever machine the server runs on. In
    a container with no `TZ` that is UTC, so a household's "22:00–07:00" became
    15:00–00:00 local: the bedroom and desk panels went to their night policy every
    afternoon and blanked after sixty seconds, all evening, for as long as they had
    had a night window.

    Nothing in the code was wrong in isolation. `is_night` wraps midnight
    correctly, `desired_state` prefers night over idle correctly, and the
    directives are right. The wrong thing was the *timezone of the argument*, which
    no unit test can see because every one of them supplies its own.
    """

    def test_the_scheduler_defaults_to_aware_local_time(self, tmp_path) -> None:
        # Pinning the default explicitly, because it is the one value the rest of
        # the suite replaces. It must be *local* — a night window is a wall-clock
        # time somebody typed, and UTC turns their evening into their afternoon —
        # and it must be *aware*, because the idle arithmetic subtracts two of
        # these and naive local subtraction is an hour wrong across a DST
        # fall-back. On a UTC host local and UTC agree and naive and aware
        # subtract the same, which is exactly the environment where both bugs are
        # invisible — so the identity of the clock is asserted, then its shape.
        import inspect
        from datetime import datetime as datetime_

        from homeframe.rules.screen import local_now

        signature = inspect.signature(ScreenScheduler.__init__)
        clock = signature.parameters["clock"].default
        assert clock is local_now

        now = clock()
        assert now.tzinfo is not None, "naive arithmetic breaks on the DST fold"
        assert now.utcoffset() == datetime_.now().astimezone().utcoffset(), (
            "the default clock must read local wall time, not UTC"
        )

    def test_idle_arithmetic_survives_the_fall_back(self, tmp_path) -> None:
        """The hour the naive clock loses, kept.

        On the fall-back night the wall clock shows 01:30 twice, an hour apart.
        Naive subtraction calls that zero seconds, so a panel idle across the
        fold looked freshly touched and stayed lit an hour past its window.
        The aware clock carries the offset the way `local_now` stamps it, and
        the same wall time an hour later subtracts to an hour.
        """
        from datetime import timezone

        panels = PanelStore(JsonStore(tmp_path))
        panels.save(
            Panel(id="kitchen", name="Kitchen", screen=ScreenPolicy(idle_seconds=900))
        )
        # 01:30 PDT, then 01:30 PST — the same digits, 3600 real seconds later.
        first_pass = datetime(2026, 11, 1, 1, 30, tzinfo=timezone(timedelta(hours=-7)))
        second_pass = datetime(2026, 11, 1, 1, 30, tzinfo=timezone(timedelta(hours=-8)))

        sched = ScreenScheduler(
            panels, None, RecordingBus(), clock=lambda: second_pass
        )
        sched._last_activity["kitchen"] = first_pass
        assert sched.desired_state(panels.get("kitchen")) != AWAKE, (
            "an hour of real idle must count as an hour, whatever the wall says"
        )

    def test_an_evening_window_is_not_night_in_the_afternoon(self, tmp_path) -> None:
        """The symptom, stated as the household would state it.

        Four in the afternoon is not night, and a panel told 22:00–07:00 must not
        blank then. This passes on any host because the clock is injected — it
        guards the *policy*, while the test above guards the clock feeding it.
        """
        panels = PanelStore(JsonStore(tmp_path))
        panels.save(
            Panel(
                id="bedroom",
                name="Bedroom",
                screen=ScreenPolicy(
                    idle_seconds=900,
                    night_start="22:00",
                    night_end="07:00",
                    night_idle_seconds=60,
                ),
            )
        )
        afternoon = datetime(2026, 7, 29, 16, 0)
        night = datetime(2026, 7, 30, 2, 0)
        scheduler = ScreenScheduler(
            panels, states=None, directives=RecordingBus(), clock=lambda: afternoon
        )
        panel = panels.get("bedroom")

        assert scheduler.desired_state(panel, afternoon) == AWAKE
        assert scheduler.desired_state(panel, night) == panel.screen.night_mode


class StillStates:
    """A state map that never emits a change — somebody standing still."""

    def __init__(self, states: dict[str, dict]) -> None:
        self._states = states

    def get_many(self, entity_ids) -> dict[str, dict]:
        return {e: self._states[e] for e in entity_ids if e in self._states}


def _presence_panel(panels, *, stay_awake: bool):
    panel = panels.get("kitchen")
    panel.screen.idle_seconds = 900
    panel.screen.wake_on = ["binary_sensor.kitchen_motion"]
    panel.screen.stay_awake_while_present = stay_awake
    return panel


def test_a_still_person_keeps_the_screen_up(panels) -> None:
    """USER-REPORTED: "we don't want tablets to sleep if there is motion."

    Presence-wake is EDGE-triggered — it fires when a sensor goes `on` and
    never again. Stand still reading a recipe and the sensor stays `on`, no
    change is emitted, nothing refreshes the activity clock, and the panel
    idles out from under you.
    """
    panel = _presence_panel(panels, stay_awake=True)
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    sched = ScreenScheduler(
        panels,
        StillStates({"binary_sensor.kitchen_motion": {"state": "on"}}),
        RecordingBus(),
        service_caller=Services(),
        clock=clock,
    )
    sched.tick()
    clock.advance(5000)          # far past the 900s idle window

    assert sched.desired_state(panel) == AWAKE


def test_the_clock_runs_again_once_the_room_empties(panels) -> None:
    """Off is the default and must stay the old behavior exactly — and when
    the sensor clears, the ordinary countdown applies rather than the screen
    being pinned on by a sensor stuck `on`."""
    panel = _presence_panel(panels, stay_awake=True)
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    sched = ScreenScheduler(
        panels,
        StillStates({"binary_sensor.kitchen_motion": {"state": "off"}}),
        RecordingBus(),
        service_caller=Services(),
        clock=clock,
    )
    sched.tick()
    clock.advance(901)

    assert sched.desired_state(panel) != AWAKE


# --- delivery is part of applying --------------------------------------------
#
# The desk panel spent a day on its near-black night face: the 07:00 ambient
# push returned delivered=0, nothing looked, and the target was recorded as
# applied — so every later tick and touch short-circuited on "no change" while
# the glass showed the old face.


def test_a_target_nobody_heard_is_not_recorded_as_applied(panels) -> None:
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    bus = DirectiveBus()  # nobody subscribed: delivery is genuinely zero
    sched = ScreenScheduler(panels, None, bus, clock=clock)
    sched.tick()
    clock.advance(901)
    sched.tick()
    assert sched.applied("kitchen") is None, "an unheard target must not stick"

    # The next tick after something connects delivers, and only then applies.
    received: list[dict] = []
    drop = bus.subscribe("kitchen", received.append)
    try:
        sched.tick()
        assert sched.applied("kitchen") == "clock"
        assert any(d["type"] == "screensaver" for d in received)
    finally:
        drop()


def test_the_page_half_landing_does_not_hide_the_missing_agent(panels) -> None:
    """delivered=1 can mean the browser heard a backlight command the agent
    never will. The target is still recorded — re-sending the page the same
    directive every tick would make the server the noisiest thing on its
    socket — and the agent's own (re)connect re-assertion closes the gap."""
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    bus = DirectiveBus()
    browser_seen: list[dict] = []
    drop_browser = bus.subscribe("kitchen", browser_seen.append, kind="browser")
    sched = ScreenScheduler(panels, None, bus, clock=clock)
    try:
        sched.tick()
        clock.advance(901)
        sched.tick()
        assert sched.applied("kitchen") == "clock"

        before = len(browser_seen)
        sched.tick()
        sched.tick()
        assert len(browser_seen) == before, "no per-tick re-send at the browser"

        # What `agent_socket` does on connect: the agent arrives and is told.
        agent_seen: list[dict] = []
        drop_agent = bus.subscribe("kitchen", agent_seen.append)
        try:
            sched.resend("kitchen")
            assert any(d["type"] == "screen_power" for d in agent_seen)
            assert sched.applied("kitchen") == "clock"
        finally:
            drop_agent()
    finally:
        drop_browser()


# --- an external override, through the scheduler ------------------------------
#
# The HA MQTT switch used to go around the scheduler: `_applied` still read
# `awake`, so the next touch short-circuited on "no change" and the panel sat
# dark believing itself awake. Routed through, the override must also *hold* —
# the 5s tick recomputes desired state, and without a recorded override it
# would revert an automation's screen-off before anyone saw it.


def test_an_external_off_survives_the_next_tick(panels) -> None:
    sched, bus, _services, clock = scheduler(panels)
    sched.note_activity("kitchen")
    sched.tick()

    sched.force("kitchen", "off")
    assert saver(bus, "kitchen")["mode"] == "black"
    powers = [d for d in bus.for_panel("kitchen") if d["type"] == "screen_power"]
    assert powers[-1]["on"] is False

    # Recent activity would read AWAKE without the override; the tick must not
    # undo what the automation asked for.
    clock.advance(5)
    sched.tick()
    assert sched.desired_state(panels.get("kitchen")) == "off"
    powers = [d for d in bus.for_panel("kitchen") if d["type"] == "screen_power"]
    assert powers[-1]["on"] is False


def test_a_tap_ends_the_external_off(panels) -> None:
    """The gesture the bypass broke: a person at the glass outranks the
    automation that turned it off."""
    sched, bus, _services, _clock = scheduler(panels)
    sched.tick()
    sched.force("kitchen", "off")

    # The tap arrives as the agent's report does: `touched=true`.
    sched.note_activity("kitchen", source="agent_touched")
    sched.tick()
    powers = [d for d in bus.for_panel("kitchen") if d["type"] == "screen_power"]
    assert powers[-1]["on"] is True
    assert sched.desired_state(panels.get("kitchen")) == AWAKE


def test_the_night_boundary_ends_an_external_override(panels) -> None:
    # Forced ambient in the evening; when the bedroom's window opens, the
    # household's own night policy takes back over.
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 21:00:00")
    sched.tick()
    sched.force("bedroom", "ambient")
    assert sched.desired_state(panels.get("bedroom")) == "ambient"

    clock.advance(3700)  # 22:01, inside 22:00–07:00
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    assert sched.desired_state(panels.get("bedroom")) == "off"


def test_an_override_cannot_sleep_a_panel_nothing_can_wake(panels) -> None:
    # The wake-health guard applies to automations too: refused outright
    # rather than applied-then-reverted, which would blink the screen.
    sched, bus, _services, _clock = scheduler(panels)
    sched.tick()
    sched.set_wake_health("kitchen", False)
    sched.set_wake_health("kitchen", False)

    before = len(bus.sent)
    sched.force("kitchen", "off")
    assert len(bus.sent) == before
    assert sched.desired_state(panels.get("kitchen")) == AWAKE


def test_presence_does_not_hold_a_bedroom_open_at_night(panels) -> None:
    """A sleeper is the most present a person ever is, and a bedroom at 3am
    should still go dark. This defers to `wake_on_during_night` exactly as
    waking does."""
    panel = _presence_panel(panels, stay_awake=True)
    panel.screen.night_start = "22:00"
    panel.screen.night_end = "07:00"
    panel.screen.wake_on_during_night = False
    clock = Clock(datetime.fromisoformat("2026-07-26 03:00:00"))
    sched = ScreenScheduler(
        panels,
        StillStates({"binary_sensor.kitchen_motion": {"state": "on"}}),
        RecordingBus(),
        service_caller=Services(),
        clock=clock,
    )
    sched._last_activity["kitchen"] = datetime(2020, 1, 1)

    assert sched.desired_state(panel) != AWAKE


# --- a wake is an edge, not "an update while on" ------------------------------
#
# Every night at 04:30 the kitchen board lit for ten minutes. The rebooting
# browser's disconnect and reconnect each re-scoped the shared subscription,
# Home Assistant answered every resubscribe with its whole snapshot, and the
# snapshot carried `binary_sensor.kitchen_presence_occupancy: on` — as it had
# for a day. The scheduler read "an update, and it says on" as an arrival.


class SnapshotStates:
    """A state stream that answers `acquire()` with a snapshot, as HA does,
    and can re-deliver it — which is what every resubscribe does."""

    def __init__(self, states: dict[str, dict]) -> None:
        self._states = dict(states)
        self._listeners: list = []

    def listen(self, listener):
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def acquire(self, entity_ids, **_kwargs) -> None:
        self.emit({e: self._states[e] for e in entity_ids if e in self._states})

    async def release(self, _entity_ids) -> None:
        return None

    def get(self, entity_id):
        return self._states.get(entity_id)

    def get_many(self, entity_ids):
        return {e: self._states[e] for e in entity_ids if e in self._states}

    def emit(self, changes: dict[str, dict]) -> None:
        self._states.update(changes)
        for listener in list(self._listeners):
            listener(changes)


@pytest.mark.asyncio
async def test_a_snapshot_with_the_sensor_already_on_does_not_wake(panels) -> None:
    states = SnapshotStates({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    bus = RecordingBus()
    sched = ScreenScheduler(panels, states, bus, clock=clock)
    await sched.start(interval=3600)
    try:
        # The snapshot that answered `acquire()` said where the sensor *is*;
        # it did not say that anybody arrived.
        assert bus.sent == [], "the start-up snapshot must not wake anything"

        sched.tick()
        clock.advance(901)
        sched.tick()
        assert saver(bus, "kitchen")["state"] == "on"

        # A browser reconnects, the subscription is re-scoped, and HA sends
        # the snapshot again — the sensor still reads on. 04:30, every night.
        before = len(bus.sent)
        states.emit({"binary_sensor.kitchen_mmwave": {"state": "on"}})
        assert len(bus.sent) == before, "a re-delivered snapshot is not an arrival"
        assert saver(bus, "kitchen")["state"] == "on"
    finally:
        await sched.stop()


def test_an_attribute_only_delta_does_not_wake(panels) -> None:
    """The sensor gained an attribute — a lux reading, a firmware counter —
    and the delta arrived with `state: on` intact. Nobody arrived."""
    sched, bus, _services, clock = scheduler(panels)
    sched.tick()
    clock.advance(901)
    sched.tick()
    # First sight of `on`, never seen before: an edge, so it wakes.
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    assert saver(bus, "kitchen")["state"] == "off"

    clock.advance(901)
    sched.tick()
    assert saver(bus, "kitchen")["state"] == "on"
    before = len(bus.sent)
    sched.on_state_change(
        {"binary_sensor.kitchen_mmwave": {"state": "on", "attributes": {"lux": 12}}}
    )
    assert len(bus.sent) == before
    assert sched._seen["binary_sensor.kitchen_mmwave"] == "on"


def test_a_real_rising_edge_still_wakes(panels, monkeypatch) -> None:
    recorder = recording_log(monkeypatch)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("kitchen")
    sched.tick()
    clock.advance(901)
    sched.tick()
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "off"}})
    assert saver(bus, "kitchen")["state"] == "on", "off is not an arrival"

    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    assert saver(bus, "kitchen")["state"] == "off"
    woke = [e for e in recorder.events("panel_screen_target") if e["target"] == AWAKE]
    assert woke[-1] == {
        "panel": "kitchen",
        "target": AWAKE,
        "reason": "wake_on:binary_sensor.kitchen_mmwave",
    }


def test_the_idle_clock_starts_when_the_room_empties(panels) -> None:
    """Held up by presence for most of an hour, then the room empties: the
    panel has `idle_seconds` from *that* moment. It used to count from the
    last presence edge — the arrival — and rest under the person walking
    away from it."""
    panel = _presence_panel(panels, stay_awake=True)
    panels.save(panel)
    states = StillStates({"binary_sensor.kitchen_motion": {"state": "on"}})
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    sched = ScreenScheduler(
        panels, states, RecordingBus(), service_caller=Services(), clock=clock
    )
    sched.tick()
    clock.advance(3000)
    sched.tick()
    assert sched.desired_state(panel) == AWAKE

    states._states["binary_sensor.kitchen_motion"] = {"state": "off"}
    clock.advance(899)
    assert sched.desired_state(panel) == AWAKE, "idle counts from the room emptying"
    clock.advance(2)
    assert sched.desired_state(panel) == panel.screen.idle_mode


# --- the transition says why ---------------------------------------------------
#
# Every wake source called `note_activity` silently, and the transition line
# said only `target=awake`. The reason rides that one line — not a line per
# tap, which on a panel in use is a line per service call and none a wake.


def test_a_presence_wake_names_its_trigger(panels, monkeypatch) -> None:
    recorder = recording_log(monkeypatch)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("kitchen")
    sched.tick()
    clock.advance(901)
    sched.tick()
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})

    kitchen = [e for e in recorder.events("panel_screen_target") if e["panel"] == "kitchen"]
    # The first tick's AWAKE is a guess, kept and never sent, so no line.
    assert [(e["target"], e["reason"]) for e in kitchen] == [
        ("clock", "idle"),
        (AWAKE, "wake_on:binary_sensor.kitchen_mmwave"),
    ]


def test_a_tap_reported_by_the_agent_names_itself(panels, monkeypatch) -> None:
    recorder = recording_log(monkeypatch)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("kitchen")
    sched.tick()
    clock.advance(901)
    sched.tick()
    lines = recorder.count("panel_screen_target")

    sched.note_activity("kitchen", source="agent_touched")
    assert recorder.count("panel_screen_target") == lines, "activity itself is not a line"
    sched.tick()
    assert recorder.events("panel_screen_target")[-1] == {
        "panel": "kitchen",
        "target": AWAKE,
        "reason": "activity:agent_touched",
    }


def test_a_wake_within_seconds_of_a_rest_is_flagged(panels, monkeypatch) -> None:
    """Dark, then straight back: a sensor chattering, or a rest that caught
    somebody mid-errand. Either way it is worth one line that says which."""
    recorder = recording_log(monkeypatch)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("kitchen")
    sched.tick()
    clock.advance(901)
    sched.tick()
    clock.advance(5)
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})

    assert recorder.events("panel_bounce") == [
        {"panel": "kitchen", "gap": 5.0, "reason": "wake_on:binary_sensor.kitchen_mmwave"}
    ]
    assert recorder.levels("panel_bounce") == ["info"]

    # A wake well after a rest is an ordinary wake.
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "off"}})
    clock.advance(901)
    sched.tick()
    clock.advance(120)
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    assert recorder.count("panel_bounce") == 1


# --- power, then page ---------------------------------------------------------
#
# The scheduler sent the pair, page then power, on every transition. Agent
# 0.2.1 read the trailing `screen_power on` as a person waking the panel and
# reported `on` for a resting screen. Power is now sent before a page mode, and
# only when the agent was last told off or dim (or never told at all).


def test_off_to_a_page_mode_sends_power_on_then_the_page(panels) -> None:
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    drop = bus.attach_agent("bedroom")
    try:
        sched._last_activity["bedroom"] = datetime(2020, 1, 1)
        sched.tick()
        assert saver(bus, "bedroom")["mode"] == "black"
        powers = [d for d in bus.for_panel("bedroom") if d["type"] == "screen_power"]
        assert powers[-1]["on"] is False

        before = len(bus.for_panel("bedroom"))
        clock.advance(8 * 3600)  # 07:30 — past the window, still idle
        sched.tick()
        sent = bus.for_panel("bedroom")[before:]
        assert [d["type"] for d in sent] == ["screen_power", "screensaver"], sent
        assert sent[0]["on"] is True
        assert sent[1]["mode"] == BEDROOM.idle_mode
    finally:
        drop()


def test_a_resend_of_an_unchanged_page_mode_is_page_only(panels) -> None:
    sched, bus, _services, clock = scheduler(panels)
    drop = bus.attach_agent("kitchen")
    try:
        sched.tick()
        clock.advance(901)
        sched.tick()
        before = len(bus.for_panel("kitchen"))
        sched.resend("kitchen")
        sent = bus.for_panel("kitchen")[before:]
        assert [d["type"] for d in sent] == ["screensaver"], sent
        assert sent[0]["mode"] == "clock"
    finally:
        drop()


def test_dim_to_a_page_mode_restores_power_first(panels) -> None:
    """`dim` left the agent at night brightness; the resting face that
    follows must not wear it. The power-on lands before the page."""
    panels.save(
        Panel(
            id="dimmed",
            name="Dimmed",
            screen=ScreenPolicy(
                idle_seconds=60, idle_mode="dim", night_start="22:00",
                night_end="07:00", night_mode="ambient", night_idle_seconds=0,
            ),
        )
    )
    sched, bus, _services, clock = scheduler(panels)
    drop = bus.attach_agent("dimmed")
    try:
        sched.tick()
        clock.advance(120)
        sched.tick()
        assert [d["type"] for d in bus.for_panel("dimmed")][-1] == "brightness"

        before = len(bus.for_panel("dimmed"))
        clock.advance(10 * 3600)  # 22:02 — night, and the night face is a page
        sched.tick()
        sent = bus.for_panel("dimmed")[before:]
        assert [d["type"] for d in sent] == ["screen_power", "screensaver"], sent
        assert sent[0]["on"] is True
        assert sent[1]["mode"] == "ambient"
    finally:
        drop()


# --- a dead tablet is one warning, not a log ------------------------------------


def test_a_dead_tablet_earns_one_undelivered_warning(panels, monkeypatch) -> None:
    """The living-room tablet spent six days in a drawer and was most of the
    backend log: the bridge's in-process subscription counted as delivery,
    so every scheduled flip logged a fresh `panel_screen_target` for a screen
    nobody could see. A tablet's agent *is* the bridge, so a tablet that is
    offline is an agent that is missing — and an outage is one warning."""
    from datetime import UTC

    recorder = recording_log(monkeypatch)
    stale = (datetime.now(UTC) - timedelta(days=6)).isoformat()
    panels.save(
        Panel(
            id="tab", name="Tablet", kind="fully", fully_host="tab.local",
            agent_last_seen=stale, last_seen=stale,
            screen=ScreenPolicy(
                idle_seconds=900, idle_mode="clock", wake_on=["binary_sensor.hall_motion"]
            ),
        )
    )
    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    bus = DirectiveBus()
    drop = bus.subscribe("tab", lambda directive: None, kind="agent")  # the bridge
    sched = ScreenScheduler(panels, None, bus, clock=clock)
    try:
        for _ in range(10):
            sched.on_state_change({"binary_sensor.hall_motion": {"state": "off"}})
            clock.advance(901)
            sched.tick()
            sched.on_state_change({"binary_sensor.hall_motion": {"state": "on"}})

        def lines(event: str) -> list[dict]:
            return [e for e in recorder.events(event) if e["panel"] == "tab"]

        assert len(lines("panel_screen_target_undelivered")) == 1
        assert lines("panel_screen_target") == []

        # Back from the drawer: the next transition is a real one.
        panel = panels.get("tab")
        panel.agent_last_seen = datetime.now(UTC).isoformat()
        panels.save(panel)
        sched.on_state_change({"binary_sensor.hall_motion": {"state": "off"}})
        clock.advance(901)
        sched.tick()
        assert lines("panel_screen_target")[-1]["target"] == "clock"
    finally:
        drop()


# --- one bad panel does not stop the rest --------------------------------------


class BrokenPanel:
    """A record whose policy cannot be read — the shape of a corrupt store."""

    id = "broken"
    kind = "agent"

    @property
    def screen(self):
        raise RuntimeError("unreadable policy")


def test_one_bad_panel_does_not_stop_the_rest(panels, monkeypatch) -> None:
    recorder = recording_log(monkeypatch)

    class Fleet:
        def list(self):
            return [BrokenPanel(), panels.get("kitchen")]

        def get(self, panel_id):
            return panels.get(panel_id)

    clock = Clock(datetime.fromisoformat("2026-07-26 12:00:00"))
    bus = RecordingBus()
    sched = ScreenScheduler(Fleet(), None, bus, clock=clock)

    sched.tick()
    # The kitchen was still decided (a guess, kept unsent) past the broken one.
    assert sched._applied["kitchen"] == AWAKE
    assert bus.for_panel("kitchen") == []
    assert recorder.events("screen_panel_failed") == [{"panel": "broken"}]

    clock.advance(901)
    sched.tick()
    assert saver(bus, "kitchen")["state"] == "on"
    sched.on_state_change({"binary_sensor.kitchen_mmwave": {"state": "on"}})
    assert saver(bus, "kitchen")["state"] == "off"
    assert recorder.count("screen_panel_failed") == 3


# --- night follows the house ------------------------------------------------


class SleepStates:
    """`input_select.sleep_state` as the scheduler reads it."""

    def __init__(self) -> None:
        self.value: dict | None = None

    def set(self, state: str, changed: str) -> None:
        self.value = {
            "state": state,
            "last_changed": datetime.fromisoformat(changed).astimezone().timestamp(),
        }

    def get(self, entity_id):
        return self.value if entity_id == "input_select.sleep_state" else None

    def get_many(self, entity_ids):
        return {}


def _following(panels, at: str, states=None):
    panel = panels.get("bedroom")
    panel.screen.night_follows = "input_select.sleep_state"
    panel.screen.night_states = ["drowsy", "asleep"]
    panels.save(panel)
    sleep = states or SleepStates()
    sched = ScreenScheduler(panels, sleep, RecordingBus(), clock=Clock(datetime.fromisoformat(at)))
    return sched, panel, sleep


def test_an_early_bedtime_is_night_before_the_window(panels) -> None:
    """Asleep at 21:30 is night, though the clock window opens at 22:00."""
    sched, panel, sleep = _following(panels, "2026-07-26 21:30:00")
    sleep.set("asleep", "2026-07-26 21:20:00")
    assert sched.is_night(panel)


def test_getting_up_early_ends_the_night(panels) -> None:
    """Awake at 06:00 — changed inside the window, after a night asleep, and
    held five minutes — is day, an hour before the clock window would have
    let the panel up."""
    sched, panel, sleep = _following(panels, "2026-07-27 05:30:00")
    sleep.set("asleep", "2026-07-26 23:40:00")
    assert sched.is_night(panel)
    sched._clock.now = datetime.fromisoformat("2026-07-27 06:10:00")
    sleep.set("awake", "2026-07-27 06:00:00")
    assert not sched.is_night(panel)


# --- a flapping sleep entity does not wake a screen at night (#105) ----------


def test_a_flapping_sleep_state_never_asleep_does_not_wake(panels) -> None:
    """awake <-> watching twenty times between 11 PM and 3 AM, never asleep:
    not somebody getting up, however long one `awake` lasts."""
    sched, panel, sleep = _following(panels, "2026-07-26 23:00:00")
    clock = sched._clock
    for minute in range(0, 240, 12):
        clock.now = datetime.fromisoformat("2026-07-26 23:00:00") + timedelta(minutes=minute)
        sleep.set("awake" if minute % 24 == 0 else "watching", clock.now.isoformat())
        clock.advance(11 * 60)
        assert sched.is_night(panel), clock.now
    assert sched.night_wake("bedroom") is None


def test_a_wake_counts_only_once_it_has_held(panels) -> None:
    sched, panel, sleep = _following(panels, "2026-07-27 01:00:00")
    clock = sched._clock
    sleep.set("asleep", "2026-07-27 00:30:00")
    assert sched.is_night(panel)
    # Up at 3:00 for a glass of water, back to bed at 3:03: still night.
    clock.now = datetime.fromisoformat("2026-07-27 03:00:00")
    sleep.set("awake", "2026-07-27 03:00:00")
    clock.advance(180)
    assert sched.is_night(panel)
    clock.now = datetime.fromisoformat("2026-07-27 03:03:00")
    sleep.set("asleep", "2026-07-27 03:03:00")
    assert sched.is_night(panel)
    # Up for real at 3:30: day once it has held five minutes, and said why.
    clock.now = datetime.fromisoformat("2026-07-27 03:30:00")
    sleep.set("awake", "2026-07-27 03:30:00")
    clock.advance(4 * 60 + 59)
    assert sched.is_night(panel)
    clock.advance(1)
    assert not sched.is_night(panel)
    woke = sched.night_wake("bedroom")
    assert woke == {
        "at": datetime.fromisoformat("2026-07-27 03:35:00"),
        "entity": "input_select.sleep_state",
        "state": "awake",
    }


def test_the_wake_hold_is_configurable(panels) -> None:
    sched, panel, sleep = _following(panels, "2026-07-27 01:00:00")
    panel.screen.wake_hold_minutes = 0
    panels.save(panel)
    panel = panels.get("bedroom")
    sleep.set("asleep", "2026-07-27 00:30:00")
    assert sched.is_night(panel)
    sched._clock.now = datetime.fromisoformat("2026-07-27 03:00:00")
    sleep.set("awake", "2026-07-27 03:00:00")
    assert not sched.is_night(panel)


def test_asleep_last_night_does_not_count_tonight(panels) -> None:
    """Asleep seen during last night's window is not "asleep first" tonight."""
    sched, panel, sleep = _following(panels, "2026-07-26 05:00:00")
    sleep.set("asleep", "2026-07-26 01:00:00")
    assert sched.is_night(panel)
    sched._clock.now = datetime.fromisoformat("2026-07-26 23:30:00")
    sleep.set("awake", "2026-07-26 23:00:00")
    assert sched.is_night(panel)


def test_a_short_asleep_between_ticks_still_counts(panels) -> None:
    """The change stream records asleep, though no tick read it."""
    sched, panel, sleep = _following(panels, "2026-07-27 02:00:00")
    sched.on_state_change({"input_select.sleep_state": {"state": "asleep"}})
    sched._clock.now = datetime.fromisoformat("2026-07-27 06:10:00")
    sleep.set("awake", "2026-07-27 06:00:00")
    assert not sched.is_night(panel)


def test_the_wake_hold_is_bounded() -> None:
    assert ScreenPolicy().wake_hold_minutes == 5
    with pytest.raises(ValueError):
        ScreenPolicy(wake_hold_minutes=-1)
    with pytest.raises(ValueError):
        ScreenPolicy(wake_hold_minutes=121)


def test_watching_tv_in_bed_keeps_the_window(panels) -> None:
    """`watching` at 23:00 is somebody in bed with the TV on, not somebody
    up: the bedroom panel keeps its night face rather than lighting the room
    with the day one."""
    sched, panel, sleep = _following(panels, "2026-07-26 23:00:00")
    sleep.set("watching", "2026-07-26 22:30:00")
    assert sched.is_night(panel)
    # ...and outside the window it is just day.
    day, panel, _ = _following(panels, "2026-07-26 20:00:00", sleep)
    assert not day.is_night(panel)


def test_a_missed_bedtime_falls_back_to_the_window(panels) -> None:
    """sleep_state still reads the `awake` it was set to that morning: the
    detector missed bedtime, and the clock window decides."""
    sched, panel, sleep = _following(panels, "2026-07-27 02:00:00")
    sleep.set("awake", "2026-07-26 07:30:00")
    assert sched.is_night(panel)


def test_an_unknown_sleep_state_falls_back_to_the_window(panels) -> None:
    sched, panel, sleep = _following(panels, "2026-07-27 02:00:00")
    assert sched.is_night(panel)  # HA has said nothing at all
    sleep.value = {"state": "unavailable", "last_changed": None}
    assert sched.is_night(panel)
    day, panel, _ = _following(panels, "2026-07-26 15:00:00", sleep)
    assert not day.is_night(panel)


def test_awake_outside_the_window_is_day(panels) -> None:
    sched, panel, sleep = _following(panels, "2026-07-26 15:00:00")
    sleep.set("awake", "2026-07-26 07:30:00")
    assert not sched.is_night(panel)


def test_the_followed_entity_is_watched(panels) -> None:
    sched, _panel, _sleep = _following(panels, "2026-07-26 15:00:00")
    assert "input_select.sleep_state" in sched.watched_entities()


def test_a_sleep_state_in_night_states_puts_the_panel_down(panels) -> None:
    """End to end through desired_state: asleep at 21:30, idle, so off."""
    sched, panel, sleep = _following(panels, "2026-07-26 21:30:00")
    sleep.set("asleep", "2026-07-26 21:20:00")
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    assert sched.desired_state(panel) == "off"


def test_night_follows_must_be_an_entity_id() -> None:
    with pytest.raises(ValueError):
        ScreenPolicy(night_follows="not an entity")
    assert ScreenPolicy(night_follows="").night_follows is None


# --- a monitor that hangs on the way back ------------------------------------


def _desk(panels, *, restart: bool = True) -> None:
    panels.save(Panel(
        id="desk", name="Desk", screen_usb_port="1-1.2", screen_restart_on_wake=restart,
        screen=ScreenPolicy(idle_seconds=600, idle_mode="ambient", night_start="22:00",
                            night_end="07:00", night_mode="black"),
    ))


def _cycles(bus) -> list[dict]:
    return [d for d in bus.for_panel("desk") if d["type"] == "screen_cycle"]


def test_a_screen_set_to_restart_is_power_cycled_when_a_touch_wakes_it(panels) -> None:
    """USER-REPORTED, the desk: its 7" went black coming out of rest, port
    powered, touch alive, page drawing; only Restart screen brought it back.
    The touch that finds it black is the wake that restarts it."""
    _desk(panels)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("desk")
    sched.tick()
    clock.advance(601)
    sched.tick()
    assert _cycles(bus) == []
    clock.advance(SCREEN_RESTART_MIN_REST_SECONDS)  # a rest, not a blink
    sched.note_activity("desk")
    sched.tick()
    assert _cycles(bus) == [{"type": "screen_cycle", "port": "1-1.2"}]


def test_the_morning_out_of_nights_black_restarts_it_too(panels) -> None:
    _desk(panels)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 23:00:00")
    bus.attach_agent("desk")
    sched.tick()
    clock.advance(120)
    sched.tick()
    assert (saver(bus, "desk")["state"], saver(bus, "desk")["mode"]) == ("on", "black")
    cycles_at_night = len(_cycles(bus))
    clock.advance(8 * 3600)  # 07:02, the night over
    sched.tick()
    assert saver(bus, "desk")["mode"] == "ambient"
    assert len(_cycles(bus)) == cycles_at_night + 1


def test_going_to_rest_and_chattering_wakes_do_not_flicker_it(panels) -> None:
    """Resting is not a wake, and wakes inside two minutes of a restart are
    left alone: a chattering sensor must not flicker the monitor's power."""
    _desk(panels)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("desk")
    desk = panels.get("desk")
    sched._restart_screen_on_wake(desk, AWAKE, "ambient", clock())
    sched._restart_screen_on_wake(desk, "ambient", "black", clock())
    assert _cycles(bus) == []
    clock.advance(SCREEN_RESTART_MIN_REST_SECONDS)
    sched._restart_screen_on_wake(desk, "ambient", AWAKE, clock())
    clock.advance(60)
    sched._restart_screen_on_wake(desk, "ambient", AWAKE, clock())
    assert len(_cycles(bus)) == 1
    clock.advance(61)
    sched._restart_screen_on_wake(desk, "ambient", AWAKE, clock())
    assert len(_cycles(bus)) == 2


def test_a_wake_seconds_after_resting_does_not_cycle_it(panels) -> None:
    """USER-REPORTED, the desk, 2026-11-28: before dawn something woke it every
    three minutes, 5-20 s after it went black, and each wake cut the monitor's
    power (28 times). The cure was switched off over it, and the next real hang
    (2026-12-01, after a 7-minute rest) stayed gray until a cable was pulled.
    A long rest still restarts the screen; a few seconds of black does not."""
    _desk(panels)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 23:00:00")
    bus.attach_agent("desk")
    sched.tick()
    clock.advance(120)
    sched.tick()
    assert saver(bus, "desk")["mode"] == "black"
    clock.advance(3600)
    sched.note_activity("desk")
    sched.tick()
    assert len(_cycles(bus)) == 1  # an hour of black: restarted
    for _ in range(5):
        clock.advance(600)  # back to black on the night's idle
        sched.tick()
        assert saver(bus, "desk")["mode"] == "black"
        clock.advance(5)
        sched.note_activity("desk")
        sched.tick()
        assert saver(bus, "desk")["state"] == "off"  # awake again
    assert len(_cycles(bus)) == 1


def test_a_rest_long_enough_restarts_it_again(panels) -> None:
    _desk(panels)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("desk")
    desk = panels.get("desk")
    sched._restart_screen_on_wake(desk, AWAKE, "ambient", clock())
    clock.advance(SCREEN_RESTART_MIN_REST_SECONDS - 1)
    sched._restart_screen_on_wake(desk, "ambient", AWAKE, clock())
    assert _cycles(bus) == []
    sched._restart_screen_on_wake(desk, AWAKE, "ambient", clock())
    clock.advance(SCREEN_RESTART_MIN_REST_SECONDS + SCREEN_RESTART_MIN_SECONDS)
    sched._restart_screen_on_wake(desk, "ambient", AWAKE, clock())
    assert _cycles(bus) == [{"type": "screen_cycle", "port": "1-1.2"}]


def test_without_the_setting_nothing_restarts(panels) -> None:
    _desk(panels, restart=False)
    sched, bus, _services, clock = scheduler(panels)
    bus.attach_agent("desk")
    sched.tick()
    clock.advance(601)
    sched.tick()
    sched.note_activity("desk")
    sched.tick()
    assert _cycles(bus) == []


# --- a person's "on" at night holds (#104) ------------------------------------
#
# The CM4 Frame went dark three seconds after somebody turned it on from Home
# Assistant at night: the "on" restarted the activity clock, and the next tick
# read "night" (a Frame's night grace is zero) and took it back.


def _frame_like(panels) -> Panel:
    """The photo frame's shape: night 22:00–07:00 and no night grace at all."""
    panel = Panel(
        id="photo-frame",
        name="Photo frame",
        screen=ScreenPolicy(
            idle_seconds=0, night_start="22:00", night_end="07:00",
            night_mode="off", night_idle_seconds=0,
        ),
    )
    panels.save(panel)
    return panel


def test_a_manual_on_at_night_holds_for_an_hour(panels) -> None:
    from homeframe.rules.screen import MANUAL_HOLD_SECONDS

    _frame_like(panels)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    sched.tick()
    assert sched.applied("photo-frame") == "off"

    sched.force("photo-frame", AWAKE, source="mqtt")
    assert sched.applied("photo-frame") == AWAKE
    assert sched.hold("photo-frame") == clock.now + timedelta(seconds=MANUAL_HOLD_SECONDS)

    # The tick that used to undo it, and every one for the next hour.
    for _ in range(3):
        clock.advance(5)
        sched.tick()
    assert sched.applied("photo-frame") == AWAKE
    clock.advance(MANUAL_HOLD_SECONDS - 60)
    sched.tick()
    assert sched.applied("photo-frame") == AWAKE

    # The hour is up: night takes it back.
    clock.advance(60)
    sched.tick()
    assert sched.applied("photo-frame") == "off"
    assert sched.hold("photo-frame") is None


def test_the_hold_ends_when_the_night_window_closes_first(panels) -> None:
    _frame_like(panels)
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-27 06:30:00")
    sched.tick()
    sched.force("photo-frame", AWAKE, source="admin")
    assert sched.hold("photo-frame") == datetime.fromisoformat("2026-07-27 07:00:00")

    clock.advance(31 * 60)  # 07:01: morning, the schedule's own "on"
    sched.tick()
    assert sched.hold("photo-frame") is None
    assert sched.applied("photo-frame") == AWAKE
    assert "photo-frame" not in sched._hold


def test_a_hold_before_midnight_runs_its_full_hour(panels) -> None:
    """A wrapping window closes tomorrow morning, not this morning."""
    _frame_like(panels)
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 22:15:00")
    sched.force("photo-frame", AWAKE, source="mqtt")
    assert sched.hold("photo-frame") == datetime.fromisoformat("2026-07-26 23:15:00")


def test_only_a_person_holds_an_automation_wake_does_not(panels) -> None:
    """A rule, a photo or an alarm waking the screen keeps night's ordinary
    grace; only the switch and the admin are a person asking."""
    _frame_like(panels)
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    sched.tick()
    sched.force("photo-frame", AWAKE, source="rule")
    assert sched.hold("photo-frame") is None
    clock.advance(5)
    sched.tick()
    assert sched.applied("photo-frame") == "off"


def test_no_hold_by_day(panels) -> None:
    _frame_like(panels)
    sched, _bus, _services, _clock = scheduler(panels, at="2026-07-26 12:00:00")
    sched.force("photo-frame", AWAKE, source="mqtt")
    assert sched.hold("photo-frame") is None


def test_a_tap_does_not_end_the_hold_and_an_off_does(panels) -> None:
    _frame_like(panels)
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    sched.force("photo-frame", AWAKE, source="mqtt")
    sched.note_activity("photo-frame", source="agent_touched")
    assert sched.hold("photo-frame") is not None

    sched.force("photo-frame", "off", source="mqtt")
    assert sched.hold("photo-frame") is None
    clock.advance(5)
    sched.tick()
    assert sched.applied("photo-frame") == "off"


def test_end_now_gives_the_screen_back_to_the_night_at_once(panels) -> None:
    """End now skips the night grace the "on" bought: the bedroom's 60 s."""
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    sched._last_activity["bedroom"] = datetime(2020, 1, 1)
    sched.tick()
    assert sched.applied("bedroom") == "off"
    sched.force("bedroom", AWAKE, source="admin")
    assert sched.applied("bedroom") == AWAKE

    assert sched.end_hold("bedroom") is True
    assert sched.applied("bedroom") == "off"
    assert sched.hold("bedroom") is None
    assert sched.end_hold("bedroom") is False, "nothing left to end"


def test_the_hold_is_reported_as_it_starts_and_ends(panels) -> None:
    _frame_like(panels)
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 23:30:00")
    told: list[tuple[str, datetime | None]] = []
    sched.on_hold = lambda panel_id, until: told.append((panel_id, until))
    sched.force("photo-frame", AWAKE, source="mqtt")
    clock.advance(3600)
    sched.tick()
    assert told == [
        ("photo-frame", datetime.fromisoformat("2026-07-27 00:30:00")),
        ("photo-frame", None),
    ]


def test_a_manual_off_by_day_holds_until_the_next_scheduled_on(panels) -> None:
    """An "off" at 3 PM: not undone by the tick, through the night it stays
    dark, and the morning is the schedule's next "on"."""
    sched, _bus, _services, clock = scheduler(panels, at="2026-07-26 15:00:00")
    sched.note_activity("bedroom")
    sched.tick()
    sched.force("bedroom", "off", source="mqtt")
    for _ in range(3):
        clock.advance(5)
        sched.tick()
        assert sched.applied("bedroom") == "off"

    clock.now = datetime.fromisoformat("2026-07-26 23:00:00")
    sched.tick()
    assert sched.applied("bedroom") == "off"
    # The night's own "off" has it now; the override ended at the boundary.
    assert "bedroom" not in sched._override

    # Morning: a person at it (or the schedule's own wake) brings it back.
    clock.now = datetime.fromisoformat("2026-07-27 07:05:00")
    sched.note_activity("bedroom", source="agent_touched")
    sched.tick()
    assert sched.applied("bedroom") == AWAKE


# --- brightness from a Home Assistant entity (#85) ----------------------------------------


class RoomStates:
    """A light level sensor and whatever else the scheduler reads."""

    def __init__(self, **states) -> None:
        self.states: dict[str, dict] = dict(states)

    def lux(self, value: float) -> None:
        self.states["sensor.hall_lux"] = {
            "state": str(value), "attributes": {"device_class": "illuminance"},
        }

    def get(self, entity_id):
        return self.states.get(entity_id)

    def get_many(self, entity_ids):
        return {e: self.states[e] for e in entity_ids if e in self.states}


def _levels(bus, panel_id):
    return [d["percent"] for d in bus.for_panel(panel_id) if d["type"] == "brightness"]


def _follower(panels, *, android: bool, at="2026-07-26 12:00:00", platform="android", **policy):
    panels.save(
        Panel(
            id="hall",
            name="Hall",
            kind="agent",
            android={"platform": platform} if android else None,
            screen=ScreenPolicy(**{
                "idle_seconds": 600, "idle_mode": "ambient",
                "brightness_follows": "sensor.hall_lux", "brightness_min": 10,
                "brightness_max": 90, **policy,
            }),
        )
    )
    states = RoomStates()
    clock = Clock(datetime.fromisoformat(at))
    bus = RecordingBus()
    sched = ScreenScheduler(panels, states, bus, clock=clock)
    return sched, bus, states, clock


def test_the_brightness_entity_is_watched(panels) -> None:
    sched, *_ = _follower(panels, android=True)
    assert "sensor.hall_lux" in sched.watched_entities()


def test_the_ipad_app_is_sent_its_levels_as_the_android_app_is(panels) -> None:
    # It keeps no dimming schedule either (ios-app/): the level for the hour
    # is the server's to send, on waking by day and by night.
    sched, bus, _states, _clock = _follower(
        panels, android=True, platform="ios", brightness_follows=None,
        night_start="22:00", night_end="06:00", night_brightness=7,
    )
    sched.note_activity("hall", source="test")
    sched.tick()
    day = _levels(bus, "hall")
    assert day and day[-1] > 7

    sched, bus, _states, _clock = _follower(
        panels, android=True, platform="ios", at="2026-07-26 23:30:00", brightness_follows=None,
        night_start="22:00", night_end="06:00", night_brightness=7,
    )
    sched.note_activity("hall", source="touch")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 7


def test_a_tablet_wears_the_level_its_entity_asks_for(panels) -> None:
    sched, bus, states, clock = _follower(panels, android=True)
    states.lux(300)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 90

    # The room goes dark: the new level, once, at the next tick it is allowed.
    states.lux(0)
    clock.advance(20)
    sched.tick()
    assert _levels(bus, "hall")[-1] == 10
    sent = len(_levels(bus, "hall"))
    clock.advance(20)
    sched.tick()
    assert len(_levels(bus, "hall")) == sent


def test_a_jittering_sensor_does_not_chatter(panels) -> None:
    sched, bus, states, clock = _follower(panels, android=True)
    states.lux(100)
    sched.note_activity("hall", source="test")
    sched.tick()
    sent = len(_levels(bus, "hall"))
    # A point or two either way is not a new level...
    for value in (104, 97, 102, 99):
        states.lux(value)
        clock.advance(20)
        sched.note_activity("hall", source="test")
        sched.tick()
    assert len(_levels(bus, "hall")) == sent
    # A real change is sent...
    states.lux(1)
    clock.advance(5)
    sched.tick()
    assert len(_levels(bus, "hall")) == sent + 1
    # ...and the next one waits out the quiet spell after it.
    states.lux(300)
    clock.advance(5)
    sched.tick()
    assert len(_levels(bus, "hall")) == sent + 1
    clock.advance(15)
    sched.tick()
    assert _levels(bus, "hall")[sent:] == [20, 90]


def test_a_followed_level_is_walked_to_not_jumped_to(panels) -> None:
    """The first level is at once; a change from it carries `ramp_ms` (#112)."""
    sched, bus, states, clock = _follower(panels, android=True)
    states.lux(300)
    sched.note_activity("hall", source="test")
    sched.tick()
    states.lux(1)
    clock.advance(20)
    sched.note_activity("hall", source="test")
    sched.tick()
    # The same level said again (the five-minute resend) is at once too.
    clock.advance(310)
    sched.note_activity("hall", source="test")
    sched.tick()
    sent = [d for d in bus.for_panel("hall") if d["type"] == "brightness"]
    assert [(d["percent"], d.get("ramp_ms")) for d in sent[-3:]] == [
        (90, None), (20, 3000), (20, None),
    ]


def test_an_unchanged_level_is_said_again_now_and_then(panels) -> None:
    """A Pi that woke on a tap put its own full level back; the next resend
    puts the followed one back without waiting for the room to change."""
    sched, bus, states, clock = _follower(panels, android=False)
    states.lux(300)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall") == [90]
    for _ in range(4):
        clock.advance(100)
        sched.note_activity("hall", source="test")
        sched.tick()
    assert _levels(bus, "hall") == [90, 90]


def test_night_wins_over_the_entity(panels) -> None:
    sched, bus, states, clock = _follower(
        panels, android=True, at="2026-07-26 21:59:30",
        night_start="22:00", night_end="07:00", night_mode="night", night_brightness=5,
    )
    states.lux(300)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 90
    clock.advance(180)
    sched.tick()
    assert _levels(bus, "hall")[-1] == 5
    # However bright the room reads, night's level stands all night.
    sent = len(_levels(bus, "hall"))
    states.lux(5)
    clock.advance(600)
    sched.tick()
    states.lux(300)
    clock.advance(600)
    sched.tick()
    assert _levels(bus, "hall")[sent:] == []

    # Morning: the entity's level again.
    clock.advance(9 * 3600)
    sched.tick()
    assert _levels(bus, "hall")[-1] == 90


def test_an_unreadable_entity_keeps_the_last_level_then_the_day_level(panels) -> None:
    sched, bus, states, clock = _follower(panels, android=True, day_brightness=70)
    # Never read: the screen's own day level.
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 70
    states.lux(0)
    clock.advance(20)
    sched.tick()
    assert _levels(bus, "hall")[-1] == 10
    # Gone unavailable: nothing new is sent, and a fresh wake keeps the last level.
    states.states["sensor.hall_lux"] = {"state": "unavailable", "attributes": {}}
    clock.advance(700)
    sched.tick()
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 10


def test_a_pi_follows_by_day_and_keeps_its_own_night(panels) -> None:
    sched, bus, states, clock = _follower(
        panels, android=False, at="2026-07-26 21:59:30",
        night_start="22:00", night_end="07:00", night_mode="night",
    )
    states.lux(300)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall") == [90]
    clock.advance(180)
    sched.tick()
    clock.advance(600)
    sched.tick()
    # Its agent dims it at night; the server sends it no level then.
    assert _levels(bus, "hall") == [90]
    # A screen that follows nothing is never sent one.
    assert not _levels(bus, "kitchen")


def test_clearing_the_setting_puts_the_day_level_back(panels) -> None:
    sched, bus, states, clock = _follower(panels, android=True, day_brightness=70)
    states.lux(0)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 10
    panel = panels.get("hall")
    panel.screen.brightness_follows = None
    panels.save(panel)
    clock.advance(10)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 70
    sent = len(_levels(bus, "hall"))
    clock.advance(400)
    sched.note_activity("hall", source="test")
    sched.tick()
    assert len(_levels(bus, "hall")) == sent


def test_a_tablet_following_an_entity_is_served_its_own_dimming_off(admin_client) -> None:
    from tests.conftest import without_session

    admin = admin_client
    assert admin.post("/api/panels", json={"id": "hall", "name": "Hall tablet"}).status_code == 201
    token = admin.post("/api/panels/hall/token").json()["token"]
    headers = {"X-Panel-Token": token}
    with without_session(admin) as anon:
        anon.post("/api/agent/report", headers=headers,
                  json={"platform": "android", "screen_state": "on", "agent_version": "0.3.0"})
        assert anon.get("/api/agent/config", headers=headers).json()["display"]["auto_brightness"]

    sent = []
    admin.raw.app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    panel = admin.get("/api/panels/hall").json()
    saved = admin.patch("/api/panels/hall", json={
        "screen": {**panel["screen"], "brightness_follows": "sensor.hall_lux",
                   "brightness_min": 15, "brightness_max": 85},
    })
    assert saved.status_code == 200, saved.text
    kept = admin.get("/api/panels/hall").json()
    assert kept["screen"]["brightness_follows"] == "sensor.hall_lux"
    assert (kept["screen"]["brightness_min"], kept["screen"]["brightness_max"]) == (15, 85)
    # The saved display care is as it was; what the tablet is served says off,
    # and it was asked to read its config again.
    assert kept["tablet_display"]["auto_brightness"] is True
    assert {"type": "agent_config"} in sent
    with without_session(admin) as anon:
        display = anon.get("/api/agent/config", headers=headers).json()["display"]
    assert display["auto_brightness"] is False

    bad = admin.patch("/api/panels/hall", json={
        "screen": {**panel["screen"], "brightness_min": 90, "brightness_max": 20},
    })
    assert bad.status_code == 422


# --- a Frame's dimmer stretch of the day (#217) -------------------------------------------


def _tablet_frame(panels, *, android=True, **frame) -> None:
    from homeframe.models.frame import FrameSettings

    panels.save(
        Panel(
            id="hall",
            name="Hall",
            kind="agent",
            android={"platform": "android"} if android else None,
            frame=FrameSettings(**frame),
            screen=ScreenPolicy(idle_seconds=0, day_brightness=frame.get("brightness", 100)),
        )
    )


def test_a_tablet_frame_is_sent_its_dimmer_level_as_the_window_opens_and_closes(panels) -> None:
    """A Frame's "Dimmer from/until" did nothing on a tablet: the app wears
    the level it was last sent, and nothing sent one at the window's edges."""
    _tablet_frame(panels, brightness=80, dim_start="20:00", dim_end="22:00", dim_level=30)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 19:59:00")
    sched.tick()
    assert _levels(bus, "hall")[-1] == 80
    clock.advance(120)  # 20:01
    sched.tick()
    assert _levels(bus, "hall")[-1] == 30
    count = len(_levels(bus, "hall"))
    clock.advance(600)
    sched.tick()
    assert len(_levels(bus, "hall")) == count, "inside the window nothing more is said"
    clock.advance(2 * 3600)  # past 22:00
    sched.tick()
    assert _levels(bus, "hall")[-1] == 80


def test_a_dimmer_level_above_the_day_level_does_not_brighten_a_frame(panels) -> None:
    _tablet_frame(panels, brightness=20, dim_start="20:00", dim_end="22:00", dim_level=40)
    sched, bus, _services, _clock = scheduler(panels, at="2026-07-26 21:00:00")
    sched.tick()
    assert set(_levels(bus, "hall")) == {20}


def test_a_tablet_frame_with_no_dimmer_window_is_sent_nothing_between_targets(panels) -> None:
    _tablet_frame(panels, brightness=80)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 19:59:00")
    sched.tick()
    assert _levels(bus, "hall") == [80]
    clock.advance(3 * 3600)
    sched.tick()
    assert _levels(bus, "hall") == [80]


def test_a_pi_frame_is_not_sent_its_dimmer_level(panels) -> None:
    """Its agent keeps the window with its policy (agent policy.py `lit_level`)."""
    _tablet_frame(panels, android=False, dim_start="20:00", dim_end="22:00", dim_level=30)
    sched, bus, _services, clock = scheduler(panels, at="2026-07-26 19:59:00")
    sched.tick()
    clock.advance(120)
    sched.tick()
    assert _levels(bus, "hall") == []
