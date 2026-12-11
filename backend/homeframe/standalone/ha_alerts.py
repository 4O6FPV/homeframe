"""Official weather alerts read from Home Assistant (#240).

A household whose weather comes from Home Assistant often has its official
alerts there too, as an entity of an alerts integration. The household picks
those entities (Settings → Calendars & weather → Official alerts from Home
Assistant) and Homeframe reads them into the same alerts the National Weather
Service feed gives (standalone/weather_alerts.py), so the banner, the full
text and the attention card work the same way. Nothing is guessed: an entity
is read only when it has one of the three shapes below, each taken from the
integration's own documentation or source (read December 2026); any other
entity gives no alerts.

- **NWS Alerts** (a custom integration, `nws_alerts`): a sensor whose state is
  the number of alerts and whose `Alerts` attribute is a list, one per alert,
  with `Event`, `ID`, `URL`, `Headline`, `Type`, `Status`, `Severity`,
  `Certainty`, `Sent`, `Onset`, `Expires`, `Ends`, `AreasAffected`,
  `Description` and `Instruction` (its coordinator.py). The values are the
  National Weather Service's own, so they are read as its feed is.
- **MeteoAlarm** (`meteoalarm`, in Home Assistant): a binary sensor that is on
  while its region has a warning, with the most severe one in its attributes:
  `event`, `headline`, `description`, `instruction`, `onset`, `effective`,
  `expires`, `severity`, `certainty`, `urgency`, `identifier`, `sent`,
  `awareness_level` ("3; orange; Severe") and `awareness_type`
  ("8; forest-fire"). Which of them are there depends on the country.
- **Deutscher Wetterdienst** (`dwd_weather_warnings`, in Home Assistant): a
  sensor whose state is the highest warning level, with `warning_count` and,
  counting from 1, `warning_<x>_level` (0 to 4), `_name`, `_headline`,
  `_description`, `_instruction`, `_start` and `_end` (UTC). The level is the
  severity: 1 a weather warning (Minor), 2 notable weather (Moderate),
  3 severe weather (Severe), 4 extreme severe weather (Extreme).

An entity that is unavailable for a while keeps the alerts it last had until
they end, so a restart of Home Assistant neither clears a card nor raises it
a second time.
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.standalone.weather_alerts import (
    _WIRE,
    MAX_ALERTS,
    MAX_DESCRIPTION,
    MAX_INSTRUCTION,
    SEVERITIES,
    URGENCIES,
    _when,
    _word,
    unwrap,
)

log = get_logger(__name__)

#: The most entities a household may pick.
MAX_ENTITIES = 6
#: The most warnings read from one Deutscher Wetterdienst sensor.
MAX_DWD = 12
_GONE = ("unavailable", "unknown")
_DWD_SEVERITY = {1: "minor", 2: "moderate", 3: "severe", 4: "extreme"}


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _iso(value: Any) -> str | None:
    moment = _when(value) if value else None
    return moment.isoformat() if moment else None


def _made_id(*parts: Any) -> str:
    return "ha-" + hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def _alert(  # noqa: PLR0913 - one alert, field by field
    *, alert_id: str, event: Any, headline: Any = "", severity: str = "unknown",
    urgency: Any = "", certainty: Any = "", onset: Any = None, until: Any = None,
    sent: Any = None, area: Any = "", sender: str = "", description: Any = "",
    instruction: Any = "",
) -> dict[str, Any]:
    return {
        "id": _text(alert_id, 200),
        "event": _text(event, 120) or "Weather alert",
        "headline": _text(headline, 400),
        "severity": severity,
        "urgency": _word(urgency, URGENCIES),
        "certainty": _text(certainty, 20).lower(),
        "onset": _iso(onset),
        "until": _iso(until),
        "sent": _iso(sent),
        "area": _text(area, 400),
        "sender": sender,
        "description": unwrap(description, MAX_DESCRIPTION),
        "instruction": unwrap(instruction, MAX_INSTRUCTION),
        "references": [],
    }


def _nws(attributes: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for item in attributes["Alerts"]:
        if not isinstance(item, dict) or not item.get("ID") or not item.get("Event"):
            continue
        if item.get("Status", "Actual") != "Actual" or item.get("Type") == "Cancel":
            continue
        out.append(_alert(
            alert_id=item["ID"], event=item["Event"], headline=item.get("Headline"),
            severity=_word(item.get("Severity"), SEVERITIES), certainty=item.get("Certainty"),
            onset=item.get("Onset"), until=item.get("Ends") or item.get("Expires"),
            sent=item.get("Sent"), area=item.get("AreasAffected"),
            sender="National Weather Service", description=item.get("Description"),
            instruction=item.get("Instruction"),
        ))
    return out


def _after_semicolon(value: Any) -> str:
    """The words of "8; forest-fire" or "3; orange; Severe": the last part."""
    parts = [part.strip() for part in str(value or "").split(";")]
    return parts[-1] if len(parts) > 1 else ""


def _meteoalarm(entity_id: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    attributes = state.get("attributes") or {}
    if state.get("state") != "on":
        return []
    severity = _word(attributes.get("severity"), SEVERITIES)
    if severity == "unknown":
        severity = _word(_after_semicolon(attributes.get("awareness_level")), SEVERITIES)
    event = (attributes.get("event") or _after_semicolon(attributes.get("awareness_type"))
             or attributes.get("headline"))
    if not event:
        return []
    onset = attributes.get("onset") or attributes.get("effective")
    return [_alert(
        alert_id=attributes.get("identifier") or _made_id(entity_id, event, onset),
        event=event, headline=attributes.get("headline"), severity=severity,
        urgency=attributes.get("urgency"), certainty=attributes.get("certainty"),
        onset=onset, until=attributes.get("expires"), sent=attributes.get("sent"),
        sender="MeteoAlarm", description=attributes.get("description"),
        instruction=attributes.get("instruction"),
    )]


def _dwd(entity_id: str, attributes: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        count = min(int(attributes.get("warning_count") or 0), MAX_DWD)
    except (TypeError, ValueError):
        return []
    out = []
    for number in range(1, count + 1):
        part = {
            name: attributes.get(f"warning_{number}_{name}")
            for name in ("name", "headline", "level", "start", "end", "description", "instruction")
        }
        event = part["name"] or part["headline"]
        try:
            level = int(part["level"])
        except (TypeError, ValueError):
            level = -1
        if not event or level == 0:
            continue
        out.append(_alert(
            alert_id=_made_id(entity_id, part["name"], part["start"], part["level"]),
            event=event, headline=part["headline"],
            severity=_DWD_SEVERITY.get(level, "unknown"),
            onset=part["start"], until=part["end"], area=attributes.get("region_name"),
            sender="Deutscher Wetterdienst", description=part["description"],
            instruction=part["instruction"],
        ))
    return out


def from_state(entity_id: str, state: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """The alerts one Home Assistant entity carries, in Homeframe's shape; an
    empty list for an entity of no known shape; None while the entity cannot
    be read (missing, unavailable)."""
    if not isinstance(state, dict) or state.get("state") in (None, *_GONE):
        return None
    attributes = state.get("attributes") or {}
    try:
        if isinstance(attributes.get("Alerts"), list):
            return _nws(attributes)
        if "warning_count" in attributes:
            return _dwd(entity_id, attributes)
        if entity_id.startswith("binary_sensor.") and (
            "awareness_level" in attributes or "severity" in attributes
            or state.get("state") == "off"
        ):
            return _meteoalarm(entity_id, state)
    except Exception:  # noqa: BLE001 - an entity of an odd shape gives no alerts
        log.exception("ha_weather_alerts_unreadable")
    return []


def in_order(alerts: list[dict[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """Those still in effect, once each (by id, and by event and end), most
    severe first, then most urgent, then newest."""
    seen: set[Any] = set()
    out = []
    for alert in alerts:
        until = _when(alert["until"])
        same = (alert["event"].casefold(), alert["until"])
        if (until is not None and until <= now) or alert["id"] in seen or same in seen:
            continue
        seen.update((alert["id"], same))
        out.append(alert)
    out.sort(key=lambda a: _when(a["sent"]) or datetime.min.replace(tzinfo=UTC), reverse=True)
    out.sort(key=lambda a: (SEVERITIES.index(a["severity"]), URGENCIES.index(a["urgency"])))
    return out


def wire(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The alerts as the screens get them."""
    return [{key: alert[key] for key in _WIRE} for alert in alerts[:MAX_ALERTS]]


