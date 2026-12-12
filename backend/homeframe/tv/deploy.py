"""Builds and tokens: the uploaded APKs, deploying one to a TV, the queue of TVs
waiting to update when idle, and the two other things that change a TV's
token or end it (rotation, removal).

An update whose build has a different application id than the TV runs (the
TV app's id changed once) is a supervised move instead of an install:
migrate.py.

What the admin's TV routes (admin.py) do, without HTTP. The TV a deploy reads
comes from `tvs._tv`, its ADB target from `devices._target`, and what it tells
the TV from `tvs._connection` — each looked up there at call time.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from typing import Any

from homeframe.core import app_stores, asked_restarts
from homeframe.core.errors import BadRequest, Conflict, Invalid, ServiceError, TooLarge
from homeframe.core.logging import get_logger
from homeframe.system import household_report
from homeframe.tv import activity, adb, apk_info, devices, handover, health, migrate, tvs
from homeframe.tv import platform as tv_platform
from homeframe.tv import store as db
from homeframe.tv.devices import AdbTarget
from homeframe.tv.pubsub import hub
from homeframe.tv.tv_api import token_hash

log = get_logger(__name__)


def apk_dir() -> str:
    return db.path("apk")


def _apks() -> list[str]:
    """Uploaded APKs, oldest first by upload time (not name: the names' clock changed zone once)."""
    if not os.path.isdir(apk_dir()):
        return []
    return sorted(
        (f for f in os.listdir(apk_dir()) if f.endswith(".apk")),
        key=lambda f: os.path.getmtime(os.path.join(apk_dir(), f)),
    )


async def save_apk(data: bytes) -> str:
    """Keep an uploaded build; its name."""
    # An APK is a zip: anything else would be installed on every TV and fail there.
    if not data.startswith(b"PK\x03\x04"):
        raise Invalid("Not an APK")
    if len(data) > 500 * 1024 * 1024:
        raise TooLarge("Larger than 500 MB")
    os.makedirs(apk_dir(), exist_ok=True)
    name = f"homeframe-{time.strftime('%Y%m%d-%H%M%S')}.apk"

    def write() -> None:
        with open(os.path.join(apk_dir(), name), "wb") as fh:
            fh.write(data)

    await asyncio.to_thread(write)
    return name


# One deploy (or token rotation) per TV at a time. Two at once (a manual deploy and
# the idle queue, 2026-10-28) each wrote a new token and handed one over; the server
# kept one and the TV the other, and it was locked out (403) for three hours.
_tv_locks: dict[str, asyncio.Lock] = {}


def _tv_lock(tv_id: str) -> asyncio.Lock:
    return _tv_locks.setdefault(tv_id, asyncio.Lock())


async def rotate_token(tv_id: str) -> str:
    tvs._tv(tv_id)
    async with _tv_lock(tv_id):
        token = secrets.token_urlsafe(32)
        # Offered beside the current one, which works until the TV first uses this
        # one (tv/handover.py): whoever carries it to the TV, it can't be locked out.
        handover.offer(tv_id, token_hash(token))
    return token


async def remove(tv_id: str) -> None:
    tvs._tv(tv_id)
    db.x("delete from tvs where id = ?", tv_id)
    db.x("delete from events where tv = ?", tv_id)
    migrate.forget(tv_id)
    # Nothing left to update: a queued TV that no longer exists would keep the
    # idle loop waking for it forever.
    if tv_id in _idle_queue:
        _idle_queue.discard(tv_id)
        _save_queue()
    await hub.drop(tv_id)


async def deploy(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    async with _tv_lock(tv_id):
        return await _deploy(tv_id, body)


def _distribution(tv: dict[str, Any]) -> Any:
    return (db.tv_row(tv).get("state") or {}).get("distribution")


def from_store(tv: dict[str, Any]) -> bool:
    """Installed from Google Play or the Amazon Appstore (core/app_stores.py): the store
    updates it. An install over a Play build from here would swap it for a sideloaded one
    behind the store's back (Play's policy), and one over an Appstore build cannot work
    (Amazon signs it with its own key)."""
    return app_stores.store(_distribution(tv)) is not None


def store_says(tv: dict[str, Any]) -> str:
    """What a TV with Homeframe from a store says instead of an update."""
    return app_stores.kept_by("TV", _distribution(tv))


async def _deploy(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    tv = tvs._tv(tv_id)
    if from_store(tv):
        _dequeue(tv_id)
        raise Conflict(store_says(tv))
    if tv_platform.is_apple(tv):
        _dequeue(tv_id)
        raise Conflict(tv_platform.FROM_APP_STORE)
    target = await devices._target(tv, body)
    apks = _apks()
    if not apks:
        raise BadRequest("no APK uploaded")
    hub_url = tvs._connection.hub_url() if tvs._connection else ""
    if not hub_url:
        raise Conflict("Set this server's address for the TVs first (TVs → Settings)")
    apk = os.path.join(apk_dir(), apks[-1])
    # The id the build installs as: the current one, or (a build from before the
    # rename, still the newest uploaded) the old one, updated in place as before.
    package = apk_info.package(apk) or adb.PACKAGE
    ha_url, ha_token = tvs._connection.ha_url(), tvs._connection.ha_token()
    # A TV whose profile restricts anything is handed no Home Assistant token (#113):
    # it goes through this server, where its profile is checked (tv/access.py).
    from homeframe.tv import access as tv_access
    from homeframe.tv import tv_api

    ha_token = tv_access.ha_token_for(tv_api.permissions, tv_id, ha_token)
    try:
        adb.first_backup(tv["room"])
        have = await migrate.installed(target)
        reported = (db.tv_row(tv).get("state") or {}).get("package")
        if migrate.needs_move(package, have, reported):
            # An update that changes the app's id: a supervised move (migrate.py).
            token = secrets.token_urlsafe(32)
            steps = await migrate.run(
                tv, target, apk, token=token, token_hash=token_hash(token),
                hub_url=hub_url, ha_url=ha_url, ha_token=ha_token,
            )
            _dequeue(tv_id)
            household_report.update_result("tv", tv_id, ok=True)
            return {
                "ok": True, "apk": apks[-1], "migrated": True, "steps": steps,
                "key_service": await _key_service(tv_id, target, package),
            }
        # Installing restarts Homeframe; if it was on screen (or nothing was), the app underneath
        # (e.g. Plex, YouTube) would pop to the front (2026-10-27, 2026-11-27), so Home is put
        # back after every step that stops it. Noted before anything is installed.
        reported = activity.for_tv(tv_id) or {}
        focused = await adb.shell(target, "dumpsys window | grep -m1 mFocusedApp")
        was_home = adb.in_front(focused, package, reported.get("app"))
        # And an update is not the TV restarting itself (#213).
        asked_restarts.ask("tv", tv_id, "update")
        out = await adb.install(target, apk, package, reopen=was_home)
        token = secrets.token_urlsafe(32)
        # The new token is offered, not swapped in: the old one keeps working until the
        # TV comes back with the new one, and the provision is repeated until it does
        # (`am start` succeeding says nothing about the app having kept it: tv/handover.py).
        handed = await handover.hand_over(
            tv_id,
            token_hash(token),
            lambda: adb.provision(target, tv["room"], hub_url, token, ha_url, ha_token, package),
        )
        if not handed["confirmed"]:
            health.log_event(
                tv_id, "token_handover_unconfirmed",
                f"not back with its new token after {handed['attempts']} provisions; "
                "still on the old one",
            )
    except migrate.MigrationFailed as exc:
        household_report.update_result("tv", tv_id, ok=False)
        raise Conflict(
            f"Moving to the new TV app failed ({exc.reason}); the TV is back on the app it had."
        ) from exc
    except (adb.AdbError, OSError) as exc:
        household_report.update_result("tv", tv_id, ok=False)
        raise Conflict(str(exc)) from exc
    # The household report's count of updates that worked (opt-in).
    household_report.update_result("tv", tv_id, ok=True)
    if was_home:
        await asyncio.sleep(2)
        await adb.open_side_by_side(target, package)
    if package == adb.PACKAGE and migrate.legacy_package() in have:
        # Left behind by a move a restart cut short: the new app is the one connected.
        await migrate.remove_legacy(tv_id, target)
    _dequeue(tv_id)
    return {
        "ok": True, "apk": apks[-1], "install": out[-200:],
        "token_handover": handed,
        "key_service": await _key_service(tv_id, target, package),
    }


async def _key_service(tv_id: str, target: str, package: str) -> str:
    """After an install: the remote's key service bound again if Android left it crashed
    (health.ensure_key_service); its state for the deploy's result. Never fails a deploy."""
    try:
        state = await health.ensure_key_service(target, adb.key_service(package))
    except (adb.AdbError, OSError) as exc:
        log.info("tv_key_service_check_failed", tv=tv_id, error=str(exc)[:200])
        return "unknown"
    if state not in ("bound", "rebound"):
        health.log_event(tv_id, "key_service_down", f"{state} after the update")
    return state


def _dequeue(tv_id: str) -> None:
    if tv_id in _idle_queue:  # it has the newest build now
        _idle_queue.discard(tv_id)
        _save_queue()


async def deploy_all() -> dict[str, Any]:
    """Install the newest uploaded build on every TV that has been set up, one at a time."""
    out = {}
    for tv in db.q("select * from tvs where last_ip is not null and last_ip != ''"):
        if from_store(tv):
            out[tv["room"]] = f"updated by {app_stores.name(_distribution(tv))}"
            continue
        if tv_platform.is_apple(tv):
            out[tv["room"]] = "updated on the Apple TV"
            continue
        try:
            r = await deploy(tv["id"], AdbTarget())
            out[tv["room"]] = "moved to the new TV app" if r.get("migrated") else "updated"
            if not (r.get("token_handover") or {}).get("confirmed", True):
                out[tv["room"]] += " (not back with its new token yet; still on the old one)"
        except ServiceError as exc:
            out[tv["room"]] = f"failed: {exc.detail}"[:160]
    return {"results": out, "apk": (_apks() or ["?"])[-1]}


# -- update when idle ----------------------------------------------------------------
def _queue_file() -> str:
    return db.path("update-queue.json")


_idle_queue: set[str] = set()
_idle_task: asyncio.Task | None = None


def _save_queue() -> None:
    with open(_queue_file(), "w") as fh:
        json.dump(sorted(_idle_queue), fh)


async def resume_idle_updates() -> None:
    """At start: carry on with TVs still waiting to update (the queue survives restarts)."""
    global _idle_task
    try:
        with open(_queue_file()) as fh:
            _idle_queue.update(json.load(fh))
    except (OSError, ValueError):
        pass
    if _idle_queue and (_idle_task is None or _idle_task.done()):
        _idle_task = asyncio.create_task(_idle_loop())


async def _is_idle(tv_id: str) -> bool:
    """Safe to restart Homeframe now: the TV is off, on the screensaver, or on the home screen
    and not showing the morning screen."""
    if not hub.online(tv_id):
        return False
    tv = tvs._tv(tv_id)
    st = db.tv_row(tv)["state"]
    last = db.q(
        "select kind from events where tv = ? and kind in ('screen_on','screen_off') "
        "order by ts desc limit 1",
        tv_id,
    )
    if st.get("screensaver_active") or (last and last[0]["kind"] == "screen_off"):
        return True
    if not st.get("home_visible"):
        return False
    return not health.morning_showing(tv)


async def _idle_loop() -> None:
    while _idle_queue:
        for tv_id in sorted(_idle_queue):
            try:
                if await _is_idle(tv_id):
                    r = await deploy(tv_id, AdbTarget())
                    health.log_event(tv_id, "updated", r.get("apk", ""))
                    _idle_queue.discard(tv_id)
                    _save_queue()
            except ServiceError as exc:
                health.log_event(tv_id, "update_failed", str(exc.detail)[:200])
            except Exception:  # noqa: BLE001 - one TV's failure must not stop the queue
                log.exception("tv_idle_update_failed", tv=tv_id)
        await asyncio.sleep(120)


def deploy_when_idle(wanted: list[str] | None) -> list[str]:
    """Queue set-up TVs (all, or those `wanted`) for the newest build; each installs when it's
    next idle (checked every 2 min). The whole queue, sorted."""
    global _idle_task
    ids = {
        t["id"]
        for t in db.q("select * from tvs where last_ip is not null and last_ip != ''")
        # A store updates those, and an Apple TV updates itself.
        if not from_store(t) and not tv_platform.is_apple(t)
    }
    want = set(wanted or ids)
    _idle_queue.update(ids & want)
    _save_queue()
    if _idle_task is None or _idle_task.done():
        _idle_task = asyncio.create_task(_idle_loop())
    return sorted(_idle_queue)


def queued() -> list[str]:
    return sorted(_idle_queue)
