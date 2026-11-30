"""Ask each configured service, every few minutes, whether it still answers.

A connection's `verified` used to be set when the admin pressed Save and then
never again: a Frigate that died at 3 am still read "connected" in the admin,
and one that came back after a failed Save still read "not connected" while
its cameras played. Music Assistant and Immich already re-asked when their
page was opened; this asks Frigate, Overseerr, Immich and Music Assistant on
a clock as well, keeps `verified` true to the answer, and puts the answer on
the status board (core/dependency_status.py) that health and the admin read.

A probe is one cheap request (Frigate's config, Overseerr's status, Immich's
album list, Music Assistant's player list) and never raises.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: Between rounds. Slow on purpose: the answer is for a badge, not an alarm.
REPROBE_SECONDS = 300.0
#: The first round, a little after startup (the services often start with us).
FIRST_SECONDS = 30.0


async def probe_frigate(ctx: Any) -> dict[str, Any] | None:
    connection = ctx.frigate_config.get()
    if connection is None:
        ctx.status.clear("frigate")
        return None
    result = await ctx.frigate.test_connection()
    ok = bool(result.get("ok"))
    if ok != connection.verified:
        ctx.frigate_config.save(connection.base_url, verified=ok)
    _note(ctx, "frigate", result, "Frigate", "frigate",
          "Check that Frigate is running and its address in Connections.")
    return result


async def probe_overseerr(ctx: Any) -> dict[str, Any] | None:
    connection = ctx.overseerr_config.get()
    if connection is None or not ctx.overseerr_config.is_configured:
        ctx.status.clear("overseerr")
        return None
    result = await ctx.overseerr.test_connection()
    ok = bool(result.get("ok"))
    if ok != connection.verified:
        ctx.overseerr_config.save(connection.base_url, verified=ok)
    _note(ctx, "overseerr", result, "Seerr", "overseerr",
          "Check that Seerr (or Overseerr) is running, and its address and API key in Connections.")
    return result


async def probe_immich(ctx: Any) -> dict[str, Any] | None:
    config = ctx.immich_config
    if not config.to_public()["configured"]:
        ctx.status.clear("immich")
        return None
    result = await config.test()
    ok = bool(result.get("ok"))
    if ok != config.to_public()["verified"]:
        config.save(config.url(), verified=ok)
    from homeframe.pictures.library import note_probe

    note_probe(ctx.status, result)
    return result


async def probe_music(ctx: Any) -> dict[str, Any] | None:
    connection = ctx.music_config.get()
    if connection is None or not ctx.music_config.get_token():
        ctx.status.clear("music_assistant")
        return None
    from homeframe.music.client import MusicError

    try:
        await ctx.music.command("players/all")
        result: dict[str, Any] = {"ok": True}
    except MusicError as exc:
        result = {"ok": False, "error": str(exc)}
    if result["ok"] != connection.verified:
        ctx.music_config.save(connection.base_url, verified=result["ok"])
    _note(ctx, "music_assistant", result, "Music Assistant", "music-assistant",
          "Check that Music Assistant is running, and its address and token in Connections.")
    return result


PROBES: dict[str, Callable[[Any], Awaitable[dict[str, Any] | None]]] = {
    "frigate": probe_frigate,
    "overseerr": probe_overseerr,
    "immich": probe_immich,
    "music_assistant": probe_music,
}


def _note(ctx: Any, key: str, result: dict[str, Any], name: str, help: str, fix: str) -> None:
    if result.get("ok"):
        ctx.status.ok(key, f"{name} is answering.")
    else:
        error = str(result.get("error") or "no answer")
        ctx.status.report(key, "degraded", f"{name} is not answering: {error}", fix=fix,
                          help=help)


async def probe_all(ctx: Any) -> dict[str, Any]:
    """One round: every configured service, each on its own (one hanging must not
    hold the others back, and one raising must not end the round)."""
    names = list(PROBES)
    found = await asyncio.gather(*(PROBES[n](ctx) for n in names), return_exceptions=True)
    out: dict[str, Any] = {}
    for name, result in zip(names, found, strict=True):
        if isinstance(result, BaseException):
            log.warning("reprobe_failed", service=name, error=str(result))
            continue
        if result is not None:
            out[name] = bool(result.get("ok"))
    return out


class Reprober:
    def __init__(self, ctx: Any, *, every: float = REPROBE_SECONDS,
                 first: float = FIRST_SECONDS) -> None:
        self._ctx = ctx
        self._every = every
        self._first = first
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(self._first)
        while True:
            try:
                await probe_all(self._ctx)
            except Exception:  # noqa: BLE001 - the next round tries again
                log.exception("reprobe_round_failed")
            await asyncio.sleep(self._every)
