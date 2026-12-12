"""Whether each TV set is actually on, from its box's HDMI hot-plug, for Home Assistant.

The bedroom TCL has two power paths that don't know about each other: the Shield
switches it over HDMI-CEC when it sleeps, and Harmony has only a PowerToggle and goes by
what it last did. Harmony's "off" after the Shield had already switched the TV off turned
it back ON (2026-10-28 09:00). The box's own HDMI-CEC service sees the TV come and go as
hot-plug events, even while the box sleeps, but no app may read them; ADB can, so the
server reads them here and publishes `binary_sensor.<tv>_tv_screen` over MQTT.

What decides, from `dumpsys hdmi_control`'s ring of recent events (the box's clock):
- the TV's own messages (CEC source 0). <Standby> or a power status of standby: off.
  Messages only a TV that is on sends (ON_MESSAGES): on; while on, the TCL asks the box
  for its power status every minute. Not its other chatter: the living-room LG
  broadcasts its vendor id every 10 s in standby.
- hot-plug: connected=false is off; connected=true is on. Hot-plug alone lags: the TCL
  keeps HDMI up for up to two minutes after standby (2026-10-28 13:30 -> 13:32).
- the box's own <Standby> proves nothing: the TCL ignored it (13:29:40).
An "on" with no word from the TV for 3 minutes becomes unknown (None), so nothing acts on
a stale "on"; "off" stands (an off TV says nothing). Kept on disk across restarts.

LG sets (office, living room) say nothing useful over CEC: they chatter in standby.
Home Assistant's own webOS entity decides for them first (`tv_set.ha_entity`, or, left
out, the one webOS media_player whose HA device has the set's `tv_set.mac`): HA holds a
session with the set and is told of every power change, and showed off within seconds
each time (2026-11-27), where the port below mistook the office set's standby for on.
HA's on is on; off, unavailable or standby is off; anything else (unknown, no such
entity, HA not connected) falls back to asking the set itself.

Asking the set (TV config `tv_set: {kind: webos, host}`): webOS's control port answers
only while the set is on (opens within 3 s of power-on, closes within ~9 s of power-off,
measured 2026-10-28, when HA's webOS entity still lagged by minutes). Off needs
two silent reads in a row, so one lost packet is not an "off". An open port is not
enough: the living-room set keeps 3000/3001 accepting connections in standby but never
answers them (2026-11-26; the stuck "on" turned the TV back on after a remote off), so
the set must reply to a request on either port within ANSWER_S. And a reply is not
enough either: the office set in standby answers on 3001 with 101 Switching Protocols
too, then closes the socket at once ("Try Again Later (EWS)", close code 1008, within
20 ms); on, it holds the socket open, waiting for a register message (2026-11-27). So on
is a 101 that stays open for SETTLE_S.

The bedroom has no `tv_set`: its reading is the Shield's CEC ring above, which is None
until the TV has said something recent (and an "on" goes stale to None after
ON_FRESH_S). None is "not known", never "on": `screen_on` then asks the box's awake
report, and music mode treats a None it had to wake as off when it leaves.

The set's address can change (its DHCP is the UniFi gateway, which cannot reserve
without a subscription): with `tv_set.mac`, the room's own box, on the same network,
is asked where that MAC is now (its neighbor table), and the config follows it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import ssl
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tv import adb, store
from homeframe.tv import platform as tv_platform

log = get_logger(__name__)

INTERVAL_S = 10
ON_FRESH_S = 180
WEBOS_PORT = 3000
WEBOS_TLS_PORT = 3001
ANSWER_S = 3
SETTLE_S = 1.0
OFF_AFTER_MISSES = 2
FOLLOW_EVERY_S = 600
_followed: dict[str, float] = {}
ON_MESSAGES = {
    "Give Device Power Status",
    "Request Active Source",
    "Active Source",
    "Set Stream Path",
    "Routing Change",
}
EVENT = re.compile(
    r"\[([RH])\] time=(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:\.\d+)? "
    r"(?:message=<([^>]+)> 0([0-9A-F]):([0-9A-F:]*)|hotplug port=\d+ connected=(true|false))"
)
CMD = "date '+%Y-%m-%d %H:%M:%S'; dumpsys hdmi_control | grep -E '\\[[RH]\\] time='"

Publish = Callable[[str, str, bool | None], None]
# An HA entity id -> its state string (None: not known, HA not connected).
HAState = Callable[[str], Awaitable[str | None]]

HA_ON = {"on", "playing", "paused", "idle", "buffering"}
HA_OFF = {"off", "unavailable", "standby"}

# TV id -> on? (None = not known yet). Read by the TV list and the remote.
current: dict[str, bool | None] = {}


def screen_on(
    tv_id: str,
    state: dict[str, Any],
    *,
    online: bool,
    watched: dict[str, bool | None] | None = None,
) -> bool:
    """Whether a TV's screen is on: the set's own word when the server has it
    (`current`, or `watched`), else a connected app that says it is awake."""
    seen = (current if watched is None else watched).get(tv_id)
    if seen is not None:
        return bool(seen)
    return online and state.get("awake") is True


def _verdict(kind: str, name: str, payload: str, plug: str) -> bool | None:
    if kind == "H":
        return plug == "true"
    if name is None:  # a message not from the TV
        return None
    if name == "Standby":
        return False
    if name == "Report Power Status":
        return payload.split(":")[-1] in ("00", "02")
    return True if name in ON_MESSAGES else None


def parse(dump: str, previous: bool | None = None) -> bool | None:
    """The TV's power from `CMD`'s output: the box's clock, then its CEC events."""
    lines = dump.strip().splitlines()
    try:
        now = datetime.strptime(lines[0].strip(), "%Y-%m-%d %H:%M:%S")
    except (IndexError, ValueError):
        return previous
    events = []
    for m in EVENT.finditer(dump):
        kind, at, name, _dest, payload, plug = m.groups()
        verdict = _verdict(kind, name, payload or "", plug or "")
        if verdict is not None:
            events.append((datetime.strptime(at, "%Y-%m-%d %H:%M:%S"), verdict))
    if not events:
        return None if previous else previous
    at, on = max(events, key=lambda e: e[0])
    if on and (now - at).total_seconds() > ON_FRESH_S:
        return None
    return on


