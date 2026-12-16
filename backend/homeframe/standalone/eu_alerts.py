"""Official weather warnings read directly in Europe (#240, from #62).

Before this, a European household saw official warnings only through a Home
Assistant integration (standalone/ha_alerts.py). Homeframe now asks two
sources itself, for the house's own place (Settings → Calendars & weather):

- **Deutscher Wetterdienst (DWD)**, for a place in Germany: the warnings for
  the municipality the house is in, from DWD's open GeoServer (the layer
  `dwd:Warnungen_Gemeinden`, filtered to the point):

      GET https://maps.dwd.de/geoserver/dwd/ows?service=WFS&request=GetFeature
          &typeName=dwd:Warnungen_Gemeinden&CQL_FILTER=INTERSECTS(THE_GEOM,POINT(lat lon))

  These include DWD's heat warnings (`EC_GROUP` HEAT: "STARKE HITZE",
  "EXTREME HITZE") and UV warnings (`EC_GROUP` UV), so they reach the screens
  like any other warning. With them come DWD's two daily health forecasts
  for the nearest of its stations (`Levels`): the UV index
  (`climate_environment/health/alerts/uvi.json`) and the heat stress of the
  thermal hazard index (`gt.json`), shown in the weather sheet.
- **MeteoAlarm**, for a place in one of its member countries: the country's
  feed (the same one Home Assistant's `meteoalarm` integration reads),

      GET https://feeds.meteoalarm.org/api/v1/warnings/feeds-<country>

  kept to the warnings whose area contains the house: an area is either a
  CAP polygon, or an EMMA_ID region code found from the region shapes
  MeteoAlarm publishes (bundled, simplified: meteoalarm_regions.json.gz,
  made by scripts/make_meteoalarm_regions.py). The region is worked out once
  per place, from its coordinates; nobody types a code. With DWD also on for
  a place in Germany, MeteoAlarm is not asked: DWD is its source there, and
  Germany's feed is the largest (about 8 MB).

Both are opt-in, need no key, and are asked with the place's coordinates and
Homeframe's project User-Agent only (weather_providers.USER_AGENT).

Polite polling. Neither source publishes a rate limit; their answers carry
no cache headers. DWD's warnings are asked at most every `DWD_SECONDS`,
MeteoAlarm's feed at most every `METEOALARM_SECONDS`, and the health
forecasts once after each `next_update` they name (at most hourly, with
`If-None-Match`/`If-Modified-Since`). A failed read waits `RETRY_SECONDS`,
doubling with each failure in a row up to `MAX_BACKOFF_SECONDS`; a 429 waits
at least what its `Retry-After` asks. Until an alert ends, a failed read keeps
it; one with no end goes after `weather_alerts.STALE_SECONDS` without an
answer.

The warnings' words (event, headline, description, instruction) are the
service's, shown as given and in its language: DWD writes German; MeteoAlarm
gives each warning in the languages its member wrote, and Homeframe takes the
house's language when there, else English, else the first.

Licenses: DWD's open data is CC BY 4.0 ("Source: Deutscher Wetterdienst");
MeteoAlarm's feeds and region shapes are CC BY 4.0 ("MeteoAlarm, data
provided by EUMETNET members"). Each warning names its sender on the screens;
the docs (docs/integrations/weather.md) carry the attribution.
"""

from __future__ import annotations

import gzip
import json
import math
import re
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone import weather_providers
from homeframe.standalone.weather import WeatherError
from homeframe.standalone.weather_alerts import (
    _WIRE,
    MAX_ALERTS,
    MAX_DESCRIPTION,
    MAX_INSTRUCTION,
    SEVERITIES,
    STALE_SECONDS,
    URGENCIES,
    _when,
    _word,
    unwrap,
)

log = get_logger(__name__)

DWD = "Deutscher Wetterdienst"
METEOALARM = "MeteoAlarm"
DWD_URL = "https://maps.dwd.de/geoserver/dwd/ows"
METEOALARM_URL = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-{country}"
UVI_URL = "https://opendata.dwd.de/climate_environment/health/alerts/uvi.json"
HEAT_URL = "https://opendata.dwd.de/climate_environment/health/alerts/gt.json"

