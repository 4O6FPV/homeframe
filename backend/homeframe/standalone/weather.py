"""Weather from Open-Meteo, without Home Assistant and without a key.

Open-Meteo (https://open-meteo.com) is free for non-commercial use, needs no
account, and serves every country's national weather models. Homeframe asks it
for one place — the town the household picked, found through Open-Meteo's own
geocoding search — and nothing else: the request carries the coordinates, the
units and the fields wanted, no identifier of the household.

The answer is turned into what Home Assistant's weather entities give, so every
reader of the weather (the screens' tile and lines, the morning brief, e-ink,
the TVs) takes it unchanged:

- a state dict like a `weather.*` entity: `state` is HA's condition
  ("sunny", "partlycloudy", "rainy", …) and the attributes carry
  `temperature`, `apparent_temperature`, `humidity`, `pressure`,
  `wind_speed`, `wind_bearing`, `uv_index`, `cloud_coverage` and the units;
- `weather.get_forecasts` answers, `daily` and `hourly`, each item with
  `datetime`, `condition`, `temperature`, `templow` (daily),
  `precipitation`, `precipitation_probability`, `wind_speed`.

Two extras HA does not have: `rain_soon` (when rain is likely in the next
hours) and `notices`, read off the forecast where it allows — thunderstorms,
heavy rain or snow, damaging gusts, extreme heat or cold. They are worded as
what the forecast says, never as an official warning: Open-Meteo does not
carry the national services' warnings, and a screen must not pretend to.

Endpoints (docs/STANDALONE.md lists every outgoing call):
- https://api.open-meteo.com/v1/forecast
- https://geocoding-api.open-meteo.com/v1/search
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from homeframe.core.logging import get_logger

log = get_logger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT = 15.0
USER_AGENT = "Homeframe weather"

CURRENT_FIELDS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,"
    "weather_code,cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m,uv_index"
)
HOURLY_FIELDS = (
    "temperature_2m,precipitation_probability,precipitation,weather_code,wind_speed_10m,"
    "wind_gusts_10m,is_day"
)
DAILY_FIELDS = (
    "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
    "precipitation_probability_max,wind_speed_10m_max,wind_gusts_10m_max,sunrise,sunset,"
    "uv_index_max,snowfall_sum"
)


class WeatherError(Exception):
    def __init__(self, message: str, *, code: str = "unreachable") -> None:
        super().__init__(message)
        self.code = code


# WMO weather interpretation codes (Open-Meteo's `weather_code`) to Home
# Assistant's conditions, so the screens' icons need nothing new.
_WMO: dict[int, str] = {
    0: "sunny",
    1: "sunny",
    2: "partlycloudy",
    3: "cloudy",
    45: "fog",
    48: "fog",
    51: "rainy",
    53: "rainy",
    55: "rainy",
    56: "snowy-rainy",
    57: "snowy-rainy",
    61: "rainy",
    63: "rainy",
    65: "pouring",
    66: "snowy-rainy",
    67: "snowy-rainy",
    71: "snowy",
    73: "snowy",
    75: "snowy",
    77: "snowy",
    80: "rainy",
    81: "rainy",
    82: "pouring",
    85: "snowy",
    86: "snowy",
    95: "lightning-rainy",
    96: "hail",
    99: "hail",
}

UNITS = {
    "metric": {
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "labels": {"temperature_unit": "°C", "wind_speed_unit": "km/h", "precipitation_unit": "mm"},
    },
    "imperial": {
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "labels": {"temperature_unit": "°F", "wind_speed_unit": "mph", "precipitation_unit": "in"},
    },
}

# Thresholds for the forecast notices, in metric (converted for imperial).
GUST_KMH = 75.0  # damaging gusts (Beaufort 9+)
HEAVY_RAIN_MM_DAY = 30.0
HEAVY_SNOW_CM_DAY = 10.0
HEAT_C = 35.0
COLD_C = -15.0
RAIN_LIKELY_PERCENT = 50


def condition(code: Any, is_day: Any = 1) -> str:
    try:
        name = _WMO.get(int(code), "cloudy")
    except (TypeError, ValueError):
        return "cloudy"
    if name == "sunny" and not _truthy(is_day):
        return "clear-night"
    return name


def _truthy(value: Any) -> bool:
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return bool(value)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _at(series: dict[str, list[Any]], key: str, index: int) -> Any:
    values = series.get(key) or []
    return values[index] if index < len(values) else None


def forecast_params(latitude: float, longitude: float, units: str) -> dict[str, Any]:
    unit = UNITS.get(units, UNITS["metric"])
    return {
        "latitude": round(float(latitude), 4),
        "longitude": round(float(longitude), 4),
        "current": CURRENT_FIELDS,
        "hourly": HOURLY_FIELDS,
        "daily": DAILY_FIELDS,
        "timezone": "auto",
        "forecast_days": 7,
        "forecast_hours": 48,
        "temperature_unit": unit["temperature_unit"],
        "wind_speed_unit": unit["wind_speed_unit"],
        "precipitation_unit": unit["precipitation_unit"],
    }


def _iso_local(value: str, offset_seconds: int) -> str:
    """Open-Meteo's local times ("2026-12-01T15:00") with their UTC offset."""
    if not value:
        return value
    sign = "+" if offset_seconds >= 0 else "-"
    total = abs(int(offset_seconds))
    suffix = f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"
    if len(value) == 10:
        return value
    if len(value) == 16:
        value += ":00"
    return value + suffix


