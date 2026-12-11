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

import asyncio
from dataclasses import dataclass, field
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.models.dashboard import Dashboard, Page, WidgetInstance
from homeframe.models.frame import FRAME_BOARD_ID, TRANSITIONS, FrameSettings, new_frame
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.pictures.rules import PhotoRules

log = get_logger(__name__)

Action = Literal["next", "previous", "pause", "resume", "photos"]
ACTIONS: tuple[str, ...] = ("next", "previous", "pause", "resume", "photos")

#: Backlight mechanisms the agent can set a level on (agent backlight.py).
#: `ddc` is a monitor dimmed over its cable (#59). Anything else (an HDMI
#: monitor's DPMS, no agent at all) dims on the page.
DIMMABLE_BACKLIGHTS = frozenset({"bl_power", "brightness", "ddc"})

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
    if settings.night_entity:
        # Its own sleep signal wins over the house's (#105).
        sleep_entity = settings.night_entity
    elif settings.follow_house_night:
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
    settings = settings or panel.frame or new_frame()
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


@dataclass(frozen=True)
class PhotoOptions:
    """How a screen walks its photos beyond which albums (#83, #122)."""

    order: str = "shuffle"
    videos: bool = False
    leave_out: tuple[str, ...] = ()
    rules: PhotoRules = field(default_factory=PhotoRules)


@dataclass(frozen=True)
class PhotoPlan:
    """Which photos a screen shows and by what rules, and whose they are
    (`source`: "frame", "screensaver:<id>", "room:<id>" or "screen:<id>")."""

    albums: tuple[str, ...]
    options: PhotoOptions
    source: str


#: How many "same as" steps are followed (a screen like a screen like a room
#: like a room...): more is a loop or a maze, and ends at the screen's own.
_SAME_AS_MOST = 6


def room_plan(ctx: Any, room_id: str | None, _seen: tuple[str, ...] = ()) -> PhotoPlan | None:
    """A room's photos (`Room.photos`), following "same as another room";
    None when the room has none of its own to give."""
    if not room_id or room_id in _seen or len(_seen) >= _SAME_AS_MOST:
        return None
    room = ctx.panels.get_room(room_id)
    photos = getattr(room, "photos", None)
    if photos is None or not photos.set:
        return None
    if photos.same_as:
        return room_plan(ctx, photos.same_as, (*_seen, room_id))
    return PhotoPlan(
        tuple(photos.albums),
        PhotoOptions(photos.order, bool(photos.videos), tuple(photos.leave_out), photos.rules),
        f"room:{room_id}",
    )


def _own_plan(ctx: Any, panel: Any) -> PhotoPlan:
    """A Frame's own albums and rules; a resting wall's screensaver's. A
    Frame with no albums of its own shows its screensaver's photos by its own
    rules, and leaves out the screensaver's people as well as its own:
    leaving somebody out is never undone by falling back."""
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    settings = getattr(panel, "frame", None)
    if settings is None:
        return PhotoPlan(
            tuple(profile.albums),
            PhotoOptions(getattr(profile, "order", "shuffle"),
                         bool(getattr(profile, "videos", False)),
                         tuple(getattr(profile, "leave_out", ()) or ()),
                         getattr(profile, "rules", None) or PhotoRules()),
            f"screensaver:{profile.id}",
        )
    people = list(settings.leave_out)
    if not settings.albums:
        people += list(getattr(profile, "leave_out", ()) or ())
    return PhotoPlan(
        tuple(settings.albums or profile.albums or ["bundled"]),
        PhotoOptions(settings.order, bool(settings.videos), tuple(dict.fromkeys(people)),
                     settings.rules),
        "frame" if settings.albums else f"screensaver:{profile.id}",
    )


def _with_own_people(plan: PhotoPlan, panel: Any) -> PhotoPlan:
    """Somebody else's plan, still leaving out the people this Frame leaves out."""
    settings = getattr(panel, "frame", None)
    own = tuple(getattr(settings, "leave_out", ()) or ())
    if not own:
        return plan
    people = tuple(dict.fromkeys((*plan.options.leave_out, *own)))
    return PhotoPlan(plan.albums, PhotoOptions(plan.options.order, plan.options.videos, people,
                                               plan.options.rules), plan.source)


