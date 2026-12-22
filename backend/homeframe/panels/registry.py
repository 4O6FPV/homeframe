"""The panel registry — FR-SEC-2, FR-P-6: register, edit, re-token and remove.

Creating or rotating returns the token exactly once; nothing here can read it
back. Every change that a panel or Home Assistant would otherwise only notice
at the next restart is announced, watched or pushed as part of the change.

`request` arguments are passed through to the audit trail only (core/audit.py
records the client address); nothing here reads them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeframe.api.dashboards import require_window_board
from homeframe.core.errors import Conflict, Invalid, NotFound
from homeframe.core.languages import screen_choice
from homeframe.core.screensavers import apply_to_walls
from homeframe.fully.client import FullyError
from homeframe.models.panel import APP_PLATFORMS, Panel, ScreenPolicy, looking_of
from homeframe.models.profile import PerformanceTier
from homeframe.models.rotation import page_rotation, turned_by
from homeframe.panels import basic_face, charge_limit, devices, home_link, looking_camera, personal
from homeframe.panels.auth import kiosk_url
from homeframe.storage.json_store import Edit, RecordNotFound

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

# The fields a PATCH may set back to nothing.
_CLEARABLE = {
    "room_id", "dashboard_id", "mqtt_prefix", "screensaver_id", "screen_usb_port",
    "photos_from",
    "charger_switch", "locale", "home_stay_open", "rotation", "device_model",
}


def _photos_from(ctx: AppContext, panel: Panel, wanted: str | None) -> str | None:
    """`Panel.photos_from` as it may be saved: a room or a screen that exists,
    and never the screen itself."""
    wanted = (wanted or "").strip()
    if not wanted:
        return None
    kind, _, ref = wanted.partition(":")
    if wanted == "own":
        return wanted
    if kind == "room" and ctx.panels.get_room(ref) is not None:
        return wanted
    if kind == "screen" and ref != panel.id and ctx.panels.get(ref) is not None:
        return wanted
    raise Invalid("Choose a room or another screen to show the same photos as")


def send_rotation(ctx: AppContext, *, before: Panel | None, after: Panel) -> None:
    """A screen's Rotation changed: tell whoever turns it, now.

    The agent gets `rotation` (it also rides every report reply, for a socket
    that was down); a page turning itself gets `page_rotation` when the turn
    it draws changed.
    """
    if turned_by(after) == "agent":
        ctx.directives.send(after.id, {"type": "rotation", "transform": after.rotation})
    turned = page_rotation(after)
    if before is None or page_rotation(before) != turned:
        ctx.directives.send(after.id, {"type": "page_rotation", "transform": turned})


def stay_open_for(ctx: AppContext, panel: Panel) -> list[str]:
    """What stays open through this screen's quiet spell: its own pick, else
    the house's (models/stay_open.py)."""
    if panel.home_stay_open is not None:
        return list(panel.home_stay_open)
    return list(ctx.appearance.get().home_stay_open)


def get(ctx: AppContext, panel_id: str) -> Panel:
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    return panel


def listing(ctx: AppContext) -> list[dict]:
    # `screen_connected` is the browser, separately from the agent's heartbeat.
    # They fail independently: a panel can have a perfectly healthy agent —
    # reporting, obeying screen commands — while the screen itself shows
    # cached state behind a "Reconnecting…" pill because its URL moved. That
    # happened here for hours and looked, on the wall, like three unrelated
    # integration faults.
    return [
        {
            **panel.public(),
            "screen_connected": _screen_connected(ctx, panel),
            # The page's own heartbeat account (panel_ws.browser_report).
            "browser_report": ctx.browser_reports.get(panel.id),
            # The board the one rule gives it, and why (rules/presence.py).
            "board": _board_of(ctx, panel),
            # Whose own app it is, by name, for "Checks in from Sam's phone".
            "owner_name": _owner_name(ctx, panel),
            "has_exit_pin": _has_exit_pin(ctx, panel.id),
            "camera_stream": _camera(ctx, panel),
            "charge_limit_percent": charge_limit.limit_for(panel),
            **_voice_held(ctx, panel),
            **_speaker_status(ctx, panel),
            **_bluetooth_proxy_status(ctx, panel),
            **looking_camera.public(ctx, panel),
            # An old iPad on the basic page (panels/basic_face.py, #77); absent otherwise.
            **basic_face.public(ctx, panel),
        }
        for panel in ctx.panels.list()
    ]