def build(payload: dict[str, Any], *, units: str = "metric", place: str = "") -> dict[str, Any]:
    """Open-Meteo's answer as {state, daily, hourly, rain_soon, notices}."""
    if not isinstance(payload, dict) or "current" not in payload:
        raise WeatherError("Open-Meteo's answer had no current weather.", code="unreadable")
    unit = UNITS.get(units, UNITS["metric"])
    offset = int(payload.get("utc_offset_seconds") or 0)
    current = payload.get("current") or {}
    attributes = {
        "friendly_name": place or "Weather",
        "temperature": _num(current.get("temperature_2m")),
        "apparent_temperature": _num(current.get("apparent_temperature")),
        "humidity": _num(current.get("relative_humidity_2m")),
        "pressure": _num(current.get("pressure_msl")),
        "wind_speed": _num(current.get("wind_speed_10m")),
        "wind_gust_speed": _num(current.get("wind_gusts_10m")),
        "wind_bearing": _num(current.get("wind_direction_10m")),
        "cloud_coverage": _num(current.get("cloud_cover")),
        "uv_index": _num(current.get("uv_index")),
        "precipitation": _num(current.get("precipitation")),
        **{k: v for k, v in unit["labels"].items()},
        "attribution": "Weather data by Open-Meteo.com",
        "source": "open_meteo",
    }
    state = {
        "state": condition(current.get("weather_code"), current.get("is_day", 1)),
        "attributes": attributes,
        "last_updated": _iso_local(str(current.get("time") or ""), offset),
    }

    daily_series = payload.get("daily") or {}
    daily: list[dict[str, Any]] = []
    for i, day in enumerate(daily_series.get("time") or []):
        daily.append(
            {
                # Local midnight with its offset, as Home Assistant gives it: a bare
                # date reads as UTC midnight, the evening before west of Greenwich.
                "datetime": _iso_local(f"{day}T00:00", offset),
                "condition": condition(_at(daily_series, "weather_code", i)),
                "temperature": _num(_at(daily_series, "temperature_2m_max", i)),
                "templow": _num(_at(daily_series, "temperature_2m_min", i)),
                "precipitation": _num(_at(daily_series, "precipitation_sum", i)),
                "precipitation_probability": _num(
                    _at(daily_series, "precipitation_probability_max", i)
                ),
                "wind_speed": _num(_at(daily_series, "wind_speed_10m_max", i)),
                "wind_gust_speed": _num(_at(daily_series, "wind_gusts_10m_max", i)),
                "uv_index": _num(_at(daily_series, "uv_index_max", i)),
                "snowfall": _num(_at(daily_series, "snowfall_sum", i)),
                "sunrise": _iso_local(str(_at(daily_series, "sunrise", i) or ""), offset),
                "sunset": _iso_local(str(_at(daily_series, "sunset", i) or ""), offset),
            }
        )

    hourly_series = payload.get("hourly") or {}
    hourly: list[dict[str, Any]] = []
    for i, hour in enumerate(hourly_series.get("time") or []):
        hourly.append(
            {
                "datetime": _iso_local(hour, offset),
                "condition": condition(
                    _at(hourly_series, "weather_code", i), _at(hourly_series, "is_day", i)
                ),
                "temperature": _num(_at(hourly_series, "temperature_2m", i)),
                "precipitation": _num(_at(hourly_series, "precipitation", i)),
                "precipitation_probability": _num(
                    _at(hourly_series, "precipitation_probability", i)
                ),
                "wind_speed": _num(_at(hourly_series, "wind_speed_10m", i)),
                "wind_gust_speed": _num(_at(hourly_series, "wind_gusts_10m", i)),
            }
        )

    now_local = str(current.get("time") or "")
    upcoming = [h for h in hourly if h["datetime"][:16] >= now_local[:16]] if now_local else hourly
    return {
        "state": state,
        "daily": daily,
        "hourly": hourly,
        "rain_soon": rain_soon(upcoming),
        "notices": notices(daily, units=units),
        "timezone": payload.get("timezone") or "",
    }