def photo_plan(ctx: Any, panel: Any, _seen: tuple[str, ...] = ()) -> PhotoPlan:
    """Whose photos a screen shows (#122), in this order:

    1. "Same as" (`Panel.photos_from`): that screen's plan, or that room's
       photos; "own" skips the room's.
    2. A Frame's own albums.
    3. Its room's photos (`Room.photos`), when the room has some.
    4. Its screensaver's.

    A "same as" that leads nowhere (the room has no photos, the screen is
    gone, a loop) falls through to the screen's own."""
    if panel is None:
        return _own_plan(ctx, None)
    source = getattr(panel, "photos_from", None) or ""
    kind, _, ref = source.partition(":")
    seen = (*_seen, getattr(panel, "id", ""))
    if kind == "screen" and ref not in seen and len(seen) < _SAME_AS_MOST:
        other = ctx.panels.get(ref)
        if other is not None:
            return _with_own_people(photo_plan(ctx, other, seen), panel)
    if kind == "room":
        plan = room_plan(ctx, ref)
        if plan is not None:
            return _with_own_people(plan, panel)
    settings = getattr(panel, "frame", None)
    if source != "own" and not kind and not (settings is not None and settings.albums):
        plan = room_plan(ctx, getattr(panel, "room_id", None))
        if plan is not None:
            return _with_own_people(plan, panel)
    return _own_plan(ctx, panel)


def photo_options(ctx: Any, panel: Any) -> PhotoOptions:
    """A screen's order, "Include videos", people left out and photo rules
    (`photo_plan`)."""
    return photo_plan(ctx, panel).options


def photo_source(ctx: Any, panel: Any) -> tuple[list[str], int]:
    """(album ids, seconds a photo) for a screen: the albums of its plan
    (`photo_plan`), at its own pace: a Frame's where it set one, its
    screensaver's otherwise."""
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    settings = getattr(panel, "frame", None)
    albums = list(photo_plan(ctx, panel).albums)
    if settings is None:
        return albums, int(profile.interval_seconds)
    seconds = getattr(settings, "interval_seconds", None) or profile.interval_seconds
    return albums, int(seconds)


def caption_choice(ctx: Any, panel: Any) -> tuple[bool, bool]:
    """(caption, with the place) for a screen: a Frame's corner setting, a
    resting wall's screensaver's (#122)."""
    settings = getattr(panel, "frame", None)
    if settings is not None:
        return bool(settings.extras.caption), bool(settings.extras.caption_place)
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    caption = bool(getattr(profile, "caption", False))
    return caption, caption and bool(getattr(profile, "caption_place", False))


#: A size a screen may say it is, in pixels (a phone at 3x is still under this).
_SIDE = (120, 10_000)
#: When nothing says how big a screen is: a landscape 1080p wall.
_ASSUMED = (1920, 1080)
# The size each screen said with its last manifest request. In memory: the
# next request (every fifteen minutes) brings it back after a restart.
_said_sizes: dict[str, tuple[int, int]] = {}


def screen_size(ctx: Any, panel: Any, said: tuple[int, int] | None = None
                ) -> tuple[tuple[int, int], str]:
    """(width, height) in pixels as the screen is seen, and where that came from.

    The screen's own word with its manifest request (`said`, its glass after
    any rotation, remembered for the admin's suggestions) first; else what
    its page last reported on its heartbeat;
    else a landscape 1080p wall, turned a quarter where the screen is
    (a `rotation` of 90 or 270, #98)."""
    def ok(w: Any, h: Any) -> tuple[int, int] | None:
        try:
            w, h = round(float(w)), round(float(h))
        except (TypeError, ValueError):
            return None
        return (w, h) if _SIDE[0] <= w <= _SIDE[1] and _SIDE[0] <= h <= _SIDE[1] else None

    panel_id = getattr(panel, "id", None)
    if said and (size := ok(*said)):
        if panel_id:
            _said_sizes[panel_id] = size
        return size, "screen"
    if panel_id in _said_sizes:
        # What it said with its last photo list: the admin judges as it does.
        return _said_sizes[panel_id], "screen"
    report = (getattr(ctx, "browser_reports", None) or {}).get(panel_id) or {}
    view = report.get("viewport") or {}
    dpr = view.get("dpr") or 1
    if view.get("w") and view.get("h") and (size := ok(view["w"] * dpr, view["h"] * dpr)):
        return size, "reported"
    w, h = _ASSUMED
    if getattr(panel, "rotation", 0) in (90, 270):
        w, h = h, w
    return (w, h), "assumed"


def fit_choice(ctx: Any, panel: Any) -> tuple[str, bool]:
    """("all" | "prefer" | "only", whether portraits pair) for a screen's photos:
    a Frame's own setting, else its screensaver's (a resting wall never pairs)."""
    settings = getattr(panel, "frame", None)
    if settings is not None:
        return settings.fit_to_screen, bool(settings.pair_portraits)
    profile = ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))
    return getattr(profile, "fit_to_screen", "all"), False


def page_dims(panel: Any) -> bool:
    """Whether the page must draw the dim itself: no backlight it can set."""
    health = getattr(panel, "health", None)
    if getattr(panel, "platform", None) in ("android", "ios"):
        return False
    return getattr(health, "backlight", None) not in DIMMABLE_BACKLIGHTS


