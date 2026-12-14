"""Official weather alerts on the TVs (#240).

The alerts are the ones the walls show (standalone/hub.py `official_alerts`:
the National Weather Service's for the house's place, and those read from
Home Assistant's alert entities). Two things a TV can do with them, each off
for every TV until its editor turns it on (tv/config.py BASE):

- `weather_alerts`: the alerts in effect go to the TV in its config
  (`weather_alerts`, the first few, most severe first: what, how severe, until
  when, and the full text: who sent it, what it says and what to do). Its
  home screen says the first in its "Weather and house alerts" line and its
  weather screen says it under the conditions, where OK opens the full text.
  When the alerts change, the TVs that show them are sent a new config; no
  other TV is.
- `wake_for_weather`: the TV is woken (ADB's wake key, the server's own
  device-control path, as Watch on TV wakes it) when a Severe or Extreme
  alert's attention card is raised for its room (standalone/weather_alerts.py
  `Announcer`): once per alert, never for a lesser one. In its quiet hours it
  is left off, unless the alert is Extreme and the TV also asked for that
  (`wake_for_weather_at_night`).

A TV's quiet hours: its room is asleep, a wall screen in its room is in its
night, or the clock is inside the TV's own bedtime hours (`bedtime.after` to
`bedtime.until`, 22:00 to 06:00 unless changed; they count here whether or not
the TV dims for bedtime). So a TV with nothing else set up still has a night.

Waking only turns the picture on: no sound, and nothing is opened. The alert's
chip is the house alert's own (alerts/house.py), sent as before.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: The most alerts a TV is sent: its line says the first and counts the rest.
MAX_ALERTS = 3
#: What of an alert a TV is sent: the line's words, and the full text its
#: weather screen opens (#240), each cut to its own length.
_SENT = {"event": 200, "headline": 200, "severity": 200, "until": 200, "sender": 200,
         "description": 4000, "instruction": 2000}
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
#: A TV's night when its config names none (tv/config.py BASE `bedtime`).
NIGHT = ("22:00", "06:00")


def for_screen(alerts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The alerts as a TV is sent them: the first few, each with its text cut
    to what a TV screen can page through."""
    out = []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        out.append({key: str(alert.get(key) or "")[:most] for key, most in _SENT.items()})
        if len(out) == MAX_ALERTS:
            break
    return out


def _minutes(text: Any, default: str) -> int:
    match = _TIME.match(text) if isinstance(text, str) else None
    if match is None:
        match = _TIME.match(default)
        assert match is not None
    return int(match.group(1)) * 60 + int(match.group(2))


def in_bedtime(cfg: dict[str, Any], now: datetime) -> bool:
    """Whether the clock is inside the TV's bedtime hours (through midnight
    when they run past it). Hours that are not times are the usual ones; the
    same time twice is no night."""
    bedtime = cfg.get("bedtime") if isinstance(cfg.get("bedtime"), dict) else {}
    after = _minutes(bedtime.get("after"), NIGHT[0])
    until = _minutes(bedtime.get("until"), NIGHT[1])
    minute = now.hour * 60 + now.minute
    if after == until:
        return False
    if after < until:
        return after <= minute < until
    return minute >= after or minute < until


