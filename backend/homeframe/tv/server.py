"""The TVs' listener and its place in the server's life.

The hub ran two apps in one process so the admin side and the TVs' sockets
shared the live connections; the same holds here: `create_tv_app()` is the
LAN listener (TV routes and nothing else), started beside the main app by
`python -m homeframe` when HOMEFRAME_TV_PORT is set, and `start()` binds the TV
health check-in and the editor's pickers to Homeframe's own Home Assistant
connection and panel registry.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from fastapi import FastAPI

from homeframe.brief.service import BriefService
from homeframe.core.logging import get_logger
from homeframe.models.panel import status_text
from homeframe.tv import (
    activity,
    admin,
    bundled_app,
    defaults,
    frigate_proxy,
    ha_proxy,
    health,
    notes,
    screen_watch,
    store,
    tv_api,
    tvs,
)
from homeframe.tv.actions import TvActions
from homeframe.tv.alert_actions import AlertActions
from homeframe.tv.pubsub import hub

log = get_logger(__name__)


def create_tv_app() -> FastAPI:
    app = FastAPI(title="screens (TVs)", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(tv_api.router)
    # Feature use for the household report (opt-in; system/household_report.py).
    from homeframe.system.household_report import FeatureUseMiddleware

    app.add_middleware(FeatureUseMiddleware)
    app.include_router(frigate_proxy.router)
    # Music mode's session routes, for a TV by its device token (api/music_mode.py).
    from homeframe.api import music_mode as music_mode_api

    app.include_router(music_mode_api.tv_router)
    app.include_router(music_mode_api.tv_cover_router)
    # Voice search: the TV's room's satellite listens on the mic button (api/voice.py).
    from homeframe.api import voice as voice_api

    app.include_router(voice_api.tv_router)

    @app.get("/healthz")
    async def tv_health() -> dict:
        return {"ok": True}

    return app


def panel_problems(ctx: Any) -> list[str]:
    """Each panel that is offline or not right, in the check-in's words."""
    out = []
    for panel in ctx.panels.list():
        if not panel.is_online:
            out.append(f"{panel.name}: offline")
            continue
        said = status_text(panel, browser_attached=ctx.directives.has_browser(panel.id))
        if said != "ok":
            out.append(f"{panel.name}: {said}")
    return out


def _held_state(ctx: Any) -> Any:
    """An HA entity's state from the live state store, holding interest in it from
    the first ask so it streams here (None while HA is not connected)."""
    held: set[str] = set()

    async def state(entity_id: str) -> str | None:
        states = getattr(ctx, "states", None)
        if states is None or not ctx.ha.is_connected:
            return None
        if entity_id not in held:
            await states.acquire([entity_id], wait_timeout=0.5)
            held.add(entity_id)
        return (states.get(entity_id) or {}).get("state")

    return state