DWD_SECONDS = 5 * 60
METEOALARM_SECONDS = 15 * 60
LEVELS_SECONDS = 60 * 60
RETRY_SECONDS = 2 * 60
MAX_BACKOFF_SECONDS = 60 * 60
#: The properties asked of DWD (no shapes: the answer stays a few KB).
DWD_PROPERTIES = (
    "AREADESC", "IDENTIFIER", "SENT", "STATUS", "MSGTYPE", "EVENT", "URGENCY", "SEVERITY",
    "CERTAINTY", "EC_II", "EC_GROUP", "EFFECTIVE", "ONSET", "EXPIRES", "SENDERNAME",
    "HEADLINE", "DESCRIPTION", "INSTRUCTION",
)
#: Germany, roughly: DWD is asked only for a place inside it.
GERMANY = (47.2, 55.1, 5.8, 15.1)

#: MeteoAlarm's member feeds, by the place's ISO country code (feeds.meteoalarm.org).
METEOALARM_FEEDS = {
    "AD": "andorra", "AT": "austria", "BE": "belgium", "BA": "bosnia-herzegovina",
    "BG": "bulgaria", "HR": "croatia", "CY": "cyprus", "CZ": "czechia", "DK": "denmark",
    "EE": "estonia", "FI": "finland", "FR": "france", "DE": "germany", "GR": "greece",
    "HU": "hungary", "IS": "iceland", "IE": "ireland", "IL": "israel", "IT": "italy",
    "LV": "latvia", "LT": "lithuania", "LU": "luxembourg", "MT": "malta", "MD": "moldova",
    "ME": "montenegro", "NL": "netherlands", "MK": "republic-of-north-macedonia",
    "NO": "norway", "PL": "poland", "PT": "portugal", "RO": "romania", "RS": "serbia",
    "SK": "slovakia", "SI": "slovenia", "ES": "spain", "SE": "sweden", "CH": "switzerland",
    "UA": "ukraine", "GB": "united-kingdom",
}
REGIONS_FILE = Path(__file__).with_name("meteoalarm_regions.json.gz")
#: A MeteoAlarm region code (EMMA_ID): two letters and three to six digits.
EMMA_ID = re.compile(r"[A-Z]{2}\d{3,6}")
#: The most regions remembered from one country's feed.
MAX_FEED_REGIONS = 600
#: A point just outside every simplified region (a coast) takes the nearest
#: region with a corner this close (degrees, about 5 km).
REGION_SLACK = 0.05
_WS = re.compile(r"\s+")

#: DWD's health-forecast stations (dwd:Uv_Stationen; for the few the heat
#: file names alone, the town's center). Summits are left out: their UV and
#: heat say little about the valleys around them.
STATIONS = {
    "Aachen": (50.784, 6.095), "Arkona": (54.682, 13.437), "Berlin": (52.566, 13.311),
    "Bonn": (50.700, 7.033), "Bremen": (53.046, 8.799), "Cottbus": (51.769, 14.317),
    "Dresden": (51.129, 13.756), "Düsseldorf": (51.297, 6.770), "Erfurt": (50.978, 11.029),
    "Frankfurt/Main": (50.046, 8.599), "Frankfurt": (50.046, 8.599),
    "Freiburg": (48.002, 7.846), "Hamburg": (53.635, 9.990), "Hannover": (52.466, 9.680),
    "Kassel": (51.298, 9.444), "Kiel": (54.378, 10.145), "Köln": (50.938, 6.960),
    "Konstanz": (47.678, 9.191), "Leipzig": (51.436, 12.241), "List auf Sylt": (55.013, 8.413),
    "List": (55.013, 8.413), "Magdeburg": (52.103, 11.584), "Mannheim": (49.489, 8.467),
    "Marienleuchte": (54.500, 11.233), "München": (48.164, 11.544),
    "Neubrandenburg": (53.548, 13.193), "Norderney": (53.714, 7.153),
    "Nürnberg": (49.504, 11.057), "Osnabrück": (52.257, 8.054), "Regensburg": (49.043, 12.104),
    "Rostock": (54.182, 12.082), "Saarbrücken": (49.234, 6.997),
    "Sankt Peter-Ording": (54.330, 8.603), "Schwerin": (53.629, 11.414),
    "Seehausen": (52.893, 11.731), "Stuttgart": (48.829, 9.201), "Ulm": (48.385, 9.954),
    "Waren": (53.523, 12.667), "Weimar": (50.976, 11.309), "Wernigerode": (51.848, 10.770),
    "Würzburg": (49.772, 9.959),
}
#: The farthest a station may be from the house to stand for it (km).
STATION_KM = 80.0
#: The thermal hazard index's words (gt.json), mildest first.
HEAT_WORDS = {"keine": "none", "gering": "low", "mittel": "moderate", "mäßig": "moderate",
              "stark": "strong", "extrem": "extreme"}
