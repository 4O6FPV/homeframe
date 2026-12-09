"""Weather services other than Open-Meteo, for a house without Home Assistant.

Open-Meteo (standalone/weather.py) stays the default and the fallback. A
household may choose a national service, often closer to its own forecasters,
or a service it has a key for:

    nws             the US National Weather Service (api.weather.gov), no key
    met_norway      MET Norway's Locationforecast (api.met.no, yr.no), no key
    bright_sky      Germany's DWD through Bright Sky (api.brightsky.dev), no key
    openweathermap  OpenWeatherMap (api.openweathermap.org), the household's own key

Each answer is turned into exactly what `weather.build` gives for Open-Meteo
({state, daily, hourly, rain_soon, notices, timezone}), in the house's units,
so the screens' tiles, the brief, e-ink and the TVs need nothing new. A service
that fails (or does not cover the place) raises `WeatherError`; the caller
(standalone/hub.py) then shows Open-Meteo's forecast and says why in the admin.

Their terms, and how they are kept:

- NWS asks for a User-Agent that names the application and a way to reach its
  makers; Homeframe sends the project's address, never the household's. The
  place's grid (/points) changes rarely and is kept for a day.
- MET Norway asks for an identifying User-Agent, coordinates to at most 4
  decimals, no more requests than the `Expires` header allows, and
  `If-Modified-Since` on repeats: all four are done here.
- Bright Sky asks only for reasonable use: one forecast and one current
  observation per refresh.
- OpenWeatherMap's free plan allows a call a minute; its advice is one call per
  place every 10 minutes. Homeframe reads it at most every 15.

Every service's minimum is in `MIN_REFRESH`; a household's longer refresh
interval wins. Nothing here sends anything but the place's coordinates (and
OpenWeatherMap's key): no identifier of the household.
"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, tzinfo
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone.weather import (
    TIMEOUT,
    UNITS,
    WeatherError,
    notices,
    rain_soon,
)

log = get_logger(__name__)

#: A generic, project-level contact for the services that ask for one: never
#: a household's or a maintainer's email.
CONTACT = "https://github.com/homeframe/homeframe"
USER_AGENT = f"Homeframe/1 (+{CONTACT})"

PROVIDER_IDS = ("open_meteo", "nws", "met_norway", "bright_sky", "openweathermap")
NAMES = {
    "open_meteo": "Open-Meteo",
    "nws": "National Weather Service",
    "met_norway": "MET Norway",
    "bright_sky": "DWD (Bright Sky)",
    "openweathermap": "OpenWeatherMap",
}
NEEDS_KEY = {"openweathermap"}
#: The shortest refresh each service's terms allow, in seconds.
MIN_REFRESH = {
    "open_meteo": 15 * 60,
    "nws": 30 * 60,
    "met_norway": 30 * 60,
    "bright_sky": 30 * 60,
    "openweathermap": 15 * 60,
}
ATTRIBUTION = {
    "nws": "Weather data by the US National Weather Service",
    "met_norway": "Weather data by MET Norway (CC BY 4.0)",
    "bright_sky": "Weather data by Deutscher Wetterdienst via Bright Sky",
    "openweathermap": "Weather data by OpenWeatherMap",
}
NWS_POINTS = "https://api.weather.gov/points/{lat},{lon}"
MET_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
BRIGHT_SKY = "https://api.brightsky.dev"
OWM = "https://api.openweathermap.org/data/2.5"
#: How long the NWS grid of a place is kept.
NWS_GRID_SECONDS = 24 * 3600
HOURS = 48
DAYS = 7


# --- the normalized model ---------------------------------------------------------
#
# Each service is read into metric values (°C, km/h, mm, hPa) and three parts:
#   current  {condition, temperature, apparent_temperature, humidity, pressure,
#             wind_speed, wind_gust_speed, wind_bearing, cloud_coverage,
#             uv_index, precipitation, time}
#   hourly   [{datetime, condition, temperature, precipitation,
#              precipitation_probability, wind_speed, wind_gust_speed}]
#   daily    [{datetime, condition, temperature, templow, precipitation,
#              precipitation_probability, wind_speed, wind_gust_speed}]
# `assemble` converts them to the house's units and adds rain_soon and notices.


def _f(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round(value: float | None, places: int = 1) -> float | None:
    return None if value is None else round(value, places)


_TEMPERATURE = ("temperature", "templow", "apparent_temperature")
_SPEED = ("wind_speed", "wind_gust_speed")


def convert(item: dict[str, Any], units: str) -> dict[str, Any]:
    """A metric item in the house's units, rounded as Open-Meteo's are."""
    imperial = units == "imperial"
    out = dict(item)
    for key in _TEMPERATURE:
        if key in out:
            value = _f(out[key])
            out[key] = _round(value * 9 / 5 + 32 if imperial and value is not None else value)
    for key in _SPEED:
        if key in out:
            value = _f(out[key])
            out[key] = _round(value / 1.609344 if imperial and value is not None else value)
    if "precipitation" in out:
        value = _f(out["precipitation"])
        out["precipitation"] = (
            _round(value / 25.4, 2) if imperial and value is not None else _round(value)
        )
    if "snowfall" in out:
        value = _f(out["snowfall"])  # cm
        out["snowfall"] = _round(value / 2.54 if imperial and value is not None else value)
    for key in ("humidity", "pressure", "wind_bearing", "cloud_coverage", "uv_index",
                "precipitation_probability"):
        if key in out:
            out[key] = _round(_f(out[key]))
    return out


def assemble(
    provider: str,
    current: dict[str, Any],
    hourly: list[dict[str, Any]],
    daily: list[dict[str, Any]],
    *,
    units: str,
    place: str,
    timezone: str = "",
) -> dict[str, Any]:
    """The normalized parts as `weather.build` gives them for Open-Meteo."""
    unit = UNITS.get(units, UNITS["metric"])
    now = convert(current, units)
    attributes = {
        "friendly_name": place or "Weather",
        **{
            key: now.get(key)
            for key in (
                "temperature", "apparent_temperature", "humidity", "pressure", "wind_speed",
                "wind_gust_speed", "wind_bearing", "cloud_coverage", "uv_index", "precipitation",
            )
        },
        **unit["labels"],
        "attribution": ATTRIBUTION.get(provider, NAMES.get(provider, provider)),
        "source": provider,
    }
    state = {
        "state": current.get("condition") or "cloudy",
        "attributes": attributes,
        "last_updated": current.get("time") or datetime.now(UTC).isoformat(),
    }
    hours = [convert(h, units) for h in hourly[:HOURS]]
    days = [convert(d, units) for d in daily[:DAYS]]
    cutoff = datetime.now(UTC) - timedelta(hours=1)
    upcoming = [h for h in hours if _instant(h.get("datetime")) > cutoff]
    return {
        "state": state,
        "daily": days,
        "hourly": hours,
        "rain_soon": rain_soon(upcoming),
        "notices": notices(days, units=units),
        "timezone": timezone,
    }


def _instant(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _zone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name) if name else UTC
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def _midnight(day: date, zone: tzinfo) -> str:
    return datetime(day.year, day.month, day.day, tzinfo=zone).isoformat()


def _worst(conditions: list[str]) -> str:
    """A day's condition from its hours: the most notable one."""
    order = (
        "hail", "lightning-rainy", "snowy", "snowy-rainy", "pouring", "rainy", "fog",
        "windy", "cloudy", "partlycloudy", "sunny", "clear-night",
    )
    present = [c for c in conditions if c]
    if not present:
        return "cloudy"
    # Wet weather counts only when it fills a few hours, not one shower.
    counts = {c: present.count(c) for c in present}
    for condition in order:
        if counts.get(condition, 0) >= (1 if condition in ("hail", "lightning-rainy") else 3):
            return "sunny" if condition == "clear-night" else condition
    common = max(counts, key=counts.get)
    return "sunny" if common == "clear-night" else common