def _config(row: dict[str, Any]) -> dict[str, Any]:
    try:
        cfg = json.loads(row.get("config") or "{}")
    except (TypeError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _rows() -> list[dict[str, Any]]:
    from homeframe.tv import store as db  # noqa: PLC0415

    return db.q("select id, room, config from tvs")


async def _adb_wake(tv_id: str) -> str | None:
    from homeframe.tv.watch_link import TvWatchLink  # noqa: PLC0415

    return await TvWatchLink().wake(tv_id)


async def _push(tv_id: str) -> bool:
    from homeframe.tv import tvs  # noqa: PLC0415

    return await tvs.push_config(tv_id)


def _local_now() -> datetime:
    from homeframe.rules.screen import local_now  # noqa: PLC0415

    return local_now()


class TvWeatherAlerts:
    """The alert line's alerts for a TV's config, and waking the TVs that asked."""

    def __init__(
        self,
        ctx: Any,
        *,
        rows: Callable[[], list[dict[str, Any]]] = _rows,
        wake: Callable[[str], Awaitable[str | None]] = _adb_wake,
        push: Callable[[str], Awaitable[Any]] = _push,
        now: Callable[[], datetime] = _local_now,
    ) -> None:
        self._ctx = ctx
        self._rows = rows
        self._wake = wake
        self._push = push
        self._now = now
        self._sent: list[dict[str, Any]] | None = None

    # --- the line ----------------------------------------------------------------

    def current(self) -> list[dict[str, Any]]:
        """The official alerts in effect, as a TV is sent them; [] when they
        cannot be read."""
        local = getattr(self._ctx, "local", None)
        if local is None or not hasattr(local, "official_alerts"):
            return []
        try:
            return for_screen(local.official_alerts())
        except Exception:  # noqa: BLE001 - no line is no line; the TV's config still goes
            log.exception("tv_weather_alerts_unreadable")
            return []

    def for_tv(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        """What this TV's config carries: the alerts, for a TV that shows them."""
        return self.current() if cfg.get("weather_alerts") is True else []

    async def tick(self) -> None:
        """At every look of the refresh loop: when the alerts changed, the TVs
        that show them get a new config. Nothing is sent to any other TV."""
        now = self.current()
        if now == self._sent or (self._sent is None and not now):
            self._sent = now
            return
        self._sent = now
        try:
            rows = self._rows()
        except Exception:  # noqa: BLE001 - no TV store is no TVs
            return
        for row in rows:
            if _config(row).get("weather_alerts") is not True:
                continue
            try:
                await self._push(row["id"])
            except Exception:  # noqa: BLE001 - one TV that cannot be told is one TV
                log.exception("tv_weather_alerts_push_failed", tv=row.get("id"))

    # --- waking ------------------------------------------------------------------

    def quiet(self, row: dict[str, Any], cfg: dict[str, Any]) -> bool:
        """Whether the TV is in its quiet hours (see the module)."""
        from homeframe.messages.world import _panel_quiet, room_asleep  # noqa: PLC0415

        room = str(row.get("room") or "")
        if in_bedtime(cfg, self._now()):
            return True
        if room and room_asleep(self._ctx, room):
            return True
        try:
            panels = list(self._ctx.panels.list())
        except Exception:  # noqa: BLE001 - walls that cannot be listed say nothing
            panels = []
        return any(
            _panel_quiet(self._ctx, panel)
            for panel in panels
            if room and (getattr(panel, "room_id", None) or "").casefold() == room.casefold()
        )

    async def wake(self, alert: dict[str, Any], rooms: Iterable[str]) -> list[str]:
        """Wake the TVs that asked, in the rooms the alert's card was raised
        for ("all": every room). The TVs woken."""
        told = {str(room).casefold() for room in rooms}
        try:
            rows = self._rows()
        except Exception:  # noqa: BLE001 - no TV store is no TVs
            return []
        woke: list[str] = []
        for row in rows:
            cfg = _config(row)
            if cfg.get("wake_for_weather") is not True:
                continue
            if "all" not in told and str(row.get("room") or "").casefold() not in told:
                continue
            extreme_at_night = (
                alert.get("severity") == "extreme" and cfg.get("wake_for_weather_at_night") is True
            )
            try:
                quiet = self.quiet(row, cfg)
            except Exception:  # noqa: BLE001 - hours that cannot be read are quiet ones
                log.exception("tv_weather_quiet_unreadable", tv=row.get("id"))
                quiet = True
            if quiet and not extreme_at_night:
                log.info("weather_alert_tv_wake_left", tv=row["id"], reason="quiet hours")
                continue
            try:
                problem = await self._wake(row["id"])
            except Exception as exc:  # noqa: BLE001 - the chip is up all the same
                problem = str(exc)
            if problem:
                log.warning("weather_alert_tv_wake_failed", tv=row["id"], error=problem)
                continue
            log.info("weather_alert_tv_woke", tv=row["id"], severity=alert.get("severity"))
            woke.append(row["id"])
        return woke