def _owner_name(ctx: AppContext, panel: Panel) -> str | None:
    account = personal.owner(ctx, panel)
    return getattr(account, "name", None) if account is not None else None


def _has_exit_pin(ctx: AppContext, panel_id: str) -> bool:
    """Whether a tablet has an exit PIN — never the PIN (panels/android.py)."""
    from homeframe.panels.android import exit_pin_key

    return ctx.secrets.get(exit_pin_key(panel_id)) is not None


def _camera(ctx: AppContext, panel: Panel) -> dict:
    """The camera stream's settings and its URL masked (panels/tablet_camera.py)."""
    from homeframe.panels import tablet_camera

    return tablet_camera.public(ctx, panel)


def public(ctx: AppContext, panel: Panel) -> dict:
    """One panel for the admin: its record, whether it has an exit PIN, and
    its camera stream with the URL masked, and where the tablet's own charge
    limit stops (panels/charge_limit.py) when it is on."""
    return {
        **panel.public(),
        "has_exit_pin": _has_exit_pin(ctx, panel.id),
        "camera_stream": _camera(ctx, panel),
        "charge_limit_percent": charge_limit.limit_for(panel),
        **_voice_held(ctx, panel),
        **_speaker_status(ctx, panel),
        **_bluetooth_proxy_status(ctx, panel),
        **looking_camera.public(ctx, panel),
        **_watch(ctx, panel),
        **_sound_rooms(ctx, panel),
        **basic_face.public(ctx, panel),
    }


def _bluetooth_proxy_status(ctx: AppContext, panel: Panel) -> dict:
    """`bluetooth_proxy_status`: what a tablet's Bluetooth proxy is doing, as
    its app last said (panels/android.py `bluetooth_proxy_status`). Absent
    for other screens."""
    if panel.platform != "android":
        return {}
    from homeframe.panels import android

    return {"bluetooth_proxy_status": android.bluetooth_proxy_status(ctx, panel)}


def _speaker_status(ctx: AppContext, panel: Panel) -> dict:
    """`speaker_status`: what a tablet used as a speaker is doing, as its app
    last said (panels/android.py `speaker_status`), or the iPhone and iPad
    app. Absent for other screens."""
    if panel.platform not in ("android", "ios"):
        return {}
    from homeframe.panels import android

    return {"speaker_status": android.speaker_status(ctx, panel)}


def _sound_rooms(ctx: AppContext, panel: Panel) -> dict:
    """`sound_rooms`: this screen's sound can be played in other rooms (#265,
    music/screen_sound.py): the household has the feature on and the screen's
    agent says it can. Absent everywhere else."""
    try:
        from homeframe.music.mode_link import screen_sound_of

        return {"sound_rooms": True} if screen_sound_of(ctx).offered(panel) else {}
    except Exception:  # noqa: BLE001 - a list of screens never fails over it
        return {}


