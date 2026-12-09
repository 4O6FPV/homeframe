"""The wake ramp: lights rising every 30 s to the alarm, and a person beating it.

What matters: the level is a function of the clock (1 % at the start, the
alarm's brightness at the alarm), every light still under the ramp shares
one call per step, a light somebody turns off or changes is left alone from
then on, and the service starts a ramp only for an occurrence that will ring.
"""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.alarms.wake import STEP_MS, ScreenRises, WakeRamps, level, percent_of
from tests.unit.test_alarms_service import MIN, add, make, ms

START = 1_000_000
AT = START + 10 * MIN


class Lights:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], int]] = []
        self.states: dict[str, dict] = {}

    def turn_on(self, lights, pct):
        self.calls.append((list(lights), pct))
        # A bulb that does as it is told: its state follows the call.
        for light in lights:
            self.states[light] = {"state": "on", "attributes": {"brightness": round(pct * 2.55)}}

    def state_of(self, light):
        return self.states.get(light)


def ramps():
    lights = Lights()
    return WakeRamps(lights.turn_on, lights.state_of), lights


def test_level_is_linear_from_one_percent_to_the_target() -> None:
    assert level(START, AT, START, 80) == 1
    assert level(START, AT, START + 5 * MIN, 80) == 41
    assert level(START, AT, AT, 80) == 80
    assert level(START, AT, AT + MIN, 80) == 80
    assert level(START, AT, START - MIN, 80) == 1
    assert percent_of({"attributes": {"brightness": 255}}) == 100
    assert percent_of({"attributes": {}}) is None


def test_steps_every_thirty_seconds_and_finishes_at_the_alarm() -> None:
    wake, lights = ramps()
    wake.begin("a1", at_ms=AT, start_ms=START, brightness=80,
               lights=["light.bed", "light.lamp"], now_ms=START)
    wake.step(START)
    assert lights.calls == [(["light.bed", "light.lamp"], 1)]
    wake.step(START + STEP_MS - 1)
    assert len(lights.calls) == 1  # not due yet
    now = START
    while wake.active():
        now += STEP_MS
        wake.step(min(now, AT))
    levels = [pct for _lights, pct in lights.calls]
    assert levels == sorted(levels)
    assert levels[-1] == 80
    assert len(lights.calls) == 10 * 2 + 1  # one call per step for both lights


def test_a_light_turned_off_or_changed_is_left_alone() -> None:
    wake, lights = ramps()
    wake.begin("a1", at_ms=AT, start_ms=START, brightness=80,
               lights=["light.bed", "light.lamp"], now_ms=START)
    wake.step(START)
    wake.step(START + STEP_MS)
    lights.states["light.bed"] = {"state": "off", "attributes": {}}
    lights.states["light.lamp"] = {"state": "on", "attributes": {"brightness": 255}}
    wake.step(START + 2 * STEP_MS)
    assert len(lights.calls) == 2  # both released before the third step
    assert wake.lights() == set()


def test_a_small_drift_is_not_a_person() -> None:
    wake, lights = ramps()
    wake.begin("a1", at_ms=AT, start_ms=START, brightness=80, lights=["light.bed"],
               now_ms=START)
    wake.step(START)
    asked = lights.calls[-1][1]
    lights.states["light.bed"] = {"state": "on", "attributes": {"brightness": round(
        (asked + 4) * 2.55)}}
    wake.step(START + STEP_MS)
    assert wake.lights() == {"light.bed"}
    assert len(lights.calls) == 2


def test_a_light_already_on_bright_is_not_dragged_down() -> None:
    wake, lights = ramps()
    lights.states["light.lamp"] = {"state": "on", "attributes": {"brightness": 200}}
    wake.begin("a1", at_ms=AT, start_ms=START, brightness=80,
               lights=["light.bed", "light.lamp"], now_ms=START)
    wake.step(START)
    assert lights.calls == [(["light.bed"], 1)]


def test_keep_only_cancels_a_ramp_whose_alarm_will_not_ring() -> None:
    wake, lights = ramps()
    wake.begin("a1", at_ms=AT, start_ms=START, brightness=80, lights=["light.bed"],
               now_ms=START)
    wake.keep_only({("a1", AT + 1)})
    assert wake.active() == []


# --- in the service -----------------------------------------------------------------