def widget_config(ctx: Any, panel: Any) -> dict[str, Any]:
    """What the `frame` widget draws for this screen (pages/frame.js)."""
    settings: FrameSettings = panel.frame
    _albums, seconds = photo_source(ctx, panel)
    extras = settings.extras.model_dump(mode="json")
    if not extras["caption"]:
        extras["caption_place"] = False
    # Today's memories say so in the corner, with or without captions (#122),
    # and so does a child's drawing (#240, pictures/drawings.py).
    from homeframe.pictures import drawings

    plan = photo_plan(ctx, panel)
    extras["memories"] = bool(plan.options.rules.leads
                              or set(plan.albums) & set(drawings.marked()))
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


# --- photos that fit (pictures/shape.py) -------------------------------------------

#: The most photos a suggestion strip shows.
SUGGEST_MOST = 60
#: Album kinds a suggested photo can be added to: an Immich album (through
#: Immich's own API) or a Homeframe upload album (a copy kept here).
ADDABLE_KINDS = ("immich", "upload")


def _album_rows() -> list[dict[str, Any]]:
    from homeframe.tv import store as db

    return [dict(row) for row in db.q("select * from albums order by created")]


def add_targets(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """The albums a suggested photo can go in, the ones this screen shows first."""
    showing, _seconds = photo_source(ctx, panel)
    rows = [row for row in _album_rows() if row["kind"] in ADDABLE_KINDS]
    rows.sort(key=lambda row: row["id"] not in showing)
    return [{"id": row["id"], "name": row["name"], "kind": row["kind"],
             "shown": row["id"] in showing} for row in rows]


async def suggestions(ctx: Any, panel: Any, *, scope: str = "albums",
                      limit: int = 24) -> dict[str, Any]:
    """The photos that fit this screen best, and how many fit.

    `scope` "albums": the photos this screen shows (its Frame's albums, else
    its screensaver's); "library": every photo in Immich, the ones it shows
    already left out of the strip (they are counted)."""
    from homeframe.pictures import library, shape
    from homeframe.pictures import rules as photo_rules

    albums, _seconds = photo_source(ctx, panel)
    options = photo_options(ctx, panel)
    showing = await library.leave_out(await library.album_items(albums), options.leave_out)
    # What its photo rules leave out is not "in rotation" (#122).
    showing = photo_rules.keep(
        showing, await asyncio.to_thread(shape.shapes_for, library.cache_dir(), showing),
        options.rules)
    if scope == "library":
        pool = [f"i/{asset}" for asset in await library.immich_search({})]
    else:
        pool = showing
    pool = list(dict.fromkeys(pool))
    shapes = await asyncio.to_thread(shape.shapes_for, library.cache_dir(), pool)
    mode, pair = fit_choice(ctx, panel)
    size, source = screen_size(ctx, panel)
    ranked = shape.rank(pool, shapes, size, pair=pair)
    shown = set(showing)
    strip = [row for row in ranked if scope != "library" or row["ref"] not in shown]
    photos = [
        {**row, "in_rotation": row["ref"] in shown,
         "url": f"/api/wallpapers/img/{row['ref']}?size=sd"}
        for row in strip[: max(1, min(limit, SUGGEST_MOST))]
    ]
    return {
        "screen": {"w": size[0], "h": size[1], "source": source},
        "mode": mode,
        "pair": pair,
        "scope": scope,
        "total": len(pool),
        "fitting": sum(1 for row in ranked if row["fits"]),
        "unknown": sum(1 for row in ranked if not row["known"]),
        "photos": photos,
        "targets": add_targets(ctx, panel),
        "immich": bool(library.immich_url()),
    }


async def add_to_album(ctx: Any, panel: Any, ref: str, album_id: str) -> dict[str, Any]:
    """One suggested photo into one album: an Immich album through Immich's
    API (adding only), or a Homeframe upload album as a copy kept here. The
    screen fetches its photos again so it shows at the next change."""
    from homeframe.pictures import library

    row = next((r for r in _album_rows() if r["id"] == album_id), None)
    if row is None or row["kind"] not in ADDABLE_KINDS:
        raise LookupError("That album cannot take photos from here")
    kind, _, name = ref.partition("/")
    if row["kind"] == "immich":
        if kind != "i":
            raise ValueError("Only a photo from Immich can go in an Immich album")
        if not await library.immich_add_to_album(row["immich_album_id"], name):
            raise RuntimeError("Immich did not take the photo")
    elif kind == "i":
        data = await library.immich_full_picture(name)
        if not data:
            raise RuntimeError("Immich did not send the photo")
        await asyncio.to_thread(library.save_upload, album_id, data)
    elif kind == "u":
        await asyncio.to_thread(library.copy_image, name, album_id)
    else:
        raise ValueError("That photo cannot be added to an album")
    if is_frame(panel):
        ctx.directives.send(panel.id, {"type": "frame", "action": "photos"})
    log.info("frame_suggestion_added", panel=getattr(panel, "id", None), kind=row["kind"])
    return {"ok": True, "album": album_id, "name": row["name"], "kind": row["kind"]}
