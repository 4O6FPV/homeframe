"""What an import holds between its steps, in memory only (one server process).

- A **staged** file: checked once on upload (packages/reader.py), then
  previewed, bound and installed by its token. Only the admin who uploaded it
  can use the token; it is gone after 30 minutes or once installed.
- A **preview** board: the board the install would make, built for a room so
  the device frame can draw it (`/dashboards/preview-…?draft=1`, an admin's
  session only). It is never stored, never listed and never on a screen.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from homeframe.models.dashboard import Dashboard
from homeframe.packages.reader import Package, ThemePackage

TTL_SECONDS = 30 * 60
MAX_STAGED = 8
MAX_PREVIEWS = 8
PREVIEW_PREFIX = "preview-"


@dataclass
class Staged:
    package: Package | ThemePackage
    file_name: str
    by: str
    at: float = field(default_factory=time.monotonic)
    #: Where it came from: a file the admin chose, or the community gallery
    #: (api/gallery.py), with the gallery entry's id.
    source: str = "file"
    entry: str | None = None


class Staging:
    def __init__(self) -> None:
        self._staged: dict[str, Staged] = {}
        self._previews: dict[str, tuple[float, Dashboard]] = {}

    def _sweep(self) -> None:
        now = time.monotonic()
        # pop, not del: sync routes sweep from the threadpool beside the loop's.
        for token, staged in list(self._staged.items()):
            if now - staged.at > TTL_SECONDS:
                self._staged.pop(token, None)
        for board_id, (at, _board) in list(self._previews.items()):
            if now - at > TTL_SECONDS:
                self._previews.pop(board_id, None)

    def stage(
        self,
        package: Package | ThemePackage,
        file_name: str,
        by: str,
        *,
        source: str = "file",
        entry: str | None = None,
    ) -> str:
        self._sweep()
        # Per admin: one admin's uploads never push out another's import.
        mine = [t for t, s in list(self._staged.items()) if s.by == by]
        while len(mine) >= MAX_STAGED:
            oldest = min(mine, key=lambda t: self._staged[t].at)
            self._staged.pop(oldest, None)
            mine.remove(oldest)
        token = secrets.token_urlsafe(18)
        self._staged[token] = Staged(package, file_name, by, source=source, entry=entry)
        return token

    def get(self, token: str, by: str) -> Staged | None:
        self._sweep()
        staged = self._staged.get(token)
        if staged is None or not secrets.compare_digest(staged.by, by):
            return None
        return staged

    def drop(self, token: str) -> None:
        self._staged.pop(token, None)

    def preview(self, board: Dashboard) -> str:
        self._sweep()
        while len(self._previews) >= MAX_PREVIEWS:
            oldest = min(self._previews, key=lambda b: self._previews[b][0])
            self._previews.pop(oldest, None)
        self._previews[board.id] = (time.monotonic(), board)
        return board.id

    def preview_board(self, board_id: str) -> Dashboard | None:
        if not board_id.startswith(PREVIEW_PREFIX):
            return None
        self._sweep()
        held = self._previews.get(board_id)
        return held[1] if held else None


def staging_of(ctx: Any) -> Staging:
    staging = getattr(ctx, "_package_staging", None)
    if staging is None:
        staging = Staging()
        ctx._package_staging = staging  # noqa: SLF001
    return staging


def new_preview_id() -> str:
    return f"{PREVIEW_PREFIX}{secrets.token_hex(6)}"
