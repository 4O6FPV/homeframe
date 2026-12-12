"""The Homeframe TVs as "Watch on <room>" plays through them (media/watch.py).

A TV runs our app, which opens a Plex title by deep link when told to
(`play_plex`, the app's HubService). So a room with a Homeframe TV needs no
Home Assistant Plex entity — HA makes those only for a client it has seen
play from its own server, and most of the house's TVs never had one.

Waking the box is ADB's KEYCODE_WAKEUP, the server's own device-control path;
the TV's screen follows its box over HDMI-CEC. A room that powers its TV
through a Harmony activity says so on its watch target, and the chain presses
that first (the house rule: TV power only through Harmony).
"""

from __future__ import annotations

import uuid
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tv import adb
from homeframe.tv import platform as tv_platform
from homeframe.tv import store as db
from homeframe.tv.pubsub import hub

log = get_logger(__name__)


class TvWatchLink:
    def known(self) -> list[dict[str, Any]]:
        """The TVs that have ever run the app: a registered TV never set up
        (no app version, never seen) has nothing to play through."""
        rows = db.q("select id, name, room, app_version, last_seen from tvs")
        return [
            {"id": row["id"], "name": row["name"], "room": row["room"]}
            for row in rows
            if row["app_version"] or float(row["last_seen"] or 0) > 0
        ]

    def online(self, tv_id: str) -> bool:
        return hub.online(tv_id)

    async def wake(self, tv_id: str) -> str | None:
        rows = db.q("select last_ip, adb_port, state from tvs where id = ?", tv_id)
        if rows and tv_platform.is_apple(rows[0]):
            return "An Apple TV can't be woken from Homeframe"
        if not rows or not rows[0]["last_ip"]:
            return "No address for the TV yet"
        ip, port = rows[0]["last_ip"], int(rows[0]["adb_port"] or 5555)
        try:
            target = await adb.connect(ip, port)
            await adb.shell(target, "input keyevent KEYCODE_WAKEUP", timeout=10)
        except Exception as exc:  # noqa: BLE001 - AdbError, a timeout: said, not raised
            log.warning("watch_wake_failed", tv=tv_id, error=str(exc))
            return f"Could not wake the TV: {exc}"
        return None

    async def playback(self, tv_id: str) -> str | None:
        """Whether Plex is playing on the box: its media session over ADB."""
        rows = db.q("select last_ip, adb_port, state from tvs where id = ?", tv_id)
        if not rows or not rows[0]["last_ip"] or tv_platform.is_apple(rows[0]):
            return None
        ip, port = rows[0]["last_ip"], int(rows[0]["adb_port"] or 5555)
        try:
            target = await adb.connect(ip, port)
            out = await adb.shell(target, "dumpsys media_session", timeout=10)
        except Exception as exc:  # noqa: BLE001 - can't ask is not "not playing"
            log.info("watch_playback_unknown", tv=tv_id, error=str(exc))
            return None
        return "playing" if plex_playing(str(out)) else "not_playing"

    async def play(self, tv_id: str, data: dict[str, Any]) -> bool:
        message = {
            "type": "command",
            "id": uuid.uuid4().hex[:12],
            "action": "play_plex",
            "data": data,
        }
        return await hub.send(tv_id, message)


def plex_playing(dump: str) -> bool:
    """Whether `dumpsys media_session` shows a Plex session playing or buffering."""
    in_plex = False
    for line in dump.splitlines():
        line = line.strip()
        if line.startswith("package="):
            in_plex = line == "package=com.plexapp.android"
        elif in_plex and line.startswith("state=PlaybackState"):
            if "state=PLAYING(3)" in line or "state=BUFFERING(6)" in line:
                return True
    return False
