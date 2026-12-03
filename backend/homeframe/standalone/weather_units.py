"""Homeframe's own weather in a screen's units (#95).

The forecast is fetched once, in the house's units (core/locale.py
`weather_units`). When neither the weather's place (Content → Sources →
Weather) nor the house (Design → Look → Language and units) chose the units,
they are left to the language, and a screen in another language gets the
weather in the units its own language implies: an en-GB screen in a US house
reads °C and km/h. The state says so (`units_follow_language`), and each
reader that knows the screen's language converts: the screens themselves
(frontend core/weather-units.js, the same rules), and the e-ink faces here.

A chosen unit is never converted: the house's choice wins.
"""

from __future__ import annotations

from typing import Any

from homeframe.standalone.weather import UNITS
from homeframe.standalone.weather_providers import convert

#: The state attribute that says the units are the language's to choose.
FOLLOWS = "units_follow_language"

_TEMPERATURE = ("temperature", "templow", "apparent_temperature", "dew_point")
_SPEED = ("wind_speed", "wind_gust_speed")
#: A notice's value, by its kind (weather.py `notices`).
_NOTICE_FIELD = {"gusts": "wind_gust_speed", "heavy_rain": "precipitation",
                 "heavy_snow": "snowfall", "heat": "temperature", "cold": "temperature"}


def units_of(attributes: dict[str, Any] | None) -> str | None:
    """metric or imperial, from a weather state's own unit labels."""
    label = str((attributes or {}).get("temperature_unit") or "")
    if label == UNITS["imperial"]["labels"]["temperature_unit"]:
        return "imperial"
    if label == UNITS["metric"]["labels"]["temperature_unit"]:
        return "metric"
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_metric(item: dict[str, Any]) -> dict[str, Any]:
    out = dict(item)
    for key in _TEMPERATURE:
        value = _number(out.get(key))
        if value is not None:
            out[key] = (value - 32) * 5 / 9
    for key in _SPEED:
        value = _number(out.get(key))
        if value is not None:
            out[key] = value * 1.609344
    value = _number(out.get("precipitation"))
    if value is not None:
        out["precipitation"] = value * 25.4
    value = _number(out.get("snowfall"))
    if value is not None:
        out["snowfall"] = value * 2.54
    return out


def convert_item(item: dict[str, Any], source: str, target: str) -> dict[str, Any]:
    """One reading (an hour, a day, the current attributes) from `source` units
    to `target` units, rounded as Open-Meteo's are. The same item when they match."""
    if source == target or target not in UNITS or source not in UNITS:
        return item
    metric = _to_metric(item) if source == "imperial" else item
    out = convert(metric, target)
    if "temperature_unit" in out:
        out.update(UNITS[target]["labels"])
    return out


def convert_forecast(items: list[dict[str, Any]], source: str, target: str) -> list[dict[str, Any]]:
    if source == target:
        return items
    return [convert_item(item, source, target) if isinstance(item, dict) else item
            for item in items]


def convert_state(state: dict[str, Any], target: str) -> dict[str, Any]:
    """A weather state in `target` units, when its units follow the language;
    else the same state."""
    attributes = state.get("attributes") if isinstance(state, dict) else None
    if not isinstance(attributes, dict) or not attributes.get(FOLLOWS):
        return state
    source = units_of(attributes)
    if source is None or source == target:
        return state
    converted = convert_item(attributes, source, target)
    notices = attributes.get("notices")
    if isinstance(notices, list):
        converted["notices"] = [_notice(n, source, target) for n in notices]
    return {**state, "attributes": converted}


def _notice(notice: Any, source: str, target: str) -> Any:
    if not isinstance(notice, dict):
        return notice
    field = _NOTICE_FIELD.get(str(notice.get("kind")))
    if field is None or _number(notice.get("value")) is None:
        return notice
    value = convert_item({field: notice["value"]}, source, target)[field]
    return {**notice, "value": value}
