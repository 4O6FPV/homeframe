"""What each TV is doing — home, screensaver, or an app and whether it plays.

The TV sends it over its screens socket whenever it changes (and every ten
minutes regardless):

  activity {state, app, app_name, title, subtitle, media_state, home_visible, display, awake}

`state` is one of `home`, `screensaver`, `playing`, `paused`, `idle`. The server
keeps the latest per TV and passes it on, so nothing in Home Assistant has to
be written by hand for it:

- **Home Assistant**: an event, `homeframe_tv_activity`, with the same fields
  plus `tv`, `room`, `name` and `server` (the integration API's server id). The
  Homeframe integration turns it into each TV's **Activity** sensor at once;
  an automation can also trigger on the event itself ("lights down when a movie
  starts in the living room").
- **The integration's poll** (`GET /api/integration/v1/screens`) carries it as
  each TV's `activity`, so the sensor is right after a Home Assistant restart.
- **The other TVs**, as `{type: tv_activity, tv, room, state, title, ...}`:
  "Continue Severance? · in the bedroom" on the TV just turned on.

Before this, each TV posted it to a Home Assistant webhook that a house had to
set up in YAML (one template sensor per room). A TV still does that when the
admin has a webhook set (Setup → Network → TVs), for a house whose automations
read those sensors.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tv.pubsub import hub

log = get_logger(__name__)

EVENT = "homeframe_tv_activity"
STATES = ("home", "screensaver", "playing", "paused", "idle")
FIELDS = ("state", "app", "app_name", "title", "subtitle", "media_state", "display")
FLAGS = ("home_visible", "awake")

# tv id -> its latest activity (FIELDS + FLAGS + `updated`).
latest: dict[str, dict[str, Any]] = {}

_ctx: Any = None
_tasks: set[asyncio.Task] = set()


def bind(ctx: Any) -> None:
    global _ctx
    _ctx = ctx


def clean(msg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {k: str(msg.get(k) or "")[:200] for k in FIELDS}
    if out["state"] not in STATES:
        out["state"] = "idle"
    for flag in FLAGS:
        value = msg.get(flag)
        out[flag] = value if isinstance(value, bool) else None
    return out


def note(tv: dict[str, Any], msg: dict[str, Any]) -> dict[str, Any] | None:
    """A TV's report: kept, and passed on when it differs from the last one."""
    report = clean(msg)
    previous = {k: v for k, v in (latest.get(tv["id"]) or {}).items() if k != "updated"}
    latest[tv["id"]] = {**report, "updated": time.time()}
    if report == previous:
        return None
    payload = {"tv": tv["id"], "room": tv.get("room") or "", "name": tv.get("name") or "", **report}
    _spawn(_fire(payload))
    _spawn(_tell_tvs(tv["id"], payload))
    return payload


def for_tv(tv_id: str) -> dict[str, Any] | None:
    return latest.get(tv_id)


def others(tv_id: str) -> list[dict[str, Any]]:
    """Every other TV's latest, for a TV's config (`tv_activity`)."""
    from homeframe.tv import store as db

    rooms = {row["id"]: row["room"] for row in db.q("select id, room from tvs")}
    return [
        {
            "tv": other,
            "room": rooms.get(other, ""),
            **{k: v for k, v in report.items() if k != "updated"},
        }
        for other, report in latest.items()
        if other != tv_id and other in rooms
    ]


def _spawn(coro: Any) -> None:
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _fire(payload: dict[str, Any]) -> None:
    ha = getattr(_ctx, "ha", None)
    if ha is None or not getattr(ha, "is_connected", False):
        return
    tokens = getattr(_ctx, "api_tokens", None)
    try:
        server = tokens.server_id() if tokens is not None else ""
        await ha.send_command(
            "fire_event", event_type=EVENT, event_data={**payload, "server": server}
        )
    except Exception as exc:  # noqa: BLE001 - advisory: the integration's poll catches up
        log.info("tv_activity_event_not_sent", tv=payload["tv"], error=str(exc))


async def _tell_tvs(source: str, payload: dict[str, Any]) -> None:
    for tv_id in list(hub.sockets):
        if tv_id != source:
            await hub.send(tv_id, {"type": "tv_activity", **payload})
