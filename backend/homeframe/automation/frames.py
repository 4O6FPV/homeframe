"""A Frame's controls (core/frames.py, docs/help/frames.md) as an action (scope
`screens`): the Home Assistant integration's Next photo, Previous photo, Paused
and Album, and the same for the HTTP API, webhooks and assistants."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import SCREENS
from homeframe.core import frames
from homeframe.core.logging import get_logger

log = get_logger(__name__)


def library_albums() -> list[dict[str, str]]:
    """The picture library's albums, for a Frame's album picker."""
    from homeframe.tv import store as tv_db

    try:
        rows = tv_db.q("select id, name from albums order by created")
    except Exception:  # noqa: BLE001 - no library (a bare test app): no albums
        rows = []
    return [{"id": "bundled", "name": "Built-in"}] + [
        {"id": row["id"], "name": row["name"]} for row in rows
    ]


class FrameBody(BaseModel):
    """Next, previous, pause, resume, or `album` (with `album`: one album id, or
    none for the screen's screensaver photos)."""

    screen: str = Field(min_length=1, max_length=64, description="The Frame's screen id.")
    action: Literal["next", "previous", "pause", "resume", "album"]
    album: str | None = Field(default=None, max_length=64,
                              description="With `album`: the album to show; empty for its "
                              "screensaver's photos.")


@action(
    "frame", scope=SCREENS, model=FrameBody, title="Control a Frame",
    description="""A Frame (a photo-only screen): the next or previous photo, pause or
    resume the slideshow, or show one album (none: its screensaver's photos).""",
    said="controlled a Frame", target=lambda b: b.screen,
)
async def frame(ctx: Any, body: FrameBody, caller: Caller) -> dict[str, Any]:
    panel = ctx.panels.get(body.screen)
    if panel is None or getattr(panel, "frame", None) is None:
        raise ActionError("No such Frame", status=404)
    if body.action == "album":
        album = body.album or None
        if album and album not in {a["id"] for a in library_albums()}:
            raise ActionError("No such album", status=422)
        frames.set_album(ctx, panel.id, album)
        out = {"ok": True, **(frames.status(ctx, ctx.panels.get(panel.id)) or {})}
    else:
        out = frames.command(ctx, panel.id, body.action)
    log.info("automation_frame", screen=panel.id, action=body.action)
    return out