HEAT_ORDER = ("none", "low", "moderate", "strong", "extreme")
_DAYS = ("today", "tomorrow", "dayafter_to")
_BERLIN = ZoneInfo("Europe/Berlin")


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _iso(value: Any) -> str | None:
    moment = _when(value) if value else None
    return moment.isoformat() if moment else None


def _alert(**fields: Any) -> dict[str, Any]:
    return {
        "id": _text(fields["id"], 200),
        "event": _text(fields.get("event"), 120) or "Weather alert",
        "headline": _text(fields.get("headline"), 400),
        "severity": _word(fields.get("severity"), SEVERITIES),
        "urgency": _word(fields.get("urgency"), URGENCIES),
        "certainty": _text(fields.get("certainty"), 20).lower(),
        "onset": _iso(fields.get("onset")),
        "until": _iso(fields.get("until")),
        "sent": _iso(fields.get("sent")),
        "area": _text(fields.get("area"), 400),
        "sender": _text(fields.get("sender"), 120),
        "description": unwrap(fields.get("description"), MAX_DESCRIPTION),
        "instruction": unwrap(fields.get("instruction"), MAX_INSTRUCTION),
        "references": list(fields.get("references") or []),
        # What kind of warning, where the service says (DWD's EC_GROUP: HEAT, UV, ...).
        "group": _text(fields.get("group"), 40).lower(),
    }


