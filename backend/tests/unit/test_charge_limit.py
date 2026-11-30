"""The tablet's own charge limit (panels/charge_limit.py) and battery care's modes.

adb is a script (no tablet is touched): `settings` answers from a dict the
fake keeps, so switching the limit on is seen by reading it back. Pinned:

- a record from before the choice is `smart_plug` with a plug, else `builtin`;
- the brand table: Samsung's limit is switched on and read back, an unknown
  brand is `unsupported`, adb failing is `error`, and nothing is touched
  unless battery care is `builtin`;
- the finding is kept on the tablet's record, carried across reports, and an
  event once per change (and every time it had to be switched on again);
- the hourly re-check: due when never checked, not again within the hour,
  at once when asked;
- not charging, by mode: holding at the limit is no fault, stopping well
  under it is; `off` is only heat and health.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from homeframe.models.panel import AndroidHealth, Panel
from homeframe.panels import battery as battery_mod
from homeframe.panels import charge_limit
from homeframe.panels.battery import NOT_CHARGING_SECONDS, BatteryCare
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.tv import adb

PLUG = "switch.tablet_charger"


def run(coro):
    return asyncio.run(coro)


class Tablet:
    """A tablet's shell: getprop and settings, every command kept."""

    def __init__(self, manufacturer: str = "samsung", stubborn: bool = False) -> None:
        self.manufacturer = manufacturer
        self.settings: dict[str, str] = {}
        self.stubborn = stubborn
        self.commands: list[str] = []
        self.fail = False

    async def shell(self, target: str, cmd: str, timeout: float = 30) -> str:
        self.commands.append(cmd)
        if self.fail:
            raise adb.AdbError("device offline")
        if cmd == "getprop ro.product.manufacturer":
            return self.manufacturer + "\n"
        words = cmd.split()
        if words[:3] == ["settings", "get", "global"]:
            return self.settings.get(words[3], "null")
        if words[:3] == ["settings", "put", "global"] and not self.stubborn:
            self.settings[words[3]] = words[4]
        return ""


class Events:
    def __init__(self) -> None:
        self.seen: list[tuple] = []

    def record(self, panel_id, kind, **detail):
        self.seen.append((panel_id, kind, detail))


@pytest.fixture
def tablet(monkeypatch) -> Tablet:
    fake = Tablet()
    monkeypatch.setattr(adb, "shell", fake.shell)
    return fake


@pytest.fixture
def ctx(tmp_path):
    store = PanelStore(JsonStore(tmp_path))
    store.save(Panel(id="hall", name="Hall tablet", adb_address="192.0.2.7:5555",
                     android=AndroidHealth(battery=60, plugged=True)))
    return SimpleNamespace(panels=store, events=Events())


@pytest.fixture(autouse=True)
def _clean():
    charge_limit._asked.clear()
    charge_limit._tried.clear()
    yield
    charge_limit._asked.clear()
    charge_limit._tried.clear()


# --- the mode ------------------------------------------------------------------


def test_a_record_from_before_the_choice_keeps_its_plug() -> None:
    assert Panel(id="a", name="A").battery_care == "builtin"
    assert Panel(id="a", name="A", charger_switch=PLUG).battery_care == "smart_plug"
    stored = Panel.model_validate({"id": "a", "name": "A", "charger_switch": PLUG})
    assert stored.battery_care == "smart_plug"
    # Said once, it stays said: clearing the plug does not change the mode.
    chosen = Panel.model_validate(
        {"id": "a", "name": "A", "battery_care": "off", "charger_switch": PLUG}
    )
    assert chosen.battery_care == "off"
    assert Panel(id="a", name="A").public()["battery_care"] == "builtin"


# --- switching it on --------------------------------------------------------------


def test_samsung_s_limit_is_switched_on_and_read_back(ctx, tablet) -> None:
    panel = ctx.panels.get("hall")
    assert run(charge_limit.ensure(ctx, panel, "t")) == "on"
    assert tablet.settings["protect_battery"] == "1"
    assert "settings put global protect_battery 1" in tablet.commands
    seen = ctx.panels.get("hall").android
    assert (seen.charge_limit, seen.manufacturer) == ("on", "samsung")
    assert seen.charge_limit_checked_at
    assert seen.battery == 60, "the report's rungs are kept"
    assert ctx.events.seen == [("hall", "charge_limit", {
        "state": "on", "was": None, "manufacturer": "samsung", "switched_on": True})]
    assert charge_limit.limit_for(ctx.panels.get("hall")) == 85

    # Already on: read, not written, and no event.
    tablet.commands.clear()
    assert run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t")) == "on"
    assert tablet.commands == [
        "getprop ro.product.manufacturer",
        "settings get global protect_battery",
    ]
    assert len(ctx.events.seen) == 1

    # Turned off on the tablet: on again, and the history says so.
    tablet.settings["protect_battery"] = "0"
    run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t"))
    assert tablet.settings["protect_battery"] == "1"
    assert ctx.events.seen[-1][2]["switched_on"] is True