def test_the_service_ramps_before_the_alarm_and_fires_the_hook(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4],
                   wake={"lights": ["light.bed"], "lead_minutes": 10, "brightness": 60,
                         "covers": ["cover.blind"]})
    clock.to(ms(2026, 11, 2, 6, 19, 59))
    service.tick()
    assert fx.lights == []
    clock.to(ms(2026, 11, 2, 6, 20))
    service.tick()
    assert fx.lights == [(["light.bed"], 1)]
    assert fx.hooks == [("wake_routine_started", alarm_id)]
    assert fx.covers == []  # covers wait for the alarm itself
    for _ in range(20):
        clock.add(STEP_MS)
        service.tick()
    assert fx.lights[-1] == (["light.bed"], 60)
    assert fx.covers == [["cover.blind"]]
    assert ("alarm_ringing", alarm_id) in fx.hooks
    # Covers with a ramp: the hook went at the ramp's start, once.
    assert [h for h in fx.hooks if h[0] == "wake_routine_started"] == [
        ("wake_routine_started", alarm_id)]
    assert service.ramps.active() == []


def test_no_ramp_for_an_occurrence_that_will_be_skipped(tmp_path) -> None:
    service, ctx, clock, fx, _col = make(tmp_path)
    add(service, days=[0, 1, 2, 3, 4], skip_next=True,
        wake={"lights": ["light.bed"], "lead_minutes": 10})
    add(service, time="07:00", person="person_alex",
        wake={"lights": ["light.lamp"], "lead_minutes": 10})
    ctx.states.set("person.alex", "not_home")
    clock.to(ms(2026, 11, 2, 6, 25))
    service.tick()
    clock.to(ms(2026, 11, 2, 6, 55))
    service.tick()
    assert fx.lights == [] and fx.hooks == []


def test_a_restart_mid_ramp_resumes_at_the_right_level(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    add(service, wake={"lights": ["light.bed"], "lead_minutes": 10, "brightness": 81})
    clock.to(ms(2026, 11, 2, 6, 25))
    service.tick()
    assert fx.lights == [(["light.bed"], 41)]


# --- the alarm's own screens as a wake light (#85) ----------------------------------


class Screens:
    def __init__(self, in_use=()) -> None:
        self.lit: list[list[str]] = []
        self.levels: list[tuple[list[str], int]] = []
        self.given_back: list[list[str]] = []
        self.in_use = set(in_use)

    def begin(self, panels):
        self.lit.append(list(panels))
        return [p for p in panels if p not in self.in_use]

    def level_to(self, panels, pct):
        self.levels.append((list(panels), pct))

    def over(self, panels):
        self.given_back.append(list(panels))


def rises(in_use=()):
    screens = Screens(in_use)
    return ScreenRises(screens.begin, screens.level_to, screens.over), screens


def test_a_screen_rises_from_one_percent_to_full_and_the_ring_takes_it() -> None:
    rise, screens = rises()
    rise.begin("a1", at_ms=AT, start_ms=START, panels=["bedroom"])
    assert screens.lit == [["bedroom"]]
    assert rise.step(START) == ["bedroom"]
    assert rise.step(START + STEP_MS - 1) == ["bedroom"]  # held, but no new level yet
    assert screens.levels == [(["bedroom"], 1)]
    now = START
    while now + STEP_MS < AT:
        now += STEP_MS
        rise.keep_only({("a1", AT)}, now)
        rise.step(now)
    levels = [pct for _panels, pct in screens.levels]
    assert levels == sorted(levels) and levels[-1] >= 95
    assert len(levels) == 20  # one every thirty seconds of the ten minutes
    # At the alarm time the rise is over and nothing is given back: it rings.
    rise.keep_only(set(), AT)
    assert rise.active() == [] and screens.given_back == []


def test_a_rise_cancelled_before_the_alarm_gives_the_screen_back() -> None:
    rise, screens = rises()
    rise.begin("a1", at_ms=AT, start_ms=START, panels=["bedroom", "hall"])
    rise.step(START)
    rise.keep_only({("a1", AT + 1)}, START + MIN)  # another occurrence: not this one
    assert rise.active() == [] and screens.given_back == [["bedroom", "hall"]]
    assert rise.step(START + 2 * MIN) == []


def test_a_screen_in_use_is_left_out_of_the_rise() -> None:
    rise, screens = rises(in_use={"hall"})
    rise.begin("a1", at_ms=AT, start_ms=START, panels=["bedroom", "hall"])
    assert rise.step(START) == ["bedroom"]
    assert screens.levels == [(["bedroom"], 1)]


def test_the_service_raises_the_alarms_screens_before_it_rings(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4], wake={"screen": True, "lead_minutes": 10})
    assert service.get(alarm_id).wake.screen is True
    clock.to(ms(2026, 11, 2, 6, 19, 59))
    service.tick()
    assert not hasattr(fx, "rose")
    clock.to(ms(2026, 11, 2, 6, 20))
    service.tick()
    assert fx.rose == [["bedroom"]] and fx.levels == [(["bedroom"], 1)]
    assert fx.kept == ["bedroom"]  # in use: the idle rule leaves it lit
    clock.to(ms(2026, 11, 2, 6, 25))
    service.tick()
    assert fx.levels[-1] == (["bedroom"], 51) and fx.rose == [["bedroom"]]
    # No lights and no blinds: nothing of Home Assistant's was started.
    assert fx.lights == [] and fx.hooks == []
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    assert fx.woken == [["bedroom"]] and service.rises.active() == []
    assert not hasattr(fx, "given_back")


