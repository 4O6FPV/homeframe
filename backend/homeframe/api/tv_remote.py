"""A room's TV, from the screens in that room — the tablet's remote.

Narrower than the admin's TV remote (homeframe/tv/admin.py) on purpose: the fixed
remote keys and the apps the TV itself reported, for any signed-in screen. No
typed text, no shell, no screenshots — a lost phone or a guest's session can
press Back on the living-room TV and nothing more.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from homeframe.auth.deps import require_viewer
from homeframe.core.logging import get_logger
from homeframe.tv import adb
from homeframe.tv import store as db
from homeframe.tv.admin import REMOTE_KEYS

log = get_logger(__name__)

router = APIRouter(prefix="/api/rooms", tags=["tv"], dependencies=[Depends(require_viewer)])

_ROOM_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
_PACKAGE_RE = re.compile(r"^[A-Za-z0-9_.]{1,200}$")
# A TV that has not reported within this is off, asleep or gone.
ONLINE_SECONDS = 90


def _tv_in(room: str) -> dict[str, Any]:
    if not _ROOM_RE.match(room):
        raise HTTPException(404, "no such room")
    rows = db.q("select * from tvs where room = ? order by last_seen desc", room)
    if not rows:
        raise HTTPException(404, f"no TV in {room}")
    return rows[0]


def _apps(tv: dict[str, Any]) -> list[dict[str, str]]:
    try:
        apps = json.loads(tv.get("apps") or "[]")
    except ValueError:
        return []
    return [
        {"package": str(a.get("package", "")), "label": str(a.get("label", ""))}
        for a in apps
        if isinstance(a, dict) and _PACKAGE_RE.match(str(a.get("package", "")))
    ]


async def _target(tv: dict[str, Any]) -> str:
    if not tv.get("last_ip"):
        raise HTTPException(409, "the TV has not reported an address yet")
    try:
        return await adb.connect(tv["last_ip"], tv.get("adb_port") or 5555)
    except adb.AdbError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{room}/tv")
def tv_status(room: str) -> dict[str, Any]:
    tv = _tv_in(room)
    try:
        state = json.loads(tv.get("state") or "{}")
    except ValueError:
        state = {}
    apps = _apps(tv)
    foreground = str(state.get("foreground") or "")
    label = next((a["label"] for a in apps if a["package"] == foreground), "")
    return {
        "id": tv["id"],
        "name": tv["name"],
        "room": tv["room"],
        "online": time.time() - float(tv.get("last_seen") or 0) < ONLINE_SECONDS,
        # Connected is not on: the box keeps its socket while it sleeps, and the
        # panel's TV sheet said "On" beside Home Assistant's "Off" (2026-10-28).
        "asleep": (state["awake"] is False) if isinstance(state.get("awake"), bool)
        else _asleep(tv["id"]),
        "home": bool(state.get("home_visible")),
        "screensaver": bool(state.get("screensaver_active")),
        "foreground": foreground,
        "foreground_label": label,
        "apps": apps,
    }


def _asleep(tv_id: str) -> bool:
    """The box's screen is off: its last screen event says so (HubService reports both)."""
    try:
        last = db.q(
            "select kind from events where tv = ? and kind in ('screen_on', 'screen_off') "
            "order by ts desc limit 1",
            tv_id,
        )
    except Exception:  # noqa: BLE001 - no history is not asleep
        return False
    return bool(last) and last[0]["kind"] == "screen_off"


class Key(BaseModel):
    key: str = Field(max_length=16)
    long: bool = False


@router.post("/{room}/tv/key")
async def press(room: str, body: Key) -> dict[str, bool]:
    code = REMOTE_KEYS.get(body.key)
    if not code:
        raise HTTPException(400, f"unknown key {body.key}")
    target = await _target(_tv_in(room))
    # Awake first: a sleeping Android TV ignores Home and the arrows (the office
    # TV did, from the desk's remote), and WAKEUP is nothing to one that is on.
    wake = "" if code in ("SLEEP", "WAKEUP") else "input keyevent KEYCODE_WAKEUP && "
    await adb.shell(
        target,
        f"{wake}input keyevent {'--longpress ' if body.long else ''}KEYCODE_{code}",
        timeout=10,
    )
    return {"ok": True}


class Launch(BaseModel):
    package: str = Field(max_length=200)


@router.post("/{room}/tv/launch")
async def launch(room: str, body: Launch) -> dict[str, bool]:
    tv = _tv_in(room)
    # Only what the TV itself listed: the package is interpolated into a shell
    # command, and the TV's own list is the allowlist.
    if body.package not in {a["package"] for a in _apps(tv)}:
        raise HTTPException(400, "not an app on this TV")
    target = await _target(tv)
    await adb.shell(
        target,
        f"monkey -p {body.package} -c android.intent.category.LEANBACK_LAUNCHER 1",
        timeout=15,
    )
    log.info("tv_app_launched", room=room, package=body.package)
    return {"ok": True}
