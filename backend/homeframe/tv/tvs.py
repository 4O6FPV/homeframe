"""The TVs as records: create, edit, configure, command, and report on them.

What the admin's TV routes (admin.py) do, without HTTP. Also where the things
bound at startup live (`bind()`): Home Assistant's states for the editor's
pickers, the house's rooms, and what a freshly deployed TV is told.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from datetime import datetime
from typing import Any

from homeframe.core.errors import BadRequest, Conflict, Invalid, NotFound, Unavailable
from homeframe.tv import config, defaults, health, migrate, tv_api
from homeframe.tv import store as db
from homeframe.tv.pubsub import hub
from homeframe.tv.tv_api import bundle_for, token_hash

# What a freshly deployed TV is told (tv/connection.py), bound at startup.
_connection: Any = None
# The editor's entity pickers read Homeframe's own HA connection (bound at startup).
_ha_states: Any = None
# The house's rooms (Home Assistant's areas, core/rooms.py), bound at startup:
# a TV's room is one of them, the same list the walls use.
_rooms: Any = None


# What the house can tell a new TV about its room (tv/defaults.py), bound at startup.
_facts: Any = None


def bind(*, states: Any, rooms: Any = None, connection: Any = None, facts: Any = None) -> None:
    global _ha_states, _rooms, _connection, _facts
    _ha_states = states
    _rooms = rooms
    _connection = connection
    _facts = facts


COMMANDS = {
    "set_wallpaper",
    "next_wallpaper",
    "start_screensaver",
    "open_app",
    "go_home",
    "show_message",
    "reload_config",
    "show_cameras",
    "show_camera",
    "close_overlay",
    "restart_app",
}


def _tv(tv_id: str) -> dict[str, Any]:
    rows = db.q("select * from tvs where id = ?", tv_id)
    if not rows:
        raise NotFound(f"no TV {tv_id}")
    return rows[0]


async def push_config(tv_id: str) -> bool:
    return await hub.send(tv_id, await bundle_for(_tv(tv_id)))


async def push_all() -> None:
    """Every TV's config again — after a change all of them show (pictures, icons)."""
    for tv in db.q("select id from tvs"):
        await push_config(tv["id"])


# What each TV's config last had from Home Assistant's registry (`_found_for`), so a
# registry that loads or changes after a TV was sent its config reaches it.
_found_seen: dict[str, Any] = {}


def _found_for(row: dict[str, Any]) -> dict[str, Any]:
    sent = _as_sent(json.loads(row["config"]), row["room"])
    keys = (*config.DISCOVERED, *config.FROM_FRIGATE)
    return {"entities": sent["entities"], **{k: sent.get(k) for k in keys}}


async def push_found_changes() -> list[str]:
    """Push the TVs whose found settings differ from what they last had (the TVs it reached).

    A TV that connects while the server is still loading Home Assistant's registry
    is sent no Music Assistant entry, no voice search and none of the found entity
    roles; this runs once the registry has loaded (every HA connect) and on every
    registry change, so it is sent them then, and only then. Before the registry
    has loaded there is nothing to compare, so it waits.
    """
    if not defaults.synced():
        return []
    reached = []
    for row in db.q("select id, room, config from tvs"):
        found = _found_for(row)
        if _found_seen.get(row["id"]) == found:
            continue
        _found_seen[row["id"]] = found
        # An offline TV is sent all of it when it connects.
        if hub.online(row["id"]):
            if await push_config(row["id"]):
                reached.append(row["id"])
            else:
                _found_seen.pop(row["id"], None)  # try again on the next one
    return reached


async def push_camera_changes() -> list[str]:
    """Push the connected TVs whose cameras differ from the ones they were last sent (the
    TVs it reached): Frigate's client calls this when its camera list changes, so a camera
    added to Frigate reaches the TVs that show all of them."""
    frigate = await defaults.frigate_cameras()
    reached = []
    for row in db.q("select id, config from tvs"):
        cameras = config.effective_cameras(json.loads(row["config"]), frigate)
        sent = tv_api.cameras_sent.get(row["id"])
        # A TV not sent a config yet is sent all of it when it connects.
        if sent is None or sent == cameras or not hub.online(row["id"]):
            continue
        if await push_config(row["id"]):
            reached.append(row["id"])
    return reached


def mark_camera_choices() -> list[str]:
    """Give every TV stored before the cameras had a mode (config.CAMERA_MODES) the mode
    it has been showing: its list, as chosen. Whether that list was Frigate's whole set
    when the TV was made or one a person narrowed cannot be told from it, so it is kept;
    the admin can switch a TV to all cameras. Runs at startup; the TVs it changed."""
    changed = []
    for row in db.q("select id, config from tvs"):
        cfg = json.loads(row["config"])
        if cfg.get("cameras_mode") in config.CAMERA_MODES:
            continue
        cfg["cameras_mode"] = "chosen"
        db.x("update tvs set config = ? where id = ?", json.dumps(cfg), row["id"])
        changed.append(row["id"])
    return changed