def _file() -> str:
    return store.path("screen-state.json")


def _load() -> dict[str, bool | None]:
    try:
        with open(_file()) as fh:
            data = json.load(fh)
        return {str(k): v for k, v in data.items() if v in (True, False, None)}
    except (OSError, ValueError):
        return {}


def _save() -> None:
    tmp = _file() + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(current, fh)
    os.replace(tmp, _file())


def _name(tv: dict[str, Any]) -> str:
    return str(tv.get("room") or tv["id"]).replace("_", " ").title()


_misses: dict[str, int] = {}


_HELLO = (
    "GET / HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
    "Sec-WebSocket-Key: aG9tZWZyYW1lLXByb2JlIQ==\r\nSec-WebSocket-Version: 13\r\n\r\n"
)


async def _answers(host: str, port: int, *, tls: bool = False) -> bool:
    """Whether the set takes a WebSocket on this port and keeps it: a 101 Switching
    Protocols, then no close (nor end of stream) for SETTLE_S. A set in standby
    either stays silent or answers 101 and closes at once."""
    ctx = None
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the set's own self-signed certificate
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ctx), ANSWER_S
        )
        writer.write(_HELLO.format(host=host).encode())
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), ANSWER_S)
        if not head.startswith(b"HTTP/1.1 101"):
            return False
        try:
            after = await asyncio.wait_for(reader.read(1), SETTLE_S)
        except TimeoutError:
            return True  # held open, waiting for a register message: on
        # End of stream or a WebSocket close frame (opcode 8): standby.
        return bool(after) and (after[0] & 0x0F) != 0x8
    except (OSError, TimeoutError, ssl.SSLError, asyncio.IncompleteReadError,
            asyncio.LimitOverrunError):
        return False
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


async def _set_answers(host: str, port: int) -> bool:
    """The set is on if it answers on its plain port or its TLS one (newer firmware)."""
    if await _answers(host, port):
        return True
    return await _answers(host, WEBOS_TLS_PORT, tls=True)


def neighbour_ip(table: str, mac: str) -> str | None:
    """The IPv4 address `ip neigh` gives for this MAC, if it knows it."""
    mac = mac.lower()
    for line in table.splitlines():
        parts = line.split()
        if (
            "lladdr" in parts
            and parts[parts.index("lladdr") + 1].lower() == mac
            and "." in parts[0]
        ):
            return parts[0]
    return None


async def _follow_set(tv: dict[str, Any], tv_set: dict[str, Any], targets: dict[str, str]) -> None:
    """Point tv_set.host at wherever the set's MAC is now, from the room's box."""
    mac = tv_set.get("mac")
    target = targets.get(tv["id"])
    if not mac or not target:
        return
    try:
        table = await adb.shell(target, "ip neigh", timeout=10)
    except adb.AdbError:
        return
    ip = neighbour_ip(table, str(mac))
    if ip and ip != tv_set.get("host"):
        cfg = json.loads(tv.get("config") or "{}")
        cfg["tv_set"] = {**tv_set, "host": ip}
        store.x("update tvs set config = ? where id = ?", json.dumps(cfg), tv["id"])
        log.info("tv_set_moved", tv=tv["id"], was=tv_set.get("host"), now=ip)
        tv_set["host"] = ip


