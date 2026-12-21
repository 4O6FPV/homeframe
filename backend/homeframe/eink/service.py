"""The e-ink side of the server: drawing a display's picture, keeping it for
its download, deciding its next wake, and what its firmware last logged.

One per app, at `app.state.eink` (eink/__init__.py installs it).
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.eink.data import Gathered, gather
from homeframe.eink.face import sample_face
from homeframe.eink.models import EinkDisplay
from homeframe.eink.refresh import Refresh, next_refresh, spend
from homeframe.eink.render import Spec, encode, render, render_pairing
from homeframe.eink.store import EinkStore
from homeframe.eink.style import DEFAULT as DEFAULT_STYLE
from homeframe.eink.style import Style, style_for

log = get_logger(__name__)

# A drawn picture waits this long for its download (TRMNL fetches it straight
# after /api/display; a minute is generous, an hour covers a slow retry).
IMAGE_TTL = 3600.0
MAX_LOG_LINES = 30


@dataclass
class Picture:
    data: bytes
    media_type: str
    # TRMNL's `filename`: changes only when the picture does; 31 characters at most.
    filename: str
    made: float


def spec_of(display: EinkDisplay) -> Spec:
    """What the face is drawn on: the panel, or the panel on its side when
    its picture is turned a quarter (`EinkDisplay.rotation`)."""
    if display.rotation in (90, 270):
        return Spec(display.height, display.width, display.levels, display.dither)
    return Spec(display.width, display.height, display.levels, display.dither)


class EinkService:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.store = EinkStore(ctx.store)
        # display id -> (download token, picture)
        self._pictures: dict[str, tuple[str, Picture]] = {}
        self._logs: dict[str, deque] = {}
        # Wrong keys and setups per client address.
        self.failures = RateLimiter(max_events=20, window_seconds=60.0)
        self.setups = RateLimiter(max_events=10, window_seconds=300.0)
        # Local time; a test sets it.
        self.now = datetime.now
        # Rendering is CPU work: one at a time, off the event loop.
        self._render_lock = asyncio.Lock()

    # --- drawing ---------------------------------------------------------------

    async def _encode(self, image_fn, display_or_spec: EinkDisplay | Spec,
                      fmt: str) -> tuple[bytes, str]:
        spec = display_or_spec if isinstance(display_or_spec, Spec) else spec_of(display_or_spec)
        turn = 0 if isinstance(display_or_spec, Spec) else display_or_spec.rotation

        def work() -> tuple[bytes, str]:
            image = image_fn(spec)
            if turn:
                # Pillow turns counter-clockwise; a quarter turn moves no gray.
                image = image.rotate(-turn, expand=True)
            return encode(image, fmt, spec.levels)  # type: ignore[arg-type]

        async with self._render_lock:
            return await asyncio.to_thread(work)

    async def face_image(self, display: EinkDisplay, *, fmt: str | None = None,
                         now: datetime | None = None) -> tuple[bytes, str, Gathered]:
        gathered = await gather(self.ctx, display, now or self.now())
        theme = self.theme_for(display)
        data, media_type = await self._encode(
            lambda spec: render(gathered.face, spec, theme, large_text=display.large_text),
            display,
            fmt or display.image_format,
        )
        return data, media_type, gathered

    def theme_for(self, display: EinkDisplay) -> Style:
        """The display's theme as a panel wears it: its own assignment, its
        room's, the house's (themes/store.py resolve), mapped by eink/style.py.
        A house without the themes store draws the house's own face."""
        themes = getattr(self.ctx, "themes", None)
        if themes is None:
            return DEFAULT_STYLE
        try:
            return style_for(themes.for_panel(panel_id=display.id, room_id=display.room_id))
        except Exception:  # noqa: BLE001 - a theme problem must never blank a display
            log.warning(
                "eink: theme for %s could not be resolved; drawing the house face", display.id
            )
            return DEFAULT_STYLE

    async def pairing_image(self, display: EinkDisplay, hint: str = "") -> tuple[bytes, str]:
        return await self._encode(
            lambda spec: render_pairing(display.code or "------", spec, hint=hint),
            display,
            display.image_format,
        )

    async def sample_image(self, spec: Spec, *, large_text: bool = False) -> tuple[bytes, str]:
        face = sample_face(self.now())
        return await self._encode(lambda s: render(face, s, large_text=large_text), spec, "png")

    def refresh_for(self, display: EinkDisplay, gathered: Gathered,
                    now: datetime | None = None) -> Refresh:
        return next_refresh(
            display.refresh,
            now=now or self.now(),
            presence=gathered.presence,
            battery=display.battery_percent,
            charging=display.charging,
            alerts=gathered.alerts,
            log=display.urgent,
            after_urgent=(display.last_refresh_reason or "").startswith("urgent:"),
            changes=gathered.changes,
        )

    def told(self, display: EinkDisplay, refresh: Refresh,
             now: datetime | None = None) -> EinkDisplay:
        """What a display was just told to do, kept: the admin's "next in"
        line, and the early wake charged to its budget. Only a device's own
        wake comes here, never a preview."""
        update = {
            "last_refresh_seconds": refresh.seconds,
            "last_refresh_reason": refresh.reason,
            "urgent": spend(display.urgent, refresh, now or self.now()),
        }
        if all(getattr(display, k) == v for k, v in update.items()):
            return display
        return self.store.save(display.model_copy(update=update))

    def keep(
        self, display: EinkDisplay, data: bytes, media_type: str, stem: str
    ) -> tuple[str, Picture]:
        """Hold a drawn picture for its download under a fresh, unguessable token."""
        self._expire()
        token = secrets.token_urlsafe(18)
        filename = f"{stem}-{int(time.time())}"[:31]
        picture = Picture(data, media_type, filename, time.monotonic())
        self._pictures[display.id] = (token, picture)
        return token, picture

    def picture(self, display_id: str, token: str) -> Picture | None:
        held = self._pictures.get(display_id)
        if held is None or not secrets.compare_digest(held[0], token):
            return None
        if time.monotonic() - held[1].made > IMAGE_TTL:
            return None
        return held[1]

    def _expire(self) -> None:
        now = time.monotonic()
        for key in [k for k, (_, p) in self._pictures.items() if now - p.made > IMAGE_TTL]:
            self._pictures.pop(key, None)

    def forget(self, display_id: str) -> None:
        self._pictures.pop(display_id, None)
        self._logs.pop(display_id, None)

    # --- the firmware's own log ------------------------------------------------

    def add_logs(self, display: EinkDisplay, entries: list[Any]) -> int:
        lines = self._logs.setdefault(display.id, deque(maxlen=MAX_LOG_LINES))
        added = 0
        for entry in entries[:MAX_LOG_LINES]:
            if isinstance(entry, dict):
                message = str(entry.get("message") or entry.get("log_message") or "")[:300]
                level = str(entry.get("level") or "")[:16]
            else:
                message, level = str(entry)[:300], ""
            if not message:
                continue
            lines.append({"at": datetime.now(UTC).isoformat(), "level": level,
                          "message": message})
            added += 1
        if added:
            self.store.touch(display, last_log_at=datetime.now(UTC).isoformat())
        return added

    def logs(self, display_id: str) -> list[dict]:
        return list(self._logs.get(display_id, ()))