def rain_soon(hourly: list[dict[str, Any]], hours: int = 6) -> dict[str, Any] | None:
    """The first hour of the next `hours` when rain (or snow) is likely."""
    for hour in hourly[:hours]:
        probability = hour.get("precipitation_probability") or 0
        if probability >= RAIN_LIKELY_PERCENT or hour.get("condition") in (
            "pouring",
            "lightning-rainy",
        ):
            return {
                "at": hour["datetime"],
                "probability": probability,
                "condition": hour.get("condition"),
            }
    return None


def notices(
    daily: list[dict[str, Any]], *, units: str = "metric", days: int = 3
) -> list[dict[str, Any]]:
    """What the forecast says is worth a warning, for the next few days.

    Each notice is {kind, day, value} with `kind` one of thunderstorm, gusts,
    heavy_rain, heavy_snow, heat, cold. Screens word them as the forecast's,
    not an official warning.
    """
    imperial = units == "imperial"
    gust = GUST_KMH / 1.609 if imperial else GUST_KMH
    rain = HEAVY_RAIN_MM_DAY / 25.4 if imperial else HEAVY_RAIN_MM_DAY
    snow = HEAVY_SNOW_CM_DAY / 2.54 if imperial else HEAVY_SNOW_CM_DAY
    heat = HEAT_C * 9 / 5 + 32 if imperial else HEAT_C
    cold = COLD_C * 9 / 5 + 32 if imperial else COLD_C
    out: list[dict[str, Any]] = []
    for day in daily[:days]:
        when = str(day.get("datetime") or "")[:10]
        if day.get("condition") in ("lightning-rainy", "hail"):
            out.append({"kind": "thunderstorm", "day": when, "value": None})
        if (day.get("wind_gust_speed") or 0) >= gust:
            out.append({"kind": "gusts", "day": when, "value": day.get("wind_gust_speed")})
        if (day.get("precipitation") or 0) >= rain and day.get("condition") not in ("snowy",):
            out.append({"kind": "heavy_rain", "day": when, "value": day.get("precipitation")})
        if (day.get("snowfall") or 0) >= snow:
            out.append({"kind": "heavy_snow", "day": when, "value": day.get("snowfall")})
        high, low = day.get("temperature"), day.get("templow")
        if high is not None and high >= heat:
            out.append({"kind": "heat", "day": when, "value": high})
        if low is not None and low <= cold:
            out.append({"kind": "cold", "day": when, "value": low})
    return out


async def fetch_forecast(
    latitude: float,
    longitude: float,
    *,
    units: str = "metric",
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    params = forecast_params(latitude, longitude, units)
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, transport=transport
        ) as client:
            response = await client.get(FORECAST_URL, params=params)
    except httpx.HTTPError as exc:
        raise WeatherError(f"Could not reach Open-Meteo: {exc.__class__.__name__}") from exc
    if response.status_code != 200:
        raise WeatherError(f"Open-Meteo answered {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise WeatherError("Open-Meteo's answer could not be read.", code="unreadable") from exc


async def search_places(
    query: str,
    *,
    language: str = "en",
    count: int = 8,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Towns matching `query`, via Open-Meteo's geocoding (GeoNames)."""
    query = (query or "").strip()
    if len(query) < 2:
        return []
    params = {
        "name": query[:80],
        "count": max(1, min(count, 20)),
        "language": (language or "en")[:5],
        "format": "json",
    }
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, transport=transport
        ) as client:
            response = await client.get(GEOCODE_URL, params=params)
    except httpx.HTTPError as exc:
        raise WeatherError(f"Could not reach Open-Meteo: {exc.__class__.__name__}") from exc
    if response.status_code != 200:
        raise WeatherError(f"Open-Meteo answered {response.status_code}.")
    try:
        results = (response.json() or {}).get("results") or []
    except ValueError as exc:
        raise WeatherError("Open-Meteo's answer could not be read.", code="unreadable") from exc
    places: list[dict[str, Any]] = []
    for item in results:
        try:
            places.append(
                {
                    "name": str(item.get("name") or ""),
                    "region": str(item.get("admin1") or ""),
                    "country": str(item.get("country") or ""),
                    "country_code": str(item.get("country_code") or "").upper(),
                    "latitude": float(item["latitude"]),
                    "longitude": float(item["longitude"]),
                    "timezone": str(item.get("timezone") or ""),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return places


def place_label(place: dict[str, Any]) -> str:
    parts = [place.get("name") or "", place.get("region") or "", place.get("country") or ""]
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ", ".join(seen)


def default_units(country_code: str) -> str:
    """Fahrenheit and mph where people expect them."""
    return (
        "imperial"
        if (country_code or "").upper()
        in {"US", "LR", "MM", "PR", "GU", "VI", "AS", "MP", "BS", "KY", "PW", "FM", "MH"}
        else "metric"
    )


def now_iso() -> str:
    return datetime.now().astimezone().isoformat()
