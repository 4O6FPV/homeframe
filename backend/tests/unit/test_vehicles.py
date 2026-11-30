"""Finding the house's car in Home Assistant (homeframe/ha/vehicles.py).

The fixtures are made-up cars ("Rover", "Scout") with the entity shapes real
car integrations make: Tesla Fleet / Teslemetry's ids and device classes, a
Kia-style integration Homeframe has no name for, and a phone (the companion
app) that has a battery and a location but is not a car.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from homeframe.features import detect, registry
from homeframe.ha import vehicles
from homeframe.tv import defaults


def ent(entity_id: str, device: str, platform: str, device_class: str | None = None,
        unit: str | None = None, device_name: str = "", name: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        entity_id=entity_id, domain=entity_id.split(".")[0], device_id=device,
        device_name=device_name, platform=platform, device_class=device_class,
        unit_of_measurement=unit, name=name or entity_id.split(".")[1].replace("_", " "),
        disabled=False, hidden=False, entity_category=None, area_id=None,
    )


class Reg:
    is_synced = True

    def __init__(self, entities: list[SimpleNamespace]) -> None:
        self.entities = entities

    def search(self, domains: list[str] | None = None, **_: Any) -> list[SimpleNamespace]:
        return [e for e in self.entities if not domains or e.domain in domains]


def tesla(name: str = "rover", device: str = "dev-rover", platform: str = "tesla_fleet") -> list:
    label = name.title()

    def e(entity_id: str, dc: str | None = None, unit: str | None = None) -> SimpleNamespace:
        return ent(entity_id.format(n=name), device, platform, dc, unit, device_name=label)

    return [
        e("sensor.{n}_battery_level", "battery", "%"),
        e("sensor.{n}_battery_range", "distance", "mi"),
        e("sensor.{n}_charging", "enum"),
        e("sensor.{n}_charge_rate", "speed", "mph"),
        e("sensor.{n}_distance_to_arrival", "distance", "mi"),
        e("binary_sensor.{n}_charge_cable", "connectivity"),
        e("binary_sensor.{n}_user_present", "presence"),
        e("lock.{n}_lock"),
        e("lock.{n}_charge_cable_lock"),
        e("device_tracker.{n}_route"),
        e("device_tracker.{n}_location"),
        e("climate.{n}_climate"),
        e("number.{n}_charge_limit", "battery", "%"),
    ]


def phone() -> list:
    return [
        ent("sensor.pixel_battery_level", "dev-phone", "mobile_app", "battery", "%",
            device_name="Pixel"),
        ent("device_tracker.pixel", "dev-phone", "mobile_app", device_name="Pixel"),
    ]


def unknown_brand() -> list:
    """A car integration Homeframe has no name for: found by its sensors."""
    return [
        ent("sensor.scout_ev_battery_level", "dev-scout", "brand_x", "battery", "%",
            device_name="Scout"),
        ent("sensor.scout_ev_range", "dev-scout", "brand_x", "distance", "km",
            device_name="Scout"),
        ent("binary_sensor.scout_plugged_in", "dev-scout", "brand_x", "plug",
            device_name="Scout"),
        ent("lock.scout_doors", "dev-scout", "brand_x", device_name="Scout"),
    ]


def test_a_tesla_is_found_with_each_role_from_its_own_entities() -> None:
    [car] = vehicles.discover(Reg(tesla()))
    assert car.name == "Rover"
    assert car.platform == "tesla_fleet"
    assert car.battery == "sensor.rover_battery_level"
    assert car.range == "sensor.rover_battery_range"
    assert car.charging == "sensor.rover_charging"
    assert car.cable == "binary_sensor.rover_charge_cable"
    assert car.lock == "lock.rover_lock"  # not the charge cable's lock
    assert car.location == "device_tracker.rover_location"  # not the route
    assert car.climate == "climate.rover_climate"
    assert car.tv_role() == {
        "name": "Rover",
        "range": "sensor.rover_battery_range",
        "level": "sensor.rover_battery_level",
        "cable": "binary_sensor.rover_charge_cable",
        "charging": "sensor.rover_charging",
    }


def test_teslemetry_reads_the_same() -> None:
    [car] = vehicles.discover(Reg(tesla(platform="teslemetry")))
    assert (car.platform, car.battery) == ("teslemetry", "sensor.rover_battery_level")


def test_a_car_from_an_integration_homeframe_does_not_know_is_found_by_its_sensors() -> None:
    [car] = vehicles.discover(Reg(unknown_brand()))
    assert car.name == "Scout"
    assert car.battery == "sensor.scout_ev_battery_level"
    assert car.range == "sensor.scout_ev_range"
    assert car.cable == "binary_sensor.scout_plugged_in"
    assert car.lock == "lock.scout_doors"


def test_a_phone_is_never_a_car() -> None:
    assert vehicles.discover(Reg(phone())) == []


def powerwall() -> list:
    """A Tesla energy site on the car integration: a battery, not a car."""
    return [
        ent("sensor.home_percentage_charged", "dev-site", "tesla_fleet", "battery", "%",
            device_name="Home"),
        ent("sensor.home_battery_power", "dev-site", "tesla_fleet", "power", "kW",
            device_name="Home"),
        ent("binary_sensor.home_grid_status", "dev-site", "tesla_fleet", "power",
            device_name="Home"),
    ]


def remote_named_orange() -> list:
    """A Zigbee remote whose name holds "range": never a car."""
    return [
        ent("sensor.orange_remote_battery", "dev-remote", "zha", "battery", "%",
            device_name="Orange remote"),
        ent("sensor.orange_remote_action", "dev-remote", "zha", device_name="Orange remote"),
        ent("sensor.orange_remote_distance", "dev-remote", "zha", "distance", "m",
            device_name="Orange remote"),
    ]


def test_a_powerwall_on_the_car_integration_is_not_a_car() -> None:
    assert [car.name for car in vehicles.discover(Reg(powerwall() + tesla()))] == ["Rover"]


def test_a_word_with_range_inside_it_is_not_a_range() -> None:
    assert vehicles.discover(Reg(remote_named_orange())) == []


def test_several_cars_are_listed_by_name() -> None:
    found = vehicles.discover(Reg(tesla("zed", "dev-z") + unknown_brand() + tesla() + phone()))
    assert [car.name for car in found] == ["Rover", "Scout", "Zed"]


def test_nothing_before_home_assistant_has_synced() -> None:
    reg = Reg(tesla())
    reg.is_synced = False
    assert vehicles.discover(reg) == []


# --- what a TV is sent -----------------------------------------------------------


def test_a_tv_is_sent_the_house_s_one_car() -> None:
    found = defaults.house_entities(Reg(tesla() + phone()))
    assert found["car"]["level"] == "sensor.rover_battery_level"


def test_with_two_cars_a_tv_is_sent_neither_the_editor_picks() -> None:
    assert "car" not in defaults.house_entities(Reg(tesla() + unknown_brand()))


# --- what a window board is filled with ------------------------------------------


def test_a_window_board_is_filled_with_the_house_s_one_car() -> None:
    from homeframe.core.window_plan import build_config, house_context

    car = vehicles.house_car(Reg(tesla() + phone()))
    assert car == {
        "name": "Rover",
        "battery": "sensor.rover_battery_level",
        "range": "sensor.rover_battery_range",
        "lock": "lock.rover_lock",
        "charging": "sensor.rover_charging",
        "location": "device_tracker.rover_location",
        "cable": "binary_sensor.rover_charge_cable",
    }
    context = house_context({}, [], car=car)
    assert context["car"] == car
    # A board that already names a car (the admin picked one) keeps it.
    kept = {"name": "Scout", "battery": "sensor.scout_battery"}
    config = build_config(candidates=[], picks=[], scenes=[], context=context, keep={"car": kept})
    assert config["car"] == kept
    assert build_config(candidates=[], picks=[], scenes=[], context=context)["car"] == car


def test_with_two_cars_a_window_board_is_filled_with_neither() -> None:
    from homeframe.core.window_plan import house_context

    two = vehicles.house_car(Reg(tesla() + unknown_brand()))
    assert two == {}
    assert "car" not in house_context({}, [], car=two)


# --- the feature detection -------------------------------------------------------


def _ctx(entities: list) -> SimpleNamespace:
    return SimpleNamespace(registry=Reg(entities), dashboards=SimpleNamespace(
        list_published=lambda: []))


def _state(ctx: SimpleNamespace) -> detect.DependencyState:
    reg = registry.load()
    return detect.evaluate(detect.Probe(ctx=ctx), "car_integration",
                           reg.dependencies["car_integration"].detect)


def test_a_car_from_an_unknown_integration_is_found() -> None:
    assert _state(_ctx(unknown_brand())).state in ("found", "configured")


def test_no_car_is_missing() -> None:
    found = _state(_ctx(phone()))
    assert (found.state, found.checked) == ("missing", True)


def test_a_window_board_that_names_the_car_s_battery_sets_it_up() -> None:
    widget = SimpleNamespace(type="window",
                             config={"car": {"battery": "sensor.rover_battery_level"}})
    board = SimpleNamespace(pages=[SimpleNamespace(widgets=[widget])])
    ctx = _ctx(tesla())
    ctx.dashboards = SimpleNamespace(list_published=lambda: [board])
    assert _state(ctx).state == "working"  # no live check of its own


def test_a_tv_that_reads_the_car_sets_it_up(monkeypatch, tmp_path) -> None:
    from homeframe.tv import store as tv_store

    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path))
    # Its own connection, put back afterwards: other tests must not see this hub.
    monkeypatch.setattr(tv_store, "_conn", None)
    monkeypatch.setattr(tv_store, "_conn_path", None)
    conn = tv_store.db()  # the hub opens its database at startup
    try:
        tv_store.x(
            "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
            "lounge", "lounge", "Lounge", "x", "{}", 0.0,
        )
        monkeypatch.setattr(defaults, "_registry", Reg(tesla()))
        # The TV stores no car: the one Home Assistant has is what it reads.
        assert _state(_ctx(tesla())).state == "working"
    finally:
        conn.close()
