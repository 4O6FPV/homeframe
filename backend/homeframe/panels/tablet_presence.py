"""The tablet camera's "only when nobody is home" (docs/TABLET-APP.md).

A tablet's security camera (panels/tablet_camera.py) in mode `away` streams
only while the house is empty. Whether it is, is the server's answer, not the
tablet's: the household's `person.*` entities, read exactly as the camera
rule's gate 3 reads them (rules/camera.py `house_empty`). Three-valued, and
privacy first: `None` (no people kept, or one unknown and nobody known home)
is never "empty", so the camera stays off on a guess.

The answer reaches each `away` tablet three ways, so a lost one is not a
camera left running:

- a `camera_presence` directive (`{"house_empty": true|false|null}`) on its
  agent socket the moment it changes, debounced as the presence resolver is;
- `house_empty` in its agent config, and `camera_presence` in every
  heartbeat reply (api/agent.py), so a socket that was down catches up within
  one heartbeat;
- and the app forgets an answer it has not heard again for a few minutes,
  so a tablet cut off from the server stops rather than streams.

Only tablets in `away` cost anything: while there are none, no person entity
is held (the FR-HA-6 posture the presence watchers keep).
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.rules.camera import house_empty, household_entities

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext
    from homeframe.models.panel import Panel

log = get_logger(__name__)

DIRECTIVE = "camera_presence"
# Coalesce a burst of person changes (two phones crossing the geofence).
DEBOUNCE_SECONDS = 0.3
# A tablet that reconnected, a person added in the admin, a mode changed by
# a client that did not say so: looked at again at least this often.
SWEEP_SECONDS = 60.0


def presence(ctx: AppContext) -> tuple[bool | None, str]:
    """(house empty?, why), for the admin and the tablets."""
    if not household_entities(ctx):
        return None, "no household people are set up"
    empty = house_empty(ctx)
    if empty is True:
        return True, "everyone is away"
    if empty is False:
        return False, "someone is home"
    return None, "a household member's presence is unknown"


def heartbeat(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """`camera_presence` for a heartbeat reply: only to a tablet, or a wall
    with a camera stream, in `away`."""
    from homeframe.panels import tablet_camera

    if not streams(panel) or tablet_camera.mode_of(panel) != "away":
        return {}
    return {"camera_presence": {"house_empty": presence(ctx)[0]}}


def streams(panel: Panel) -> bool:
    """A device with a camera stream: a tablet with the app, or a wall with
    Homeframe's agent (its house camera)."""
    from homeframe.panels import av

    return panel.platform == "android" or av.is_wall(panel)


class TabletCameraPresence:
    def __init__(self, ctx: AppContext, *, sweep_seconds: float = SWEEP_SECONDS) -> None:
        self._ctx = ctx
        self._sweep_seconds = sweep_seconds
        self._subscribed: set[str] = set()
        self._unlisten = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending: asyncio.Task | None = None
        self._sweeper: asyncio.Task | None = None
        # panel id -> the answer it was last sent, so a sweep tells only the
        # tablets whose answer moved (or that are new to `away`).
        self._told: dict[str, bool | None] = {}

    def tablets(self) -> list[Panel]:
        """The tablets whose camera runs only when nobody is home."""
        from homeframe.panels import tablet_camera

        return [
            panel for panel in self._ctx.panels.list()
            if streams(panel) and tablet_camera.mode_of(panel) == "away"
        ]

    # --- running -----------------------------------------------------------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._unlisten = self._ctx.states.listen(self._on_change)
        await self.refresh()
        self._sweeper = self._loop.create_task(self._sweep())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        for task in (self._pending, self._sweeper):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._pending = None
        self._sweeper = None
        await self._ctx.states.release(self._subscribed)
        self._subscribed = set()
        self._loop = None

    async def refresh(self) -> None:
        """Hold the household's people while a tablet is in `away`, none
        otherwise; then tell whoever's answer moved."""
        wanted = set(household_entities(self._ctx)) if self.tablets() else set()
        try:
            if wanted - self._subscribed:
                await self._ctx.states.acquire(wanted - self._subscribed)
            if self._subscribed - wanted:
                await self._ctx.states.release(self._subscribed - wanted)
        except Exception as exc:  # noqa: BLE001 - no Home Assistant yet: unknown, so off
            log.debug("tablet_presence_acquire_failed", error=str(exc))
        else:
            self._subscribed = wanted
        self.push()

    def request_refresh(self) -> None:
        """`refresh` soon, from any thread (an admin route runs on a worker)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(lambda: loop.create_task(self._guarded(self.refresh())))

    async def _sweep(self) -> None:
        while True:
            await asyncio.sleep(self._sweep_seconds)
            await self._guarded(self.refresh())

    @staticmethod
    async def _guarded(coro) -> None:
        try:
            await coro
        except Exception:  # noqa: BLE001 - a background task's raise is otherwise lost
            log.exception("tablet_presence_failed")

    def _on_change(self, changes: dict) -> None:
        """Called from the HA read loop: must not block."""
        if any(entity_id in self._subscribed for entity_id in changes):
            self._schedule()

    def _schedule(self) -> None:
        if self._pending is not None and not self._pending.done():
            return
        try:
            self._pending = asyncio.get_running_loop().create_task(self._debounced())
        except RuntimeError:
            self.push()

    async def _debounced(self) -> None:
        await asyncio.sleep(DEBOUNCE_SECONDS)
        try:
            self.push()
        except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
            log.exception("tablet_presence_push_failed")

    # --- telling -------------------------------------------------------------

    def push(self) -> int:
        """Send `camera_presence` to every `away` tablet whose answer moved."""
        house_empty_now, reason = presence(self._ctx)
        tablets = self.tablets()
        kept = {panel.id for panel in tablets}
        for panel_id in [p for p in self._told if p not in kept]:
            self._told.pop(panel_id, None)
        told = 0
        for panel in tablets:
            if panel.id in self._told and self._told[panel.id] == house_empty_now:
                continue
            self._told[panel.id] = house_empty_now
            self._ctx.directives.send(panel.id, {"type": DIRECTIVE, "house_empty": house_empty_now})
            told += 1
        if told:
            log.info(
                "tablet_camera_presence", tablets=told, house_empty=house_empty_now, reason=reason
            )
        return told
