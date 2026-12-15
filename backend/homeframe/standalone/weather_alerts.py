"""Official weather alerts from the US National Weather Service (#62).

With the National Weather Service chosen for the forecast
(standalone/weather_providers.py), Homeframe also reads the watches, warnings
and advisories in effect for the house's point:

    GET https://api.weather.gov/alerts/active?point=<lat>,<lon>

and puts them on `weather.homeframe` as the `alerts` attribute, most severe
first, so the screens show a banner and the full text without asking anyone
themselves. Another service, or a place NWS does not cover: nothing is asked
and nothing is shown.

What the service asks, and how it is kept (api.weather.gov's documentation
and OpenAPI description, read December 2026):

- a User-Agent naming the application: the provider's own, the project's
  address and never a household's;
- the rate limit is not published ("reasonable"); an answer says how long it
  may be cached (`Cache-Control: max-age`, `Expires`). Homeframe waits that
  long and never less than `MIN_SECONDS`, and after a failed read
  `RETRY_SECONDS`;
- a point outside its area is answered 400: that place is not asked again.

An alert is a CAP message. Its `severity` is Extreme, Severe, Moderate, Minor
or Unknown; `ends` is when the event is expected to end and `expires` when the
message stops being valid, so "until" is `ends`, else `expires`. An update is
a new message with a new id whose `references` name the ones it replaces.
Only `status: Actual` is shown (never Test, Exercise, System or Draft).

The alert's words (event, headline, description, instruction) are the
service's, shown as given: Homeframe only joins the lines a paragraph was
wrapped into, so it wraps to the screen instead.

`Announcer` raises Severe and Extreme alerts as a house alert
(alerts/house.py: the walls' attention card, the TVs' chip) when the household
turned that on: once per event, an update only when its severity rose, never
in a room whose screens are in their quiet hours unless it is Extreme, and
taken down when the alert ends or is canceled. What it told is kept in the
store, so a restart tells nothing twice. A wall screen whose owner asked
(`ScreenPolicy.wake_for_weather`) is woken when the card is raised.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone import weather_providers
from homeframe.standalone.weather import WeatherError

log = get_logger(__name__)

URL = "https://api.weather.gov/alerts/active"
NAME = weather_providers.NAMES["nws"]
#: Never asked more often than this, whatever the answer's cache headers allow.
MIN_SECONDS = 5 * 60
#: A failed read is tried again after this.
RETRY_SECONDS = 2 * 60
#: With no good read for this long, an alert that names no end is dropped.
STALE_SECONDS = 3600
#: The most alerts sent to the screens, and the most of each alert's words.
MAX_ALERTS = 12
MAX_DESCRIPTION = 6000
MAX_INSTRUCTION = 3000

#: Most severe first (CAP's severity), then most urgent (CAP's urgency).
SEVERITIES = ("extreme", "severe", "moderate", "minor", "unknown")
URGENCIES = ("immediate", "expected", "future", "past", "unknown")
#: The severities the attention card may be raised for.
LOUD = ("extreme", "severe")

_WIRE = ("id", "event", "headline", "severity", "urgency", "certainty", "onset", "until",
         "sent", "area", "sender", "description", "instruction")
_MAX_AGE = re.compile(r"max-age=(\d+)")
#: A line this long that is followed by more words was wrapped, not ended.
_WRAPPED = 55


def _when(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _word(value: Any, known: tuple[str, ...]) -> str:
    word = str(value or "").strip().lower()
    return word if word in known else "unknown"


def unwrap(value: Any, limit: int) -> str:
    """The service's words with a paragraph's wrapped lines joined: a full line
    followed by more text runs on; a short line, a blank one and a line that
    starts a list item ("* WHAT...") stay as they are."""
    lines = [line.rstrip() for line in str(value or "").strip().splitlines()]
    out: list[str] = []
    for line in lines:
        previous = out[-1] if out else ""
        if (
            len(previous) >= _WRAPPED
            and line
            and not line[0].isspace()
            and line[0] not in "*-."
        ):
            out[-1] = f"{previous} {line}"
        else:
            out.append(line)
    return "\n".join(out)[:limit]


def parse(payload: Any, *, now: datetime) -> list[dict[str, Any]]:
    """The alerts in effect in an `/alerts/active` answer (GeoJSON), in order:
    most severe, then most urgent, then newest. One that another replaces
    (`references`), one that is not `Actual`, a cancellation and one that has
    ended are left out."""
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        raise WeatherError(f"{NAME}'s answer could not be read.", code="unreadable")
    found: dict[str, dict[str, Any]] = {}
    replaced: set[str] = set()
    for feature in features:
        about = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(about, dict):
            continue
        alert_id = str(about.get("id") or feature.get("id") or "")[:200]
        if not alert_id or about.get("status") != "Actual" or about.get("messageType") == "Cancel":
            continue
        until = _when(about.get("ends")) or _when(about.get("expires"))
        if until is not None and until <= now:
            continue
        references = [
            str(item.get("identifier") or "")[:200]
            for item in about.get("references") or []
            if isinstance(item, dict) and item.get("identifier")
        ]
        replaced.update(references)
        sent = _when(about.get("sent"))
        onset = _when(about.get("onset")) or _when(about.get("effective"))
        event = str(about.get("event") or "").strip()[:120]
        found[alert_id] = {
            "id": alert_id,
            "event": event or "Weather alert",
            "headline": str(about.get("headline") or "").strip()[:400],
            "severity": _word(about.get("severity"), SEVERITIES),
            "urgency": _word(about.get("urgency"), URGENCIES),
            "certainty": str(about.get("certainty") or "").strip().lower()[:20],
            "onset": onset.isoformat() if onset else None,
            "until": until.isoformat() if until else None,
            "sent": sent.isoformat() if sent else None,
            "area": str(about.get("areaDesc") or "").strip()[:400],
            "sender": str(about.get("senderName") or "").strip()[:120],
            "description": unwrap(about.get("description"), MAX_DESCRIPTION),
            "instruction": unwrap(about.get("instruction"), MAX_INSTRUCTION),
            "references": references,
        }
    alerts = [alert for alert_id, alert in found.items() if alert_id not in replaced]
    alerts.sort(key=lambda a: _when(a["sent"]) or datetime.min.replace(tzinfo=UTC), reverse=True)
    alerts.sort(key=lambda a: (SEVERITIES.index(a["severity"]), URGENCIES.index(a["urgency"])))
    return alerts


def next_read(response: httpx.Response, now: float) -> float:
    """When the answer may be asked for again: what its cache headers say, and
    never sooner than `MIN_SECONDS`."""
    wait = 0.0
    found = _MAX_AGE.search(response.headers.get("cache-control", ""))
    if found:
        wait = float(found.group(1))
    try:
        wait = max(wait, parsedate_to_datetime(response.headers["expires"]).timestamp() - now)
    except (KeyError, TypeError, ValueError):
        pass
    return now + max(MIN_SECONDS, min(wait, 24 * 3600.0))


class Feed:
    """The alerts for one point, and when they may be read again."""

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self.items: list[dict[str, Any]] = []
        #: Why the last read failed ("" when it did not).
        self.error = ""
        self._spot: tuple[float, float] | None = None
        self._next = 0.0
        self._read_at = 0.0
        self._outside = False

    @property
    def read(self) -> bool:
        """Whether the service has answered for this place since the start."""
        return self._outside or self._read_at > 0

    def wire(self) -> list[dict[str, Any]]:
        """The alerts as the screens get them."""
        return [{key: alert[key] for key in _WIRE} for alert in self.items[:MAX_ALERTS]]

    async def refresh(
        self,
        latitude: float,
        longitude: float,
        *,
        now: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        spot = (round(latitude, 4), round(longitude, 4))
        if spot != self._spot:
            self.clear()
            self._spot = spot
        if not self._outside and now >= self._next:
            try:
                await self._read(spot, now, transport)
            except WeatherError as exc:
                self.error = str(exc)
                self._next = now + RETRY_SECONDS
                log.info("weather_alerts_failed", code=exc.code)
        self._prune(now)

    async def _read(
        self, spot: tuple[float, float], now: float, transport: httpx.AsyncBaseTransport | None
    ) -> None:
        response = await weather_providers._get(  # noqa: SLF001 - the providers' one way out
            URL,
            name=NAME,
            params={"point": f"{spot[0]},{spot[1]}"},
            headers={"Accept": "application/geo+json"},
            transport=transport,
        )
        if response.status_code in (400, 404):
            # Not a place the service covers: nothing to show, and not asked again.
            self._outside = True
            self.items = []
            self.error = ""
            return
        if response.status_code == 429:
            raise WeatherError(f"{NAME} asked Homeframe to slow down.", code="busy")
        if response.status_code != 200:
            raise WeatherError(f"{NAME} answered {response.status_code}.")
        payload = weather_providers._json(response, NAME)  # noqa: SLF001
        self.items = parse(payload, now=datetime.fromtimestamp(now, UTC))
        self.error = ""
        self._read_at = now
        self._next = next_read(response, now)

    def _prune(self, now: float) -> None:
        """Without a new answer, an alert still goes when it ends."""
        moment = datetime.fromtimestamp(now, UTC)
        stale = now - self._read_at > STALE_SECONDS

        def live(alert: dict[str, Any]) -> bool:
            until = _when(alert["until"])
            return not stale if until is None else until > moment

        self.items = [alert for alert in self.items if live(alert)]


# --- the attention card -------------------------------------------------------------

KEY_PREFIX = "weather-alert-"
#: A card with an end stays no longer than this without being raised again.
MAX_CARD_SECONDS = 24 * 3600


#: Where what was told is kept across a restart: one record, no history.
TOLD_COLLECTION = "weather_alerts_told"
TOLD_ID = "told"
#: The most alert ids remembered for one event (an event updated all day).
MAX_TOLD_IDS = 60


@dataclass
class _Told:
    """One event the household was told about."""

    key: str
    rank: int
    event: str
    ids: set[str] = field(default_factory=set)
    rooms: set[str] = field(default_factory=set)
    #: When this is forgotten if the alert is not seen again (epoch seconds):
    #: the alert's own end, or a day after it was last seen with none.
    until: float = 0.0
    #: Somebody dismissed the card (or it ran out): a restart does not put it back.
    dismissed: bool = False
    #: Read from the store and not seen in the feed since.
    restored: bool = False

    def record(self) -> dict[str, Any]:
        return {
            "key": self.key, "rank": self.rank, "event": self.event,
            "ids": sorted(self.ids)[:MAX_TOLD_IDS], "rooms": sorted(self.rooms),
            "until": self.until, "dismissed": self.dismissed,
        }


def _rank(alert: dict[str, Any]) -> int:
    """Higher is more severe."""
    return len(SEVERITIES) - SEVERITIES.index(alert["severity"])


async def _guarded_tv_wake(tvs: Any, alert: dict[str, Any], rooms: set[str]) -> None:
    try:
        await tvs.wake(alert, rooms)
    except Exception:  # noqa: BLE001 - a TV that cannot be woken is a TV, not the walls
        log.exception("weather_alert_tv_wake_failed")


class Announcer:
    """Severe and Extreme alerts on the attention card, when the household asked.

    - Once per event: an update (the same id, one it references, or the same
      kind of event while that is still in effect) changes nothing on the
      screens unless its severity rose.
    - Quiet hours, as for a message (messages/world.py): a room that is asleep,
      or whose screen is in its night, is not shown a Severe alert; it is when
      the room wakes, if the alert still stands and nobody dismissed it. An
      Extreme alert goes to every screen at once.
    - Gone when the alert ends, is canceled, or stops being Severe.
    - The same for the alerts read from Home Assistant's alert entities
      (standalone/ha_alerts.py), when the household asked for those, and for
      DWD's and MeteoAlarm's (standalone/eu_alerts.py) under the place's own
      switch.
    - A wall screen that asked (`ScreenPolicy.wake_for_weather`, off unless
      its owner turned it on) is woken when a card is raised for its room:
      through the screen scheduler, as a rule or the morning does, so its own
      idle rule rests it again. In its quiet hours it is left dark, unless the
      alert is Extreme and the screen also asked for that
      (`wake_for_weather_at_night`). No sound, no brightness change.
    - A TV that asked is woken then too (tv/weather_alerts.py, #240), by the
      same rule, with its own quiet hours.

    What was told is kept in the store (`TOLD_COLLECTION`) until the alert
    ends: after a restart, an alert still in effect is not told again. Its
    card is put back on the walls (unless it was dismissed) without a TV chip
    and without waking a screen. Until the service has answered once, what
    was told is kept rather than taken for ended.
    """

    def __init__(self, ctx: Any, *, clock: Any = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self._told: list[_Told] = []
        self._saved: list[dict[str, Any]] | None = None
        self._tv_wakes: set[asyncio.Task[None]] = set()
        self._load()

    # --- kept across a restart -------------------------------------------------------

    def _collection(self) -> Any:
        store = getattr(self._ctx, "store", None)
        if store is None:
            return None
        try:
            return store.collection(TOLD_COLLECTION, revisions=False)
        except Exception:  # noqa: BLE001 - a store that cannot keep it: memory only
            log.exception("weather_alert_told_store_failed")
            return None

    def _load(self) -> None:
        collection = self._collection()
        if collection is None:
            return
        try:
            records = list(dict(collection.get(TOLD_ID)).get("told") or [])
        except Exception:  # noqa: BLE001 - nothing was ever told
            return
        now = self._clock()
        for record in records:
            try:
                told = _Told(
                    key=str(record["key"]), rank=int(record["rank"]), event=str(record["event"]),
                    ids={str(i) for i in record.get("ids") or []},
                    rooms={str(r) for r in record.get("rooms") or []},
                    until=float(record.get("until") or 0),
                    dismissed=bool(record.get("dismissed")), restored=True,
                )
            except (KeyError, TypeError, ValueError):
                continue
            if told.key.startswith(KEY_PREFIX) and told.until > now:
                self._told.append(told)
        self._saved = [told.record() for told in self._told]

    def _save(self) -> None:
        records = [told.record() for told in self._told]
        if records == (self._saved or []):
            return
        collection = self._collection()
        if collection is None:
            return
        try:
            collection.put(TOLD_ID, {"told": records})
            self._saved = records
        except Exception:  # noqa: BLE001 - told in memory all the same
            log.exception("weather_alert_told_save_failed")

    def _seen(self, told: _Told, alert: dict[str, Any], now: float) -> None:
        """When it may be forgotten: the alert's end, else a day from now
        (moved on only when half of that has gone, to keep the store quiet)."""
        until = _when(alert["until"])
        if until is not None:
            told.until = until.timestamp()
        elif told.until - now < MAX_CARD_SECONDS / 2:
            told.until = now + MAX_CARD_SECONDS

    # --- each look -------------------------------------------------------------------

    async def tick(self) -> None:
        local = getattr(self._ctx, "local", None)
        house = getattr(self._ctx, "house", None)
        if local is None or house is None:
            return
        now = self._clock()
        config = local.config()
        place = config.weather
        nws = place is not None and place.alerts and place.alerts_announce
        # Those read directly in Europe (standalone/eu_alerts.py): each source
        # gives none unless it is on.
        europe = getattr(local, "europe", None)
        eu = bool(place is not None and place.alerts_announce and europe is not None)
        # Those read from Home Assistant's alert entities (standalone/ha_alerts.py).
        chosen = getattr(config, "ha_alerts", None)
        ha = bool(getattr(chosen, "announce", False) and getattr(chosen, "entities", None))
        found = [
            *(local.alerts.items if nws else []),
            *(europe.items if eu else []),
            *(getattr(local, "ha_alerts", []) if ha else []),
        ]
        loud = sorted(
            (a for a in found if a["severity"] in LOUD),
            key=lambda a: SEVERITIES.index(a["severity"]),
        )
        standing: list[_Told] = []
        for alert in loud:  # most severe first
            ids = {alert["id"], *alert["references"]}
            told = next(
                (t for t in self._told if t.ids & ids or t.event == alert["event"].casefold()),
                None,
            )
            if told is not None and _rank(alert) <= told.rank:
                told.ids |= ids
                self._seen(told, alert, now)
                if told not in standing:
                    standing.append(told)
                    if told.restored:
                        # Told before the restart: its card comes back, quietly.
                        told.restored = False
                        if not told.dismissed:
                            self._raise(house, told, alert, told.rooms, tvs=False)
                    elif told.key not in house.alerts:
                        told.dismissed = True
                    self._widen(house, told, alert)
                continue
            rooms = self._rooms(alert["severity"] == "extreme")
            if rooms is None:
                # Every screen is in its quiet hours: it waits.
                if told is not None and told not in standing:
                    standing.append(told)
                continue
            if told is not None:
                # Its severity rose: the old card goes, a new one is raised.
                await house.dismiss(told.key, caller="weather")
                self._told.remove(told)
                if told in standing:
                    standing.remove(told)
            new = _Told(
                key=KEY_PREFIX + hashlib.sha256(alert["id"].encode()).hexdigest()[:12],
                rank=_rank(alert),
                event=alert["event"].casefold(),
                ids=ids,
                rooms=rooms,
            )
            self._seen(new, alert, now)
            self._raise(house, new, alert, rooms)
            self._wake(alert, rooms)
            self._wake_tvs(alert, rooms)
            self._told.append(new)
            standing.append(new)
            log.info("weather_alert_told", severity=alert["severity"], rooms=sorted(rooms))
        # Before the service's first answer since the start, what the store
        # remembers is still in effect as far as anyone knows.
        unread = (
            (nws and not getattr(local.alerts, "read", True))
            or (eu and not getattr(europe, "read", True))
            or (ha and not getattr(local, "ha_alerts_read", True))
        )
        for told in [t for t in self._told if t not in standing]:
            if told.restored and unread and told.until > now:
                continue
            # Ended, canceled, no longer Severe, or the household turned this off.
            await house.dismiss(told.key, caller="weather")
            self._told.remove(told)
        self._save()

    def _wake(self, alert: dict[str, Any], rooms: set[str]) -> None:
        """Wake the wall screens that asked to be woken for this (see the class)."""
        screens = getattr(self._ctx, "screens", None)
        if screens is None or not hasattr(screens, "force"):
            return
        from homeframe.messages.world import _panel_quiet  # noqa: PLC0415

        try:
            panels = list(self._ctx.panels.list())
        except Exception:  # noqa: BLE001 - screens that cannot be listed are not woken
            return
        told = {room.casefold() for room in rooms}
        for panel in panels:
            policy = getattr(panel, "screen", None)
            if not getattr(policy, "wake_for_weather", False):
                continue
            if "all" not in told and (getattr(panel, "room_id", None) or "").casefold() not in told:
                continue
            if _panel_quiet(self._ctx, panel) and not (
                alert["severity"] == "extreme"
                and getattr(policy, "wake_for_weather_at_night", False)
            ):
                log.info("weather_alert_wake_left", panel=panel.id, reason="quiet hours")
                continue
            try:
                screens.force(panel.id, "awake", source="weather")
                log.info("weather_alert_woke", panel=panel.id, severity=alert["severity"])
            except Exception:  # noqa: BLE001 - the card is up all the same
                log.exception("weather_alert_wake_failed", panel=panel.id)

    def _wake_tvs(self, alert: dict[str, Any], rooms: set[str]) -> None:
        """Wake the TVs that asked (tv/weather_alerts.py, #240), in a task: a
        TV is woken over ADB, which may take seconds, and the walls do not wait."""
        tvs = getattr(self._ctx, "tv_weather", None)
        if tvs is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(_guarded_tv_wake(tvs, alert, set(rooms)))
        self._tv_wakes.add(task)
        task.add_done_callback(self._tv_wakes.discard)

    def _raise(self, house: Any, told: _Told, alert: dict[str, Any], rooms: set[str],
               *, tvs: bool = True) -> None:
        until = _when(alert["until"])
        left = int((until - datetime.now(UTC)).total_seconds()) if until else 0
        house.raise_alert(
            key=told.key,
            title=alert["event"],
            message=alert["headline"],
            kind="weather",
            severity="critical" if alert["severity"] == "extreme" else "warn",
            rooms=sorted(rooms),
            seconds=max(60, min(left, MAX_CARD_SECONDS)) if until else 0,
            tvs=tvs,
        )

    def _widen(self, house: Any, told: _Told, alert: dict[str, Any]) -> None:
        """A room that was asleep and is awake now gets the card too, unless
        somebody dismissed it meanwhile."""
        if "all" in told.rooms or told.key not in house.alerts:
            return
        rooms = self._rooms(False)
        if rooms is None or rooms <= told.rooms:
            return
        new = rooms - told.rooms
        told.rooms = {"all"} if "all" in rooms else told.rooms | rooms
        self._raise(house, told, alert, told.rooms, tvs=False)
        held = house.alerts[told.key]
        house.send_tvs(
            {"action": "show_alert", "data": {
                "key": held.key, "kind": held.kind, "title": held.title,
                "message": held.message, "camera": "", "seconds": 0, "actions": [],
            }},
            None if "all" in new else sorted(new),
        )

    def _rooms(self, extreme: bool) -> set[str] | None:
        """The rooms to tell: every one ({"all"}) for an Extreme alert or a
        house with nobody asleep, else the rooms whose screens are awake; None
        when there is none. A screen with no room is reached only by "all"."""
        if extreme:
            return {"all"}
        from homeframe.messages.world import _panel_quiet  # noqa: PLC0415

        try:
            panels = list(self._ctx.panels.list())
        except Exception:  # noqa: BLE001 - screens that cannot be listed are all told
            return {"all"}
        quiet = [panel for panel in panels if _panel_quiet(self._ctx, panel)]
        if not quiet:
            return {"all"}
        asleep = {panel.room_id for panel in quiet if panel.room_id}
        awake = {
            panel.room_id for panel in panels
            if panel not in quiet and panel.room_id and panel.room_id not in asleep
        }
        return awake or None