def test_no_screen_rise_without_a_lead_time_or_when_it_will_not_ring(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    add(service, wake={"screen": True})  # lead_minutes 0: the screen wakes at the ring
    add(service, time="06:40", skip_next=True, wake={"screen": True, "lead_minutes": 10})
    clock.to(ms(2026, 11, 2, 6, 35))
    service.tick()
    assert not hasattr(fx, "rose")


def test_skipping_mid_rise_gives_the_screen_back(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    alarm_id = add(service, days=[0, 1, 2, 3, 4], wake={"screen": True, "lead_minutes": 10})
    clock.to(ms(2026, 11, 2, 6, 22))
    service.tick()
    assert fx.rose == [["bedroom"]]
    service.toggle_skip_next(alarm_id)
    clock.add(1000)
    service.tick()
    assert fx.given_back == [["bedroom"]] and service.rises.active() == []
    kept = len(fx.kept)
    clock.add(STEP_MS)
    service.tick()
    assert len(fx.kept) == kept and len(fx.levels) == 1


def test_a_screen_in_use_by_day_keeps_its_level(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    fx.in_use = {"bedroom"}
    add(service, wake={"screen": True, "lead_minutes": 10})
    clock.to(ms(2026, 11, 2, 6, 22))
    service.tick()
    assert fx.rose == [["bedroom"]] and not hasattr(fx, "levels") and fx.kept == []


def test_the_house_lights_a_screen_through_its_scheduler_then_sets_the_level() -> None:
    from homeframe.alarms.effects import HouseEffects
    from tests.unit.test_alarms_service import Bus

    calls: list[tuple] = []
    night = {"bedroom": True, "kitchen": False}
    ctx = SimpleNamespace(
        directives=Bus(),
        panels=SimpleNamespace(get=lambda pid: SimpleNamespace(id=pid)),
        screens=SimpleNamespace(
            force=lambda pid, target, source="": calls.append(("force", pid, target, source)),
            resend=lambda pid: calls.append(("resend", pid)),
            applied=lambda pid: "awake",
            is_night=lambda panel: night[panel.id],
        ),
    )
    house = HouseEffects(ctx)
    # The kitchen is awake by day: somebody is using it, so it is left alone.
    assert house.rise_screens(["bedroom", "kitchen"]) == ["bedroom"]
    assert calls == [("force", "bedroom", "awake", "alarm")]
    house.screens_to(["bedroom"], 1)
    assert ctx.directives.to == [
        ("bedroom", {"type": "screen_power", "on": True}),
        ("bedroom", {"type": "brightness", "percent": 1}),
    ]
    house.rise_over(["bedroom"])
    assert calls[-1] == ("resend", "bedroom")


def test_a_rise_never_dims_a_screen_that_is_ringing() -> None:
    rise, screens = rises()
    rise.begin("late", at_ms=AT, start_ms=START, panels=["bedroom", "hall"])
    assert rise.step(START, leave={"bedroom"}) == ["bedroom", "hall"]
    assert screens.levels == [(["hall"], 1)]


def test_another_alarms_ring_keeps_its_full_screen_through_a_rise(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)
    add(service, time="06:25")
    add(service, time="06:40", wake={"screen": True, "lead_minutes": 10})
    clock.to(ms(2026, 11, 2, 6, 25))
    service.tick()
    assert fx.woken == [["bedroom"]]
    clock.to(ms(2026, 11, 2, 6, 30))
    service.tick()
    # The later alarm's rise is on, and holds the screen, but sets no level under the ring.
    assert fx.rose == [["bedroom"]] and not hasattr(fx, "levels")


def test_an_alarm_rings_whatever_happens_to_its_screens_rise(tmp_path) -> None:
    service, _ctx, clock, fx, _col = make(tmp_path)

    def broken(*_args):
        raise RuntimeError("no such screen")

    fx.rise_screens = fx.screens_to = fx.rise_over = broken
    service.rises = ScreenRises(broken, broken, broken)
    add(service, wake={"screen": True, "lead_minutes": 10})
    for at in (ms(2026, 11, 2, 6, 22), ms(2026, 11, 2, 6, 30)):
        clock.to(at)
        service.tick()
    assert fx.woken == [["bedroom"]]
    assert [r["alarm_id"] for r in service.state()["ringing"]] != []