def ha_power(state: str | None) -> bool | None:
    """HA's media_player state as on/off; None where it does not say."""
    if state in HA_ON:
        return True
    if state in HA_OFF:
        return False
    return None


def find_ha_entity(registry: Any, mac: str | None) -> str | None:
    """The one webOS media_player whose HA device has this MAC; None if none or several."""
    if not mac or registry is None or not getattr(registry, "is_synced", False):
        return None
    mac = str(mac).lower()
    snapshot = registry.snapshot
    found = [
        e.entity_id
        for e in snapshot.entities.values()
        if e.platform == "webostv" and e.domain == "media_player" and not e.disabled
        and e.device_id
        and mac in getattr(snapshot.devices.get(e.device_id), "macs", ())
    ]
    return found[0] if len(found) == 1 else None


_ha_state: HAState | None = None
_registry: Any = None


def bind(*, ha_state: HAState | None = None, registry: Any = None) -> None:
    """Home Assistant's state reader and registry, from the server (tv/server.py)."""
    global _ha_state, _registry
    _ha_state, _registry = ha_state, registry


async def _ha_says(tv_set: dict[str, Any]) -> bool | None:
    if _ha_state is None:
        return None
    entity = tv_set.get("ha_entity") or find_ha_entity(_registry, tv_set.get("mac"))
    if not entity:
        return None
    try:
        return ha_power(await _ha_state(str(entity)))
    except Exception as exc:  # noqa: BLE001 - HA away: the set is asked instead
        log.debug("tv_screen_ha_unreadable", entity=entity, error=str(exc))
        return None


async def _read_set(tv_id: str, tv_set: dict[str, Any]) -> bool | None:
    said = await _ha_says(tv_set)
    if said is not None:
        _misses[tv_id] = 0 if said else OFF_AFTER_MISSES
        return said
    if await _set_answers(str(tv_set["host"]), int(tv_set.get("port") or WEBOS_PORT)):
        _misses[tv_id] = 0
        return True
    _misses[tv_id] = _misses.get(tv_id, 0) + 1
    return False if _misses[tv_id] >= OFF_AFTER_MISSES else current.get(tv_id)


def _tv_set(tv: dict[str, Any]) -> dict[str, Any] | None:
    try:
        cfg = json.loads(tv.get("config") or "{}")
    except ValueError:
        return None
    tv_set = cfg.get("tv_set") or {}
    return tv_set if tv_set.get("kind") == "webos" and tv_set.get("host") else None


async def _read(tv: dict[str, Any], targets: dict[str, str]) -> bool | None:
    tv_set = _tv_set(tv)
    if tv_set:
        now = time.monotonic()
        if tv_set.get("mac") and now - _followed.get(tv["id"], 0) > FOLLOW_EVERY_S:
            _followed[tv["id"]] = now
            if tv["id"] not in targets:
                try:
                    targets[tv["id"]] = await adb.connect(tv["last_ip"], tv.get("adb_port") or 5555)
                except adb.AdbError:
                    pass
            await _follow_set(tv, tv_set, targets)
        return await _read_set(tv["id"], tv_set)
    previous = current.get(tv["id"])
    target = targets.get(tv["id"])
    if target:
        out = await adb.shell(target, CMD, timeout=10)
        if "not found" not in out and "offline" not in out:
            return parse(out, previous)
    targets[tv["id"]] = await adb.connect(tv["last_ip"], tv.get("adb_port") or 5555)
    return parse(await adb.shell(targets[tv["id"]], CMD, timeout=10), previous)


async def loop(publish: Publish) -> None:
    current.update(_load())
    targets: dict[str, str] = {}
    announced: set[str] = set()
    while True:
        tvs = store.q(
            "select id, room, last_ip, adb_port, config, state from tvs "
            "where coalesce(last_ip, '') != ''"
        )
        # An Apple TV has no ADB to read its screen over (tv/platform.py).
        tvs = [tv for tv in tvs if not tv_platform.is_apple(tv)]
        changed = False
        for tv in tvs:
            try:
                on = await _read(tv, targets)
            except adb.AdbError as exc:
                targets.pop(tv["id"], None)
                log.debug("tv_screen_unreadable", tv=tv["id"], error=str(exc))
                continue
            if tv["id"] in announced and current.get(tv["id"]) == on:
                continue
            if tv["id"] in announced:
                log.info("tv_screen", tv=tv["id"], on=on)
            current[tv["id"]] = on
            announced.add(tv["id"])
            changed = True
            publish(tv["id"], _name(tv), on)
        if changed:
            try:
                _save()
            except OSError as exc:
                log.warning("tv_screen_save_failed", error=str(exc))
        await asyncio.sleep(INTERVAL_S)
