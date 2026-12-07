"""The tablet app's view of the alarms: what rings on this panel, soon and now.

Carried by the agent config and every heartbeat reply (api/agent.py) so the
tablet's native fallback can ring when the page in its WebView cannot. It is
deliberately small: the next 48 hours of this panel's rings, snoozed ones at
their new time, and the ids ringing here right now.

Since #151 it also carries each alarm's rule (`rules`, with the house's
`zone` and `covered_ms`), so a tablet that stays offline longer than the 48
hours works out the later rings itself. The split is by time: up to
`covered_ms` after a reply the tablet rings exactly what `upcoming` lists
(the server knows who is away, what was snoozed and which occurrence it has
dealt with); past that it rings from the rules. The new keys are additive: an
older app reads `upcoming` and `ringing` as before, and an app that gets no
`rules` (an older server) keeps to `upcoming`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, tzinfo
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


def zone_name(zone: tzinfo) -> str | None:
    """The zone's IANA name (`America/Chicago`, `UTC`), which the tablet looks
    up in its own zone data; None for a zone without one (a fixed offset)."""
    name = getattr(zone, "key", None)
    if isinstance(name, str) and name:
        return name
    return "UTC" if zone is UTC else None


def rule(alarm: Alarm, anchor: int, zone: tzinfo, *, schedulable: bool) -> dict[str, Any]:
    """One alarm as the tablet needs it to ring by itself for weeks.

    `time` and `days` (0 = Monday) are the alarm's own, in the house's zone.
    A one-off has no pattern to work out, so it carries the one time it rings
    (`once_at`, epoch ms). `skip_at` is the occurrence "skip next" will pass.
    `enabled` is false for an alarm that is off and for a one-off that has
    had its occurrence (it is ringing or snoozed: `upcoming` has that).
    """
    first = schedule.first_after(alarm, anchor, zone) if schedulable else None
    return {
        "id": alarm.id, "label": alarm.label, "enabled": schedulable,
        "time": alarm.time, "days": list(alarm.days),
        "once_at": first if alarm.one_off else None,
        "skip_at": first if alarm.skip_next else None,
        "snooze_minutes": alarm.snooze_minutes, "sound": alarm.sound,
        "sounds": list(alarm.sounds), "rise_seconds": alarm.rise_seconds,
        "volume": alarm.volume,
    }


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
    """`{"revision", "upcoming": [...], "ringing": [ids]}` for one panel, and
    `{"zone", "covered_ms", "rules": [...]}` when the house's zone has a name.

    `alarms` are the ones that can still ring (the service's schedulable
    list); `ringing` the live rings; `by_id` every alarm, on or off.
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
    out: dict[str, Any] = {"revision": revision, "upcoming": upcoming, "ringing": now_ringing}
    name = zone_name(zone)
    if name is not None:
        can_ring = {alarm.id for alarm in alarms}
        out["zone"] = name
        out["covered_ms"] = HORIZON_MS
        out["rules"] = [
            rule(alarm, anchors.get(alarm.id, now), zone, schedulable=alarm.id in can_ring)
            for alarm in sorted(by_id.values(), key=lambda a: a.id)
            if panel_id in alarm.panels
        ]
    return out
