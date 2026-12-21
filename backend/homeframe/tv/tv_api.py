"""What the TVs talk to (LAN listener, port 8520). Every request carries the TV's token.

Ported from the Homeframe hub byte-for-byte on the wire: same paths, same
messages, same status codes. A TV cannot tell which server it reached.

    WS  /api/tv/ws            the TV's persistent connection (pub/sub, see pubsub.py)
    GET /api/tv/config        config fallback for a TV that can't hold a socket
    GET /api/tv/images?for=wallpaper|screensaver   image refs for this TV
    GET /img/{ref}?size=4k|hd photo (u/<id>, i/<immich asset>, b/<bundled file>)
    GET /icon/{package}       custom app icon
    GET /plex/poster/{key}    a seasonal row's poster (seasons/), relayed from Plex once
    GET /plex/image/{key}/{kind}  a publisher row's poster or backdrop (seasons/feeds.py)
    GET /api/tv/plex/feed/{name}  the Plex rows / search results (seasons/feeds.py)
    GET /seerr/poster/{file}  a request tile's poster, relayed from Overseerr's image proxy
    POST /api/tv/request      request a seasonal row's suggested title (seasons/requests.py)
    GET  /api/tv/seerr/search?q=      Search's "Not in your library · Request it"
                                      (overseerr/requesting.py)
    GET  /api/tv/seerr/show/{tmdb_id} a show's seasons, for "Which seasons?"
    POST /api/tv/seerr/request        request a title a search showed this TV

    POST /api/bridge/command   HA / voice brain -> TVs (X-Bridge-Token, a separate secret)
    POST /api/bridge/note      "leave a note on the TVs" by voice
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from homeframe.core import asked_restarts
from homeframe.core.discovery import discovery_secret, proof
from homeframe.core.errors import Invalid
from homeframe.core.locale import house_locale, screen_language
from homeframe.core.logging import get_logger
from homeframe.core.screensavers import tv_block
from homeframe.frigate.config import camera_label
from homeframe.models.appearance import Appearance
from homeframe.models.panel import clean_last_restart, clean_restarts, sane_vital
from homeframe.models.screensaver import Screensaver
from homeframe.overseerr.client import OverseerrError
from homeframe.pictures import library
from homeframe.pictures.rules import PhotoRules
from homeframe.tv import (
    activity,
    config,
    defaults,
    ha_proxy,
    handover,
    health,
    icons,
    migrate,
    notes,
)
from homeframe.tv import platform as tv_platform
from homeframe.tv import store as db
from homeframe.tv.acks import acks
from homeframe.tv.pubsub import hub

router = APIRouter()
log = get_logger(__name__)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# What a TV may change about itself from its own Settings screen and app menus.
TV_EDITABLE = {
    "favorites",
    "hidden_apps",
    "layout",
    "theme",
    "accent",
    "wallpaper",
    # Not "screensaver": it is the TV's profile (models/screensaver.py), shared
    # with other screens and set in the admin; a TV's own edit would be
    # overwritten on its next config, or change every screen on the profile.
    "new_in_plex",
    "coming_soon",
    "bedtime",
    "info_panel",
    "calendars",
    "watchlist_card",
    "notes",
    "camera_alert_mode",
    "alerts",
    "room_lights",
    "calendar_hide",
    "sleep_keys",
    "quick_actions",
    "text_scale",
    "sounds",
    "resume_prompt",
    "calendar_names",
    "calendar_styles",
    # Long-press a camera tile: its favorites lead this TV's grid (config.effective_cameras).
    "camera_favorites",
}


def activity_webhook_file() -> str:
    return db.path("activity-webhook")


def bridge_token_file() -> str:
    return db.path("bridge-token")


def _deep(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Nested dicts (wallpaper, screensaver, bedtime) merge key by key."""
    out = dict(patch)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = {**base[k], **v}
    return out


def tv_for_token(token: str | None) -> dict[str, Any]:
    if not token:
        raise HTTPException(401, "missing device token")
    presented = token_hash(token)
    # Its token, or one handed over and not yet used (promoted on this first use:
    # tv/handover.py), so a hand-over that never reached the TV can't lock it out.
    row = handover.match(presented)
    if row is None and (moving := migrate.tv_for_pending(presented)):
        # The new app of a TV moving to the current app id (migrate.py).
        row = next(iter(db.q("select * from tvs where id = ?", moving)), None)
    if row is None:
        raise HTTPException(401, "unknown device token")
    return row


def cameras_allowed(tv: dict[str, Any], path: str | None = None) -> bool:
    """Whether this TV's profile includes the cameras (a Guest TV's does not, as a
    Guest screen is refused /api/frigate/: permissions/http.py). With `path`, a
    refusal is written down as the screens' routes are (Permissions.check_route)."""
    if permissions is None:
        return True
    caller = f"tv:{tv['id']}"
    try:
        if path is not None:
            return permissions.check_route(caller, ["cameras"], path) is None
        return all(policy.cameras for policy in permissions.policies_for(caller))
    except Exception:  # noqa: BLE001 - an unreadable profile shows no camera
        log.exception("tv_camera_access_unread", tv=tv["id"])
        return False


#: What a TV is told about the cameras; all of it left empty for one that may not see them.
CAMERA_KEYS_EMPTY: dict[str, Any] = {
    "cameras": [], "camera_favorites": [], "camera_stream_base": "",
    "camera_snapshot_base": "", "camera_live_base": "",
}


def notes_for(room: str) -> list[dict[str, Any]]:
    return notes.for_room(room)


