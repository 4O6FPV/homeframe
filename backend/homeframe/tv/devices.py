"""Talking to a TV over ADB: setup (discover, check, pair, keep authorized,
make default, roll back) and the phone remote (keys, text, a look at the screen).

What the admin's TV routes (admin.py) do, without HTTP; adb.py is the wire.
An `AdbError` that is not turned into a refusal here reaches app.py's handler
and is said as a bad gateway — the TV did not answer.

`_target` is looked up on this module at call time — deploy.py calls it as
`devices._target` — so there is one place to stand in for a TV.
"""

from __future__ import annotations

import asyncio
import io
import json
from typing import Any

from pydantic import BaseModel

from homeframe.core.errors import BadRequest, Conflict
from homeframe.tv import adb, migrate, tvs
from homeframe.tv import store as db


class AdbTarget(BaseModel):
    ip: str | None = None  # only before the TV's first heartbeat
    port: int | None = None
    disable_stock: bool = False  # Method B: only with the owner's explicit OK
    uninstall: bool = False


async def _target(tv: dict[str, Any], body: AdbTarget) -> str:
    ip = body.ip or tv["last_ip"]
    if not ip:
        raise BadRequest("no address yet: give the TV's IP for its first discovery")
    try:
        return await adb.connect(ip, body.port or tv["adb_port"] or 5555)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc


async def discover(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    tv = tvs._tv(tv_id)
    ip = body.ip or tv["last_ip"]
    if not ip:
        raise BadRequest("no address yet")
    try:
        info = await adb.discover(tv["room"], ip, body.port or tv["adb_port"] or 5555)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc
    db.x(
        "update tvs set last_ip = ?, adb_port = ? where id = ?",
        ip,
        body.port or tv["adb_port"] or 5555,
        tv_id,
    )
    return info["summary"] | {"backup_file": info["backup_file"]}


def _address(tv: dict[str, Any], body: AdbTarget) -> tuple[str, int]:
    ip = body.ip or tv["last_ip"]
    if not ip:
        raise BadRequest("no address yet: give the TV's IP address")
    return ip, body.port or tv["adb_port"] or 5555


def _remember(tv_id: str, ip: str, port: int) -> None:
    """The address that answered becomes the TV's, as discovery does."""
    db.x("update tvs set last_ip = ?, adb_port = ? where id = ?", ip, port, tv_id)


async def check(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    """The setup guide's poll: unreachable / unauthorized / offline / ready, never an error
    for the TV's part (the guide says what to do about each)."""
    ip, port = _address(tvs._tv(tv_id), body)
    result = await adb.check(ip, port)
    if result["state"] == "ready":
        _remember(tv_id, ip, port)
    return result


async def pair(tv_id: str, ip: str, pair_port: int, code: str, port: int | None) -> dict[str, Any]:
    """Wireless debugging's pairing code (Google TV), then — given the connect port — a check."""
    tvs._tv(tv_id)
    try:
        await adb.pair(ip, pair_port, code)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc
    out: dict[str, Any] = {"paired": True}
    if port:
        out["check"] = await adb.check(ip, port)
        if out["check"]["state"] == "ready":
            _remember(tv_id, ip, port)
    return out


async def keep_authorized(tv_id: str, body: AdbTarget) -> bool:
    """Turn the 7-day authorization timeout off, so the TV never needs Allow pressed again."""
    target = await _target(tvs._tv(tv_id), body)
    return await adb.keep_authorized(target)


async def open_side_by_side(tv_id: str, body: AdbTarget) -> Any:
    target = await _target(tvs._tv(tv_id), body)
    return await adb.open_side_by_side(target, await migrate.app_package(target))


async def make_default(tv_id: str, body: AdbTarget) -> Any:
    tv = tvs._tv(tv_id)
    target = await _target(tv, body)
    stock = (adb.first_backup(tv["room"]).get("home_default", "").splitlines() or [""])[-1].split(
        "/"
    )[0]
    return await adb.make_default(
        target, body.disable_stock, stock, await migrate.app_package(target)
    )


async def use_on_screen_keyboard(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    """The admin's "Use the on-screen keyboard": Gboard (or Leanback) as the TV's default
    input method again, in place of the phone bridge (keyboards.py). Asked for, never automatic."""
    tv = tvs._tv(tv_id)
    target = await _target(tv, body)
    try:
        chosen = await adb.use_on_screen_keyboard(target)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc
    # Said at once on the page; the TV's next heartbeat says so too.
    rows = db.q("select state from tvs where id = ?", tv_id)
    state = json.loads((rows[0]["state"] if rows else None) or "{}")
    state["keyboard"] = chosen
    db.x("update tvs set state = ? where id = ?", json.dumps(state), tv_id)
    return {"keyboard": chosen}


async def rollback(tv_id: str, body: AdbTarget) -> Any:
    tv = tvs._tv(tv_id)
    try:
        target = await _target(tv, body)
        return await adb.rollback(
            target, tv["room"], body.uninstall, await migrate.app_package(target)
        )
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc


# -- remote control from the hub (phone) ---------------------------------------------------
REMOTE_KEYS = {
    "up": "DPAD_UP",
    "down": "DPAD_DOWN",
    "left": "DPAD_LEFT",
    "right": "DPAD_RIGHT",
    "ok": "DPAD_CENTER",
    "back": "BACK",
    "home": "HOME",
    "menu": "MENU",
    "playpause": "MEDIA_PLAY_PAUSE",
    "rewind": "MEDIA_REWIND",
    "forward": "MEDIA_FAST_FORWARD",
    "wake": "WAKEUP",
    "sleep": "SLEEP",
    "delete": "DEL",
    "search": "SEARCH",
}


async def remote_key(tv_id: str, key: str, long: bool) -> None:
    code = REMOTE_KEYS.get(key)
    if not code:
        raise BadRequest(f"unknown key {key}")
    target = await _target(tvs._tv(tv_id), AdbTarget())
    await adb.shell(
        target, f"input keyevent {'--longpress ' if long else ''}KEYCODE_{code}", timeout=10
    )


async def remote_text(tv_id: str, text: str) -> None:
    target = await _target(tvs._tv(tv_id), AdbTarget())
    await adb.text(target, text)


async def screen_jpeg(tv_id: str) -> bytes:
    """What's on the TV right now, as a small JPEG (the remote refreshes it every few seconds)."""
    from PIL import Image

    target = await _target(tvs._tv(tv_id), AdbTarget())
    try:
        png = await adb.screencap(target)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc

    def shrink() -> bytes:
        im = Image.open(io.BytesIO(png)).convert("RGB")
        im.thumbnail((960, 540))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=72)
        return buf.getvalue()

    return await asyncio.to_thread(shrink)