def bind(ctx: Any) -> None:
    store.configure(ctx.settings.data_dir / "tv")

    async def all_states() -> list[dict[str, Any]]:
        return list(await ctx.ha.send_command("get_states") or [])

    async def state(entity_id: str) -> str | None:
        held = ctx.states.get(entity_id) if ctx.states is not None else None
        if held is not None:
            return held.get("state")
        for item in await all_states():
            if item.get("entity_id") == entity_id:
                return item.get("state")
        return None

    async def notify(title: str, message: str, notification_id: str) -> None:
        await ctx.services.call(
            "persistent_notification",
            "create",
            service_data={"title": title, "message": message, "notification_id": notification_id},
            caller="tv_checkin",
        )

    health.bind(state=state, notify=notify, panels=lambda: panel_problems(ctx))
    admin.bind(
        states=all_states, rooms=ctx.panels, connection=ctx.tv_connection,
        facts=lambda room: defaults.gather(ctx, room),
    )
    # The entity roles a TV has not set come from HA's registry when its config is sent,
    # and the cameras and their addresses from the Frigate connection.
    defaults.bind(getattr(ctx, "registry", None), ctx.frigate_config, ctx.frigate)
    tv_api.screensavers = ctx.screensavers
    tv_api.appearance = ctx.appearance
    tv_api.camera_names = ctx.frigate_config.camera_names
    tv_api.themes = getattr(ctx, "themes", None)
    tv_api.connection = ctx.tv_connection
    tv_api.secret_store = ctx.secrets
    tv_api.seasonal = ctx.seasons
    from homeframe.overseerr.requesting import requests_of

    tv_api.seerr = requests_of(ctx)
    tv_api.permissions = getattr(ctx, "permissions", None)
    if tv_api.permissions is not None:
        from homeframe.tv import access as tv_access

        hub.shape = lambda tv_id, message: tv_access.shape_command(
            tv_api.permissions, tv_id, message)
    tv_api.plex_feeds = ctx.plex_feeds
    tv_api.plex_rows = getattr(ctx, "plex_rows", None)
    tv_api.panel_display = ctx.house.display
    # Notes reach the walls too (tv/notes.py), from the voice bridge as well.
    tv_api.notes_changed = lambda: notes.changed(ctx)
    # Music mode: resent to a TV as it connects, and its routes on this listener.
    from homeframe.api import music_mode as music_mode_api
    from homeframe.music.mode_link import music_mode_of

    tv_api.music_mode = music_mode_of(ctx)
    music_mode_api.tv_service = tv_api.music_mode
    music_mode_api.tv_permissions = getattr(ctx, "permissions", None)
    music_mode_api.tv_data_dir = ctx.settings.data_dir
    from homeframe.api import voice as voice_api
    from homeframe.voice.listen import voice_of

    voice_api.tv_service = voice_of(ctx)
    # The morning brief (brief/): in every config a TV is sent, and sent fresh
    # just before its morning screen comes up, since a config can be hours old.
    briefs = BriefService(ctx)

    async def morning_brief(room: str, calendars: list[str], weather: str | None) -> dict[str, Any]:
        return await briefs.for_room(room, calendars=calendars, weather=weather)

    tv_api.morning_brief = morning_brief
    # The trip countdown (trips/): in every config, and every TV pushed a new
    # one when its line changes (a new day, a new read, a rename).
    from homeframe.trips.service import trips_of

    trips = trips_of(ctx)
    tv_api.trip_countdown = trips.next
    trips.on_change(tvs.push_all)
    # Trash day on the TVs whose info card shows it (#136): in their config, and
    # every TV told again when the line changes (the evening before, the day, after).
    from homeframe.tv.trash import TvTrash

    tv_trash = TvTrash(ctx, tvs.push_all)
    tv_api.trash_now = tv_trash.now
    if getattr(ctx, "local", None) is not None:
        ctx.local.on_tick(tv_trash.tick)
    # Official weather alerts on the TVs that asked (tv/weather_alerts.py, #240):
    # in their config, sent again when the alerts change, and the waking.
    from homeframe.tv.weather_alerts import TvWeatherAlerts

    ctx.tv_weather = TvWeatherAlerts(ctx)
    tv_api.weather_alerts = ctx.tv_weather.for_tv
    if getattr(ctx, "local", None) is not None:
        ctx.local.on_tick(ctx.tv_weather.tick)

    async def before_command(tv_id: str, message: dict[str, Any]) -> None:
        if message.get("action") == "show_morning":
            await tvs.push_config(tv_id)

    hub.before_command = before_command
    # Every screen command's answer waited for, and brought up over ADB when it never came
    # or Android kept it behind another app (tv/acks.py).
    from homeframe.tv.acks import acks

    hub.after_command = acks.sent
    acks.send = hub.send
    ha_proxy.bind(ctx)

    async def directory() -> dict[str, Any]:
        from homeframe.core.window_plan import house_directory

        states = {s["entity_id"]: s for s in await all_states() if isinstance(s, dict)}
        try:
            cameras = [c.name for c in await ctx.frigate.cameras() if c.enabled]
        except Exception:  # noqa: BLE001 - no Frigate is no cameras
            cameras = []
        return house_directory(
            states,
            dict(ctx.registry.snapshot.entities),
            {a.area_id: a.name for a in ctx.registry.list_areas()},
            cameras,
            ctx.frigate_config.camera_names(),
        )

    tv_api.house_directory = directory
    # What is wrong right now, worst first: the same list the panels are pushed.
    tv_api.house_alerts = lambda: ctx.alert_watcher.current()
    # The alert popups' buttons and Back, answered from the remote.
    tv_api.alert_actions = AlertActions(ctx)
    # The TVs' own actions (buttons, music, sleep timer) and the house's hooks for them.
    tv_api.tv_actions = TvActions(ctx)
    hooks = getattr(ctx, "ha_hooks", None)
    tv_api.ha_hooks = (lambda: hooks.get().scripts) if hooks is not None else None
    # What each TV is doing, to Home Assistant and the other TVs.
    activity.bind(ctx)


