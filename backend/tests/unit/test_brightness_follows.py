"""A screen's brightness from a Home Assistant entity (rules/brightness.py)."""

from __future__ import annotations

import pytest

from homeframe.models.panel import ScreenPolicy
from homeframe.rules import brightness


def lux(value: object, **attributes) -> dict:
    return {"state": str(value), "attributes": {"device_class": "illuminance", **attributes}}


def test_a_light_level_runs_from_the_dimmest_to_the_brightest_on_a_log_curve() -> None:
    assert brightness.level("sensor.hall_lux", lux(0), 10, 90) == 10
    assert brightness.level("sensor.hall_lux", lux(300), 10, 90) == 90
    assert brightness.level("sensor.hall_lux", lux(20_000), 10, 90) == 90
    middle = brightness.level("sensor.hall_lux", lux(15), 10, 90)
    # 15 lux is about half way up a log curve to 300, far more than 15/300.
    assert 45 <= middle <= 55
    levels = [brightness.level("sensor.hall_lux", lux(v), 10, 90) for v in (1, 5, 30, 120, 300)]
    assert levels == sorted(levels)


def test_a_sensor_in_lux_by_its_unit_is_a_light_level() -> None:
    state = {"state": "300", "attributes": {"unit_of_measurement": "lx"}}
    assert brightness.level("sensor.window", state, 20, 80) == 80


def test_a_number_is_a_percentage_kept_inside_the_limits() -> None:
    def number(value: object) -> dict:
        return {"state": str(value), "attributes": {"unit_of_measurement": "%"}}

    assert brightness.level("input_number.wall", number(55), 10, 90) == 55
    assert brightness.level("input_number.wall", number(3), 10, 90) == 10
    assert brightness.level("number.wall", number("100.0"), 10, 90) == 90


def test_a_light_gives_its_own_brightness() -> None:
    on = {"state": "on", "attributes": {"brightness": 128}}
    assert brightness.level("light.lamp", on, 5, 100) == 50
    assert brightness.level("light.lamp", {"state": "off", "attributes": {}}, 5, 100) == 5
    # On with no brightness (a plain switch of a light) is as bright as it goes.
    assert brightness.level("light.lamp", {"state": "on", "attributes": {}}, 5, 80) == 80


@pytest.mark.parametrize("state", [None, {}, {"state": "unavailable"}, {"state": "unknown"},
                                   {"state": "bright"}, {"state": "nan"}, {"state": ""}])
def test_an_entity_with_nothing_to_say_gives_no_level(state) -> None:
    assert brightness.level("sensor.hall_lux", state, 10, 90) is None


def test_the_policy_checks_the_entity_and_the_limits() -> None:
    policy = ScreenPolicy(brightness_follows="sensor.hall_lux")
    assert (policy.brightness_min, policy.brightness_max) == (10, 100)
    assert ScreenPolicy().brightness_follows is None
    assert ScreenPolicy(brightness_follows="").brightness_follows is None
    with pytest.raises(ValueError):
        ScreenPolicy(brightness_follows="not an entity")
    with pytest.raises(ValueError):
        ScreenPolicy(brightness_min=80, brightness_max=40)
