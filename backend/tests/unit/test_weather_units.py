"""Homeframe's own weather in a screen's units (#95, standalone/weather_units.py)."""

from __future__ import annotations

from homeframe.eink.data import in_screen_units
from homeframe.models.appearance import Appearance
from homeframe.standalone.weather_units import (
    convert_forecast,
    convert_item,
    convert_state,
    units_of,
)

US_STATE = {
    "state": "sunny",
    "attributes": {
        "temperature": 68.0, "apparent_temperature": 50.0, "wind_speed": 10.0,
        "wind_gust_speed": 20.0, "precipitation": 0.1, "humidity": 40.0,
        "temperature_unit": "°F", "wind_speed_unit": "mph", "precipitation_unit": "in",
        "units_follow_language": True,
        "notices": [{"kind": "heat", "day": "2026-12-03", "value": 104.0},
                    {"kind": "thunderstorm", "day": "2026-12-03", "value": None}],
    },
}
US_DAYS = [{"datetime": "2026-12-03", "temperature": 50.0, "templow": 32.0, "snowfall": 1.0}]


def test_imperial_and_metric_both_ways() -> None:
    metric = convert_item({"temperature": 68.0, "wind_speed": 10.0, "precipitation": 1.0},
                          "imperial", "metric")
    assert metric == {"temperature": 20.0, "wind_speed": 16.1, "precipitation": 25.4}
    back = convert_item(metric, "metric", "imperial")
    assert back["temperature"] == 68.0 and back["wind_speed"] == 10.0
    assert convert_item({"temperature": 1.0}, "metric", "metric") == {"temperature": 1.0}


def test_a_state_left_to_the_language_is_converted_with_its_labels_and_notices() -> None:
    state = convert_state(US_STATE, "metric")
    attrs = state["attributes"]
    assert (attrs["temperature"], attrs["apparent_temperature"]) == (20.0, 10.0)
    assert (attrs["temperature_unit"], attrs["wind_speed_unit"]) == ("°C", "km/h")
    assert attrs["precipitation_unit"] == "mm" and attrs["humidity"] == 40.0
    assert attrs["notices"][0]["value"] == 40.0 and attrs["notices"][1]["value"] is None
    assert units_of(attrs) == "metric"
    # Units the house chose are never converted.
    chosen = {**US_STATE, "attributes": {**US_STATE["attributes"], "units_follow_language": False}}
    assert convert_state(chosen, "metric") is chosen
    assert convert_state(US_STATE, "imperial") is US_STATE


def test_an_eink_display_in_british_english_reads_celsius_in_a_us_house() -> None:
    states = {"weather.homeframe": US_STATE}
    got, days = in_screen_units(states, "weather.homeframe", US_DAYS, Appearance(), "en-GB")
    assert got["weather.homeframe"]["attributes"]["temperature"] == 20.0
    assert (days[0]["temperature"], days[0]["templow"], days[0]["snowfall"]) == (10.0, 0.0, 2.5)
    # In US English, or with the house's unit chosen: as it came.
    assert in_screen_units(states, "weather.homeframe", US_DAYS, Appearance(), "en-US") == (
        states, US_DAYS)
    chosen = Appearance(temperature_unit="F")
    assert in_screen_units(states, "weather.homeframe", US_DAYS, chosen, "en-GB")[1] == US_DAYS
    assert convert_forecast(US_DAYS, "imperial", "imperial") is US_DAYS
