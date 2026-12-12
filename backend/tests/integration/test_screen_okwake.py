"""The ok-to-wake clock in the screen scheduler (#136): the screen rests on a
lit black page with the clock's numbers, dim, and a light follows if asked."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.rules.screen import AWAKE, ScreenScheduler
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore


class RecordingBus(DirectiveBus):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def of(self, panel_id, kind):
        return [d for target, d in self.sent if target == panel_id and d["type"] == kind]


class Services:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def call(self, domain, service, *, target=None, service_data=None, caller=None):
        self.calls.append({"service": f"{domain}.{service}", "target": target,
                           "data": service_data, "caller": caller})
        return {}


class Clock:
    def __init__(self, at: str) -> None:
        self.now = datetime.fromisoformat(at)

    def __call__(self) -> datetime:
        return self.now

    def to(self, at: str) -> None:
        self.now = datetime.fromisoformat(at)


CLOCK = {"enabled": True, "start": "19:00", "weekday_time": "07:00",
         "almost_minutes": 15, "ok_minutes": 30, "brightness": 4}


def rig(tmp_path, at: str, *, android: bool = False, **policy):
    policy.setdefault("night_idle_seconds", 0)
    policy.setdefault("ok_to_wake", CLOCK)
    panels = PanelStore(JsonStore(tmp_path / "store"))
    panels.save(Panel(id="kid", name="Kid", screen=ScreenPolicy(**policy),
                      android={"platform": "android"} if android else None))
    clock, bus, services = Clock(at), RecordingBus(), Services()
    sched = ScreenScheduler(panels, None, bus, service_caller=services, clock=clock)
    # Somebody was at it a while ago: the first tick is a decision, not a guess.
    sched._last_activity["kid"] = clock.now - timedelta(hours=2)
    return sched, bus, services, clock, panels


# 2026-07-27 is a Monday.


def test_the_screen_rests_on_the_clock_from_its_start(tmp_path) -> None:
    sched, bus, _services, clock, panels = rig(tmp_path, "2026-07-27 18:00:00")
    sched.tick()
    assert sched.applied("kid") == AWAKE
    assert sched.okwake_stage(panels.get("kid")) is None

    clock.to("2026-07-27 19:00:05")
    sched.tick()
    saver = bus.of("kid", "screensaver")[-1]
    assert saver["state"] == "on"
    # A black page an agent or an old page already knows; the picture is extra.
    assert saver["mode"] == "black"
    assert sched.applied("kid") == "black"
    assert sched.shown_matches("kid", "black") is True
    assert saver["okwake"] == {
        "weekday": "07:00", "weekend": "07:30", "start": "19:00",
        "almost_minutes": 15, "ok_minutes": 30, "stage": "night",
        "now": int(clock.now.astimezone().timestamp() * 1000),
    }
    # Lit, and dim: the clock's level, under the screen's night level of 12.
    assert bus.of("kid", "brightness")[-1]["percent"] == 4
    assert sched._reason["kid"] == "ok_to_wake:night"


def test_each_stage_is_said_once_and_the_day_comes_back_after(tmp_path) -> None:
    sched, bus, _services, clock, _panels = rig(tmp_path, "2026-07-27 21:00:00",
                                                day_brightness=80)
    sched.tick()
    sched.tick()
    assert len(bus.of("kid", "screensaver")) == 1

    clock.to("2026-07-28 06:50:00")
    sched.tick()
    assert bus.of("kid", "screensaver")[-1]["okwake"]["stage"] == "almost"
    assert bus.of("kid", "brightness")[-1]["percent"] == 4

    clock.to("2026-07-28 07:00:00")
    sched.tick()
    sched.tick()
    assert [d["okwake"]["stage"] for d in bus.of("kid", "screensaver")] == [
        "night", "almost", "ok"]
    # Time to get up: the level the screen wears by day.
    assert bus.of("kid", "brightness")[-1]["percent"] == 80

    clock.to("2026-07-28 07:30:00")
    sched.tick()
    last = bus.of("kid", "screensaver")[-1]
    assert last["state"] == "off" and "okwake" not in last
    assert sched.applied("kid") == AWAKE


def test_the_night_face_is_never_brighter_than_the_screens_night(tmp_path) -> None:
    sched, bus, *_ = rig(
        tmp_path, "2026-07-27 23:00:00", android=True,
        night_start="22:00", night_end="06:00", night_mode="off", night_brightness=3,
        ok_to_wake={**CLOCK, "brightness": 40, "start": None},
    )
    sched.tick()
    assert bus.of("kid", "screensaver")[-1]["okwake"]["start"] == "22:00"
    assert {d["percent"] for d in bus.of("kid", "brightness")} == {3}
    # The clock keeps a bedroom's glass lit where its night alone turns it off.
    assert bus.of("kid", "screen_power")[-1]["on"] is True


def test_a_tap_gets_the_board_and_the_clock_comes_back(tmp_path) -> None:
    sched, bus, _services, clock, _panels = rig(tmp_path, "2026-07-27 21:00:00",
                                                night_idle_seconds=60)
    sched.tick()
    assert bus.of("kid", "screensaver")[-1]["okwake"]["stage"] == "night"
    sched.note_activity("kid", source="touch")
    sched.tick()
    assert sched.applied("kid") == AWAKE
    clock.to("2026-07-27 21:01:30")
    sched.tick()
    assert bus.of("kid", "screensaver")[-1]["okwake"]["stage"] == "night"


def test_a_person_s_off_outranks_the_clock(tmp_path) -> None:
    sched, bus, *_ = rig(tmp_path, "2026-07-27 21:00:00")
    sched.tick()
    sched.force("kid", "off", source="mqtt")
    sched.tick()
    assert sched.applied("kid") == "off"
    assert "okwake" not in bus.of("kid", "screensaver")[-1]
    assert bus.of("kid", "screen_power")[-1]["on"] is False


def test_a_page_that_reconnects_is_told_the_clock_again(tmp_path) -> None:
    sched, bus, *_ = rig(tmp_path, "2026-07-27 21:00:00")
    sched.tick()
    sched.resend("kid")
    savers = bus.of("kid", "screensaver")
    assert len(savers) == 2 and savers[-1]["okwake"]["stage"] == "night"


def test_a_changed_wake_time_reaches_a_resting_screen(tmp_path) -> None:
    sched, bus, _services, _clock, panels = rig(tmp_path, "2026-07-27 21:00:00")
    sched.tick()
    panel = panels.get("kid")
    panels.save(panel.model_copy(update={"screen": ScreenPolicy(
        night_idle_seconds=0, ok_to_wake={**CLOCK, "weekday_time": "06:30"})}))
    sched.tick()
    assert bus.of("kid", "screensaver")[-1]["okwake"]["weekday"] == "06:30"


def test_a_screen_without_the_clock_is_told_nothing_new(tmp_path) -> None:
    sched, bus, *_ = rig(
        tmp_path, "2026-07-27 23:00:00",
        night_start="22:00", night_end="06:00", night_mode="black",
        ok_to_wake={"enabled": False},
    )
    sched.tick()
    saver = bus.of("kid", "screensaver")[-1]
    assert saver == {"type": "screensaver", "state": "on", "mode": "black",
                     "appearance": "dark"}
    assert bus.of("kid", "brightness") == []


@pytest.mark.asyncio
async def test_the_light_follows_the_stages_it_saw_begin(tmp_path) -> None:
    sched, _bus, services, clock, _panels = rig(
        tmp_path, "2026-07-27 21:00:00",
        ok_to_wake={**CLOCK, "light": "light.lamp", "light_night": 0,
                    "light_almost": 10, "light_ok": 40},
    )

    async def tick(at: str) -> None:
        clock.to(at)
        sched.tick()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    # Mid-night at the first tick (a restart): a baseline, the lamp is left alone.
    await tick("2026-07-27 21:00:00")
    assert services.calls == []
    await tick("2026-07-28 06:45:00")
    await tick("2026-07-28 06:46:00")
    await tick("2026-07-28 07:00:00")
    await tick("2026-07-28 07:30:00")
    await tick("2026-07-28 19:00:00")
    assert [(c["service"], c["data"].get("brightness_pct")) for c in services.calls] == [
        ("light.turn_on", 10), ("light.turn_on", 40),
        ("light.turn_off", None), ("light.turn_off", None),
    ]
    assert {c["caller"] for c in services.calls} == {"okwake:kid"}
    assert all(c["target"] == {"entity_id": "light.lamp"} for c in services.calls)
    assert "rgb_color" in services.calls[0]["data"]


@pytest.mark.asyncio
async def test_no_light_is_touched_unless_one_was_picked(tmp_path) -> None:
    sched, _bus, services, clock, _panels = rig(tmp_path, "2026-07-27 21:00:00")
    sched.tick()
    clock.to("2026-07-28 07:00:00")
    sched.tick()
    await asyncio.sleep(0)
    assert services.calls == []


def test_a_child_s_clock_shows_on_the_screens_in_their_room(tmp_path) -> None:
    """#136: the clock lives on the child; a screen in their room shows it, a
    screen elsewhere does not, and a screen's own clock wins over theirs."""
    from homeframe.models.person import Person, PersonWake

    panels = PanelStore(JsonStore(tmp_path / "store"))
    for pid, room in (("bedside", "robin_room"), ("hall", "hall")):
        panels.save(Panel(id=pid, name=pid, room_id=room,
                          screen=ScreenPolicy(night_idle_seconds=0)))
    clock, bus = Clock("2026-07-27 20:00:00"), RecordingBus()
    sched = ScreenScheduler(panels, None, bus, clock=clock)
    for pid in ("bedside", "hall"):
        sched._last_activity[pid] = clock.now - timedelta(hours=2)
    robin = Person(id="local_robin", entity_id="", kid=True,
                   wake=PersonWake(room_id="robin_room", weekday_time="06:30", start="19:30"))
    sched.people = lambda: [robin]
    sched.tick()
    saver = bus.of("bedside", "screensaver")[-1]
    assert saver["okwake"]["stage"] == "night"
    assert (saver["okwake"]["weekday"], saver["okwake"]["start"]) == ("06:30", "19:30")
    assert sched.okwake_stage(panels.get("hall")) is None
    # The screen's own clock is the one it shows.
    own = panels.get("bedside")
    own.screen = ScreenPolicy(night_idle_seconds=0, ok_to_wake={**CLOCK, "weekday_time": "07:15"})
    panels.save(own)
    clock.to("2026-07-27 20:01:00")
    sched.tick()
    assert bus.of("bedside", "screensaver")[-1]["okwake"]["weekday"] == "07:15"