def daily_from_hours(
    hours: list[dict[str, Any]], zone: tzinfo, *, days: int = DAYS
) -> list[dict[str, Any]]:
    """Days built from hourly (or 3-hourly) metric items, in the place's time."""
    grouped: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for hour in hours:
        grouped[_instant(hour["datetime"]).astimezone(zone).date()].append(hour)
    out: list[dict[str, Any]] = []
    for day in sorted(grouped)[:days]:
        items = grouped[day]
        temps = [t for t in (_f(h.get("temperature")) for h in items) if t is not None]
        highs = [t for t in (_f(h.get("high")) for h in items) if t is not None]
        lows = [t for t in (_f(h.get("low")) for h in items) if t is not None]
        probabilities = [
            p for p in (_f(h.get("precipitation_probability")) for h in items) if p is not None
        ]
        winds = [w for w in (_f(h.get("wind_speed")) for h in items) if w is not None]
        gusts = [g for g in (_f(h.get("wind_gust_speed")) for h in items) if g is not None]
        rain = [r for r in (_f(h.get("precipitation")) for h in items) if r is not None]
        snow = [s for s in (_f(h.get("snowfall")) for h in items) if s is not None]
        out.append(
            {
                "datetime": _midnight(day, zone),
                "condition": _worst([h.get("condition") for h in items]),
                "temperature": max(temps + highs) if temps or highs else None,
                "templow": min(temps + lows) if temps or lows else None,
                "precipitation": sum(rain) if rain else None,
                "precipitation_probability": max(probabilities) if probabilities else None,
                "wind_speed": max(winds) if winds else None,
                "wind_gust_speed": max(gusts) if gusts else None,
                **({"snowfall": sum(snow)} if snow else {}),
            }
        )
    return out


