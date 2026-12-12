"""Moving a TV from the TV app's old application id to the current one.

An install may have run a build of the TV app under another application id
(the `tv_legacy_package` setting, HOMEFRAME_TV_LEGACY_PACKAGE; empty, the
default, means none); it is `adb.PACKAGE` now. Android cannot rename an installed app:
the new id installs as a second app, with no access to the old one's storage.
So an update to a TV still on the old id is a supervised move, run by deploy.py
in place of the plain install (the admin's Update buttons and update-when-idle
alike), one TV at a time, under that TV's deploy lock:

1. detected      the TV has the old id installed (and the newest build is the new id)
2. installed     the new app is installed and given every grant the old one had
                 (overlay, write settings, usage access, notification listener,
                 secure settings, the KeyService accessibility service)
3. provisioned   the new app gets the room, server address, Home Assistant
                 details and a fresh device token over ADB (ProvisionActivity),
                 so it pairs with no one at the TV. The token is *pending*: the
                 server accepts it next to the old one until the move ends.
4. home_set      the old app is stopped; the new one takes its place as the home
                 app and screensaver (where the old one had them) and is started
5. connected     the new app said hello to the server with the pending token,
                 within `CONNECT_TIMEOUT`
6. promoted      the pending token becomes the TV's only token
7. old_removed   the old app is uninstalled

If anything before 6 fails, or the new app does not connect in time, the move
is rolled back: the pending token is forgotten, the home app, screensaver and
accessibility services are put back as they were, the new app is uninstalled
and the old one started again — still holding its own token, which was never
changed. A server restart mid-move keeps the pending token (a file): the new
app connecting afterwards finishes the move, and the next update removes the
old app.

The old id is that install's own setting, never in the code: it named one
household.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import time
from collections.abc import Awaitable, Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.core.settings import get_settings
from homeframe.tv import adb, health
from homeframe.tv import store as db

log = get_logger(__name__)


def legacy_package() -> str:
    """The id this install's TVs ran the app under before `adb.PACKAGE`, or ""."""
    return get_settings().tv_legacy_package.strip()


#: How long the new app has to connect before the move is rolled back.
CONNECT_TIMEOUT = 180.0
POLL = 2.0


