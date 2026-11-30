"""The tablet app's view of the alarms: what rings on this panel, soon and now.

Carried by the agent config and every heartbeat reply (api/agent.py) so the
tablet's native fallback can ring when the page in its WebView cannot. It is
deliberately small: the next 48 hours of this panel's rings, snoozed ones at
their new time, and the ids ringing here right now.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import tzinfo
from typing import Any

from homeframe.alarms import schedule
from homeframe.alarms.model import Alarm

HORIZON_MS = 48 * schedule.HOUR_MS


def entry(alarm: Alarm, at: int, sound: str | None = None) -> dict[str, Any]:
    """One ring. `sound` is the sound's id; its file is
    `/api/alarms/sounds/<sound>/file`, which the tablet keeps a copy of so it
    can ring with it when the server cannot be reached."""
    return {"id": alarm.id, "at": at, "label": alarm.label,
            "snooze_minutes": alarm.snooze_minutes, "sound": sound or alarm.sound_at(at),
            "rise_seconds": alarm.rise_seconds, "volume": alarm.volume}


def block(
    panel_id: str,
    *,
    alarms: list[Alarm],
    ringing: list[dict[str, Any]],
    by_id: Mapping[str, Alarm],
    anchors: Mapping[str, int],
    revision: int,
    now: int,
    zone: tzinfo,
    presence: Mapping[str, str | None],
) -> dict[str, Any]:
    """`{"revision", "upcoming": [...], "ringing": [ids]}` for one panel.

    `alarms` are the ones that can still ring (the service's schedulable
    list); `ringing` the live rings.
    """
    upcoming = []
    for alarm in alarms:
        if panel_id not in alarm.panels:
            continue
        for at in schedule.rings_within(alarm, anchors[alarm.id], now + HORIZON_MS,
                                        zone, presence):
            upcoming.append(entry(alarm, at))
    for ring in ringing:
        alarm = by_id.get(ring["alarm_id"])
        if alarm and ring.get("snoozed_until") and panel_id in ring["panels"]:
            upcoming.append(entry(alarm, int(ring["snoozed_until"]), ring.get("sound")))
    upcoming.sort(key=lambda e: (e["at"], e["id"]))
    # Ringing here right now (not snoozed): the tablet's native alarm polls its
    # config while it rings and stops when its id is gone, which is how a
    # Dismiss pressed on another screen silences the nightstand.
    now_ringing = [r["alarm_id"] for r in ringing
                   if not r.get("snoozed_until") and panel_id in r["panels"]]
    return {"revision": revision, "upcoming": upcoming, "ringing": now_ringing}