def _clean(hour: dict[str, Any]) -> dict[str, Any]:
    """An hour as the screens get it (no working fields)."""
    return {
        key: hour.get(key)
        for key in (
            "datetime", "condition", "temperature", "precipitation",
            "precipitation_probability", "wind_speed", "wind_gust_speed",
        )
    }


async def _get(
    url: str,
    *,
    name: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT, **(headers or {})},
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            return await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise WeatherError(f"Could not reach {name}: {exc.__class__.__name__}") from exc


def _json(response: httpx.Response, name: str) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise WeatherError(f"{name}'s answer could not be read.", code="unreadable") from exc


def _check(response: httpx.Response, name: str) -> None:
    if response.status_code == 404:
        raise WeatherError(f"{name} has no forecast for this place.", code="not_covered")
    if response.status_code in (401, 403):
        raise WeatherError(f"{name} refused the key.", code="denied")
    if response.status_code == 429:
        raise WeatherError(f"{name} asked Homeframe to slow down.", code="busy")
    if response.status_code != 200:
        raise WeatherError(f"{name} answered {response.status_code}.")


class Provider:
    """One weather service; an instance keeps that service's caches."""

    id = ""

    @property
    def name(self) -> str:
        return NAMES[self.id]

    async def fetch(
        self,
        latitude: float,
        longitude: float,
        *,
        units: str,
        place: str = "",
        timezone: str = "",
        key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


# --- the National Weather Service (US) -------------------------------------------

# NWS icon codes (api.weather.gov/icons) to Home Assistant's conditions, as Home
# Assistant's own NWS integration maps them.
_NWS: dict[str, str] = {
    "skc": "sunny", "few": "sunny", "sct": "partlycloudy", "bkn": "partlycloudy",
    "ovc": "cloudy", "wind_skc": "windy", "wind_few": "windy", "wind_sct": "windy",
    "wind_bkn": "windy", "wind_ovc": "windy", "snow": "snowy", "rain_snow": "snowy-rainy",
    "rain_sleet": "snowy-rainy", "snow_sleet": "snowy-rainy", "fzra": "snowy-rainy",
    "rain_fzra": "snowy-rainy", "snow_fzra": "snowy-rainy", "sleet": "snowy-rainy",
    "rain": "rainy", "rain_showers": "rainy", "rain_showers_hi": "rainy",
    "tsra": "lightning-rainy", "tsra_sct": "lightning-rainy", "tsra_hi": "lightning-rainy",
    "tornado": "exceptional", "hurricane": "exceptional", "tropical_storm": "exceptional",
    "dust": "fog", "smoke": "fog", "haze": "fog", "fog": "fog", "hot": "sunny",
    "cold": "sunny", "blizzard": "snowy",
}


def nws_condition(icon: str, is_day: bool = True) -> str:
    """The condition in an NWS icon link (".../icons/land/day/tsra,40/rain?size=…")."""
    path = str(icon or "").split("?")[0]
    parts = path.split("/")
    try:
        first = parts[parts.index("day" if "day" in parts else "night") + 1]
    except (ValueError, IndexError):
        first = parts[-1] if parts else ""
    code = first.split(",")[0]
    condition = _NWS.get(code, "cloudy")
    if condition == "sunny" and not is_day:
        return "clear-night"
    return condition


def _nws_speed(text: Any) -> float | None:
    """"10 km/h" or "10 to 20 km/h" (SI units asked for): the higher number."""
    numbers = [int(word) for word in str(text or "").split() if word.isdigit()]
    return float(max(numbers)) if numbers else None


_COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def _bearing(text: Any) -> float | None:
    word = str(text or "").upper()
    return float(_COMPASS.index(word) * 22.5) if word in _COMPASS else None


def _value(item: Any) -> Any:
    return item.get("value") if isinstance(item, dict) else item


class NWS(Provider):
    id = "nws"

    def __init__(self) -> None:
        self._grids: dict[tuple[float, float], tuple[float, dict[str, str]]] = {}

    def covers(self, latitude: float, longitude: float) -> bool:
        """Whether the service has answered for this place (its grid was found)."""
        return (round(latitude, 4), round(longitude, 4)) in self._grids

    async def grid(
        self, latitude: float, longitude: float, transport: httpx.AsyncBaseTransport | None
    ) -> dict[str, str]:
        spot = (round(latitude, 4), round(longitude, 4))
        kept = self._grids.get(spot)
        if kept and time.time() - kept[0] < NWS_GRID_SECONDS:
            return kept[1]
        response = await _get(
            NWS_POINTS.format(lat=spot[0], lon=spot[1]),
            name=self.name,
            headers={"Accept": "application/geo+json"},
            transport=transport,
        )
        _check(response, self.name)
        properties = (_json(response, self.name) or {}).get("properties") or {}
        found = {
            "forecast": str(properties.get("forecast") or ""),
            "hourly": str(properties.get("forecastHourly") or ""),
            "timezone": str(properties.get("timeZone") or ""),
        }
        if not found["forecast"].startswith("https://api.weather.gov/") or not found[
            "hourly"
        ].startswith("https://api.weather.gov/"):
            raise WeatherError(f"{self.name} has no forecast for this place.", code="not_covered")
        self._grids[spot] = (time.time(), found)
        return found

    async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                    transport=None):  # noqa: ANN001 - as Provider.fetch
        grid = await self.grid(latitude, longitude, transport)
        hourly_raw = await self._periods(grid["hourly"], transport)
        daily_raw = await self._periods(grid["forecast"], transport)
        return build_nws(hourly_raw, daily_raw, units=units, place=place,
                         timezone=grid["timezone"] or timezone)

    async def _periods(
        self, url: str, transport: httpx.AsyncBaseTransport | None
    ) -> list[dict[str, Any]]:
        response = await _get(
            url, name=self.name, params={"units": "si"},
            headers={"Accept": "application/geo+json"}, transport=transport,
        )
        _check(response, self.name)
        periods = ((_json(response, self.name) or {}).get("properties") or {}).get("periods")
        if not isinstance(periods, list) or not periods:
            raise WeatherError(f"{self.name}'s answer had no forecast.", code="unreadable")
        return periods