def in_order(alerts: list[dict[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """Those in effect, once each, not replaced by another: most severe first,
    then most urgent, then newest."""
    replaced = {ref for alert in alerts for ref in alert["references"]}
    seen: set[Any] = set()
    out = []
    for alert in alerts:
        until = _when(alert["until"])
        same = (alert["event"].casefold(), alert["until"], alert["area"])
        if (until is not None and until <= now) or alert["id"] in replaced:
            continue
        if alert["id"] in seen or same in seen:
            continue
        seen.update((alert["id"], same))
        out.append(alert)
    out.sort(key=lambda a: _when(a["sent"]) or datetime.min.replace(tzinfo=UTC), reverse=True)
    out.sort(key=lambda a: (SEVERITIES.index(a["severity"]), URGENCIES.index(a["urgency"])))
    return out


# --- DWD ---------------------------------------------------------------------------


def in_germany(latitude: float, longitude: float, country: str = "") -> bool:
    south, north, west, east = GERMANY
    inside = south <= latitude <= north and west <= longitude <= east
    return inside and (country or "DE").upper() == "DE"


def dwd_params(latitude: float, longitude: float) -> dict[str, str]:
    return {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeName": "dwd:Warnungen_Gemeinden", "outputFormat": "application/json",
        "propertyName": ",".join(DWD_PROPERTIES),
        # WFS 2.0 in EPSG:4326 takes latitude first.
        "CQL_FILTER": f"INTERSECTS(THE_GEOM,POINT({latitude:.4f} {longitude:.4f}))",
    }


def parse_dwd(payload: Any, *, now: datetime) -> list[dict[str, Any]]:
    """The warnings in a `Warnungen_Gemeinden` answer (GeoJSON, one feature per
    warning for the municipality)."""
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        raise WeatherError(f"{DWD}'s answer could not be read.", code="unreadable")
    out = []
    for feature in features:
        about = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(about, dict) or not about.get("IDENTIFIER"):
            continue
        if about.get("STATUS", "Actual") != "Actual" or about.get("MSGTYPE") == "Cancel":
            continue
        out.append(_alert(
            id=about["IDENTIFIER"], event=about.get("EVENT"), headline=about.get("HEADLINE"),
            severity=about.get("SEVERITY"), urgency=about.get("URGENCY"),
            certainty=about.get("CERTAINTY"),
            onset=about.get("ONSET") or about.get("EFFECTIVE"), until=about.get("EXPIRES"),
            sent=about.get("SENT"), area=about.get("AREADESC"),
            sender=about.get("SENDERNAME") or DWD, description=about.get("DESCRIPTION"),
            instruction=about.get("INSTRUCTION"), group=about.get("EC_GROUP"),
        ))
    return in_order(out, now=now)


# --- MeteoAlarm --------------------------------------------------------------------


@cache
def _regions() -> dict[str, list[tuple[str, str, list[list[tuple[float, float]]]]]]:
    """The bundled region shapes, by country (the code's first two letters)."""
    made = json.loads(gzip.decompress(REGIONS_FILE.read_bytes()))
    scale = float(made["scale"])
    out: dict[str, list[tuple[str, str, list[list[tuple[float, float]]]]]] = {}
    for code, name, rings in made["regions"]:
        shapes = [
            [(ring[i] / scale, ring[i + 1] / scale) for i in range(0, len(ring), 2)]
            for ring in rings
        ]
        out.setdefault(code[:2], []).append((code, name, shapes))
    return out


def _inside(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _ring_area(ring: list[tuple[float, float]]) -> float:
    return abs(sum(
        ring[i][0] * ring[i - 1][1] - ring[i - 1][0] * ring[i][1] for i in range(len(ring))
    )) / 2


def find_region(latitude: float, longitude: float, country: str) -> tuple[str, str] | None:
    """The MeteoAlarm region (EMMA_ID code, name) the point is in: the smallest
    that contains it, else the nearest within `REGION_SLACK`; None when none."""
    best: tuple[float, str, str] | None = None
    near: tuple[float, str, str] | None = None
    for code, name, shapes in _regions().get(country.upper(), []):
        for ring in shapes:
            if _inside(longitude, latitude, ring):
                area = _ring_area(ring)
                if best is None or area < best[0]:
                    best = (area, code, name)
            elif best is None:
                gap = min(math.hypot(x - longitude, y - latitude) for x, y in ring)
                if gap <= REGION_SLACK and (near is None or gap < near[0]):
                    near = (gap, code, name)
    found = best or near
    return (found[1], found[2]) if found else None


def regions_of(country: str) -> list[tuple[str, str]]:
    """The bundled regions of a country, (code, name), by name."""
    return sorted(
        ((code, _WS.sub(" ", name)) for code, name, _shapes in _regions().get(country.upper(), [])),
        key=lambda pair: (pair[1].casefold(), pair[0]),
    )


def feed_regions(payload: Any) -> dict[str, str]:
    """The regions a country's feed names (EMMA_ID code: its areaDesc), for a
    country the bundled map lacks: what an admin can pick from there."""
    out: dict[str, str] = {}
    warnings = payload.get("warnings") if isinstance(payload, dict) else None
    for item in warnings if isinstance(warnings, list) else []:
        cap = item.get("alert") if isinstance(item, dict) else None
        for info in (cap.get("info") or []) if isinstance(cap, dict) else []:
            for area in (info.get("area") or []) if isinstance(info, dict) else []:
                if not isinstance(area, dict):
                    continue
                for g in area.get("geocode") or []:
                    if (isinstance(g, dict) and g.get("valueName") == "EMMA_ID"
                            and EMMA_ID.fullmatch(str(g.get("value") or ""))):
                        name = _WS.sub(" ", str(area.get("areaDesc") or "")).strip()[:80]
                        out.setdefault(str(g["value"]), name or str(g["value"]))
                if len(out) >= MAX_FEED_REGIONS:
                    return out
    return out


def _polygon_has(polygon: Any, latitude: float, longitude: float) -> bool:
    """Whether a CAP polygon ("lat,lon lat,lon ...") contains the point."""
    try:
        ring = [
            (float(pair.split(",")[1]), float(pair.split(",")[0]))
            for pair in str(polygon).split()
        ]
    except (IndexError, ValueError):
        return False
    return len(ring) >= 3 and _inside(longitude, latitude, ring)


def _pick_info(infos: list[Any], language: str) -> dict[str, Any] | None:
    infos = [info for info in infos if isinstance(info, dict)]
    lang = (language or "en").split("-")[0].lower()
    for wanted in (lang, "en"):
        for info in infos:
            if str(info.get("language") or "").lower().split("-")[0] == wanted:
                return info
    return infos[0] if infos else None


def _parameter(info: dict[str, Any], name: str) -> str:
    for item in info.get("parameter") or []:
        if isinstance(item, dict) and item.get("valueName") == name:
            return str(item.get("value") or "")
    return ""


def _cap_references(value: Any) -> list[str]:
    """CAP's `references`: "sender,identifier,sent" triples, space-separated."""
    out = []
    for triple in str(value or "").split():
        parts = triple.split(",")
        if len(parts) >= 2 and parts[1]:
            out.append(parts[1][:200])
    return out


def parse_meteoalarm(  # noqa: C901 - one CAP alert, field by field
    payload: Any,
    *,
    latitude: float,
    longitude: float,
    region: str | None,
    language: str,
    now: datetime,
) -> list[dict[str, Any]]:
    """The warnings in a country's feed for the house: those whose area is the
    house's region, or a polygon around it. A "green" warning (awareness
    level 1: no particular awareness needed) is left out."""
    warnings = payload.get("warnings") if isinstance(payload, dict) else None
    if not isinstance(warnings, list):
        raise WeatherError(f"{METEOALARM}'s answer could not be read.", code="unreadable")
    out = []
    for item in warnings:
        cap = item.get("alert") if isinstance(item, dict) else None
        if not isinstance(cap, dict) or not cap.get("identifier"):
            continue
        if cap.get("status") != "Actual" or cap.get("msgType") == "Cancel":
            continue
        info = _pick_info(cap.get("info") or [], language)
        if info is None:
            continue
        here = ""
        for area in info.get("area") or []:
            if not isinstance(area, dict):
                continue
            codes = {
                str(g.get("value")) for g in area.get("geocode") or []
                if isinstance(g, dict) and g.get("valueName") == "EMMA_ID"
            }
            polygons = area.get("polygon") or []
            if (region and region in codes) or any(
                _polygon_has(p, latitude, longitude) for p in polygons
            ):
                here = str(area.get("areaDesc") or "")
                break
        else:
            continue
        level = _parameter(info, "awareness_level")
        if level.split(";")[0].strip() == "1":
            continue
        severity = info.get("severity")
        if _word(severity, SEVERITIES) == "unknown":
            severity = level.split(";")[-1].strip() if ";" in level else ""
        out.append(_alert(
            id=cap["identifier"], event=info.get("event") or info.get("headline"),
            headline=info.get("headline"), severity=severity, urgency=info.get("urgency"),
            certainty=info.get("certainty"), onset=info.get("onset") or info.get("effective"),
            until=info.get("expires"), sent=cap.get("sent"), area=here,
            sender=info.get("senderName") or METEOALARM, description=info.get("description"),
            instruction=info.get("instruction"), references=_cap_references(cap.get("references")),
            group=_parameter(info, "awareness_type").split(";")[-1].strip(),
        ))
    return in_order(out, now=now)


# --- polite polling ----------------------------------------------------------------


def _retry_after(response: httpx.Response, now: float) -> float:
    value = response.headers.get("retry-after", "")
    try:
        return float(value)
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(value).timestamp() - now
    except (TypeError, ValueError):
        return 0.0


class Feed:
    """One source's warnings for one place: when it may be asked again, and
    what it last said (kept, until each warning ends, while it cannot be read)."""

    def __init__(self, name: str, every: float) -> None:
        self.name = name
        self.every = every
        self.clear()

    def clear(self) -> None:
        self.items: list[dict[str, Any]] = []
        #: Why the last read failed ("" when it did not).
        self.error = ""
        self._key: Any = None
        self._next = 0.0
        self._read_at = 0.0
        self._failures = 0

    @property
    def read(self) -> bool:
        return self._read_at > 0

    def wire(self) -> list[dict[str, Any]]:
        return [{key: alert[key] for key in _WIRE} for alert in self.items[:MAX_ALERTS]]

    def failed(self, now: float, *, wait: float = 0.0) -> None:
        backoff = min(RETRY_SECONDS * 2 ** self._failures, MAX_BACKOFF_SECONDS)
        self._failures += 1
        self._next = now + max(backoff, min(wait, 24 * 3600.0))

    async def refresh(self, key: Any, now: float, ask: Any) -> None:
        """Ask (`await ask()`, giving the warnings) when it is time, for `key`
        (the place: a new one starts afresh)."""
        if key != self._key:
            self.clear()
            self._key = key
        if now >= self._next:
            try:
                self.items = await ask()
                self.error = ""
                self._failures = 0
                self._read_at = now
                self._next = now + self.every
            except WeatherError as exc:
                self.error = str(exc)
                self.failed(now, wait=getattr(exc, "wait", 0.0))
                log.info("eu_weather_alerts_failed", source=self.name, code=exc.code)
        self._prune(now)

    def _prune(self, now: float) -> None:
        moment = datetime.fromtimestamp(now, UTC)
        stale = now - self._read_at > STALE_SECONDS

        def live(alert: dict[str, Any]) -> bool:
            until = _when(alert["until"])
            return not stale if until is None else until > moment

        self.items = [alert for alert in self.items if live(alert)]


def _check(response: httpx.Response, name: str, now: float) -> None:
    if response.status_code == 429:
        exc = WeatherError(f"{name} asked Homeframe to slow down.", code="busy")
        exc.wait = _retry_after(response, now)  # type: ignore[attr-defined]
        raise exc
    if response.status_code != 200:
        raise WeatherError(f"{name} answered {response.status_code}.")


# --- DWD's UV and heat levels ------------------------------------------------------


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(
        (lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def nearest_station(latitude: float, longitude: float, names: list[str]) -> str | None:
    """Of the stations a file names, the nearest within `STATION_KM`."""
    known = [(name, _km((latitude, longitude), STATIONS[name])) for name in names
             if name in STATIONS]
    known = [pair for pair in known if pair[1] <= STATION_KM]
    return min(known, key=lambda pair: pair[1])[0] if known else None


def _shift(payload: dict[str, Any], today: date) -> int:
    """How many days the file's "today" is behind the house's today."""
    try:
        day = date.fromisoformat(str(payload.get("forecast_day") or "")[:10])
    except ValueError:
        return 0
    return max(0, (today - day).days)


def parse_uv(payload: Any, latitude: float, longitude: float, today: date) -> dict[str, Any] | None:
    """DWD's UV index for the nearest station: {today, tomorrow, near}."""
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, list):
        raise WeatherError(f"{DWD}'s UV index could not be read.", code="unreadable")
    rows = {str(r.get("city")): r.get("forecast") for r in content if isinstance(r, dict)}
    near = nearest_station(latitude, longitude, list(rows))
    if near is None or not isinstance(rows[near], dict):
        return None
    shift = _shift(payload, today)
    values = []
    for offset in (0, 1):
        index = shift + offset
        value = rows[near].get(_DAYS[index]) if index < len(_DAYS) else None
        values.append(int(value) if isinstance(value, int | float) and value >= 0 else None)
    if values[0] is None and values[1] is None:
        return None
    return {"today": values[0], "tomorrow": values[1], "near": near}


def parse_heat(
    payload: Any, latitude: float, longitude: float, today: date
) -> dict[str, Any] | None:
    """DWD's heat stress (thermal hazard index) for the nearest station: the
    highest of each day's four forecasts, {today, tomorrow, near}."""
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, list):
        raise WeatherError(f"{DWD}'s heat forecast could not be read.", code="unreadable")
    rows = {str(r.get("city")): r.get("forecast") for r in content if isinstance(r, dict)}
    near = nearest_station(latitude, longitude, list(rows))
    if near is None or not isinstance(rows[near], dict):
        return None
    shift = _shift(payload, today)
    words = []
    for offset in (0, 1):
        index = shift + offset
        prefix = _DAYS[index] if index < len(_DAYS) else ""
        found = [
            HEAT_WORDS.get(str(value).strip().lower())
            for key, value in rows[near].items() if prefix and key.startswith(prefix + "_")
        ]
        found = [word for word in found if word]
        words.append(max(found, key=HEAT_ORDER.index) if found else None)
    if words[0] is None and words[1] is None:
        return None
    return {"today": words[0], "tomorrow": words[1], "near": near}


class Levels:
    """DWD's UV index and heat stress for the house, each file asked once
    after the `next_update` it names (conditionally), at most hourly."""

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self.uv: dict[str, Any] | None = None
        self.heat: dict[str, Any] | None = None
        self.error = ""
        self._key: Any = None
        self._files: dict[str, dict[str, Any]] = {}

    def wire(self) -> dict[str, Any] | None:
        if self.uv is None and self.heat is None:
            return None
        return {"uv": self.uv, "heat": self.heat, "sender": DWD}

    async def refresh(
        self, latitude: float, longitude: float, *, now: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        key = (round(latitude, 4), round(longitude, 4))
        if key != self._key:
            self.clear()
            self._key = key
        today = datetime.fromtimestamp(now, _BERLIN).date()
        errors = []
        for url, parse, attr in ((UVI_URL, parse_uv, "uv"), (HEAT_URL, parse_heat, "heat")):
            try:
                payload = await self._file(url, now, transport)
            except WeatherError as exc:
                errors.append(str(exc))
                payload = self._files.get(url, {}).get("payload")
            if payload is not None:
                try:
                    setattr(self, attr, parse(payload, latitude, longitude, today))
                except WeatherError as exc:
                    errors.append(str(exc))
        self.error = errors[0] if errors else ""

    async def _file(
        self, url: str, now: float, transport: httpx.AsyncBaseTransport | None
    ) -> Any:
        held = self._files.setdefault(url, {"next": 0.0, "failures": 0})
        if now < held["next"]:
            return held.get("payload")
        headers = {"Accept": "application/json"}
        if held.get("etag"):
            headers["If-None-Match"] = held["etag"]
        if held.get("modified"):
            headers["If-Modified-Since"] = held["modified"]
        try:
            response = await weather_providers._get(  # noqa: SLF001 - the providers' one way out
                url, name=DWD, headers=headers, transport=transport)
            if response.status_code != 304:
                _check(response, DWD, now)
                held["payload"] = weather_providers._json(response, DWD)  # noqa: SLF001
                held["etag"] = response.headers.get("etag", "")
                held["modified"] = response.headers.get("last-modified", "")
        except WeatherError as exc:
            wait = min(RETRY_SECONDS * 2 ** held["failures"], MAX_BACKOFF_SECONDS)
            held["failures"] += 1
            held["next"] = now + max(wait, getattr(exc, "wait", 0.0))
            raise
        held["failures"] = 0
        held["next"] = _after_update(held.get("payload"), now)
        return held.get("payload")


def _after_update(payload: Any, now: float) -> float:
    """A little after the file's own `next_update` (German time), never sooner
    than `LEVELS_SECONDS` and never later than a day."""
    wait = float(LEVELS_SECONDS)
    try:
        moment = datetime.fromisoformat(str(payload.get("next_update")))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_BERLIN)
        wait = max(wait, moment.timestamp() + 10 * 60 - now)
    except (AttributeError, TypeError, ValueError):
        pass
    return now + min(wait, 24 * 3600.0)


# --- the two sources together ------------------------------------------------------


class Europe:
    """DWD and MeteoAlarm for the house's place, as the household chose."""

    def __init__(self) -> None:
        self.dwd = Feed(DWD, DWD_SECONDS)
        self.meteoalarm = Feed(METEOALARM, METEOALARM_SECONDS)
        self.levels = Levels()
        self._on: list[Feed] = []
        #: The MeteoAlarm region found for the place: (code, name), or None.
        self.region: tuple[str, str] | None = None
        self._region_for: Any = None
        #: The regions each country's feed named lately (code: name), for the
        #: admin's picker where the bundled map has none.
        self.seen: dict[str, dict[str, str]] = {}

    @property
    def items(self) -> list[dict[str, Any]]:
        return [*self.dwd.items, *self.meteoalarm.items]

    @property
    def read(self) -> bool:
        """Whether every source that is on has answered since the start."""
        return all(feed.read for feed in self._on)

    def clear(self) -> None:
        self.dwd.clear()
        self.meteoalarm.clear()
        self.levels.clear()
        self._on = []

    @staticmethod
    def covers(place: Any) -> dict[str, bool]:
        """Which of the two the place can be read from."""
        country = str(getattr(place, "country_code", "") or "").upper()
        return {
            "dwd": in_germany(place.latitude, place.longitude, country),
            "meteoalarm": country in METEOALARM_FEEDS,
        }

    def regions(self, country: str) -> list[tuple[str, str]]:
        """What an admin can pick for a place in this country: the bundled
        regions, and those its feed named that the map lacks."""
        try:
            bundled = regions_of(country)
        except Exception:  # noqa: BLE001 - the feed's own still count
            log.exception("meteoalarm_regions_unreadable")
            bundled = []
        known = {code for code, _name in bundled}
        extra = [(code, name) for code, name in self.seen.get(country.upper(), {}).items()
                 if code not in known]
        return bundled + sorted(extra, key=lambda pair: (pair[1].casefold(), pair[0]))

    def region_for(self, place: Any) -> tuple[str, str] | None:
        chosen = str(getattr(place, "meteoalarm_region", "") or "")
        if chosen:
            # An admin's pick (#240 leftover) stands over the map's guess.
            name = next((n for c, n in self.regions(place.country_code) if c == chosen), chosen)
            return (chosen, name)
        key = (round(place.latitude, 4), round(place.longitude, 4), place.country_code)
        if key != self._region_for:
            self._region_for = key
            try:
                self.region = find_region(place.latitude, place.longitude, place.country_code)
            except Exception:  # noqa: BLE001 - polygons in the feed still match
                log.exception("meteoalarm_regions_unreadable")
                self.region = None
        return self.region

    async def refresh(
        self, place: Any, *, now: float, language: str = "en",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        covers = self.covers(place) if place is not None else {"dwd": False, "meteoalarm": False}
        dwd = bool(place is not None and getattr(place, "alerts_dwd", False) and covers["dwd"])
        # DWD is MeteoAlarm's source for Germany: with DWD on, it is not asked twice.
        meteo = bool(
            place is not None and getattr(place, "alerts_meteoalarm", False)
            and covers["meteoalarm"] and not (dwd and place.country_code.upper() == "DE")
        )
        self._on = [feed for feed, on in ((self.dwd, dwd), (self.meteoalarm, meteo)) if on]
        moment = datetime.fromtimestamp(now, UTC)
        spot = (round(place.latitude, 4), round(place.longitude, 4)) if place else None
        if dwd:
            async def ask_dwd() -> list[dict[str, Any]]:
                response = await weather_providers._get(  # noqa: SLF001
                    DWD_URL, name=DWD, params=dwd_params(*spot),
                    headers={"Accept": "application/json"}, transport=transport)
                _check(response, DWD, now)
                return parse_dwd(weather_providers._json(response, DWD), now=moment)  # noqa: SLF001

            await self.dwd.refresh(spot, now, ask_dwd)
            await self.levels.refresh(*spot, now=now, transport=transport)
        else:
            self.dwd.clear()
            self.levels.clear()
        if meteo:
            country = place.country_code.upper()
            region = self.region_for(place)

            async def ask_meteoalarm() -> list[dict[str, Any]]:
                response = await weather_providers._get(  # noqa: SLF001
                    METEOALARM_URL.format(country=METEOALARM_FEEDS[country]), name=METEOALARM,
                    headers={"Accept": "application/json"}, transport=transport)
                _check(response, METEOALARM, now)
                payload = weather_providers._json(response, METEOALARM)  # noqa: SLF001
                named = feed_regions(payload)
                if named:
                    self.seen[country] = named
                return parse_meteoalarm(
                    payload,
                    latitude=spot[0], longitude=spot[1], region=region[0] if region else None,
                    language=language, now=moment,
                )

            # The region is part of the key: picking another asks again at once.
            await self.meteoalarm.refresh(
                (spot, country, region[0] if region else None), now, ask_meteoalarm)
        else:
            self.meteoalarm.clear()

    def status(self, place: Any) -> dict[str, Any]:
        """For the admin: what each source can do here, and how it is going."""
        covers = self.covers(place) if place is not None else {"dwd": False, "meteoalarm": False}
        region = self.region_for(place) if place is not None and covers["meteoalarm"] else None
        offered = (
            self.regions(place.country_code)
            if covers["meteoalarm"] and getattr(place, "alerts_meteoalarm", False) else []
        )
        if offered and region and region[0] not in {code for code, _ in offered}:
            offered.append(region)  # picked from a feed not read since a restart
        return {
            "covers": covers,
            "dwd_now": len(self.dwd.items),
            "dwd_error": self.dwd.error or self.levels.error,
            "meteoalarm_now": len(self.meteoalarm.items),
            "meteoalarm_error": self.meteoalarm.error,
            "region": _WS.sub(" ", region[1]) if region else "",
            # Picked by an admin rather than found from the map, and what can
            # be picked: the region's code is the choice's value, never shown.
            "region_chosen": bool(getattr(place, "meteoalarm_region", "")),
            "region_code": region[0] if region else "",
            "regions": [{"code": code, "name": name} for code, name in offered],
            "levels": self.levels.wire(),
        }