def _watch(ctx: AppContext, panel: Panel) -> dict:
    """Whether this screen's hardware may play video itself (#234), and when
    not, why, as a reason code the admin puts into words; and what it plays."""
    service = getattr(ctx, "wall_watch", None)
    if service is None or panel.platform in ("android", "ios"):
        return {"watch_capable": False, "watch_why_not": "not-a-pc"}
    from homeframe.panels.tiering import top_tier_shortfall

    capable = service.capable(panel)
    why = None
    if not capable:
        # Earned and pinned lower, or not earned: the hardware's own shortfall
        # first, else the tier somebody chose.
        why = top_tier_shortfall(ctx, panel) or "tier-pinned"
    from homeframe.panels import av

    return {
        "watch_capable": capable,
        "watch_why_not": why,
        "watch_now": service.session(panel.id),
        # Its speaker has a level of its own: video plays at that, and the
        # screen's "Starting volume" is not used (the admin hides it).
        "watch_own_volume": capable and av.speaker_level(ctx, panel.id) is not None,
    }


def _voice_held(ctx: AppContext, panel: Panel) -> dict:
    """`voice_held_by`: the Kid or Guest profile keeping a tablet's voice
    assistant off, with `voice_held_why` (profile_off, ended, routing); or
    `voice_scoped`: the profile its voice is limited to (#68, docs/PERMISSIONS.md
    "Voice"). Absent when the voice is the house's own."""
    permissions = getattr(ctx, "permissions", None)
    if panel.platform != "android" or permissions is None:
        return {}
    state = permissions.voice_state(panel.id)
    if state["mode"] == "off":
        return {"voice_held_by": state["profile"], "voice_held_why": state["why"]}
    if state["mode"] == "scoped":
        return {"voice_scoped": state["profile"]}
    return {}


def _board_of(ctx: AppContext, panel: Panel) -> dict:
    choice = ctx.presence.choose_for_panel(panel)
    return {"board_id": choice.board_id, "source": choice.source, "reason": choice.reason()}


def _screen_connected(ctx: AppContext, panel: Panel) -> bool | None:
    """Whether a browser is attached — `None` where that cannot be answered.

    For a Pi this is the whole point of the field and it stays a boolean: the
    agent subscribes as `agent`, the kiosk browser as `browser`, and the absence
    of the second with the first present is exactly "the machine is fine and the
    screen is not".

    A Fully tablet has no such pair. The bridge stands in as its `agent` from
    this side, and its WebView is not a process we supervise: Fully suspends it
    with the screen, so a tablet asleep on its own night schedule has no socket
    and is working perfectly. Returning `False` there called a healthy tablet
    dead — screen on, right page, battery fine, heartbeat seconds old, and a red
    "No screen" pill beside it — which is the failure this field was added to
    prevent, pointed the other way.

    So a tablet reports `True` on positive evidence and `None` otherwise. Not
    `False`: the device's own report says whether the screen is lit and whether
    our page is loaded, but nothing reachable from here proves the page is
    *rendering*, and asserting health we cannot observe is the same sin as
    asserting a fault we cannot observe. `Panel.fully_health` is where a tablet
    says what it does know.
    """
    if ctx.directives.has_browser(panel.id):
        return True
    # An old iPad's basic page has no socket: it asks every 20 seconds instead.
    if basic_face.is_attached(ctx, panel.id):
        return True
    # An adopted kiosk app's browser is the same: not a process we supervise.
    return None if panel.kind in ("fully", "kiosk") else False


def create(
    ctx: AppContext,
    *,
    panel_id: str,
    name: str,
    room_id: str | None,
    dashboard_id: str | None,
    performance_tier: PerformanceTier,
    screen: ScreenPolicy,
    actor: str,
    request: Any,
) -> tuple[Panel, str]:
    """Create a panel; its token comes back here and nowhere else, ever."""
    require_window_board(ctx, dashboard_id)
    try:
        panel, token = ctx.panels.create(
            panel_id,
            name,
            room_id=room_id,
            dashboard_id=dashboard_id,
            performance_tier=performance_tier,
            screen=screen,
        )
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    # Its idle timer and look come from its screensaver (the default until
    # one is chosen), from the start rather than at the next profile edit.
    if apply_to_walls(ctx):
        panel = ctx.panels.get(panel.id) or panel

    # Announce immediately. The bridge announces every panel when it connects
    # to the broker, which covers a restart — but a panel registered while the
    # server is already running would have no entities in Home Assistant until
    # the next reconnect, and "I added the panel and nothing appeared" is
    # indistinguishable from a broken integration.
    ctx.mqtt.announce(panel)
    # And watch its wake entities now, for the same reason: the scheduler
    # acquired its set at startup, and a panel registered afterwards would get
    # no touch- or presence-wake until the next restart. Scheduled, not
    # awaited — this handler is synchronous and the refresh is not.
    ctx.screens.refresh_watched_soon()
    ctx.audit.record(actor=actor, action="panel.create", target=panel.id, request=request)
    return panel, token


