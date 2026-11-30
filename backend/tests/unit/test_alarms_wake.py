"""The wake ramp: lights rising every 30 s to the alarm, and a person beating it.

What matters: the level is a function of the clock (1 % at the start, the
alarm's brightness at the alarm), every light still under the ramp shares
one call per step, a light somebody turns off or changes is left alone from
then on, and the service starts a ramp only for an occurrence that will ring.
"""

from __future__ import annotations

from homeframe.alarms.wake import STEP_MS, WakeRamps, level, percent_of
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