def build_nws(
    hourly_periods: list[dict[str, Any]],
    day_periods: list[dict[str, Any]],
    *,
    units: str,
    place: str = "",
    timezone: str = "",
) -> dict[str, Any]:
    """NWS's hourly and 12-hour periods (asked for in SI units)."""
    hours = []
    for period in hourly_periods:
        is_day = bool(period.get("isDaytime", True))
        hours.append(
            {
                "datetime": str(period.get("startTime") or ""),
                "condition": nws_condition(period.get("icon", ""), is_day),
                "temperature": _f(period.get("temperature")),
                "precipitation": None,  # NWS's periods carry chances, not amounts
                "precipitation_probability": _f(_value(period.get("probabilityOfPrecipitation"))),
                "wind_speed": _nws_speed(period.get("windSpeed")),
                "wind_gust_speed": None,
                "humidity": _f(_value(period.get("relativeHumidity"))),
                "wind_bearing": _bearing(period.get("windDirection")),
            }
        )
    if not hours:
        raise WeatherError("The National Weather Service had no forecast.", code="unreadable")
    zone = _zone(timezone)
    first = hours[0]
    current = {
        "condition": first["condition"],
        "temperature": first["temperature"],
        "humidity": first["humidity"],
        "wind_speed": first["wind_speed"],
        "wind_bearing": first["wind_bearing"],
        "time": first["datetime"],
    }
    # Days from the 12-hour periods: the day's period gives the high and the
    # condition, the night after it the low; the hours add the wind.
    by_day: dict[date, dict[str, Any]] = {}
    for period in day_periods:
        start = _instant(period.get("startTime")).astimezone(zone)
        day = start.date()
        entry = by_day.setdefault(day, {"high": None, "low": None, "condition": None,
                                        "probability": None})
        temperature = _f(period.get("temperature"))
        probability = _f(_value(period.get("probabilityOfPrecipitation")))
        if period.get("isDaytime", True):
            entry["high"] = temperature
            entry["condition"] = nws_condition(period.get("icon", ""), True)
        else:
            entry["low"] = temperature
            entry["condition"] = entry["condition"] or nws_condition(period.get("icon", ""), True)
        if probability is not None:
            entry["probability"] = max(entry["probability"] or 0, probability)
    from_hours = {d["datetime"]: d for d in daily_from_hours(hours, zone, days=DAYS + 1)}
    daily = []
    for day in sorted(by_day)[:DAYS]:
        entry = by_day[day]
        extra = from_hours.get(_midnight(day, zone), {})
        daily.append(
            {
                "datetime": _midnight(day, zone),
                "condition": entry["condition"] or extra.get("condition") or "cloudy",
                "temperature": entry["high"] if entry["high"] is not None
                else extra.get("temperature"),
                "templow": entry["low"] if entry["low"] is not None else extra.get("templow"),
                "precipitation": None,
                "precipitation_probability": entry["probability"],
                "wind_speed": extra.get("wind_speed"),
                "wind_gust_speed": None,
            }
        )
    return assemble("nws", current, [_clean(h) for h in hours], daily, units=units, place=place,
                    timezone=timezone)