class Watch:
    """Reads the household's chosen alert entities at each look of the local
    sources' loop, and gives what it found to the local sources (the e-ink
    band, the attention card, Homeframe's own weather entity) and to the state
    store (Home Assistant's weather entities, as their `alerts` attribute)."""

    def __init__(self, ctx: Any, *, clock: Any = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self._held: set[str] = set()
        #: What each entity last gave, kept while it cannot be read.
        self._last: dict[str, list[dict[str, Any]]] = {}

    async def tick(self) -> None:
        local = getattr(self._ctx, "local", None)
        states = getattr(self._ctx, "states", None)
        if local is None or states is None:
            return
        chosen = getattr(local.config(), "ha_alerts", None)
        wanted = set(getattr(chosen, "entities", None) or [])
        if wanted != self._held:
            try:
                if self._held - wanted:
                    await states.release(self._held - wanted)
                if wanted - self._held:
                    await states.acquire(wanted - self._held)
                self._held = set(wanted)
            except Exception:  # noqa: BLE001 - tried again at the next look
                log.exception("ha_weather_alerts_watch_failed")
            self._last = {key: value for key, value in self._last.items() if key in wanted}
        found = states.get_many(sorted(wanted)) if wanted else {}
        unread = []
        alerts: list[dict[str, Any]] = []
        for entity_id in sorted(wanted):
            got = from_state(entity_id, found.get(entity_id))
            if got is None:
                unread.append(entity_id)
                got = self._last.get(entity_id, [])
            else:
                self._last[entity_id] = got
            alerts += got
        items = in_order(alerts, now=datetime.fromtimestamp(self._clock(), UTC))
        # Read: every chosen entity has answered since the start.
        local.set_ha_alerts(items, read=all(e in self._last for e in wanted), unread=unread)
        if hasattr(states, "set_weather_alerts"):
            states.set_weather_alerts(wire(items))
