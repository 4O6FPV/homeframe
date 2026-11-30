"""What a rule can do to the whole house rather than to one panel.

The engine's first actions were all per panel — pop this up, wake that — and
reached only the walls. Three things a household asks for are not shaped like
that: an alert ("the garage is open and it is dark"), a note ("the washer is
done"), and the morning brief. Each belongs to rooms, not panels, and each
already has one way onto every screen in those rooms, walls and TVs alike:

- an **alert** is a house alert raised here (alerts/house.py `raise_alert`):
  the walls' alert list and the TVs' chip, cleared together;
- a **note** is a family note (tv/notes.py): the TVs' notes area, the walls'
  line under the weather, until it expires;
- the **morning brief** is the TVs' morning screen (`show_morning`) and, on
  the walls, simply being awake in the morning — the window's face turns
  into the brief by itself in its morning hours.

Rooms are the house's room ids; `["all"]` is every screen.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)


class HouseOutputs:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._tasks: set[asyncio.Task] = set()

    def alert(
        self,
        key: str,
        *,
        title: str,
        message: str = "",
        kind: str = "info",
        rooms: list[str],
        seconds: int = 0,
        camera: str = "",
    ) -> list[str]:
        self._ctx.house.raise_alert(
            key=key, title=title, message=message, kind=kind, camera=camera,
            rooms=rooms or ["all"], seconds=seconds,
        )
        return rooms or ["all"]

    def note(self, text: str, rooms: list[str], hours: float) -> list[str]:
        from homeframe.tv import notes

        notes.add(text, rooms or ["all"], hours)
        self._spawn(notes.changed(self._ctx), "note")
        return rooms or ["all"]

    def morning(self, rooms: list[str]) -> list[str]:
        """The TVs' morning screen; the walls in those rooms woken onto it."""
        every = not rooms or "all" in rooms
        self._ctx.house.send_tvs({"action": "show_morning", "data": {}}, None if every else rooms)
        woken = []
        screens = getattr(self._ctx, "screens", None)
        for panel in self._ctx.panels.list():
            if every or (panel.room_id or "") in rooms:
                if screens is not None:
                    screens.force(panel.id, "awake", source="rule")
                woken.append(panel.id)
        return woken

    def _spawn(self, coro: Any, what: str) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return

        async def guarded() -> None:
            try:
                await coro
            except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
                log.exception("house_output_failed", what=what)

        task = loop.create_task(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