def listing() -> list[dict[str, Any]]:
    out = []
    for r in db.q("select * from tvs order by created"):
        tv = db.tv_row(r)
        tv["connected"] = hub.online(tv["id"])
        tv["legacy_app"] = migrate.on_legacy(tv)
        out.append(tv)
    return out


def _check_room(room: str) -> None:
    if _rooms is not None and _rooms.get_room(room) is None:
        raise Invalid(f"Unknown room: {room!r}")


async def create(tv_id: str, room: str, name: str, copy_from: str | None = None) -> str:
    """A new TV; its device token, which is never shown again.

    It starts from what the house has (tv/defaults.py), or as a copy of another
    TV with this room's own lights, speaker and controls.
    """
    if db.q("select id from tvs where id = ?", tv_id):
        raise Conflict("exists")
    _check_room(room)
    facts = await _facts(room) if _facts is not None else {}
    if copy_from:
        cfg = config.copied_config(json.loads(_tv(copy_from)["config"]), facts)
    else:
        cfg = config.default_config(room, facts)
    token = secrets.token_urlsafe(32)
    db.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        tv_id,
        room,
        name,
        token_hash(token),
        json.dumps(cfg),
        time.time(),
    )
    return token


def _as_sent(cfg: dict[str, Any], room: str) -> dict[str, Any]:
    """The config with the entity roles and found settings the TV is sent (the editor shows
    what the TV reads)."""
    return {
        **config.effective_settings(cfg, defaults.found_settings(room)),
        "entities": config.effective_entities(cfg.get("entities"), defaults.found_entities()),
        # Which cameras it shows, said outright for a TV stored before there was a choice.
        "cameras_mode": config.camera_mode(cfg),
    }


def get(tv_id: str) -> dict[str, Any]:
    tv = db.tv_row(_tv(tv_id))
    tv["config"] = _as_sent(tv["config"], tv["room"])
    tv["connected"] = hub.online(tv_id)
    tv["legacy_app"] = migrate.on_legacy(tv)
    return tv


async def put_config(tv_id: str, patch: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Merge a config patch, store it, push it; the config and whether it reached the TV."""
    row = _tv(tv_id)
    cfg = config.merge(json.loads(row["config"]), patch)
    db.x("update tvs set config = ? where id = ?", json.dumps(cfg), tv_id)
    return _as_sent(cfg, row["room"]), await push_config(tv_id)


async def update(tv_id: str, name: str | None, room: str | None) -> dict[str, Any]:
    """Rename a TV or move it to another room (a room from the house's list)."""
    _tv(tv_id)
    if room is not None:
        _check_room(room)
    if name is not None:
        db.x("update tvs set name = ? where id = ?", name, tv_id)
    if room is not None:
        db.x("update tvs set room = ? where id = ?", room, tv_id)
    await push_config(tv_id)
    return get(tv_id)


async def command(tv_id: str, action: str, data: dict[str, Any]) -> list[str]:
    """Send a command to one TV, or to every one (`all`); the TVs it reached."""
    if action not in COMMANDS:
        raise BadRequest(f"unknown action {action}")
    msg = {"type": "command", "id": uuid.uuid4().hex[:12], "action": action, "data": data}
    if tv_id == "all":
        return await hub.broadcast(msg)
    return [tv_id] if await hub.send(tv_id, msg) else []


async def ha_entities(domains: set[str]) -> list[dict[str, Any]]:
    """The editor's entity pickers: HA's entities in these domains."""
    if _ha_states is None:
        raise Unavailable("not connected to Home Assistant")
    try:
        states = await _ha_states()
    except Exception as exc:  # noqa: BLE001 - HA down: the picker says so
        raise Unavailable("Home Assistant did not answer") from exc
    return [
        {
            "entity_id": s["entity_id"],
            "name": s["attributes"].get("friendly_name", s["entity_id"]),
            "state": s["state"],
        }
        for s in states
        if s["entity_id"].split(".")[0] in domains
    ]


def health_report(hours: float) -> dict[str, Any]:
    """Per TV over the last `hours`: reconnects, crashes, time offline, screen and morning events;
    plus this morning's check-in."""
    since = time.time() - hours * 3600
    tvs = []
    for r in db.q("select * from tvs order by created"):
        s = health.summary(r, since)
        row = db.tv_row(r)
        s.update(
            online=hub.online(r["id"]),
            last_seen=row["last_seen"],
            version=row["app_version"],
            state=row["state"],
            morning_check=health.morning_settings(r),
        )
        tvs.append(s)
    # The house's today, in the server's local time: the zone a check-in's `day` is named in.
    # A browser's own date is another day whenever the admin is opened from another zone.
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    return {"tvs": tvs, "checkin": health.latest_checkin(), "today": today}
