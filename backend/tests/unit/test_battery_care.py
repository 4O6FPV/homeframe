"""Battery care (panels/battery.py): the charge band, no flapping, and the three alerts.

The plug is `switch.tablet_charger`, a neutral example; Home Assistant is a
recorder of service calls and a dict of states.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.models.panel import AndroidHealth, Panel
from homeframe.panels.battery import (
    NOT_CHARGING_SECONDS,
    SETTLE_SECONDS,
    BatteryCare,
)

PLUG = "switch.tablet_charger"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class States:
    def __init__(self) -> None:
        self.values: dict[str, dict] = {}
        self.acquired: list[str] = []

    def get(self, entity_id):
        return self.values.get(entity_id)

    async def acquire(self, entity_ids, wait_timeout=2.0):
        self.acquired.extend(entity_ids)

    async def release(self, entity_ids):
        pass


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    async def call(self, domain, service, *, target=None, caller="", **_):
        self.calls.append((domain, service, target["entity_id"]))


class Events:
    def __init__(self) -> None:
        self.seen: list[tuple] = []

    def record(self, panel_id, kind, **detail):
        self.seen.append((panel_id, kind, detail))


def _care(panels: list[Panel] | None = None):
    clock = Clock()
    ctx = SimpleNamespace(
        states=States(), services=Services(), events=Events(),
        panels=SimpleNamespace(list=lambda: panels or []),
    )
    return BatteryCare(ctx, clock=clock), ctx, clock


def _tablet(battery: int | None = 60, **android) -> Panel:
    return Panel(
        id="hall", name="Hall tablet", charger_switch=PLUG,
        android=AndroidHealth(battery=battery, **android),
    )


def run(coro):
    return asyncio.run(coro)


def test_the_plug_goes_off_at_the_top_of_the_band_and_on_at_the_bottom() -> None:
    care, ctx, clock = _care()
    assert run(care.on_report(_tablet(79))) is None, "inside the band: nothing"
    assert run(care.on_report(_tablet(80))) == "turn_off"
    assert ctx.services.calls == [("switch", "turn_off", PLUG)]
    assert ctx.states.acquired == [PLUG], "the plug's state is watched"
    clock.now += SETTLE_SECONDS + 1
    assert run(care.on_report(_tablet(55))) is None
    assert run(care.on_report(_tablet(40))) == "turn_on"
    assert ctx.services.calls[-1] == ("switch", "turn_on", PLUG)
    assert ctx.events.seen[-1][1] == "charger"


def test_no_flapping_a_command_is_not_repeated_or_reversed_while_it_settles() -> None:
    care, ctx, clock = _care()
    run(care.on_report(_tablet(81)))
    run(care.on_report(_tablet(81)))
    clock.now += 60
    run(care.on_report(_tablet(39)))
    assert ctx.services.calls == [("switch", "turn_off", PLUG)]
    clock.now += SETTLE_SECONDS
    run(care.on_report(_tablet(39)))
    assert [call[1] for call in ctx.services.calls] == ["turn_off", "turn_on"]


def test_a_plug_already_where_it_should_be_is_left_alone() -> None:
    care, ctx, _clock = _care()
    ctx.states.values[PLUG] = {"state": "off"}
    assert run(care.on_report(_tablet(95))) is None
    assert ctx.services.calls == []


def test_without_a_plug_or_a_battery_nothing_is_switched() -> None:
    care, ctx, _clock = _care()
    run(care.on_report(Panel(id="hall", name="Hall", android=AndroidHealth(battery=95))))
    run(care.on_report(_tablet(None)))
    run(care.on_report(Panel(id="pi", name="Pi")))
    assert ctx.services.calls == []


def test_the_three_battery_alerts() -> None:
    hot = _tablet(60, battery_temp_c=46.0, plugged=True)
    care, ctx, clock = _care([hot])
    states = care.alert_states()
    assert states["panel_battery.hall"]["state"] == "hot"
    assert "Hall tablet" in states["panel_battery.hall"]["attributes"]["friendly_name"]

    worn = _tablet(60, battery_health="overheat")
    care, ctx, clock = _care([worn])
    assert care.alert_states()["panel_battery.hall"]["state"] == "poor_health"
    # "unknown" is a tablet that cannot say, not a bad battery.
    care, ctx, clock = _care([_tablet(60, battery_health="unknown")])
    assert care.alert_states()["panel_battery.hall"]["state"] == "ok"

    unplugged = _tablet(60, plugged=False)
    care, ctx, clock = _care([unplugged])
    ctx.states.values[PLUG] = {"state": "on"}
    run(care.on_report(unplugged))
    assert care.alert_states()["panel_battery.hall"]["state"] == "ok", "not yet ten minutes"
    clock.now += NOT_CHARGING_SECONDS
    run(care.on_report(unplugged))
    assert care.alert_states()["panel_battery.hall"]["state"] == "not_charging"
    # Plugged back in: cleared.
    run(care.on_report(_tablet(60, plugged=True)))
    assert care.alert_states()["panel_battery.hall"]["state"] == "ok"


def test_unplugged_with_the_plug_off_is_the_band_working_not_a_fault() -> None:
    unplugged = _tablet(70, plugged=False)
    care, ctx, clock = _care([unplugged])
    ctx.states.values[PLUG] = {"state": "off"}
    run(care.on_report(unplugged))
    clock.now += NOT_CHARGING_SECONDS * 3
    run(care.on_report(unplugged))
    assert care.alert_states()["panel_battery.hall"]["state"] == "ok"


def test_only_tablets_reporting_a_battery_are_alertable() -> None:
    care, _ctx, _clock = _care([Panel(id="pi", name="Pi"), _tablet(None)])
    assert care.alert_states() == {}
