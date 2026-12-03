"""Frames: display-only photo screens (models/frame.py, docs/help/frames.md).

Everything a Frame needs beyond what every screen already has, in one place:

- the built-in `frame` board every Frame loads, made and published here on
  demand (one page, one `frame` widget; it holds no settings of its own);
- the widget's config for one Frame, filled in from its settings when the
  screen connects (`fill_board`, called from the panel socket's hello);
- the screen behavior those settings mean (`screen_policy`): night, dim,
  presence, brightness, written onto the screen's `ScreenPolicy` so the
  scheduler, the agent and the page do what they do for every screen;
- the photos (`photo_source`): the Frame's own albums, else its screensaver's;
- the commands (`command`): next, previous, pause, resume, and which album,
  one entry point for the admin, the Home Assistant integration and any
  later automation API.

Nothing in this module knows about HTTP: api/frames.py and api/integration.py
are its callers.
"""

from __future__ import annotations

from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.models.dashboard import Dashboard, Page, WidgetInstance
from homeframe.models.frame import FRAME_BOARD_ID, TRANSITIONS, FrameSettings
from homeframe.models.panel import Panel, ScreenPolicy

log = get_logger(__name__)

Action = Literal["next", "previous", "pause", "resume", "photos"]
ACTIONS: tuple[str, ...] = ("next", "previous", "pause", "resume", "photos")

#: Backlight mechanisms the agent can set a level on (agent backlight.py).
#: Anything else (an HDMI monitor's DPMS, no agent at all) dims on the page.
DIMMABLE_BACKLIGHTS = frozenset({"bl_power", "brightness"})

#: The profile the frame board is drawn against when the house has it.
_PROFILE = "pi-15in-1080p"

# Paused Frames, by panel id. Kept in memory on purpose: a restart resumes
# them, which is what a photo frame left paused by an automation should do.
_paused: set[str] = set()


def is_frame(panel: Any) -> bool:
    return getattr(panel, "frame", None) is not None


def is_frame_board(dashboard: Any) -> bool:
    """The built-in board: one page, one `frame` widget."""
    pages = getattr(dashboard, "pages", None) or []
    return bool(pages) and all(
        len(page.widgets) == 1 and page.widgets[0].type == "frame" for page in pages
    )


def frame_board(profile_id: str) -> Dashboard:
    """The vessel. Its widget's config is filled per screen (`fill_board`)."""
    return Dashboard(
        id=FRAME_BOARD_ID,
        name="Frame",
        profile_id=profile_id,
        # Photos are never re-tinted by a phase: the night is the screen's own.
        phases=["day"],
        dock_enabled=False,
        pages=[
            Page(
                id="frame",
                name="Frame",
                layout="grid",
                grid_columns=1,
                grid_rows=1,
                widgets=[WidgetInstance(id="frame", type="frame", x=0, y=0, w=1, h=1, config={})],
            )
        ],
    )


def ensure_board(ctx: Any) -> Dashboard:
    """The frame board, published; made the first time a screen becomes a Frame."""
    published = ctx.dashboards.get_published(FRAME_BOARD_ID)
    if published is not None and is_frame_board(published):
        return published
    profiles = [p.id for p in ctx.profiles.list()]
    profile = _PROFILE if _PROFILE in profiles else (profiles[0] if profiles else _PROFILE)
    ctx.dashboards.save_draft(frame_board(profile))
    board = ctx.dashboards.publish(FRAME_BOARD_ID)
    log.info("frame_board_published", version=board.version)
    return board


# --- what the screen does ----------------------------------------------------


def screen_policy(settings: FrameSettings, panel: Panel, ctx: Any) -> dict[str, Any]:
    """The ScreenPolicy a Frame with these settings wears.

    Night is the house's night when asked (the sleep entity under Design →
    Look, `Appearance.sleep_entity`), its window as well; `off` powers the
    display down where the agent can, and the page goes black either way.
    Presence: with `presence_minutes`, the Frame goes off after that long with
    nobody in its room and comes back the moment somebody walks in. Nothing
    touches a Frame, so no grace after a touch at night.
    """
    current = panel.screen.model_dump(mode="json")
    sleep_entity = None
    if settings.follow_house_night:
        sleep_entity = getattr(ctx.appearance.get(), "sleep_entity", None)
    wake = list(settings.wake_on)
    if not wake and settings.presence_minutes and panel.room_id:
        room = ctx.panels.get_room(panel.room_id)
        wake = list(getattr(room, "occupancy_sources", []) or [])[:8]
    night = settings.night != "on"
    policy = {
        **current,
        "idle_seconds": settings.presence_minutes * 60 if wake else 0,
        "idle_mode": "off",
        "idle_appearance": "dark",
        "night_start": settings.night_start if night else None,
        "night_end": settings.night_end if night else None,
        "night_mode": "dim" if settings.night == "dim" else "off",
        "night_brightness": settings.night_level,
        "night_idle_seconds": 0,
        "night_follows": sleep_entity if night else None,
        "day_brightness": settings.brightness,
        "wake_on": wake,
        "wake_on_during_night": False,
        "stay_awake_while_present": bool(wake),
    }
    # Validated here so a bad combination is refused before anything is saved.
    return ScreenPolicy.model_validate(policy).model_dump(mode="json")