async def create_fully(
    ctx: AppContext,
    *,
    panel_id: str,
    name: str,
    host: str,
    password: str,
    room_id: str | None,
    dashboard_id: str | None,
    screen: ScreenPolicy,
    base_url: str,
    actor: str,
    request: Any,
) -> tuple[Panel, str, str, str | None]:
    """Register a Fully Kiosk tablet: create the panel, then configure the
    device itself — startURL pointed at `/panel` with its token, so the tablet
    boots into asking the server what to show (ENDPOINT-CONTRACT.md).

    Registration succeeds even when the tablet cannot be reached right now:
    the record and its secrets are what the poll loop needs to converge the
    device later, and "register, then power the tablet on" must work in either
    order. Returns the panel, its token, its kiosk URL, and why the device
    could not be configured (None when it was).
    """
    require_window_board(ctx, dashboard_id)
    try:
        panel, token = ctx.panels.create(
            panel_id,
            name,
            room_id=room_id,
            dashboard_id=dashboard_id,
            screen=screen,
            kind="fully",
            fully_host=host,
        )
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    # Its idle timer and look come from its screensaver (the default until
    # one is chosen), from the start rather than at the next profile edit.
    if apply_to_walls(ctx):
        panel = ctx.panels.get(panel.id) or panel

    url = kiosk_url(base_url, token)
    # The kiosk URL carries the token, which is why it lives beside the
    # password in the encrypted store rather than in the panel record: the
    # bridge must be able to re-assert it on a device that wandered, and a
    # secret that must be re-sendable cannot be hash-only.
    ctx.fully.store_credentials(panel.id, password=password, start_url=url)
    ctx.fully.watch(panel.id)

    device_error: str | None = None
    try:
        await ctx.fully.configure_device(panel)
    except FullyError as exc:
        device_error = str(exc)

    # Same reasoning as ordinary creation: announce now, or a device added
    # while the server is up has no HA entities until the next reconnect —
    # and watch its wake entities, or presence-wake waits for a restart.
    ctx.mqtt.announce(panel)
    ctx.screens.refresh_watched_soon()
    ctx.audit.record(actor=actor, action="panel.fully.create", target=panel.id, request=request)
    return panel, token, url, device_error