def test_a_limit_that_does_not_take_is_off(ctx, tablet) -> None:
    tablet.stubborn = True
    assert run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t")) == "off"
    assert ctx.panels.get("hall").android.charge_limit == "off"
    assert charge_limit.limit_for(ctx.panels.get("hall")) is None


def test_an_unknown_brand_is_unsupported_and_nothing_is_written(ctx, tablet) -> None:
    tablet.manufacturer = "SomeBrand"
    assert run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t")) == "unsupported"
    assert tablet.commands == ["getprop ro.product.manufacturer"]
    seen = ctx.panels.get("hall").android
    assert (seen.charge_limit, seen.manufacturer) == ("unsupported", "somebrand")


def test_adb_failing_is_an_error_never_an_exception(ctx, tablet) -> None:
    tablet.fail = True
    assert run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t")) == "error"
    assert ctx.panels.get("hall").android.charge_limit == "error"


@pytest.mark.parametrize("mode", ["smart_plug", "off"])
def test_nothing_is_touched_unless_battery_care_is_builtin(ctx, tablet, mode) -> None:
    panel = ctx.panels.update("hall", {"battery_care": mode})
    assert run(charge_limit.ensure(ctx, panel, "t")) is None
    assert tablet.commands == []
    assert ctx.panels.get("hall").android.charge_limit is None


def test_the_brand_table_is_keyed_by_manufacturer_lowercased() -> None:
    assert charge_limit.brand_of("Samsung") is charge_limit.BRANDS["samsung"]
    assert charge_limit.brand_of(None) is None
    for name, brand in charge_limit.BRANDS.items():
        assert name == name.lower()
        assert 50 <= brand.limit <= 95
        assert brand.read and brand.on


def test_a_report_carries_the_finding_forward(ctx, tablet) -> None:
    run(charge_limit.ensure(ctx, ctx.panels.get("hall"), "t"))
    ctx.panels.record_heartbeat(
        "hall", android=AndroidHealth(battery=81, plugged=True, charging=False)
    )
    seen = ctx.panels.get("hall").android
    assert (seen.battery, seen.charging) == (81, False)
    assert (seen.charge_limit, seen.manufacturer) == ("on", "samsung")


# --- when to look again -------------------------------------------------------------


def test_the_check_is_due_hourly_and_at_once_when_asked(ctx, tablet) -> None:
    panel = ctx.panels.get("hall")
    now = time.monotonic()
    assert charge_limit.due(panel, now), "never checked"
    charge_limit.tried("hall", now)
    assert not charge_limit.due(panel, now + 60), "tried a minute ago, even if it failed"
    assert charge_limit.due(panel, now + charge_limit.RECHECK_SECONDS + 1)

    run(charge_limit.ensure(ctx, panel, "t"))
    charge_limit.forget("hall")
    assert not charge_limit.due(ctx.panels.get("hall"), now), "checked just now"
    charge_limit.ask("hall")
    assert charge_limit.due(ctx.panels.get("hall"), now)

    # Only a tablet, with an address, on its own limit.
    assert not charge_limit.due(panel.model_copy(update={"battery_care": "smart_plug"}), now)
    assert not charge_limit.due(panel.model_copy(update={"adb_address": None}), now)
    assert not charge_limit.due(Panel(id="pi", name="Pi", adb_address="192.0.2.8:5555"), now)


# --- not charging, by mode --------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class States:
    def __init__(self) -> None:
        self.values: dict[str, dict] = {}

    def get(self, entity_id):
        return self.values.get(entity_id)

    async def acquire(self, entity_ids, wait_timeout=2.0):
        pass

    async def release(self, entity_ids):
        pass


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def call(self, domain, service, *, target=None, caller="", **_):
        self.calls.append((service, target["entity_id"]))


