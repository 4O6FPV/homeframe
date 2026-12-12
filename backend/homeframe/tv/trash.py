"""Trash day on the TVs (#136): the line a TV's info card shows, and when to tell them.

A TV whose editor ticked "Trash day" under its info card gets the line in its
config (tv_api.py `trash_for`): `{when, date, recycling, moved, text}`, the
words already said in the TV's language (eink/words.py), as the trip countdown
comes. The line changes three times a pickup (the evening before, the day,
the day after), so at every look of the standalone refresh loop this checks
whether it changed and, when it did, every TV gets a new config. Nothing is
sent while it stays the same, and nothing at all with trash day off.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

FEATURE = "trash_day"


class TvTrash:
    def __init__(self, ctx: Any, push_all: Callable[[], Awaitable[Any]],
                 *, clock: Callable[[], datetime] | None = None) -> None:
        self._ctx = ctx
        self._push_all = push_all
        self._clock = clock or datetime.now
        # What the TVs were last told, without its words; None: not yet looked.
        self._sent: tuple | None = None

    def showing(self) -> dict[str, Any] | None:
        """standalone/trash.py `showing` now, or None (off, or nothing due)."""
        from homeframe.features.gates import feature_on
        from homeframe.standalone import trash

        local = getattr(self._ctx, "local", None)
        if local is None:
            return None
        day = local.config().trash
        if day.weekday is None or not feature_on(self._ctx, FEATURE):
            return None
        return trash.showing(day, self._clock())

    def now(self, tag: str | None) -> dict[str, Any] | None:
        """The line for a TV in `tag`'s language, or None."""
        from homeframe.eink.words import trash_line

        shown = self.showing()
        if shown is None:
            return None
        return {**shown, "text": trash_line(tag, shown) or ""}

    async def tick(self) -> None:
        try:
            shown = self.showing()
        except Exception:  # noqa: BLE001 - the loop goes on; next look tries again
            log.exception("tv_trash_unread")
            return
        key = tuple(sorted((shown or {}).items()))
        if self._sent is None:
            # The first look is a baseline: every config sent from now carries it.
            self._sent = key
            return
        if key == self._sent:
            return
        self._sent = key
        try:
            await self._push_all()
        except Exception:  # noqa: BLE001 - a TV that cannot be told now is told when it asks
            log.exception("tv_trash_push_failed")