class MigrationFailed(Exception):
    """The move did not finish; the TV is back on the old app."""

    def __init__(self, reason: str, steps: list[str]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.steps = steps


# -- the pending token -----------------------------------------------------------------
# tv id -> hash of the token handed to the new install. Kept in a file, so a restart
# mid-move doesn't lock the new app out.
_pending: dict[str, str] = {}
_loaded = False
# TVs whose new app said hello with its pending token.
_connected: set[str] = set()
# TVs with a move in progress in this process (it promotes, not the hello).
_running: set[str] = set()


def _file() -> str:
    return db.path("app-migrations.json")


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        with open(_file()) as fh:
            _pending.update(json.load(fh))
    except (OSError, ValueError):
        pass


def _save() -> None:
    os.makedirs(os.path.dirname(_file()), exist_ok=True)
    with open(_file(), "w") as fh:
        json.dump(_pending, fh)


def _begin(tv_id: str, token_hash: str) -> None:
    _load()
    _pending[tv_id] = token_hash
    _connected.discard(tv_id)
    _save()


def forget(tv_id: str) -> None:
    _load()
    _connected.discard(tv_id)
    if _pending.pop(tv_id, None) is not None:
        _save()


def _promote(tv_id: str) -> None:
    db.x("update tvs set token_hash = ? where id = ?", _pending[tv_id], tv_id)
    forget(tv_id)


def tv_for_pending(token_hash: str) -> str | None:
    """The TV whose move handed out this token, if one is under way."""
    _load()
    return next((tv for tv, h in _pending.items() if h == token_hash), None)


def note_hello(tv_id: str, token_hash: str) -> None:
    """A TV said hello. With its pending token, the new app is connected; a move that a
    restart cut short is finished here (the old app goes at the next update)."""
    _load()
    if _pending.get(tv_id) != token_hash:
        return
    _connected.add(tv_id)
    if tv_id not in _running:
        _promote(tv_id)
        health.log_event(tv_id, "migrated", "finished after a restart")


# -- which app a TV runs ---------------------------------------------------------------
def on_legacy(tv: dict[str, Any]) -> bool:
    """The TV's app has checked in and is not the current id (the old app doesn't say
    which it is: only builds with the current id send `package`)."""
    state = tv.get("state") or {}
    if isinstance(state, dict) and state.get("platform") == "tvos":
        return False  # the Apple TV app (tv/platform.py): another app, not an old one
    return bool(tv.get("app_version")) and state.get("package") != adb.PACKAGE


async def installed(target: str) -> set[str]:
    old = legacy_package()
    return await adb.installed(target, (adb.PACKAGE, old) if old else (adb.PACKAGE,))


async def app_package(target: str) -> str:
    """The id of the TV app on this TV: the current one unless only the old is there."""
    have, old = await installed(target), legacy_package()
    return old if old and have == {old} else adb.PACKAGE


def needs_move(build: str, have: set[str], reported: str | None) -> bool:
    """An update of `build` moves the TV: the build is the current id, the old app is
    installed, and the app talking to the server is not already the new one."""
    old = legacy_package()
    return (
        bool(old)
        and build == adb.PACKAGE
        and old in have
        and (adb.PACKAGE not in have or reported != adb.PACKAGE)
    )


async def remove_legacy(tv_id: str, target: str) -> bool:
    """Uninstall an old app left behind (a move a restart cut short); True when gone."""
    old = legacy_package()
    if not old:
        return True
    try:
        # Its key service let go before the app is stopped (adb.quiet_key_service).
        await adb.quiet_key_service(target, old)
        await adb.shell(target, f"am force-stop {old}")
        await adb.uninstall(target, old)
    except adb.AdbError as exc:
        health.log_event(tv_id, "migration_old_kept", str(exc)[:200])
        return False
    return True


# -- the move --------------------------------------------------------------------------
async def _home(target: str) -> str:
    out = await adb.shell(
        target,
        "cmd package resolve-activity --brief -a android.intent.action.MAIN"
        " -c android.intent.category.HOME",
    )
    return (out.splitlines() or [""])[-1].strip()


#: Provisions handed to the new app while it is waited for (the first included):
#: `am start` succeeding doesn't mean the app ran and kept the token (tv/handover.py).
PROVISIONS = 3


async def _wait_connected(
    tv_id: str, timeout: float, again: Callable[[], Awaitable[Any]] | None = None
) -> bool:
    """The new app said hello in time. `again` hands it the token once more at each
    of the timeout's later slices, while it hasn't."""
    start = time.monotonic()
    deadline = start + timeout
    slices = PROVISIONS if again is not None else 1
    sent = 1
    while tv_id not in _connected:
        now = time.monotonic()
        if now >= deadline:
            return False
        if again is not None and sent < slices and now >= start + timeout * sent / slices:
            sent += 1
            try:
                await again()
            except adb.AdbError as exc:
                log.info("tv_migration_reprovision_failed", tv=tv_id, error=str(exc)[:200])
        await asyncio.sleep(POLL)
    return True


async def run(
    tv: dict[str, Any],
    target: str,
    apk: str,
    *,
    token: str,
    token_hash: str,
    hub_url: str,
    ha_url: str,
    ha_token: str,
    timeout: float | None = None,
) -> list[str]:
    """Move `tv` to the new app (the module's steps); the steps done. Raises
    MigrationFailed after rolling back."""
    tv_id, new, old = tv["id"], adb.PACKAGE, legacy_package()
    steps: list[str] = []
    _running.add(tv_id)
    # What the rollback puts back.
    home = await _home(target)
    saver = (await adb.shell(target, "settings get secure screensaver_components")).strip()
    services = ""
    try:
        if old not in await installed(target):
            raise adb.AdbError("the old app is not installed")
        steps.append("detected")
        services = (
            await adb.shell(target, "settings get secure enabled_accessibility_services")
        ).strip()
        await adb.install(target, apk, new)
        steps.append("installed")
        _begin(tv_id, token_hash)
        async def provision() -> str:
            return await adb.provision(target, tv["room"], hub_url, token, ha_url, ha_token, new)

        await provision()
        steps.append("provisioned")
        # The old app stops talking to the server (two apps on one TV would take
        # turns closing each other's connection) and hands over the screen; its key
        # service let go first (adb.quiet_key_service; the rollback puts it back).
        await adb.quiet_key_service(target, old)
        await adb.shell(target, f"am force-stop {old}")
        if home.startswith(old + "/"):
            await adb.set_home_activity(target, adb.home_activity(new))
        if adb.dream(old) in saver:
            await adb.shell(
                target,
                "settings put secure screensaver_components "
                + shlex.quote(saver.replace(adb.dream(old), adb.dream(new))),
            )
        await adb.open_side_by_side(target, new)
        steps.append("home_set")
        if not await _wait_connected(
            tv_id, CONNECT_TIMEOUT if timeout is None else timeout, again=provision
        ):
            raise adb.AdbError("the new app did not connect to the server in time")
        steps.append("connected")
        _promote(tv_id)
        steps.append("promoted")
    except (adb.AdbError, OSError) as exc:
        await _roll_back(tv_id, target, steps, home, saver, services)
        _running.discard(tv_id)
        health.log_event(tv_id, "migration_rolled_back", str(exc)[:200])
        raise MigrationFailed(str(exc), steps) from exc
    _running.discard(tv_id)
    if await remove_legacy(tv_id, target):
        steps.append("old_removed")
    health.log_event(tv_id, "migrated", "now on the current app id")
    log.info("tv_app_migrated", tv=tv_id, steps=steps)
    return steps


async def _roll_back(
    tv_id: str, target: str, steps: list[str], home: str, saver: str, services: str
) -> None:
    """Put the TV back on the old app; each part tried even if one fails."""
    new, old = adb.PACKAGE, legacy_package()
    forget(tv_id)
    if "detected" not in steps:  # nothing was changed yet
        steps.append("rolled_back")
        return

    async def attempt(cmd: str) -> None:
        try:
            await adb.shell(target, cmd)
        except adb.AdbError:
            log.warning("tv_migration_rollback_step_failed", tv=tv_id, cmd=cmd.split(" ")[0])

    try:
        await adb.quiet_key_service(target, new)
    except adb.AdbError:
        log.warning("tv_migration_rollback_quiet_failed", tv=tv_id)
    await attempt(f"am force-stop {new}")
    if home and "/" in home:
        await attempt(f"cmd package set-home-activity {shlex.quote(home)}")
    if saver and saver != "null":
        await attempt(f"settings put secure screensaver_components {shlex.quote(saver)}")
    if services:
        await attempt("settings put secure enabled_accessibility_services null")
        await attempt(f"settings put secure enabled_accessibility_services {shlex.quote(services)}")
        await attempt("settings put secure accessibility_enabled 1")
    try:
        await adb.uninstall(target, new)
    except adb.AdbError:
        log.warning("tv_migration_rollback_uninstall_failed", tv=tv_id)
    # Starting the old app's home screen starts the app, and with it its connection.
    await attempt(f"am start -n {adb.home_activity(old)}")
    steps.append("rolled_back")