class TvRuntime:
    """The TV side's background work: the daily health jobs and the
    update-when-idle queue a restart must not forget."""

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []
        self._ha_keys: list[int] = []
        self._ctx: Any = None

    async def start(self, ctx: Any) -> None:
        bind(ctx)
        store.db()
        # TVs stored before a TV chose all cameras or some keep the list they had.
        if marked := tvs.mark_camera_choices():
            log.info("tv_cameras_marked_chosen", tvs=marked)
        # The TV app the release image carries, ready to install (tv/bundled_app.py).
        bundled_app.seed()
        await admin.resume_idle_updates()
        # The sleep timers that were running when the server stopped (tv/actions.py).
        if tv_api.tv_actions is not None:
            tv_api.tv_actions.resume()
        self._tasks.append(asyncio.get_running_loop().create_task(health.loop()))
        # The seasonal Plex rows: a library scan a day (and when a season starts), and
        # the TVs' config again when today's rows differ from what they have.
        self._tasks.append(asyncio.get_running_loop().create_task(ctx.seasons.loop(tvs.push_all)))
        # The other Plex rows, built here when no publisher sends them (seasons/rows_source.py).
        if getattr(ctx, "plex_rows", None) is not None:
            self._tasks.append(
                asyncio.get_running_loop().create_task(ctx.plex_rows.loop(tvs.push_all))
            )
        self._ctx = ctx
        # Whether each TV set is really on (HA's webOS entity, the set's port, or HDMI
        # hot-plug over ADB), for HA's power logic.
        screen_watch.bind(ha_state=_held_state(ctx), registry=getattr(ctx, "registry", None))
        self._tasks.append(
            asyncio.get_running_loop().create_task(screen_watch.loop(ctx.mqtt.publish_tv_screen))
        )
        # Home Assistant's TV commands, straight to the TVs over their socket (Phase 4).
        # The TVs' own HA user may not subscribe to events, so HA has written each one
        # into sensor.homeframe_last_command for them to watch; that stays as the
        # fallback, and a TV runs a command id once whichever way it arrives.
        try:
            self._ha_keys.append(
                await ctx.ha.subscribe(self.on_command, event_type="homeframe_command")
            )
        except Exception as exc:  # noqa: BLE001 - no HA yet: the sensor path still works
            log.warning("tv_command_subscribe_failed", error=str(exc))
        # What the server works out from HA's registry for each TV (its Music Assistant
        # entry, voice search, the entity roles it has not set) is empty until the
        # registry has loaded, and a TV can connect before that: send those TVs their
        # config again once it has (the registry's refresh runs first on each connect),
        # and when a registry change alters what a TV would be sent.
        # Before that, once: the guessed roles each TV was sent become its own
        # (tv/roles.py), so the end of guessing changes nothing on an existing TV.
        from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
        from homeframe.tv import roles

        settings_col = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)

        def adopt_roles() -> None:
            try:
                roles.adopt_guesses(getattr(ctx, "registry", None), settings_col)
            except Exception as exc:  # noqa: BLE001 - the next connect tries again
                log.warning("tv_roles_adopt_failed", error=str(exc))

        ctx.ha.on_connect(adopt_roles)
        adopt_roles()
        ctx.ha.on_connect(tvs.push_found_changes)
        registry = getattr(ctx, "registry", None)
        if registry is not None:
            registry.on_change(tvs.push_found_changes)
        # A camera added to Frigate (or removed, or turned off) reaches the TVs it changes.
        ctx.frigate.on_change(tvs.push_camera_changes)
        # HA may have connected before this was listening.
        try:
            await tvs.push_found_changes()
        except Exception as exc:  # noqa: BLE001 - the next connect or change tries again
            log.warning("tv_found_push_failed", error=str(exc))
        log.info("tv_runtime_started", data_dir=store.data_dir())

    def on_command(self, event: dict[str, Any]) -> None:
        data = event.get("data") or {}
        action = str(data.get("action") or "")
        if not action:
            return
        room = str(data.get("room") or "all")
        extra = data.get("data") if isinstance(data.get("data"), dict) else {}
        house = getattr(self._ctx, "house", None)
        if action == "show_alert" and house is not None and extra.get("key"):
            # A Home Assistant alert with an action button (alerts/house.py):
            # the chip offers it, and the server runs it (tv/alert_actions.py).
            actions = house.tv_actions_for(str(extra["key"]), extra.get("actions"))
            if actions:
                extra = {**extra, "actions": actions}
        msg = {
            "type": "command",
            # HA's context id, the same id the sensor carries: a TV that hears
            # both runs it once.
            "id": str(data.get("id") or (event.get("context") or {}).get("id") or ""),
            "action": action,
            "data": extra,
        }
        asyncio.get_running_loop().create_task(
            hub.broadcast(msg, None if room == "all" else [room])
        )
        log.info("tv_command_forwarded", action=action, room=room, id=msg["id"])

    async def stop(self) -> None:
        for key in self._ha_keys:
            with contextlib.suppress(Exception):
                await self._ctx.ha.unsubscribe(key)
        self._ha_keys.clear()
        from homeframe.tv.acks import acks

        await acks.stop()
        if tv_api.tv_actions is not None:
            await tv_api.tv_actions.stop()
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