# --- MET Norway (yr.no) -------------------------------------------------------------


def met_condition(symbol: str) -> str:
    """A MET Norway symbol code ("lightrainshowers_day") as Home Assistant's condition."""
    code = str(symbol or "")
    night = code.endswith("_night")
    base = code.split("_")[0]
    if "thunder" in base:
        return "lightning-rainy"
    if "sleet" in base:
        return "snowy-rainy"
    if "snow" in base:
        return "snowy"
    if base.startswith("heavyrain"):
        return "pouring"
    if "rain" in base:
        return "rainy"
    if base == "fog":
        return "fog"
    if base == "cloudy":
        return "cloudy"
    if base in ("partlycloudy", "fair"):
        return "partlycloudy"
    if base == "clearsky":
        return "clear-night" if night else "sunny"
    return "cloudy"


def _ms(value: Any) -> float | None:
    speed = _f(value)
    return None if speed is None else speed * 3.6


def build_met(payload: dict[str, Any], *, units: str, place: str = "",
              timezone: str = "") -> dict[str, Any]:
    """MET Norway's Locationforecast 2.0 `complete` answer."""
    series = ((payload or {}).get("properties") or {}).get("timeseries")
    if not isinstance(series, list) or not series:
        raise WeatherError("MET Norway's answer had no forecast.", code="unreadable")
    zone = _zone(timezone)
    hours: list[dict[str, Any]] = []
    for item in series:
        data = item.get("data") or {}
        now = (data.get("instant") or {}).get("details") or {}
        one = data.get("next_1_hours") or {}
        six = data.get("next_6_hours") or {}
        step = one or six
        symbol = (step.get("summary") or {}).get("symbol_code", "")
        details = step.get("details") or {}
        hours.append(
            {
                "datetime": str(item.get("time") or ""),
                "condition": met_condition(symbol),
                "temperature": _f(now.get("air_temperature")),
                "apparent_temperature": _f(now.get("apparent_air_temperature")),
                # A 6-hour step's rain counts once, in that step.
                "precipitation": _f(details.get("precipitation_amount")),
                "precipitation_probability": _f(details.get("probability_of_precipitation")),
                "wind_speed": _ms(now.get("wind_speed")),
                "wind_gust_speed": _ms(now.get("wind_speed_of_gust")),
                "humidity": _f(now.get("relative_humidity")),
                "pressure": _f(now.get("air_pressure_at_sea_level")),
                "wind_bearing": _f(now.get("wind_from_direction")),
                "cloud_coverage": _f(now.get("cloud_area_fraction")),
                "uv_index": _f(now.get("ultraviolet_index_clear_sky")),
                # The 6-hour range only where a step is 6 hours (an hourly step's
                # would reach into the next day).
                "high": None if one else _f((six.get("details") or {}).get("air_temperature_max")),
                "low": None if one else _f((six.get("details") or {}).get("air_temperature_min")),
                "hourly_step": bool(one),
            }
        )
    first = hours[0]
    current = {key: first.get(key) for key in (
        "condition", "temperature", "apparent_temperature", "humidity", "pressure",
        "wind_speed", "wind_gust_speed", "wind_bearing", "cloud_coverage", "uv_index",
    )}
    current["time"] = first["datetime"]
    current["precipitation"] = first["precipitation"] if first["hourly_step"] else None
    # Days: the hourly steps, then the 6-hourly ones; a 6-hour step's rain
    # counts for its day once (the hourly steps carry their own).
    daily = daily_from_hours(
        [h for h in hours if h["hourly_step"] or _instant(h["datetime"]).hour % 6 == 0], zone
    )
    hourly = [_clean(h) for h in hours if h["hourly_step"]][:HOURS]
    return assemble("met_norway", current, hourly, daily, units=units, place=place,
                    timezone=timezone)