# The screensaver profiles (storage/screensavers.py), bound at startup by
# tv/server.py; a bare TV app (tests) gets the built-in default.
screensavers: Any = None
# The house's appearance record (calendar_hide), bound at startup.
appearance: Any = None
# What a TV is told about finding this server (tv/connection.py) and the
# install's discovery secret (core/discovery.py), bound at startup.
connection: Any = None
secret_store: Any = None
# The seasonal Plex rows (seasons/service.SeasonalRows), bound at startup; none in a bare TV app.
seasonal: Any = None
# Seerr search and requests for the TVs' Search (overseerr/requesting.MediaRequests), bound at
# startup; none in a bare TV app, whose Search then has no request section.
seerr: Any = None
# The house's profiles (permissions/service.py), bound at startup: what music a
# Guest TV may use (#106). None in a bare TV app: every TV has full music.
permissions: Any = None
# The house publisher's Plex rows and their artwork (seasons/feeds.PlexFeeds), bound at startup.
plex_feeds: Any = None
# Who fills those rows, and this server building them (seasons/rows_source.PlexRowsSource).
plex_rows: Any = None
# The household's camera names (Connections → Camera names), bound at startup.
camera_names: Any = None
# The theme library (themes/store.py), bound at startup: the world this TV
# wears (its own "tv:<id>", else its room's, else the house's), in its bundle.
themes: Any = None
# The cameras each TV was last sent (tvs.push_camera_changes): a change to Frigate's
# list is sent to the TVs it changes.
cameras_sent: dict[str, list[str]] = {}


# The morning brief for a TV's room (brief/service.py `for_room`), bound at
# startup; a bare TV app (tests) has none and its TVs get no brief.
morning_brief: Any = None
# How long a config push waits for the brief before going without it.
BRIEF_SECONDS = 5.0


def _free_mb(value: Any) -> float | None:
    """A TV's free storage in MB, or None when it did not say a usable number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e8:
        return None
    return round(float(value), 1)


async def brief_for(tv: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The brief this TV's morning screen shows: the one person in its room
    (where is everyone), else the house's (brief/assemble.py, who sees whose)."""
    if morning_brief is None:
        return None
    try:
        calendars = list(cfg.get("calendars") or [])
        weather = cfg.get("weather_entity") or None
        return await asyncio.wait_for(morning_brief(tv["room"], calendars, weather), BRIEF_SECONDS)
    except Exception:  # noqa: BLE001 - the TV draws its own morning without it
        log.info("tv_brief_failed", tv=tv["id"])
        return None


# The trip countdown (trips/service.py `next`), bound at startup; a bare TV app
# (tests) has none and its TVs get no countdown.
trip_countdown: Any = None
# The official weather alerts a TV's config carries (tv/weather_alerts.py
# `for_tv`, #240): [] for a TV that does not show them. Bound at startup.
weather_alerts: Any = None
# Trash day as the screens say it now (standalone/trash.py `showing`, with its
# words in a language: `trash_now(tag)`), bound at startup; None in a bare app.
trash_now: Any = None


def trash_for(cfg: dict[str, Any], tag: str | None) -> dict[str, Any] | None:
    """Trash day for a TV that shows it on its info card (#136): an opt-in
    line, `trash` in `info_panel`; None for every other TV."""
    if trash_now is None or "trash" not in (cfg.get("info_panel") or []):
        return None
    try:
        return trash_now(tag)
    except Exception:  # noqa: BLE001 - a config without trash day is still a config
        log.info("tv_trash_failed")
        return None


async def trip_for() -> dict[str, Any] | None:
    """The house's next trip, as every screen says it, or None."""
    if trip_countdown is None:
        return None
    try:
        return await asyncio.wait_for(trip_countdown(), BRIEF_SECONDS)
    except Exception:  # noqa: BLE001 - a config without the countdown is still a config
        log.info("tv_trip_failed")
        return None


def _screensavers() -> Any:
    if screensavers is None:
        class _Default:
            def resolve(self, _id: str | None) -> Screensaver:
                return Screensaver(id="default", name="Default", albums=["bundled"], style="frame",
                                   interval_seconds=20, start_after_minutes=10)
        return _Default()
    return screensavers


#: Enough of the family's own photos that they lead the show.
MEMORIES_LEAD = 6