def update(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str,
    request: Any,
    edit: Edit | None = None,
) -> Panel:
    """FR-P-6: reassign a panel's dashboard without touching the Pi.

    `sent` is what the PATCH sent, not what defaulted: null *clears* a room, a
    board or a prefix (the admin's "—"); for the rest null means nothing to
    change.
    """
    panel = get(ctx, panel_id)
    patch = {key: value for key, value in sent.items() if value is not None or key in _CLEARABLE}
    # The password is not a record field and must never become one: it goes to
    # the encrypted store, and the patch dict — which reaches the audit log —
    # only ever says that it changed.
    new_password = patch.pop("fully_password", None)
    if new_password is not None:
        if panel.kind != "fully":
            raise Invalid("Only a Fully Kiosk device has an admin password")
        ctx.fully.store_password(panel_id, new_password)
    if isinstance(patch.get("wall_watch"), dict):
        # YouTube's CC is the screen's own choice (api/wallwatch.py, #240), not
        # the admin's: an admin page opened before it was pressed keeps it.
        patch["wall_watch"] = {**patch["wall_watch"],
                               "youtube_captions": panel.wall_watch.youtube_captions}
    if patch.get("fully_host") and panel.kind != "fully":
        raise Invalid("Only a Fully Kiosk device has a device address")
    if patch.get("screen_usb_port") and panel.kind == "fully":
        raise Invalid("A tablet's screen is not on a USB port")
    if patch.get("screen_restart_on_wake") and panel.kind == "fully":
        raise Invalid("A tablet's screen is not on a USB port")
    if panel.kind == "kiosk" and (
        patch.get("screen_usb_port") or patch.get("screen_restart_on_wake")
    ):
        raise Invalid("A screen run by another screen app is not restarted from a USB port")
    if patch.get("rotation") and panel.platform == "ios":
        raise Invalid("The iPhone and iPad app turns with the device")
    if patch.get("rotation") and panel.platform == "android":
        raise Invalid(
            "The tablet app turns with its own orientation (Display care), and "
            "Android cannot mirror the picture"
        )
    if "screensaver_id" in patch:
        wanted = patch["screensaver_id"] or None
        if wanted in (None, "default"):
            patch["screensaver_id"] = None
        elif ctx.screensavers.get(wanted) is None:
            raise Invalid(f"Unknown screensaver: {wanted!r}")
    if "photos_from" in patch:
        patch["photos_from"] = _photos_from(ctx, panel, patch["photos_from"])
    if "device_model" in patch:
        # "" clears it, as null does; anything else is one of the catalog's.
        wanted = patch["device_model"] or None
        if wanted is not None and devices.get(wanted) is None:
            raise Invalid(f"Unknown device: {wanted!r}")
        patch["device_model"] = wanted
    if "use" in patch or "user_id" in patch:
        _check_use(ctx, panel, patch)
    if patch.get("dashboard_id") and not ctx.dashboards.exists(patch["dashboard_id"]):
        raise Invalid(f"Unknown dashboard: {patch['dashboard_id']!r}")
    # Published, not merely existing. The reassign directive navigates the
    # panel's browser immediately, and an unpublished board answers with a
    # closed socket — so accepting a draft here turns a dropdown choice into a
    # blank screen on a wall. The admin disables these options too; this is the
    # guarantee for every other caller of the API.
    if patch.get("dashboard_id") and ctx.dashboards.get_published(patch["dashboard_id"]) is None:
        raise Invalid(
            f"Dashboard {patch['dashboard_id']!r} has never been published. "
            "Publish it first, or the panel would show a blank screen."
        )
    require_window_board(ctx, patch.get("dashboard_id"))
    # Without a board of its own a screen shows its room's; with neither it
    # would be blank, so that combination is refused rather than written.
    if ("dashboard_id" in patch or "room_id" in patch) and panel.dashboard_id:
        would_be = panel.model_copy(
            update={k: patch[k] for k in ("dashboard_id", "room_id") if k in patch}
        )
        if ctx.presence.choose_for_panel(would_be).board_id is None:
            raise Invalid(
                "This screen's room has no board, so without one of its own it would be "
                "blank. Pick a board for the room first, or keep this screen's."
            )

    # Read-merge-write under the store's lock: this handler runs on the
    # threadpool while heartbeats write the same record, and the unlocked
    # `save(panel.model_copy(...))` it replaced could be silently reverted
    # by a heartbeat that read the record a moment earlier.
    try:
        updated = ctx.panels.update(panel_id, patch, edit=edit)
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    except ValueError as exc:
        # The record's own checks across fields (the charge band's room).
        raise Invalid(_first_error(exc)) from exc
    # Re-announce: a rename should show up in HA as a rename, not require
    # someone to notice the device card still says the old thing.
    ctx.mqtt.announce(updated)
    # Battery care turned to the tablet's own limit: switched on at the
    # tablet's next report, not within the hour (panels/charge_limit.py).
    if patch.get("battery_care") == "builtin" and panel.battery_care != "builtin":
        charge_limit.ask(panel_id)
    # Who's looking from a wall's own camera: its agent opens or lets go of
    # the camera now, not at its next report.
    if "looking" in patch and looking_camera.is_wall(updated):
        ctx.directives.send(
            panel_id, {"type": "looking", "settings": looking_camera.agent_settings(updated, ctx)}
        )
    # Who's looking switched off: its viewer sensor goes from Home Assistant.
    if "looking" in patch and not looking_of(updated).active:
        ctx.mqtt.retire_viewer(panel_id)
        if getattr(ctx, "looking", None) is not None:
            ctx.looking.forget(panel_id)
    # A patched `wake_on` names entities the scheduler has never acquired, and
    # an unacquired entity never streams a change — the new sensor would wake
    # nothing until the next server restart.
    if "screen" in patch:
        ctx.screens.refresh_watched_soon()
        # Brightness now follows an entity, or stopped: the tablet app reads
        # its config again, where its own light-sensor dimming is served off
        # or back on (api/agent.py `_display`).
        if (
            updated.platform == "android"
            and updated.screen.brightness_follows != panel.screen.brightness_follows
        ):
            ctx.directives.send(panel_id, {"type": "agent_config"})
    # Larger text changes the type every tile was fitted at: the screen
    # reloads and fits again at the new size, rather than shedding live.
    if "text_size" in patch and patch["text_size"] != panel.text_size:
        ctx.directives.reload(panel_id, text_size={"screen": updated.text_size}, by="person")
    # Its own language: the screen switches its words (and its direction)
    # where it stands, with no reload (runtime/screen-language.js).
    if "locale" in patch and updated.locale != panel.locale:
        ctx.directives.language(
            panel_id, screen_choice(ctx.appearance.get().locale, updated.locale)
        )
    # Which way up: whoever turns this screen hears it now (models/rotation.py).
    if "rotation" in patch and patch["rotation"] != panel.rotation:
        send_rotation(ctx, before=panel, after=updated)
    # Going home after a quiet spell is the runtime's own clock: the new
    # length reaches a screen that is up now, without a reload.
    if ("home_after_s" in patch and patch["home_after_s"] != panel.home_after_s) or (
        "home_stay_open" in patch and patch["home_stay_open"] != panel.home_stay_open
    ):
        ctx.directives.send(panel_id, {
            "type": "home_return",
            "after_s": updated.home_after_s,
            "stay_open": stay_open_for(ctx, updated),
        })
    # Taking no touch (#222): the page hears it now (runtime/ignore-touch.js),
    # the agent with its next report's reply (api/agent.py `served_screen`).
    if "ignore_touch" in patch and patch["ignore_touch"] != panel.ignore_touch:
        ctx.directives.send(panel_id, {"type": "ignore_touch", "on": updated.ignore_touch})
    # Watch on this screen (#234): the page hears it now, and stops playing
    # if it was switched off (media/wallwatch.py).
    # A tier somebody chose decides whether it may watch at all, so that
    # change is one for the page as well.
    if ("wall_watch" in patch and updated.wall_watch != panel.wall_watch) or (
            "performance_tier" in patch
            and updated.performance_tier != panel.performance_tier
            and updated.wall_watch.enabled):
        ctx.wall_watch.settings_changed(updated)
    # Now Playing on this screen (#202): the page hears it now
    # (frontend core/now-playing-pref.js) and shows or drops its card.
    if "now_playing" in patch and updated.now_playing != panel.now_playing:
        ctx.directives.send(panel_id, {"type": "now_playing", "on": updated.now_playing})
    if "photos_from" in patch or "room_id" in patch:
        # Its photos are somebody else's now (#122): a Frame fetches them again.
        ctx.directives.send(panel_id, {"type": "frame", "action": "photos"})
    if "screensaver_id" in patch or "screen" in patch:
        # The profile owns the idle fields: an assignment (or a screen edit
        # that touched them) is re-applied from it.
        apply_to_walls(ctx)
    ctx.audit.record(
        actor=actor,
        action="panel.update",
        target=panel_id,
        # The fact of a password change is auditable; the value never is.
        detail={**patch, **({"fully_password": "***changed***"} if new_password else {})},  # noqa: S106
        request=request,
    )
    # A reassignment must reach the panel without it polling: the directive
    # goes over the panel's existing socket, with the board the one rule
    # gives now (its own pick, or its room's once the pick is cleared or the
    # room changes), resolved through that board's presence rules (#75).
    if "use" in patch or "user_id" in patch:
        # The app hears its new use at its next config read (#90); the page
        # reloads now, onto the board that use gives.
        ctx.directives.send(panel_id, {"type": "use", "use": updated.use})
        resolved = ctx.presence.resolve_for_panel(updated)
        if resolved:
            ctx.presence.note_shown(panel_id, resolved)
            ctx.directives.reassign(panel_id, resolved)
        else:
            ctx.directives.reload(panel_id, by="person")
    elif "dashboard_id" in patch or "room_id" in patch:
        resolved = ctx.presence.resolve_for_panel(updated)
        if resolved:
            ctx.presence.note_shown(panel_id, resolved)
            ctx.directives.reassign(panel_id, resolved)
    return updated