def _care(panel: Panel):
    clock = Clock()
    ctx = SimpleNamespace(states=States(), services=Services(), events=Events(),
                          panels=SimpleNamespace(list=lambda: [panel]))
    return BatteryCare(ctx, clock=clock), ctx, clock


def _state_after_ten_minutes(panel: Panel) -> dict:
    care, _ctx, clock = _care(panel)
    run(care.on_report(panel))
    clock.now += NOT_CHARGING_SECONDS
    run(care.on_report(panel))
    return care.alert_states()["panel_battery.hall"]


def _builtin(**android) -> Panel:
    return Panel(id="hall", name="Hall tablet", battery_care="builtin",
                 android=AndroidHealth(charge_limit="on", manufacturer="samsung", **android))


def test_holding_at_the_limit_is_not_a_fault() -> None:
    for level in (76, 84, 85):
        said = _state_after_ten_minutes(_builtin(battery=level, plugged=True, charging=False))
        assert said["state"] == "ok", level


def test_stopping_well_under_the_limit_is_not_charging() -> None:
    said = _state_after_ten_minutes(_builtin(battery=45, plugged=True, charging=False))
    assert said["state"] == "not_charging"
    assert (
        said["attributes"]["friendly_name"]
        == "Hall tablet: the tablet is plugged in but not charging"
    )
    # Charging, unplugged (somebody took it off the wall), or an app too old
    # to say: no alert.
    for android in ({"charging": True, "plugged": True}, {"plugged": False, "charging": False},
                    {"plugged": True}):
        assert _state_after_ten_minutes(_builtin(battery=45, **android))["state"] == "ok", android


def test_builtin_still_says_hot_and_poor_health() -> None:
    assert _state_after_ten_minutes(_builtin(battery=80, battery_temp_c=47.0))["state"] == "hot"
    assert (
        _state_after_ten_minutes(_builtin(battery=80, battery_health="dead"))["state"]
        == "poor_health"
    )


def test_off_is_only_heat_and_health() -> None:
    off = Panel(id="hall", name="Hall tablet", battery_care="off", charger_switch=PLUG,
                android=AndroidHealth(battery=30, plugged=False, charging=False))
    care, ctx, clock = _care(off)
    ctx.states.values[PLUG] = {"state": "on"}
    run(care.on_report(off))
    clock.now += NOT_CHARGING_SECONDS
    run(care.on_report(off))
    assert care.alert_states()["panel_battery.hall"]["state"] == "ok"
    assert ctx.services.calls == [], "nothing is switched"
    hot = off.model_copy(
        update={"android": off.android.model_copy(update={"battery_temp_c": 50.0})}
    )
    assert _state_after_ten_minutes(hot)["state"] == "hot"


def test_the_smart_plug_band_runs_only_in_smart_plug_mode() -> None:
    full = AndroidHealth(battery=95, plugged=True)
    plugged = Panel(id="hall", name="Hall tablet", charger_switch=PLUG, android=full)
    care, ctx, _clock = _care(plugged)
    assert run(care.on_report(plugged)) == "turn_off"
    for mode in ("builtin", "off"):
        other = plugged.model_copy(update={"battery_care": mode})
        care, ctx, _clock = _care(other)
        assert run(care.on_report(other)) is None, mode


def test_a_plug_left_off_is_put_back_on_under_the_tablet_s_own_limit() -> None:
    left = Panel(id="hall", name="Hall tablet", battery_care="builtin", charger_switch=PLUG,
                 android=AndroidHealth(battery=50, plugged=False))
    care, ctx, _clock = _care(left)
    ctx.states.values[PLUG] = {"state": "off"}
    assert run(care.on_report(left)) == "turn_on"
    assert ctx.services.calls == [("turn_on", PLUG)]
    # A plug already on, or one whose state is unknown, is left alone.
    care, ctx, _clock = _care(left)
    assert run(care.on_report(left)) is None
    ctx.states.values[PLUG] = {"state": "on"}
    assert run(care.on_report(left)) is None


def test_a_changed_mode_ends_a_not_charging_alert_at_once() -> None:
    stalled = _builtin(battery=45, plugged=True, charging=False)
    care, ctx, clock = _care(stalled)
    run(care.on_report(stalled))
    clock.now += NOT_CHARGING_SECONDS
    assert care.problem(stalled) == battery_mod.NOT_CHARGING
    assert care.problem(stalled.model_copy(update={"battery_care": "off"})) == battery_mod.OK