def mix_memories(memories: list[str], albums: list[str]) -> list[str]:
    """The screensaver's order. With enough photos from around this date, they lead:
    two of them, then one from the albums. With only a few, the albums lead and a
    memory comes every third photo, so a handful is not looped on its own."""
    if not memories:
        return albums
    if not albums:
        return memories
    mixed: list[str] = []
    if len(memories) >= MEMORIES_LEAD:
        for i, ref in enumerate(memories):
            mixed.append(ref)
            if i % 2 == 1:
                mixed.append(albums[(i // 2) % len(albums)])
        return mixed
    for i, ref in enumerate(albums):
        mixed.append(ref)
        if i % 2 == 1:
            mixed.append(memories[(i // 2) % len(memories)])
    return mixed


def access_for(tv: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """What this TV may use, as a wall's hello says it: the music (#106, #67),
    `music` full, queue or none, and `play_next` (queue only's one option);
    and what it may switch (#66, tv/access.py): `profile`, `doors` "status"
    or "full", `blocked` (things it may never switch) and `ask`. The server
    refuses the rest whatever the TV draws; this is so it doesn't draw it."""
    from homeframe.tv import access

    if permissions is None:
        return {"music": "full", "play_next": True, **access.OPEN}
    said = permissions.music_access(f"tv:{tv['id']}")
    ctx = getattr(permissions, "ctx", None)
    return {"music": said["level"], "play_next": bool(said["play_next"]),
            **access.access_for(permissions, ctx, tv, cfg or {})}


def world_for(tv: dict[str, Any]) -> dict[str, Any] | None:
    if themes is None:
        return None
    try:
        return themes.for_tv(tv_id=tv["id"], room_id=tv["room"])
    except Exception:  # noqa: BLE001 - a TV without its theme still gets its config
        log.exception("tv_world_failed", tv=tv["id"])
        return None


def _room_photos(tv: dict[str, Any]) -> Any:
    """The photos of this TV's room (#122), or None: the room has none, or
    this is a bare TV app with no rooms to ask."""
    ctx = getattr(permissions, "ctx", None)
    if ctx is None:
        return None
    try:
        from homeframe.core import frames

        return frames.room_plan(ctx, tv["room"])
    except Exception:  # noqa: BLE001 - a TV without its room's photos shows its own
        log.exception("tv_room_photos_failed")
        return None


async def bundle_for(tv: dict[str, Any]) -> dict[str, Any]:
    """Everything a TV needs to draw itself: config + resolved image lists + notes."""
    cfg = json.loads(tv["config"])
    # The TV's screensaver is its profile (models/screensaver.py), not its own block.
    profile = _screensavers().resolve(cfg.get("screensaver_id"))
    cfg["screensaver"] = tv_block(profile, cfg.get("screensaver"))
    # Its photo filters (favorites only, a rating, archived left out: #122),
    # and its room's photos where the room has some (core/frames.py `room_plan`).
    photo_rules = getattr(profile, "rules", None) or PhotoRules()
    room_photos = _room_photos(tv)
    if room_photos is not None:
        cfg["screensaver"]["albums"] = list(room_photos.albums) or ["bundled"]
        cfg["screensaver"]["leave_out"] = list(room_photos.options.leave_out)
        photo_rules = room_photos.options.rules
    # The house's hidden calendar words (Setup → Look) on top of this TV's own.
    if appearance is not None:
        house = appearance.get().calendar_hide
        cfg["calendar_hide"] = list(dict.fromkeys([*house, *(cfg.get("calendar_hide") or [])]))
    # The house's entities by role; the ones this TV has not set, from what HA has now
    # (a TV made before the roles existed keeps its stored config as it was).
    # New in Plex is this server's own entity while it builds the Plex rows (rows_source.py).
    found = defaults.found_entities()
    if plex_rows is not None:
        found = plex_rows.tv_entities(found)
    cfg["entities"] = config.effective_entities(cfg.get("entities"), found)
    cfg = config.effective_settings(cfg, defaults.found_settings(tv["room"]))
    # A Kid or Guest TV (#66): without the quick controls and buttons it may never use.
    from homeframe.tv import access as tv_access

    cfg = tv_access.shape_config(permissions, tv, cfg)
    # ... and through this server to Home Assistant, never its own token (#113).
    cfg = tv_access.guard_transport(permissions, tv, cfg)
    # The house's own words: its sleep entity (Setup → Look → Night) and its camera names.
    if appearance is not None:
        look = appearance.get()
        cfg["sleep_entity"] = look.sleep_entity or ""
        cfg["asleep_states"] = list(look.asleep_states)
        cfg["drowsy_states"] = list(look.drowsy_states)
    # Its language and units (#95): its own, else the house's; the app sets it as its own.
    language = screen_language(appearance.get() if appearance is not None else Appearance(),
                               cfg.get("locale"))
    # Its cameras: Frigate's, or the ones it chose of them (config.CAMERA_MODES), each by
    # the household's name (Connections → Camera names) else Frigate's made readable,
    # so the grid, the alert pop-ups and a camera the voice opens all say the same.
    frigate = await defaults.frigate_cameras()
    cfg["cameras_mode"] = config.camera_mode(cfg)
    cfg["cameras"] = config.effective_cameras(cfg, frigate)
    cameras_sent[tv["id"]] = cfg["cameras"]
    # Live video as HLS through this server, for a TV that plays nothing else (tvOS).
    cfg["camera_live_base"] = defaults.live_base()
    names = camera_names() if camera_names is not None else {}
    cfg["camera_names"] = {
        **names, **{c: camera_label(c, names) for c in [*(frigate or []), *cfg["cameras"]]}
    }
    if not cameras_allowed(tv):
        # A profile without the cameras (Guest): no camera, and no address to reach one
        # (the RTSP base can carry go2rtc's login).
        cfg.update(copy.deepcopy(CAMERA_KEYS_EMPTY))
        cfg["camera_names"] = {}
        cameras_sent[tv["id"]] = []
    # Optional: a Home Assistant webhook the TV also posts what it is doing to, for a
    # house whose own YAML reads it (tv/activity.py has the built-in way).
    webhook = _setting("activity_webhook", activity_webhook_file())
    if webhook:
        cfg["activity_webhook"] = "homeframe_activity_" + webhook
    # The house's own scripts for the TV's actions (ha/hooks.py, tv/actions.py): the
    # TV shows the buttons only a hook makes possible, and calls a hook itself
    # when this server cannot be reached.
    hooks = ha_hooks() if ha_hooks is not None else {}
    cfg["hooks"] = {k: v for k, v in hooks.items() if k.startswith("tv_")}
    # Plex search and Mark watched / Hide without the house's scripts: answered here
    # (tv/actions.py), so the TV gets a stand-in name that turns its menu items on.
    if plex_rows is not None:
        cfg["hooks"] = plex_rows.tv_hooks(cfg["hooks"])
    # "Ask the speaker" needs only a voice assistant in the room: the TV asks this
    # server (api/voice.py, a bounded search listen) and gets the words back itself.
    # It no longer needs the house's `tv_listen` script, whose full assistant listen
    # ran ~18 s on silence (2026-11-27).
    cfg["voice_search"] = bool(cfg.get("voice_search"))
    brief = await brief_for(tv, cfg)
    world = world_for(tv)
    trip = await trip_for()
    house_look = appearance.get() if appearance is not None else Appearance()
    trash = trash_for(cfg, house_locale(house_look, screen=cfg.get("locale")))
    saver = await library.album_items(cfg.get("screensaver", {}).get("albums", ["bundled"]))
    # What each captioned picture's line says (pictures/captions.py): the TV app
    # words it in its own language; `screensaver_captions` is the English line
    # for an app too old to (#240).
    captions: dict[str, dict[str, Any]] = {}
    if cfg.get("screensaver", {}).get("memories"):
        # Photos from around this date in past years, captioned with when.
        mems = await library.immich_memories()
        captions = dict(mems)
        saver = mix_memories([r for r, _ in mems], saver)
    # The people this screensaver leaves out (#83), memories included.
    saver = await library.leave_out(saver, cfg.get("screensaver", {}).get("leave_out") or [])
    # The kids' drawings among them (an album marked "Drawings by", #240).
    from homeframe.pictures import captions as caption_facts
    from homeframe.pictures import drawings, shape, tv_show
    from homeframe.pictures import rules as rules_of

    drawn = await drawings.of_albums(cfg.get("screensaver", {}).get("albums", ["bundled"]))
    arranged = bool(photo_rules.favor_recent or photo_rules.leads or drawn)
    shapes: dict[str, Any] = {}
    if photo_rules.filters or arranged:
        shapes = await asyncio.to_thread(shape.shapes_for, library.cache_dir(), saver)
    if photo_rules.filters:
        # They judge photos; a drawing is left alone.
        passed = set(rules_of.keep([ref for ref in saver if ref not in drawn], shapes,
                                   photo_rules))
        saver = [ref for ref in saver if ref in drawn or ref in passed]
    kept = set(saver)
    captions = {ref: words for ref, words in captions.items() if ref in kept}
    show: dict[str, Any] = {}
    if photo_rules.no_repeats or arranged:
        # The order the photo rules ask for, as a wall gets it (pictures/tv_show.py).
        today = datetime.date.today()
        birthdays = (await library.immich_birthdays(
            today, tuple(cfg.get("screensaver", {}).get("leave_out") or ()))
            if photo_rules.birthdays else {})
        saver, said, show = tv_show.arrange(
            saver, shapes, photo_rules, today=today,
            salt=f"tv:{tv['id']}:{today.isoformat()}", birthdays=birthdays, who=drawn)
        captions = {**captions, **said}
    official = weather_alerts(cfg) if weather_alerts is not None else []
    return {
        "type": "config",
        "tv": {"id": tv["id"], "room": tv["room"], "name": tv["name"]},
        # Where this server is now, so a TV follows a change of address while
        # it can still reach the old one, and the secret a server it finds on
        # the network must prove it holds before the TV moves to it.
        "hub_url": connection.hub_url() if connection is not None else "",
        "discovery_secret": discovery_secret(secret_store) if secret_store is not None else "",
        "config": cfg,
        "language": language,
        "wallpapers": await library.album_items(
            cfg.get("wallpaper", {}).get("albums", ["bundled"])
        ),
        "wallpapers_evening": await library.album_items(
            cfg.get("wallpaper", {}).get("evening_albums") or []
        ),
        "screensaver": saver,
        "screensaver_captions": {
            ref: caption_facts.words(parts) for ref, parts in captions.items()
        },
        "screensaver_caption_parts": captions,
        # How to walk it (#240): no repeats, the server's order, the pictures
        # shown whole. Absent, the TV walks it as it always has.
        **({"screensaver_show": show} if show else {}),
        "custom_icons": [r["package"] for r in db.q("select package from icons")],
        "notes": notes_for(tv["room"]) if cfg.get("notes", True) else [],
        # The theme it wears (themes/tv.py), for an app that knows it: an older
        # app reads config.theme/accent as before, and with no `world` (an old
        # server, no theme library) the app draws exactly as it always has.
        **({"world": world} if world else {}),
        # The morning screen's brief (MorningUi.kt); absent, it draws the house's.
        **({"brief": brief} if brief else {}),
        # The house's next trip (trips/): "Vietnam in 4 days", on Up next and the morning screen.
        **({"trip": trip} if trip else {}),
        # Trash day (#136), for a TV whose info card shows it: "Trash goes out tomorrow".
        **({"trash": trash} if trash else {}),
        # Official weather alerts in effect (tv/weather_alerts.py, #240), for a TV
        # that shows them; absent for every other TV and when there is none.
        **({"weather_alerts": official} if official else {}),
        # "For Halloween" and the like: only while a season is on and has the titles for it.
        "seasonal": seasonal.rows() if seasonal is not None else [],
        # Requested in Overseerr and not in Plex yet, for a TV that shows it.
        "coming_soon": seasonal.coming_soon()
        if seasonal is not None and cfg.get("coming_soon") else [],
        # Search's "Not in your library · Request it": shown only with Seerr set up, and
        # whether this TV may request (a Kid or Guest TV may look, not ask: why, in words).
        "seerr": seerr.for_tv(tv["id"]) if seerr is not None
        else {"search": False, "request": False, "why": ""},
        # The music it may use (#106): a Guest TV sees what plays and the queue, and adds songs.
        "access": access_for(tv, cfg),
        # Its sleep timer (tv/actions.py), and what the other TVs are doing (tv/activity.py).
        "sleep_timer_ends": tv_actions.sleep_ends(tv["id"]) if tv_actions is not None else 0,
        "tv_activity": activity.others(tv["id"]),
    }


def hook_scripts() -> set[str]:
    """The house's scripts for the TVs' actions (ha/hooks.py), which a TV's
    HA-through-the-server calls may run like the old homeframe_* ones."""
    hooks = ha_hooks() if ha_hooks is not None else {}
    return {value.removeprefix("script.") for value in hooks.values()}


@router.websocket("/api/tv/ws")
async def tv_socket(ws: WebSocket) -> None:
    token = ws.query_params.get("token") or ws.headers.get("x-device-token")
    try:
        tv = tv_for_token(token)
    except HTTPException:
        await ws.close(code=4401)
        return
    await ws.accept()
    await hub.attach(tv["id"], ws)
    health.log_event(tv["id"], "connect", ws.client.host if ws.client else "")
    # Home Assistant through the server, for a TV in `proxy` mode (ha_proxy.py).
    ha = ha_proxy.TvHaSession(
        tv["id"], lambda m: hub.send(tv["id"], m), hook_scripts
    )
    try:
        await ws.send_json(await bundle_for(tv))
        # A session already playing (music/mode.py): its state, and music mode
        # opened again when this TV's room is in it, so a TV that reconnects
        # (an app update, a reboot) comes back to what the house is doing.
        if music_mode is not None:
            try:
                await music_mode.resend_tv(tv["id"])
            except Exception:  # noqa: BLE001 - a connect must not fail on music
                log.exception("tv_music_mode_resend_failed", tv=tv["id"])
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            ip = msg.get("ip") or (ws.client.host if ws.client else "")
            if kind in ("hello", "heartbeat"):
                prev = json.loads(
                    db.q("select state from tvs where id = ?", tv["id"])[0]["state"] or "{}"
                )
                was = str(tv.get("app_version") or "")
                now_on = str(msg.get("version") or "")
                version_changed = bool(was and now_on and was != now_on)
                if version_changed:
                    # Whatever updated it (a deploy, Google Play, a hand install):
                    # the Device health page's "last updated" (#123).
                    health.log_event(tv["id"], "version", f"{was} → {now_on}")
                if now_on:
                    # Also a TV's first word of its version: the next change
                    # is compared with it (and is an update, #213).
                    tv["app_version"] = now_on
                if (msg.get("crashes") or 0) > (prev.get("crashes") or 0):
                    health.log_event(tv["id"], "crash", (msg.get("last_crash") or "")[:400])
                    # Kept for a problem report, and said in Activity (system/crashes.py).
                    try:
                        from homeframe.system import crashes

                        crashes.note(
                            ws.app.state.ctx, kind="tv", device_id=tv["id"],
                            name=tv.get("name") or tv["id"],
                            detail=str(msg.get("last_crash") or ""),
                            app_version=str(msg.get("version") or "") or None,
                        )
                    except Exception:  # noqa: BLE001 - a heartbeat never fails on this
                        log.exception("tv_crash_note_failed", tv=tv["id"])
                # Its restarts since the app was installed and the last one (#213),
                # in the panels' shape (models/panel.py). Totals come with every
                # heartbeat, so only one that grew is news: said once in its history,
                # which is where the Device health page counts the week's from.
                restarts = clean_restarts(msg.get("restarts")) or None
                last_restart = clean_last_restart(msg.get("last_restart"))
                # One somebody asked for (an update, Device health's Restart) is
                # not the TV restarting itself (#213, core/asked_restarts.py):
                # kept as a second total, and in its history under another name.
                judged = asked_restarts.Judged(
                    tally=prev.get("restarts_asked")
                    if isinstance(prev.get("restarts_asked"), dict)
                    else None,
                    last_asked=bool(prev.get("last_restart_asked")),
                )
                if restarts and isinstance(prev.get("restarts"), dict):
                    judged = asked_restarts.judge(
                        "tv",
                        tv["id"],
                        before=clean_restarts(prev["restarts"]),
                        totals=restarts,
                        tally=judged.tally,
                        last_asked=judged.last_asked,
                        last_kind=(last_restart or {}).get("kind"),
                        last_reason=(last_restart or {}).get("reason"),
                        version_changed=version_changed,
                    )
                    if judged.own.get("app", 0) > 0:
                        health.log_event(
                            tv["id"], "restart", (last_restart or {}).get("reason") or ""
                        )
                    elif judged.asked.get("app", 0) > 0:
                        health.log_event(tv["id"], "asked_restart", judged.why or "")
                db.x(
                    "update tvs set last_seen = ?, last_ip = ?, adb_port = coalesce(?, adb_port), "
                    "app_version = ?, "
                    "state = ? where id = ?",
                    time.time(),
                    ip,
                    msg.get("adb_port"),
                    msg.get("version", ""),
                    json.dumps(
                        {
                            k: msg.get(k)
                            for k in (
                                "home_visible",
                                "screensaver_active",
                                # On its morning screen (health.morning_showing).
                                "morning",
                                "awake",
                                "foreground",
                                "wallpaper",
                                "ha_connected",
                                "ha_via",
                                "android",
                                # An Apple TV's system ("tvOS 26.2"); Android says `android`.
                                "os",
                                "model",
                                "crashes",
                                "safe_mode",
                                "adb_keeper",
                                "package",
                                # `play`, `amazon`: updated by its store, never by deploy.py
                                "distribution",
                                # Fire OS, and whether it may draw over other apps (#91): the
                                # Device health page says what this TV leaves out.
                                "fire_os",
                                "overlay",
                                # Its default input method (tv/keyboards.py): the admin offers
                                # the on-screen keyboard when it is one that draws none.
                                "keyboard",
                                # The pages this app has (#241): `calendar`, `lists`. An
                                # older app is sent its morning screen for the calendar.
                                "pages",
                            )
                        }
                        # The TV's vitals for the Device health page (#123), each
                        # checked like a panel's (models/panel.py `sane_vital`).
                        | {
                            k: sane_vital(k, msg.get(k))
                            for k in ("wifi_rssi_dbm", "network", "temp_c", "uptime_s")
                        }
                        | {"storage_free_mb": _free_mb(msg.get("storage_free_mb"))}
                        # Android TV or Apple TV (tv/platform.py): no ADB for the latter.
                        | {"platform": tv_platform.clean(msg.get("platform"))}
                        | {"restarts": restarts, "last_restart": last_restart}
                        | {
                            "restarts_asked": judged.tally,
                            "last_restart_asked": judged.last_asked,
                        }
                    ),
                    tv["id"],
                )
                if kind == "hello":
                    migrate.note_hello(tv["id"], token_hash(token or ""))
                    acks.hello(tv["id"], msg)
                if kind == "hello" and alert_actions is not None:
                    # The rule chips up now: a TV that was away missed them.
                    for chip in alert_actions.chips_for(tv):
                        await hub.send(
                            tv["id"], {"type": "command", "id": uuid.uuid4().hex[:12], **chip}
                        )
                if msg.get("last_crash"):
                    with open(db.path(f"crash-{os.path.basename(tv['room'])}.txt"), "w") as fh:
                        fh.write(msg["last_crash"])
            elif kind == "command_result":
                # what became of a command (tv/acks.py): logged, and brought up over ADB
                # when the app could not put it in front
                acks.result(tv["id"], msg)
            elif kind == "event":
                health.log_event(
                    tv["id"], str(msg.get("kind", ""))[:40], str(msg.get("detail", ""))
                )
            elif kind == "apps":
                db.x(
                    "update tvs set apps = ? where id = ?",
                    json.dumps(msg.get("apps", [])),
                    tv["id"],
                )
            elif kind == "config_patch":
                # Changes made on the TV itself (favorites, layout, theme, ...): the hub stays
                # the source of truth, so merge, save, and echo the result back.
                patch = {k: v for k, v in (msg.get("patch") or {}).items() if k in TV_EDITABLE}
                if patch:
                    row = db.q("select * from tvs where id = ?", tv["id"])[0]
                    try:
                        cfg = config.merge(
                            json.loads(row["config"]), _deep(json.loads(row["config"]), patch)
                        )
                    except Invalid as exc:
                        # A patch in the wrong shape changes nothing; the TV keeps its socket.
                        log.info("tv_config_patch_refused", tv=tv["id"], error=str(exc))
                        continue
                    db.x("update tvs set config = ? where id = ?", json.dumps(cfg), tv["id"])
                    await ws.send_json(
                        await bundle_for(db.q("select * from tvs where id = ?", tv["id"])[0])
                    )
            elif kind == "get_config":
                await ws.send_json(
                    await bundle_for(db.q("select * from tvs where id = ?", tv["id"])[0])
                )
            elif kind in ("alert_action", "alert_dismiss", "door_reply"):
                # A chip's button or Back, from the remote (tv/alert_actions.py).
                if alert_actions is not None:
                    alert_actions.handle(tv, msg)
            elif kind == "tv_action":
                # A button, the music card, the sleep timer (tv/actions.py).
                if tv_actions is not None:
                    tv_actions.handle(tv, msg)
            elif kind == "activity":
                # What the TV is doing, for HA and the other TVs (tv/activity.py).
                activity.note(tv, msg)
            elif isinstance(kind, str) and kind.startswith("ha_"):
                await ha.handle(msg)
            elif kind in ("tv_lists", "tv_list_check", "tv_list_update"):
                # The lists page, in either mode (ha_proxy.py, #241).
                await ha.handle_tv(msg)
    except WebSocketDisconnect:
        pass
    finally:
        await ha.close()
        if await hub.detach(tv["id"], ws):
            health.log_event(tv["id"], "disconnect")


@router.get("/api/tv/config")
async def tv_config(x_device_token: str | None = Header(None)) -> dict[str, Any]:
    return await bundle_for(tv_for_token(x_device_token))


@router.get("/api/tv/identity")
async def tv_identity(nonce: str = Query(..., pattern=r"^[0-9a-f]{32,64}$"),
                      host: str | None = Header(None)) -> dict[str, Any]:
    """What a TV asks a server it found on the network before moving to it:
    HMAC(discovery secret, nonce + newline + the address it was reached at),
    the same proof the Pi agents check (api/agent.py `agent_identity`)."""
    if secret_store is None:
        raise HTTPException(503, "not ready")
    return {"proof": proof(discovery_secret(secret_store), nonce, host or "")}


@router.get("/img/{kind}/{ref}")
async def image(
    kind: str,
    ref: str,
    size: str = Query("4k"),
    t: str | None = None,
    x_device_token: str | None = Header(None),
):
    tv_for_token(x_device_token or t)
    # The TVs default to the 4k rendition; everyone else to hd.
    path = await library.image_path(kind, ref, "hd" if size == "hd" else "4k")
    if not path:
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800, immutable"})


@router.get("/icon/{package}")
async def icon(package: str, t: str | None = None, x_device_token: str | None = Header(None)):
    tv_for_token(x_device_token or t)
    path = icons.icon_path(package)
    if not (path and os.path.exists(path)):
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/plex/poster/{rating_key}")
async def plex_poster(
    rating_key: str, t: str | None = None, x_device_token: str | None = Header(None)
):
    """A seasonal row's poster: fetched from Plex the first time, then from disk."""
    tv_for_token(x_device_token or t)
    path = await seasonal.poster(rating_key) if seasonal is not None else None
    if path is None:
        raise HTTPException(404)
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"}
    )


@router.get("/plex/image/{rating_key}/{kind}")
async def plex_image(
    rating_key: str, kind: str, t: str | None = None, x_device_token: str | None = Header(None)
):
    """A publisher row's poster or backdrop (`poster` / `art`): from Plex once, then from disk."""
    tv_for_token(x_device_token or t)
    path = await plex_feeds.image(rating_key, kind) if plex_feeds is not None else None
    if path is None:
        raise HTTPException(404)
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"}
    )


@router.get("/api/tv/plex/feed/{name}")
async def plex_feed(name: str, x_device_token: str | None = Header(None)) -> Response:
    """The Plex feed `name` (rows, new, search-<id>), built here or sent by a publisher."""
    tv_for_token(x_device_token)
    body = plex_feeds.get(name) if plex_feeds is not None else None
    if body is None:
        raise HTTPException(404)
    return Response(body, media_type="application/json", headers={"Cache-Control": "no-store"})


@router.get("/seerr/poster/{name}")
async def seerr_poster(name: str, t: str | None = None, x_device_token: str | None = Header(None)):
    """A request tile's poster, from Overseerr's image proxy: a TV never reaches TMDB."""
    tv_for_token(x_device_token or t)
    requests = getattr(seasonal, "requests", None)
    if requests is None or not requests.configured:
        raise HTTPException(404)
    try:
        body, content_type = await requests.poster(os.path.basename(name))
    except OverseerrError as exc:
        raise HTTPException(404) from exc
    return Response(body, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=604800"})


class TitleRequest(BaseModel):
    tmdb_id: int = Field(ge=1)


@router.post("/api/tv/request")
async def tv_request(
    body: TitleRequest, x_device_token: str | None = Header(None)
) -> dict[str, Any]:
    """OK on a seasonal row's request tile. Only a title the TVs were offered can be
    requested (not any id a caller names), as a movie, through the server's Overseerr."""
    tv = tv_for_token(x_device_token)
    if seasonal is None or getattr(seasonal, "requests", None) is None:
        raise HTTPException(503, "requests are not set up")
    if not seasonal.requests.offered(body.tmdb_id):
        raise HTTPException(404, "not a title the TVs were offered")
    try:
        state = await seasonal.request(body.tmdb_id)
    except OverseerrError as exc:
        log.warning("tv_request_failed", tv=tv["id"], tmdb_id=body.tmdb_id, code=exc.code)
        raise HTTPException(502, str(exc)) from exc
    log.info("tv_requested", tv=tv["id"], tmdb_id=body.tmdb_id)
    # Every TV's tile says "Requested" now, not just this one's.
    from homeframe.tv import tvs

    await seasonal.changed(tvs.push_all)
    return {"ok": True, "request": state}


def _seerr_or_404() -> Any:
    if seerr is None or not seerr.configured:
        raise HTTPException(404, "Seerr is not set up")
    return seerr


def _seerr_fail(tv: dict[str, Any], exc: OverseerrError, what: str) -> HTTPException:
    log.warning("tv_seerr_failed", tv=tv["id"], what=what, code=exc.code)
    if exc.code == "not_offered":
        return HTTPException(404, "not a title this TV was shown")
    return HTTPException(502, str(exc))


@router.get("/api/tv/seerr/search")
async def tv_seerr_search(
    q: str = Query(min_length=1, max_length=200), x_device_token: str | None = Header(None)
) -> dict[str, Any]:
    """Seerr's movies and shows for a search, with where each stands. The TV leaves out
    the ones its Plex results already show."""
    tv = tv_for_token(x_device_token)
    found = _seerr_or_404()
    try:
        results = await found.tv_search(q)
    except OverseerrError as exc:
        raise _seerr_fail(tv, exc, "search") from exc
    return {"results": results, **found.for_tv(tv["id"])}


@router.get("/api/tv/seerr/show/{tmdb_id}")
async def tv_seerr_show(tmdb_id: int, x_device_token: str | None = Header(None)) -> dict[str, Any]:
    """A show's seasons and where each stands, for "Which seasons?"."""
    tv = tv_for_token(x_device_token)
    found = _seerr_or_404()
    try:
        return {"seasons": await found.tv_seasons(tmdb_id)}
    except OverseerrError as exc:
        raise _seerr_fail(tv, exc, "show") from exc


class SeerrRequest(BaseModel):
    media_type: str = Field(pattern="^(movie|tv)$")
    tmdb_id: int = Field(ge=1)
    # A show's seasons; none: every season not in Plex or asked for already.
    seasons: list[int] | None = Field(default=None, max_length=100)


@router.post("/api/tv/seerr/request")
async def tv_seerr_request(
    body: SeerrRequest, x_device_token: str | None = Header(None)
) -> dict[str, Any]:
    """OK on "Request <title>?" in Search. Refused, in the profile's words, on a Kid
    or Guest TV (docs/PERMISSIONS.md); only a title a search showed a TV."""
    tv = tv_for_token(x_device_token)
    found = _seerr_or_404()
    try:
        reply = await found.tv_request(tv["id"], body.media_type, body.tmdb_id, body.seasons)
    except OverseerrError as exc:
        raise _seerr_fail(tv, exc, "request") from exc
    if reply.get("refused"):
        raise HTTPException(403, {"error": reply["why"], "code": "not_permitted"})
    log.info("tv_seerr_requested", tv=tv["id"], media_type=body.media_type,
             tmdb_id=body.tmdb_id, outcome=reply.get("outcome"))
    return reply


@router.get("/clip/{name}")
async def clip(name: str, t: str | None = None, x_device_token: str | None = Header(None)):
    """Morning-brief background loops (Mixkit free license, see clips/SOURCES.txt)."""
    tv_for_token(x_device_token or t)
    path = db.path("clips", f"{os.path.basename(name)}.mp4")
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(
        path, media_type="video/mp4", headers={"Cache-Control": "public, max-age=604800"}
    )


# -- bridge: Home Assistant and the voice brain -------------------------------------
BRIDGE_COMMANDS = {
    "next_wallpaper",
    "start_screensaver",
    "show_message",
    "show_cameras",
    "show_camera",
    "show_weather",
    "search",
    "play_plex",
    "show_morning",
    "show_night",
    "show_calendar",
    "show_lists",
    "show_alert",
    "announce",
    "go_home",
    "open_app",
    "close_overlay",
    "set_wallpaper",
}


# The panels' half of the display bus (plan Phase 3): the voice brain's
# bridge commands that make sense on a wall panel reach the panels in the
# same rooms too. Bound at startup to HouseContracts.display; None in a bare
# TV app (tests), where only TVs exist.
panel_display: Any = None
# Rooms, their speakers and the cameras' names (core/window_plan.house_directory),
# bound at startup like panel_display.
house_directory: Any = None
house_alerts: Any = None
# A TV's own actions (tv/actions.TvActions) and the house's hooks for them
# (ha/hooks.py, hook -> script entity id), bound at startup.
tv_actions: Any = None
ha_hooks: Any = None

# A chip's buttons and Back from the remote (tv/alert_actions.AlertActions),
# bound at startup like panel_display; None in a bare TV app (tests).
alert_actions: Any = None
# Every screen re-reads its notes (tv/notes.changed), bound at startup.
notes_changed: Any = None
# Music mode (music/mode.py), bound by tv/server.py.
music_mode: Any = None


def _to_panels(action: str, data: dict[str, Any], room: str) -> list[str]:
    """Translate a TV command into a panel display request, where one exists."""
    if panel_display is None:
        return []
    rooms = room or "all"
    if action == "show_camera" and data.get("camera"):
        request = {"what": "camera", "camera": data.get("camera"), "seconds": data.get("seconds")}
    elif action in ("show_message", "announce"):
        request = {"what": "message", "title": data.get("title") or "",
                   "message": data.get("message") or data.get("text") or "",
                   "seconds": data.get("seconds")}
    elif action == "close_overlay":
        request = {"what": "clear"}
    else:
        return []  # TV-only: go_home, open_app, play_plex, wallpapers, the morning screen...
    try:
        return list(panel_display({**request, "rooms": rooms}))
    except Exception:  # noqa: BLE001 - the TVs already have it; a panel miss is logged
        log.exception("bridge_panel_display_failed", action=action)
        return []


def _setting(name: str, legacy_file: str) -> str:
    """A TV setting from Setup → TVs (tv/connection.py); the old hand-made
    file only when there is no store (a bare TV app) or nothing saved yet."""
    value = getattr(connection, name)() if connection is not None else ""
    if value:
        return value
    try:
        with open(legacy_file) as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _bridge_ok(token: str | None) -> None:
    expected = _setting("bridge_token", bridge_token_file())
    if not expected or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(401, "bad bridge token")


@router.post("/api/bridge/command")
async def bridge_command(
    body: dict[str, Any], x_bridge_token: str | None = Header(None)
) -> dict[str, Any]:
    _bridge_ok(x_bridge_token)
    action = body.get("action", "")
    if action not in BRIDGE_COMMANDS:
        raise HTTPException(400, f"unknown action {action}")
    room = body.get("room") or "all"
    msg = {
        "type": "command",
        "id": uuid.uuid4().hex[:12],
        "action": action,
        "data": body.get("data") or {},
    }
    sent = await hub.broadcast(msg, None if room == "all" else [room])
    # "sent" stays the TVs, as the hub answered; the panels are reported beside it.
    return {"sent": sent, "panels": _to_panels(action, body.get("data") or {}, room)}


@router.post("/api/bridge/note")
async def bridge_note(
    body: dict[str, Any], x_bridge_token: str | None = Header(None)
) -> dict[str, Any]:
    _bridge_ok(x_bridge_token)
    text = str(body.get("text", "")).strip()[:300]
    if not text:
        raise HTTPException(400, "empty note")
    notes.add(text, body.get("rooms") or ["all"], float(body.get("hours", 24)))
    if notes_changed is not None:
        await notes_changed()
    else:  # a bare TV app (tests): only TVs exist
        for tv in db.q("select * from tvs"):
            await hub.send(tv["id"], await bundle_for(tv))
    return {"ok": True}


@router.get("/api/bridge/directory")
async def bridge_directory(x_bridge_token: str | None = Header(None)) -> dict[str, Any]:
    """Rooms with their speakers, and the cameras by the household's names: the voice
    brain reads this instead of keeping its own maps."""
    _bridge_ok(x_bridge_token)
    if house_directory is None:
        raise HTTPException(503, "no directory here")
    return await house_directory()


@router.get("/api/bridge/alerts")
async def bridge_alerts(x_bridge_token: str | None = Header(None)) -> dict[str, Any]:
    """What is wrong in the house right now, worst first (the panels' list): for the
    voice brain's "what's going on?"."""
    _bridge_ok(x_bridge_token)
    return {"alerts": list(house_alerts() if house_alerts else [])}


@router.get("/api/bridge/status")
async def bridge_status(x_bridge_token: str | None = Header(None)) -> dict[str, Any]:
    """For the nightly self-test: each set-up TV's last check-in, version and crash state."""
    _bridge_ok(x_bridge_token)
    out = []
    for tv in db.q("select * from tvs"):
        state = json.loads(tv["state"] or "{}") if tv["state"] else {}
        out.append(
            {
                "room": tv["room"],
                "last_seen": tv["last_seen"] or 0,
                "version": tv["app_version"] or "",
                "connected": hub.online(tv["id"]),
                "safe_mode": bool(state.get("safe_mode")),
                "crashes": state.get("crashes") or 0,
                "ha_connected": state.get("ha_connected"),
            }
        )
    return {"now": time.time(), "tvs": out}