def make(ctx: Any, panel_id: str, settings: FrameSettings | None = None) -> Panel:
    """Make this screen a Frame (or save a Frame's settings)."""
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise KeyError(panel_id)
    if panel.kind == "fully":
        raise ValueError(
            "A Fully Kiosk tablet cannot be a Frame. Use a Raspberry Pi, the Homeframe "
            "tablet app, or any browser paired by code."
        )
    settings = settings or panel.frame or FrameSettings()
    ensure_board(ctx)
    was = is_frame(panel)
    updated = ctx.panels.update(
        panel_id,
        {"frame": settings.model_dump(mode="json"),
         "screen": screen_policy(settings, panel, ctx)},
    )
    ctx.screens.refresh_watched_soon()
    # Whatever its touchscreen said before, a Frame is woken by its schedule and
    # its room, never by a tap (api/agent.py skips the report for a Frame).
    ctx.screens.set_wake_health(panel_id, True)
    # A screen that just became a Frame goes there now; a Frame whose settings
    # changed reloads with them (a second of black, once, after a save).
    if was:
        ctx.directives.reload(panel_id)
    else:
        ctx.directives.switch_dashboard(panel_id, FRAME_BOARD_ID)
    log.info("frame_saved", panel=panel_id, new=not was)
    return updated


def unmake(ctx: Any, panel_id: str) -> Panel:
    """Back to an ordinary screen, on its own or its room's board."""
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise KeyError(panel_id)
    _paused.discard(panel_id)
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    from homeframe.core.screensavers import wall_idle

    screen = {**ScreenPolicy().model_dump(mode="json"), **wall_idle(profile)}
    updated = ctx.panels.update(panel_id, {"frame": None, "screen": screen})
    ctx.screens.refresh_watched_soon()
    choice = ctx.presence.choose_for_panel(updated)
    if choice.board_id:
        ctx.directives.switch_dashboard(panel_id, choice.board_id)
    else:
        ctx.directives.reload(panel_id)
    return updated


# --- the photos --------------------------------------------------------------


def photo_source(ctx: Any, panel: Any) -> tuple[list[str], int]:
    """(album ids, seconds a photo) for a screen: a Frame's own albums and pace
    where it set them, its screensaver's otherwise."""
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    settings = getattr(panel, "frame", None)
    if settings is None:
        return list(profile.albums), int(profile.interval_seconds)
    albums = list(settings.albums or profile.albums or ["bundled"])
    seconds = getattr(settings, "interval_seconds", None) or profile.interval_seconds
    return albums, int(seconds)


def page_dims(panel: Any) -> bool:
    """Whether the page must draw the dim itself: no backlight it can set."""
    health = getattr(panel, "health", None)
    if getattr(panel, "platform", None) == "android":
        return False
    return getattr(health, "backlight", None) not in DIMMABLE_BACKLIGHTS


def widget_config(ctx: Any, panel: Any) -> dict[str, Any]:
    """What the `frame` widget draws for this screen (pages/frame.js)."""
    settings: FrameSettings = panel.frame
    _albums, seconds = photo_source(ctx, panel)
    extras = settings.extras.model_dump(mode="json")
    if not extras["caption"]:
        extras["caption_place"] = False
    return {
        "interval_seconds": seconds,
        "transition": settings.transition,
        "transitions": list(TRANSITIONS),
        "fit": settings.fit,
        "order": settings.order,
        "pair_portraits": settings.pair_portraits,
        "extras": extras,
        "corner": settings.corner,
        "weather": settings.weather,
        "calendars": list(settings.calendars),
        "dim": (
            {"start": settings.dim_start, "end": settings.dim_end, "level": settings.dim_level}
            if settings.dim_start and settings.dim_end else None
        ),
        "brightness": settings.brightness,
        "page_dims": page_dims(panel),
        "paused": panel.id in _paused,
    }


def fill_board(record: dict[str, Any], ctx: Any, panel: Any) -> dict[str, Any]:
    """The frame board as one Frame draws it; any other board as it is."""
    if record.get("id") != FRAME_BOARD_ID or not is_frame(panel):
        return record
    config = widget_config(ctx, panel)
    pages = [
        {**page, "widgets": [{**widget, "config": config} for widget in page.get("widgets", [])]}
        for page in record.get("pages", [])
    ]
    return {**record, "pages": pages}


# --- commands ------------------------------------------------------------------


def paused(panel_id: str) -> bool:
    return panel_id in _paused


def command(ctx: Any, panel_id: str, action: str) -> dict[str, Any]:
    """Next, previous, pause, resume, or "photos" (fetch the photo list again).

    Delivered to the page as a `frame` directive; 0 delivered means the Frame
    is not connected, which the caller says.
    """
    panel = ctx.panels.get(panel_id)
    if panel is None or not is_frame(panel):
        raise KeyError(panel_id)
    if action not in ACTIONS:
        raise ValueError(f"Unknown Frame action {action!r}")
    if action == "pause":
        _paused.add(panel_id)
    elif action == "resume":
        _paused.discard(panel_id)
    delivered = ctx.directives.send(panel_id, {"type": "frame", "action": action})
    return {"ok": True, "delivered": delivered, "paused": panel_id in _paused}


def set_album(ctx: Any, panel_id: str, album_id: str | None) -> Panel:
    """Show one album (or, with None, the screen's screensaver photos)."""
    panel = ctx.panels.get(panel_id)
    if panel is None or not is_frame(panel):
        raise KeyError(panel_id)
    albums = [album_id] if album_id else []
    updated = ctx.panels.update(
        panel_id, {"frame": {**panel.frame.model_dump(mode="json"), "albums": albums}}
    )
    ctx.directives.send(panel_id, {"type": "frame", "action": "photos"})
    return updated


def status(ctx: Any, panel: Any) -> dict[str, Any] | None:
    """A Frame's state for the integration: paused, and which album."""
    if not is_frame(panel):
        return None
    albums = list(panel.frame.albums)
    return {
        "paused": panel.id in _paused,
        "album": albums[0] if len(albums) == 1 else None,
        "albums": albums,
        "transition": panel.frame.transition,
    }