def _check_use(ctx: AppContext, panel: Panel, patch: dict[str, Any]) -> None:
    """A screen for a room or someone's own app (#90): only the Homeframe app
    can be someone's own, and only with an account to be theirs."""
    use = patch.get("use", panel.use)
    user_id = patch.get("user_id", panel.user_id)
    if patch.get("user_id") and ctx.users.get(patch["user_id"]) is None:
        raise Invalid(f"Unknown account: {patch['user_id']!r}")
    if use == "personal":
        if panel.kind != "agent" or panel.platform not in APP_PLATFORMS:
            raise Invalid("Only the Homeframe app on a phone or tablet can be someone's own.")
        if panel.frame is not None:
            raise Invalid("A Frame cannot be someone's own app.")
        if not user_id:
            raise Invalid("Choose whose app this is.")


def _first_error(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors):
        found = errors()
        if found:
            return str(found[0].get("msg", exc)).removeprefix("Value error, ")
    return str(exc)


async def rotate_token(
    ctx: AppContext, panel_id: str, *, base_url: str, actor: str, request: Any
) -> tuple[Panel, str, str, str]:
    """A new token, its kiosk URL, and the note that goes with them."""
    try:
        panel, token = ctx.panels.rotate_token(panel_id)
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc

    url = kiosk_url(base_url, token)
    note = "The previous token stopped working immediately."
    if panel.kind == "fully":
        # A rotated token means a new kiosk URL, and a Fully device's URL is
        # ours to keep true: store it, push it, and if the tablet is off right
        # now the poll loop re-asserts it when it answers.
        ctx.fully.store_start_url(panel.id, url)
        try:
            await ctx.fully.configure_device(panel)
        except FullyError:
            note = (
                "The previous token stopped working immediately. The tablet "
                "could not be reached; its URL will be corrected when it answers."
            )

    elif panel.kind == "kiosk":
        # The same for an adopted kiosk app: its page is ours to keep true.
        from homeframe.kiosk.adapter import KioskError, KioskUnsupported

        ctx.kiosks.store_url(panel.id, url)
        try:
            await ctx.kiosks.point(panel)
        except KioskUnsupported:
            # Panel Assistant shows no page of ours; Kiosk Satellite without
            # its remote admin was given the page by hand, so by hand again.
            if panel.kiosk_app == "kiosk_satellite":
                note = (
                    "The previous token stopped working immediately. Kiosk Satellite "
                    "was given this screen's page by hand: replace its custom page's "
                    "address with the new one, or give its remote admin password on "
                    "the screen's page."
                )
        except KioskError:
            note = (
                "The previous token stopped working immediately. The screen app "
                "could not be reached; its page will be corrected when it answers."
            )

    ctx.audit.record(actor=actor, action="panel.token.rotate", target=panel_id, request=request)
    return panel, token, url, note