class MetNorway(Provider):
    id = "met_norway"

    def __init__(self) -> None:
        self._payload: dict[str, Any] | None = None
        self._spot: tuple[float, float] | None = None
        self._expires = 0.0
        self._last_modified = ""

    async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                    transport=None):  # noqa: ANN001 - as Provider.fetch
        spot = (round(latitude, 4), round(longitude, 4))
        if spot != self._spot:
            self._payload, self._expires, self._last_modified = None, 0.0, ""
        if self._payload is None or time.time() >= self._expires:
            headers = {"Accept": "application/json"}
            if self._payload is not None and self._last_modified:
                headers["If-Modified-Since"] = self._last_modified
            response = await _get(
                MET_URL, name=self.name, params={"lat": spot[0], "lon": spot[1]},
                headers=headers, transport=transport,
            )
            if response.status_code == 304 and self._payload is not None:
                self._expires = _expires(response)
            else:
                _check(response, self.name)
                self._payload = _json(response, self.name)
                self._spot = spot
                self._expires = _expires(response)
                self._last_modified = response.headers.get("last-modified", "")
        return build_met(self._payload or {}, units=units, place=place, timezone=timezone)


def _expires(response: httpx.Response) -> float:
    """When MET Norway says to ask again (its `Expires`), else in 30 minutes."""
    try:
        return parsedate_to_datetime(response.headers["expires"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return time.time() + MIN_REFRESH["met_norway"]


def http_date(when: float) -> str:
    return format_datetime(datetime.fromtimestamp(when, UTC), usegmt=True)


# --- DWD through Bright Sky (Germany) -----------------------------------------------

_BRIGHT_SKY: dict[str, str] = {
    "clear-day": "sunny", "clear-night": "clear-night", "partly-cloudy-day": "partlycloudy",
    "partly-cloudy-night": "partlycloudy", "cloudy": "cloudy", "fog": "fog", "wind": "windy",
    "rain": "rainy", "sleet": "snowy-rainy", "snow": "snowy", "hail": "hail",
    "thunderstorm": "lightning-rainy",
}


def bright_sky_condition(icon: Any, condition: Any = None) -> str:
    found = _BRIGHT_SKY.get(str(icon or ""))
    if found:
        return found
    return {"rain": "rainy", "snow": "snowy", "sleet": "snowy-rainy", "hail": "hail",
            "thunderstorm": "lightning-rainy", "fog": "fog"}.get(str(condition or ""), "cloudy")


def build_bright_sky(current_payload: dict[str, Any], weather_payload: dict[str, Any], *,
                     units: str, place: str = "", timezone: str = "") -> dict[str, Any]:
    """Bright Sky's /current_weather and /weather answers (asked for in DWD units: km/h)."""
    now = (current_payload or {}).get("weather")
    records = (weather_payload or {}).get("weather")
    if not isinstance(now, dict) or not isinstance(records, list) or not records:
        raise WeatherError("Bright Sky's answer had no forecast.", code="unreadable")
    zone = _zone(timezone)
    current = {
        "condition": bright_sky_condition(now.get("icon"), now.get("condition")),
        "temperature": _f(now.get("temperature")),
        "humidity": _f(now.get("relative_humidity")),
        "pressure": _f(now.get("pressure_msl")),
        "wind_speed": _f(now.get("wind_speed_10") or now.get("wind_speed")),
        "wind_gust_speed": _f(now.get("wind_gust_speed_10") or now.get("wind_gust_speed")),
        "wind_bearing": _f(now.get("wind_direction_10") or now.get("wind_direction")),
        "cloud_coverage": _f(now.get("cloud_cover")),
        "precipitation": _f(now.get("precipitation_60")),
        "time": str(now.get("timestamp") or ""),
    }
    hours = [
        {
            "datetime": str(item.get("timestamp") or ""),
            "condition": bright_sky_condition(item.get("icon"), item.get("condition")),
            "temperature": _f(item.get("temperature")),
            "precipitation": _f(item.get("precipitation")),
            "precipitation_probability": _f(item.get("precipitation_probability")),
            "wind_speed": _f(item.get("wind_speed")),
            "wind_gust_speed": _f(item.get("wind_gust_speed")),
        }
        for item in records
    ]
    daily = daily_from_hours(hours, zone)
    return assemble("bright_sky", current, hours, daily, units=units, place=place,
                    timezone=timezone)


class BrightSky(Provider):
    id = "bright_sky"

    async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                    transport=None):  # noqa: ANN001 - as Provider.fetch
        spot = {"lat": round(latitude, 4), "lon": round(longitude, 4)}
        zone = timezone or "Europe/Berlin"
        today = datetime.now(_zone(zone)).date()
        current = await _get(f"{BRIGHT_SKY}/current_weather", name=self.name, params=spot,
                             transport=transport)
        _check(current, self.name)
        forecast = await _get(
            f"{BRIGHT_SKY}/weather", name=self.name,
            params={**spot, "date": today.isoformat(),
                    "last_date": (today + timedelta(days=DAYS)).isoformat(),
                    "tz": zone, "units": "dwd"},
            transport=transport,
        )
        _check(forecast, self.name)
        return build_bright_sky(_json(current, self.name), _json(forecast, self.name),
                                units=units, place=place, timezone=zone)


# --- OpenWeatherMap (the household's own key) ---------------------------------------


def owm_condition(code: Any, icon: Any = "") -> str:
    """An OpenWeatherMap condition id (openweathermap.org/weather-conditions)."""
    try:
        number = int(code)
    except (TypeError, ValueError):
        return "cloudy"
    night = str(icon or "").endswith("n")
    if 200 <= number < 300:
        return "lightning-rainy"
    if 300 <= number < 400:
        return "rainy"
    if number in (502, 503, 504, 522):
        return "pouring"
    if number == 511:
        return "snowy-rainy"
    if 500 <= number < 600:
        return "rainy"
    if number in (611, 612, 613, 615, 616):
        return "snowy-rainy"
    if 600 <= number < 700:
        return "snowy"
    if number == 771:
        return "windy"
    if number == 781:
        return "exceptional"
    if 700 <= number < 800:
        return "fog"
    if number == 800:
        return "clear-night" if night else "sunny"
    if number in (801, 802):
        return "partlycloudy"
    return "cloudy"


def _owm_weather(item: dict[str, Any]) -> tuple[Any, Any]:
    first = (item.get("weather") or [{}])[0] or {}
    return first.get("id"), first.get("icon")


def _owm_rain(item: dict[str, Any], key: str) -> float | None:
    total = None
    for kind in ("rain", "snow"):
        amount = _f((item.get(kind) or {}).get(key))
        if amount is not None:
            total = (total or 0.0) + amount
    return total


def build_owm(current_payload: dict[str, Any], forecast_payload: dict[str, Any], *,
              units: str, place: str = "", timezone: str = "") -> dict[str, Any]:
    """OpenWeatherMap's free /weather and /forecast (3-hour steps), asked for in metric."""
    entries = (forecast_payload or {}).get("list")
    if "main" not in (current_payload or {}) or not isinstance(entries, list) or not entries:
        raise WeatherError("OpenWeatherMap's answer had no forecast.", code="unreadable")
    offset = int(((forecast_payload.get("city") or {}).get("timezone")) or 0)
    zone = _zone(timezone) if timezone else _fixed(offset)
    main = current_payload.get("main") or {}
    wind = current_payload.get("wind") or {}
    code, icon = _owm_weather(current_payload)
    current = {
        "condition": owm_condition(code, icon),
        "temperature": _f(main.get("temp")),
        "apparent_temperature": _f(main.get("feels_like")),
        "humidity": _f(main.get("humidity")),
        "pressure": _f(main.get("pressure")),
        "wind_speed": _ms(wind.get("speed")),
        "wind_gust_speed": _ms(wind.get("gust")),
        "wind_bearing": _f(wind.get("deg")),
        "cloud_coverage": _f((current_payload.get("clouds") or {}).get("all")),
        "precipitation": _owm_rain(current_payload, "1h"),
        "time": datetime.fromtimestamp(int(current_payload.get("dt") or time.time()), UTC)
        .astimezone(zone).isoformat(),
    }
    hours = []
    for item in entries:
        item_main = item.get("main") or {}
        code, icon = _owm_weather(item)
        pop = _f(item.get("pop"))
        hours.append(
            {
                "datetime": datetime.fromtimestamp(int(item.get("dt") or 0), UTC)
                .astimezone(zone).isoformat(),
                "condition": owm_condition(code, icon),
                "temperature": _f(item_main.get("temp")),
                "precipitation": _owm_rain(item, "3h"),
                "precipitation_probability": None if pop is None else pop * 100,
                "wind_speed": _ms((item.get("wind") or {}).get("speed")),
                "wind_gust_speed": _ms((item.get("wind") or {}).get("gust")),
                "high": _f(item_main.get("temp_max")),
                "low": _f(item_main.get("temp_min")),
            }
        )
    daily = daily_from_hours(hours, zone)
    return assemble("openweathermap", current, [_clean(h) for h in hours], daily, units=units,
                    place=place, timezone=timezone)


def _fixed(offset_seconds: int) -> tzinfo:
    from datetime import timezone as _tz  # noqa: PLC0415

    return _tz(timedelta(seconds=offset_seconds))


class OpenWeatherMap(Provider):
    id = "openweathermap"

    async def fetch(self, latitude, longitude, *, units, place="", timezone="", key="",
                    transport=None):  # noqa: ANN001 - as Provider.fetch
        if not key:
            raise WeatherError("OpenWeatherMap needs your key.", code="denied")
        params = {"lat": round(latitude, 4), "lon": round(longitude, 4), "units": "metric",
                  "appid": key}
        current = await _get(f"{OWM}/weather", name=self.name, params=params,
                             transport=transport)
        _check(current, self.name)
        forecast = await _get(f"{OWM}/forecast", name=self.name, params=params,
                              transport=transport)
        _check(forecast, self.name)
        return build_owm(_json(current, self.name), _json(forecast, self.name), units=units,
                         place=place, timezone=timezone)


def make(provider_id: str) -> Provider | None:
    """A new instance (with empty caches) of a service other than Open-Meteo."""
    return {"nws": NWS, "met_norway": MetNorway, "bright_sky": BrightSky,
            "openweathermap": OpenWeatherMap}.get(provider_id, lambda: None)()
