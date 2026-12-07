"""FastAPI application factory.

`create_app()` takes an explicit `Settings` so tests can build an app over a
temp data dir without touching the environment.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from homeframe import __version__, eink
from homeframe.api import access as access_api
from homeframe.api import activity as activity_api
from homeframe.api import admin as admin_api
from homeframe.api import admin_events as admin_events_api
from homeframe.api import admin_test as admin_test_api
from homeframe.api import agent as agent_api
from homeframe.api import alarms as alarms_api
from homeframe.api import alerts as alerts_api
from homeframe.api import android as android_api
from homeframe.api import app_update as app_update_api
from homeframe.api import appearance as appearance_api
from homeframe.api import arrange as arrange_api
from homeframe.api import automation as automation_api
from homeframe.api import automation_keys as automation_keys_api
from homeframe.api import backup as backup_api
from homeframe.api import brief as brief_api
from homeframe.api import briefs as briefs_api
from homeframe.api import chores as chores_api
from homeframe.api import connections as connections_api
from homeframe.api import cook as cook_api
from homeframe.api import dashboards as dashboards_api
from homeframe.api import dependency_status as dependency_status_api
from homeframe.api import device_health as device_health_api
from homeframe.api import features as features_api
from homeframe.api import frames as frames_api
from homeframe.api import frigate as frigate_api
from homeframe.api import gallery as gallery_api
from homeframe.api import groups as groups_api
from homeframe.api import ha as ha_api
from homeframe.api import ha_data, health, panel_ws, runtime, setup
from homeframe.api import ha_hooks as ha_hooks_api
from homeframe.api import ignored as ignored_api
from homeframe.api import inbox as inbox_api
from homeframe.api import inbox_phone as inbox_phone_api
from homeframe.api import inbox_settings as inbox_settings_api
from homeframe.api import integration as integration_api
from homeframe.api import integrations as integrations_api
from homeframe.api import intercom as intercom_api
from homeframe.api import kiosk as kiosk_api
from homeframe.api import limits as limits_api
from homeframe.api import login as login_api
from homeframe.api import mcp as mcp_api
from homeframe.api import mealie as mealie_api
from homeframe.api import mealplan as mealplan_api
from homeframe.api import media as media_api
from homeframe.api import messages as messages_api
from homeframe.api import moments as moments_api
from homeframe.api import music as music_api
from homeframe.api import oidc as oidc_api
from homeframe.api import packages as packages_api
from homeframe.api import pages as pages_api
from homeframe.api import pairing as pairing_api
from homeframe.api import panels as panels_api
from homeframe.api import people as people_api
from homeframe.api import permissions as permissions_api
from homeframe.api import photos as photos_api
from homeframe.api import pictures as pictures_api
from homeframe.api import problem_report as problem_report_api
from homeframe.api import provision as provision_api
from homeframe.api import provision_guide as provision_guide_api
from homeframe.api import proxy_signin as proxy_signin_api
from homeframe.api import rules as rules_api
from homeframe.api import screen_updates as screen_updates_api
from homeframe.api import screensavers as screensavers_api
from homeframe.api import sleep as sleep_api
from homeframe.api import standalone as standalone_api
from homeframe.api import starter as starter_api
from homeframe.api import status as status_api
from homeframe.api import themes as themes_api
from homeframe.api import trips as trips_api
from homeframe.api import tv_remote as tv_remote_api
from homeframe.api import updates as updates_api
from homeframe.api import users as users_api
from homeframe.api import voice as voice_api
from homeframe.api import wallpapers as wallpapers_api
from homeframe.api import where as where_api
from homeframe.api import window as window_api
from homeframe.api.revision import STALE_MESSAGE
from homeframe.auth import router as auth_router
from homeframe.auth.ingress import IngressMiddleware
from homeframe.auth.proxy_signin import ProxySignInMiddleware
from homeframe.core.audit import AuditMiddleware
from homeframe.core.compress import StaticGZipMiddleware
from homeframe.core.context import AppContext
from homeframe.core.env import getenv
from homeframe.core.errors import ServiceError
from homeframe.core.forwarded import ForwardedMiddleware
from homeframe.core.logging import configure_logging, get_logger
from homeframe.core.security_headers import SecurityHeadersMiddleware
from homeframe.core.settings import Settings, get_settings
from homeframe.core.timezone import start_of_day
from homeframe.core.watchdog import LoopWatchdog
from homeframe.storage.json_store import (
    InvalidRecordId,
    RecordNotFound,
    StaleRevision,
    StorageError,
)
from homeframe.tv import adb
from homeframe.tv import admin as tv_admin
from homeframe.tv import roles as tv_roles

log = get_logger(__name__)


def _log_local_time(ctx: AppContext) -> None:
    """Say what time the server thinks it is, and who that puts to bed.

    Every night window in the system is a wall-clock time somebody typed meaning
    their own evening, and the scheduler compares them against `datetime.now()` —
    the container's local time. With no `TZ` that is UTC, so "22:00–07:00" meant
    three in the afternoon until midnight, and two panels blanked after sixty
    seconds every afternoon for as long as they have had a night window.

    Nothing caught it: the scheduler takes an injected clock and every test passes
    one, so the only untested value was the default. This line is the assertion
    the tests cannot make — it states the rung (which zone, what time) alongside
    the outcome (who is in their night window), so a wrong zone is one line at boot
    instead of a mystery at 3pm.
    """
    now = datetime.now().astimezone()
    nightly = sorted(
        panel.id
        for panel in ctx.panels.list()
        if panel.screen.has_night_window and panel.screen.is_night(now.time())
    )
    log.info(
        "local_time",
        now=now.strftime("%Y-%m-%d %H:%M:%S"),
        timezone=str(now.tzinfo),
        utc_offset=now.strftime("%z"),
        # Empty at four in the afternoon and populated at four in the morning. A
        # list that looks wrong for the hour is the symptom, named.
        panels_in_night_window=nightly,
        # The other deployment fact that fails silently: with no CIDRs every
        # `network:` rule is "unknown" and no guest phone is ever served.
        trusted_local_networks=[str(net) for net in ctx.settings.trusted_local_networks],
    )


def _seconds_until_local_midnight(now: datetime) -> float:
    """How long until the next local midnight, when `local_time` says itself again.

    Once at boot was not enough: the host journal had rolled the container's
    first days off by the time anyone looked, and with them the only line that
    states the zone. Said daily, at the boundary a wrong zone shows up on, it
    is always in the last day of the log. Never zero, so a clock that lands
    exactly on midnight cannot spin.
    """
    tomorrow = start_of_day(now, 1)
    return max((tomorrow - now).total_seconds(), 1.0)


async def _reemit_local_time_daily(ctx: AppContext) -> None:
    while True:
        await asyncio.sleep(_seconds_until_local_midnight(datetime.now().astimezone()))
        _log_local_time(ctx)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    ctx: AppContext = app.state.ctx
    log.info(
        "startup",
        version=__version__,
        data_dir=str(ctx.settings.data_dir),
        first_run=ctx.is_first_run,
    )
    _log_local_time(ctx)
    # Onto the one rule for which board a screen shows, once, before anything
    # is served (rules/board_migrate.py).
    from homeframe.rules import board_migrate

    board_migrate.run(ctx)
    local_time_daily = asyncio.create_task(_reemit_local_time_daily(ctx))
    legacy = ctx.panels.legacy_token_panels()
    if legacy:
        # Each of these still costs an Argon2 verify per junk token until it
        # next checks in successfully and rewrites itself as a digest. Named
        # at boot so a panel that never comes back is a known residue, not a
        # surprise in the CPU graph.
        log.warning(
            "panel_tokens_on_legacy_hash",
            panels=legacy,
            hint=(
                "each upgrades to a digest on its next successful request; "
                "rotate the token of any panel that will be re-provisioned"
            ),
        )
    # Non-blocking: if HA is down at boot the app still serves, so panels can
    # load cached dashboards and the admin can fix the config (NFR-5).
    await ctx.start_ha()
    # Homeframe's own calendars, weather and lists (standalone/hub.py): with
    # no Home Assistant they are the house's; beside it they are extras.
    ctx.adopt_local_timezone()
    await ctx.local.start()
    await ctx.refresh_local_registry()
    await ctx.start_mqtt()
    await ctx.start_rules()
    # As a Home Assistant add-on: offer the integration, token included, so
    # Home Assistant sets it up with one press (homeframe/addon.py).
    from homeframe import addon

    if os.environ.get("SUPERVISOR_TOKEN"):
        asyncio.create_task(asyncio.to_thread(  # noqa: RUF006 - fire and forget, logged
            addon.offer_integration, ctx.secrets, ctx.api_tokens, ctx.settings.port))
    # Every configured service is asked again every few minutes, so "connected"
    # stays true to the answer (core/reprobe.py).
    from homeframe.core.reprobe import Reprober

    reprober = Reprober(ctx)
    await reprober.start()
    # The tablet app's store and its update-when-idle queue (panels/android.py):
    # on every server, TV listener or not.
    from homeframe.panels import android as tablet_app

    await tablet_app.start(ctx)
    # Chores (chores/): the midnight rollover and Home Assistant's sensors.
    from homeframe.chores.service import chores_of

    await chores_of(ctx).start()
    # The trip countdown (trips/): reads the travel calendars on its own clock.
    from homeframe.trips.service import trips_of

    await trips_of(ctx).start()
    # The household inbox (inbox/): originals deleted past the retention
    # setting, and the email mailbox read, on its own clock.
    from homeframe.inbox.service import service_of as inbox_service_of

    await inbox_service_of(ctx).start()
    # Cook mode's timers (cook/): they go off on the server's clock.
    from homeframe.cook.service import cook_of

    await cook_of(ctx).start_ticking()
    # A board's Home Assistant timer rings on the walls when it finishes, as a
    # cook timer does (alerts/ha_timers.py).
    from homeframe.alerts.ha_timers import HaTimerRinger

    ctx.ha_timers = HaTimerRinger(ctx)
    await ctx.ha_timers.start()
    # Alarm clocks (alarms/): they ring, and wake the lights, on the server's clock.
    from homeframe.alarms.service import alarms_of

    await alarms_of(ctx).start_ticking()
    # Bedroom presence and the sleep guess (sleep/): after alarms, whose
    # dismissals it hears, and MQTT, whose Frigate events it reads.
    from homeframe.sleep.service import sleep_of

    await sleep_of(ctx).start()
    # Messages for people and rooms (messages/): routed again on their own
    # tick, as people move, sleep and come home.
    from homeframe.messages.service import messages_of

    await messages_of(ctx).start()
    # The doorbell rings on the screens where people are, with no automation
    # (moments/doorbell.py, #142).
    from homeframe.moments.doorbell import doorbell_of

    await doorbell_of(ctx).start()
    # A guest's evening lights, and the morning: waking, the kitchen, the lights
    # on the way (moments/guest.py, moments/morning.py).
    from homeframe.moments.guest import guest_of
    from homeframe.moments.morning import morning_of

    await guest_of(ctx).start()
    await morning_of(ctx).start()
    # The morning brief in shadow mode (brief/shadow.py): it decides and logs
    # what it would do, and never speaks or commands anything.
    from homeframe.brief.shadow import shadow_of

    await shadow_of(ctx).start()
    # The intercom (intercom/): rings run out and calls end on the server's clock,
    # and Home Assistant's "call the kitchen" arrives over MQTT.
    from homeframe.intercom.calls import attach_mqtt, intercom_of

    await intercom_of(ctx).start_ticking()
    attach_mqtt(ctx, intercom_of(ctx))
    # Themes (§16.4): the face the house wore becomes its theme, once, so
    # nothing on a screen changes until someone picks another: a house that
    # already had an admin (screens set up before themes) keeps exactly what
    # they drew, as "Your current look"; a new one starts on a shipped theme.
    # Never in the way of the server starting: a failure leaves no assignments
    # record, so the screens wear the default and it is tried again next start.
    try:
        ctx.themes.adopt_appearance(ctx.appearance.get(), existing=not ctx.is_first_run)
    except Exception:  # noqa: BLE001
        log.exception("themes_adopt_failed")
    # The TVs (homeframe/tv): only on the server that opens their port.
    tv_runtime = None
    if ctx.settings.tv_port:
        from homeframe.tv.server import TvRuntime

        tv_runtime = TvRuntime()
        await tv_runtime.start(ctx)
        # A TV port another app held (homeframe/listen.py): the TVs already set
        # up were given the old one and must find the new one on the network.
        # Then Immich moves from the environment into Connections, once.
        from homeframe.listen import moved as moved_ports
        from homeframe.tv import store as tv_store

        if "tv" in moved_ports:
            paired = tv_store.q("select count(*) as n from tvs")[0]["n"]
            if paired:
                log.warning("tv_port_moved_with_paired_tvs", paired=paired,
                            wanted=moved_ports["tv"].wanted, port=moved_ports["tv"].port)

        ctx.immich_config.adopt_environment(tv_store.path("immich-api-key"))
        # So do the TVs' own settings (tv/connection.py).
        ctx.tv_connection.adopt_environment(tv_store.path("ha-tv-token"))
        ctx.tv_connection.adopt_files(
            tv_store.path("bridge-token"), tv_store.path("activity-webhook")
        )
        # The words the TVs hid on their calendars become the house's list, once.
        import json

        ctx.appearance.adopt_calendar_hide([
            word
            for row in tv_store.q("select config from tvs")
            for word in json.loads(row["config"]).get("calendar_hide") or []
        ])
        # One picture library and screensaver profiles (pictures/migrate.py):
        # once, in the background — re-encoding the family album takes a minute.
        from homeframe.pictures import migrate

        async def _migrate() -> None:
            try:
                await asyncio.to_thread(migrate.run, ctx)
            except Exception:  # noqa: BLE001 - logged; the old stores still serve
                log.exception("pictures_migration_failed")

        # Held on app.state: a task nothing references can be collected mid-run.
        app.state.pictures_migration = asyncio.get_running_loop().create_task(_migrate())
    # The update center's daily check, and telling the optional updater
    # helper which version runs (system/server_update.py). The first check
    # waits a quarter of an hour; "off" makes no call at all.
    from homeframe.system.server_update import updates_of

    await updates_of(ctx).start(ctx)
    # A stuck loop exits the process so the container is restarted
    # (core/watchdog.py); off in tests, where a debugger pause is not a wedge.
    watchdog = LoopWatchdog() if getenv("LOOP_WATCHDOG", "1") != "0" else None
    if watchdog is not None:
        watchdog.start()
    # One container (the Home Assistant add-on): the server announces itself,
    # where compose runs the separate `announce` service (homeframe/announce.py).
    announcing = None
    if getenv("ANNOUNCE") == "1":
        import threading

        from homeframe import announce

        announcing = threading.Event()
        threading.Thread(
            target=announce.run, args=(announcing,), name="announce", daemon=True
        ).start()
    try:
        yield
    finally:
        if announcing is not None:
            announcing.set()
        if watchdog is not None:
            await watchdog.stop()
        if tv_runtime is not None:
            await tv_runtime.stop()
        await reprober.stop()
        await updates_of(ctx).stop()
        local_time_daily.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await local_time_daily
        await tablet_app.stop()
        await chores_of(ctx).stop()
        await trips_of(ctx).stop()
        await inbox_service_of(ctx).stop()
        await cook_of(ctx).stop()
        await sleep_of(ctx).stop()
        await messages_of(ctx).stop()
        from homeframe.moments.doorbell import doorbell_of

        await doorbell_of(ctx).stop()
        from homeframe.moments.guest import guest_of
        from homeframe.moments.morning import morning_of

        await guest_of(ctx).stop()
        await morning_of(ctx).stop()
        await shadow_of(ctx).stop()
        await intercom_of(ctx).stop()
        if (voice := getattr(ctx, "_voice_listen", None)) is not None:
            await voice.aclose()
        await alarms_of(ctx).stop()
        await ctx.local.stop()
        await ctx.fully.stop()
        await ctx.kiosks.stop()
        await ctx.where.stop()
        await ctx.panel_liveness.stop()
        await ctx.house.stop()
        await ctx.tablet_presence.stop()
        await ctx.presence_switch.stop()
        await ctx.presence.stop()
        await ctx.screens.stop()
        await ctx.engine.stop()
        await ctx.stop_mqtt()
        await ctx.stop_ha()
        log.info("shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="Homeframe",
        version=__version__,
        lifespan=lifespan,
        # The admin SPA is served same-origin, so there is no CORS story to
        # get wrong. Docs are off in favor of not advertising the API surface
        # on a LAN appliance; re-enable behind auth if we want them.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.ctx = AppContext.build(settings)

    # The Host allow-list (security-6), inside the headers middleware so its
    # 400 wears `nosniff` too. Unset is accepted and named: a wrong list would
    # refuse every wall panel, so the gap is logged rather than guessed at.
    allowed_hosts = settings.allowed_hosts_list
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    else:
        log.warning(
            "allowed_hosts_unset",
            hint=(
                "any Host header is accepted and a WebSocket Origin is only held "
                "to it; set the names this server answers to in Settings → Network & sign-in"
            ),
        )

    # Outermost, so the static mounts get their headers too — an asset served
    # around the middleware would be an asset served without `nosniff`.
    # Innermost of these: the bundle and the shell's scripts leave compressed
    # (core/compress.py), under the security headers.
    # Who may do what (docs/PERMISSIONS.md): the screens' routes that are not a
    # service call (music, the TV, deleting, a screen's settings, cameras).
    # Innermost, so a refusal still wears the security headers.
    from homeframe.permissions.http import PermissionsMiddleware

    app.add_middleware(PermissionsMiddleware)
    app.add_middleware(StaticGZipMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AuditMiddleware)
    # The hosted read-only demo refuses changes (core/demo.py); off elsewhere.
    if settings.demo_readonly:
        from homeframe.core.demo import DemoReadOnlyMiddleware

        app.add_middleware(DemoReadOnlyMiddleware, seed_key=settings.demo_seed_key)
    # Proxy sign-in decides which session a request carries before anything
    # reads one, and keeps identity headers out of every handler
    # (auth/proxy_signin.py). Outside it, outermost of all, the forwarded
    # headers: the socket's own peer is recorded first, then the phone's
    # address and scheme are applied from a trusted proxy (core/forwarded.py).
    # Home Assistant's ingress (auth/ingress.py), inside proxy sign-in: its
    # headers are believed from the Supervisor only, and a Home Assistant
    # admin is signed in to their own account.
    app.add_middleware(IngressMiddleware, ctx=app.state.ctx)
    app.add_middleware(ProxySignInMiddleware, ctx=app.state.ctx)
    app.add_middleware(
        ForwardedMiddleware,
        trusted_proxies=settings.trusted_proxy_ips_list,
        evidence=app.state.ctx.proxy_evidence,
    )

    # A profile's refusal that a route did not catch itself (a to-do item from a
    # Kid screen, an alert's action): 403 with the words the glass shows.
    from homeframe.ha.service import NotPermitted

    @app.exception_handler(NotPermitted)
    async def _not_permitted(_request: Request, exc: NotPermitted) -> JSONResponse:
        return JSONResponse(
            {"detail": {"error": exc.message, "code": exc.code, "reason": exc.reason}},
            status_code=403,
        )

    # A record that is not there, or an id no record could have, is a 404
    # wherever it surfaces — not a 500 from every route that forgot to catch it.
    @app.exception_handler(RecordNotFound)
    @app.exception_handler(InvalidRecordId)
    async def _not_found(_request: Request, exc: StorageError) -> JSONResponse:
        return JSONResponse({"detail": str(exc) or "Not found"}, status_code=404)

    # An edit made from a copy someone has since saved over (api/revision.py):
    # refused, so the later save cannot silently undo the earlier one.
    @app.exception_handler(StaleRevision)
    async def _stale(_request: Request, exc: StaleRevision) -> JSONResponse:
        return JSONResponse(
            {"detail": STALE_MESSAGE},
            status_code=409,
            headers={"X-Current-Revision": str(exc.actual)},
        )

    # A TV that did not answer over ADB is the TV's problem, not a server
    # fault: said as a bad gateway with what adb said, from every route.
    @app.exception_handler(adb.AdbError)
    async def _adb_failed(_request: Request, exc: adb.AdbError) -> JSONResponse:
        return JSONResponse({"detail": f"The TV did not answer: {exc}"}, status_code=502)

    # A service's refusal (core/errors.py) is said the way the route that
    # called it would have said it as an HTTPException.
    @app.exception_handler(ServiceError)
    async def _refused(_request: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    app.include_router(health.router)
    app.include_router(dependency_status_api.router)
    app.include_router(status_api.router)
    app.include_router(features_api.router)
    app.include_router(admin_test_api.router)
    app.include_router(auth_router.router)
    app.include_router(setup.router)
    app.include_router(proxy_signin_api.router)
    app.include_router(oidc_api.router)
    app.include_router(ha_api.router)
    app.include_router(ha_data.router)
    app.include_router(dashboards_api.router)
    app.include_router(arrange_api.router)
    app.include_router(frigate_api.router)
    app.include_router(android_api.router)
    app.include_router(kiosk_api.router)
    app.include_router(panels_api.router)
    app.include_router(pairing_api.router)
    app.include_router(alerts_api.router)
    app.include_router(pictures_api.router)
    app.include_router(screensavers_api.router)
    app.include_router(wallpapers_api.router)
    app.include_router(tv_remote_api.router)
    app.include_router(window_api.router)
    app.include_router(starter_api.router)
    app.include_router(packages_api.router)
    app.include_router(gallery_api.router)
    app.include_router(login_api.router)
    app.include_router(music_api.router)
    app.include_router(mealie_api.router)
    app.include_router(mealplan_api.router)
    app.include_router(cook_api.router)
    app.include_router(alarms_api.router)
    app.include_router(sleep_api.router)
    app.include_router(media_api.router)
    app.include_router(provision_api.router)
    app.include_router(provision_guide_api.router)
    app.include_router(screen_updates_api.router)
    app.include_router(people_api.router)
    app.include_router(photos_api.router)
    app.include_router(frames_api.router)
    app.include_router(groups_api.router)
    app.include_router(limits_api.router)
    app.include_router(ignored_api.router)
    app.include_router(appearance_api.router)
    app.include_router(themes_api.router)
    app.include_router(ha_hooks_api.router)
    app.include_router(rules_api.router)
    app.include_router(where_api.router)
    app.include_router(messages_api.router)
    app.include_router(moments_api.router)
    app.include_router(inbox_api.router)
    app.include_router(inbox_settings_api.router)
    app.include_router(inbox_phone_api.router)
    app.include_router(integrations_api.router)
    app.include_router(brief_api.router)
    app.include_router(briefs_api.router)
    app.include_router(activity_api.router)
    app.include_router(updates_api.router)
    app.include_router(problem_report_api.router)
    app.include_router(device_health_api.router)
    app.include_router(admin_events_api.router)
    app.include_router(trips_api.router)
    app.include_router(standalone_api.router)
    app.include_router(connections_api.router)
    app.include_router(chores_api.router)
    app.include_router(intercom_api.router)
    app.include_router(voice_api.router)
    app.include_router(users_api.router)
    app.include_router(access_api.router)
    app.include_router(permissions_api.router)
    # Home Assistant's Homeframe integration: its tokens and its versioned API.
    app.include_router(integration_api.router)
    app.include_router(integration_api.v1)
    # The automation API for everything else (scripts, Node-RED, webhooks), its
    # keys in the admin, and the MCP server for AI assistants: one action layer
    # behind all of them and the integration (automation/).
    app.include_router(automation_keys_api.router)
    app.include_router(automation_api.v1)
    app.include_router(mcp_api.router)
    app.include_router(backup_api.router)
    app.include_router(agent_api.router)
    app.include_router(app_update_api.router)
    app.include_router(panel_ws.router)
    app.include_router(runtime.router)
    app.include_router(admin_api.router)
    app.include_router(tv_admin.router)
    app.include_router(tv_roles.router)
    # E-ink displays: TRMNL's device API, ESPHome's endpoints, the admin page.
    eink.install(app)
    app.include_router(pages_api.router)
    pages_api.mount_pages(app)
    runtime.mount_runtime_assets(app, settings)
    admin_api.mount_admin_assets(app, settings)

    return app