def revoke_token(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> Panel:
    try:
        panel = ctx.panels.revoke_token(panel_id)
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.token.revoke", target=panel_id, request=request)
    return panel


def forget_home_icon(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> Panel:
    """The basic view's Home Screen icon unpaired (panels/home_link.py): its key
    stops at once, as a revoked token does, and the screen keeps its own."""
    try:
        panel = home_link.forget(ctx, panel_id)
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.home_icon.forget", target=panel_id, request=request)
    return panel


def delete(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> str | None:
    """Delete the panel; returns the trash entry that can put it back."""
    panel = get(ctx, panel_id)
    # Kept for 7 days, so the delete can be undone (storage/trash.py).
    from homeframe.storage.trash import trash_of

    kept = trash_of(ctx).keep("screen", panel_id, panel.name, by=actor)
    ctx.panels.delete(panel_id)
    # Tombstone the discovery topics, or the panel's five entities outlive it
    # in Home Assistant forever.
    ctx.mqtt.forget(panel_id)
    # And shred any Fully credentials. Unconditional: for an agent panel this
    # deletes nothing, and a deleted device whose password outlived it in the
    # secret store would be a credential nobody remembers holding.
    ctx.fully.remove(panel_id)
    # And an adopted kiosk app's stored page, which carries the token.
    if panel.kind == "kiosk":
        ctx.kiosks.remove(panel)
    # And a tablet's exit PIN, on the same reasoning.
    from homeframe.panels.android import exit_pin_key

    ctx.secrets.delete(exit_pin_key(panel_id))
    # And its camera stream's URL, which may carry a password.
    from homeframe.panels import tablet_camera

    tablet_camera.forget(ctx, panel_id)
    # A tablet's battery memory goes with it, or a re-registered id would
    # inherit a stale "not charging" clock.
    if getattr(ctx, "battery_care", None) is not None:
        ctx.battery_care.forget(panel_id)
    charge_limit.forget(panel_id)
    # And who was looking at it (rules/looking.py).
    if getattr(ctx, "looking", None) is not None:
        ctx.looking.forget(panel_id)
    # Release its wake entities — a deleted panel must not keep the state
    # stream subscribed to its touch sensor forever.
    ctx.screens.refresh_watched_soon()
    ctx.audit.record(actor=actor, action="panel.delete", target=panel_id, request=request)
    return kept["id"] if kept else None


def events(ctx: AppContext, panel_id: str, limit: int) -> list:
    """What happened to this panel, newest first (core/panel_events.py)."""
    get(ctx, panel_id)
    return ctx.events.recent(panel_id, max(1, min(limit, 1000)))


def heartbeat(ctx: AppContext, panel_id: str, screen_state: str | None) -> str | None:
    """Record a page's heartbeat; the board the panel should be showing.

    The browser's subject, not the agent's: this is called for a page, and a
    page's hello must not keep a dead panel looking alive — the bedroom Pi
    spent five days off the network with a minutes-old `last_seen` because a
    browser somewhere still held its token URL.
    """
    updated = ctx.panels.record_heartbeat(
        panel_id,
        source="browser",
        screen_state=screen_state,
    )
    # The panel learns its assignment here too, so a reassignment lands
    # even if the panel's socket was down when the directive was pushed.
    # Resolved through presence rules (#75) so this path cannot fight the
    # pushed directive — the heartbeat winning that race is exactly how
    # reassignments once got undone.
    return ctx.presence.resolve_for_panel(updated) if updated else None
