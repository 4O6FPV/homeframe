"""Adopting a screen that already runs a kiosk app: find it, test it, add it.

- **Found.** FreeKiosk, TouchKio and WallPanel on the house's broker, from
  their own retained topics (kiosk/mqtt.py); Panel Assistant panels, from
  the entities its integration put in Home Assistant; Kiosk Satellite
  kiosks, from their ESPHome devices in Home Assistant (and by the network
  sweep, provision/sweep.py, which knocks on its remote admin's port 2324). Screens already
  adopted are left out. Fully Kiosk tablets are found by the network sweep
  (provision/sweep.py, its port 2323), as before.
- **Test.** Ask the app for its status with what the admin typed, saving
  nothing.
- **Add.** An ordinary screen record (room, board, screen schedule) of kind
  `kiosk`, its token issued, its kiosk URL (`/panel?token=…`) kept in the
  encrypted store and sent to the app, which opens it and is paired by it:
  nothing to type on the screen. An app that is off right now is sent it when
  it answers. Kiosk Satellite takes the page through its remote admin, whose
  password is used once to get a token (kiosk/kiosk_satellite.py) and never
  kept; without it the screen is still driven, and its page is set by hand.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from homeframe.core.errors import Conflict, Invalid
from homeframe.core.screensavers import apply_to_walls
from homeframe.kiosk import apps
from homeframe.kiosk.adapter import KioskAdapter, KioskError, KioskStatus
from homeframe.kiosk.bridge import remote_key
from homeframe.kiosk.freekiosk_rest import (
    BAD_ADDRESS,
    is_rest_ref,
    parse_address,
)
from homeframe.kiosk.freekiosk_rest import remote_record as rest_record
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.panels.auth import kiosk_url

if TYPE_CHECKING:
    from homeframe.core.context import AppContext


def build_adapter(
    ctx: AppContext, app_id: str, ref: str, *, remote: dict[str, Any] | None = None
) -> KioskAdapter | None:
    """The adapter for an app and its reference (topic root or HA device id).

    `remote` is Kiosk Satellite's remote admin address and token, where
    Homeframe has them (kiosk/kiosk_satellite.py).
    """
    if app_id == "panel_assistant":
        from homeframe.kiosk.panel_assistant import PanelAssistantAdapter

        return PanelAssistantAdapter(ctx.kiosk_ha, ref)
    if app_id == "kiosk_satellite":
        from homeframe.kiosk.kiosk_satellite import KioskSatelliteAdapter

        return KioskSatelliteAdapter(ctx.kiosk_ha, ref, remote)
    if app_id == "freekiosk" and is_rest_ref(ref):
        from homeframe.kiosk.freekiosk_rest import FreeKioskRestAdapter

        return FreeKioskRestAdapter(remote) if remote else None  # type: ignore[arg-type]
    from homeframe.kiosk.mqtt import adapter_for

    return adapter_for(app_id, ctx.kiosk_mqtt, ref)


def stored_remote(ctx: AppContext, panel_id: str, *, rest: bool = False) -> dict[str, Any] | None:
    raw = ctx.secrets.get(remote_key(panel_id))
    if rest:
        from homeframe.kiosk.freekiosk_rest import read_remote as read_rest

        return read_rest(raw)  # type: ignore[return-value]
    from homeframe.kiosk.kiosk_satellite import read_remote

    return read_remote(raw)


def adapter_for_panel(ctx: AppContext, panel: Panel) -> KioskAdapter | None:
    if panel.kind != "kiosk" or not panel.kiosk_app or not panel.kiosk_ref:
        return None
    if panel.kiosk_app == "freekiosk" and is_rest_ref(panel.kiosk_ref):
        remote = stored_remote(ctx, panel.id, rest=True)
    elif panel.kiosk_app == "kiosk_satellite":
        remote = stored_remote(ctx, panel.id)
    else:
        remote = None
    return build_adapter(ctx, panel.kiosk_app, panel.kiosk_ref, remote=remote)


async def remote_login(
    ctx: AppContext, ref: str, password: str, address: str | None
) -> dict[str, Any]:
    """Log in to a Kiosk Satellite's remote admin: its address and a token.

    The address is what the admin typed, or else where Home Assistant says
    its remote admin is. Raises KioskError in the admin's words.
    """
    from homeframe.kiosk import kiosk_satellite as ks

    base = ks.admin_base(address) if address and address.strip() else None
    if address and address.strip() and base is None:
        raise KioskError(
            "That is not an address Homeframe can use. Give the kiosk's address, "
            "like 192.168.0.40 or http://192.168.0.40:2324."
        )
    if base is None and ctx.kiosk_ha.connected:
        entities = ks.satellites(ctx.kiosk_ha).get(ref)
        if entities is not None:
            await ctx.kiosk_ha.watch(entities.ids())
            base = ks.remote_base(ctx.kiosk_ha, entities)
    if base is None:
        raise KioskError(
            "Home Assistant does not say where Kiosk Satellite's remote admin is. "
            "Give the kiosk's address."
        )
    token = await ks.login(base, password)
    return {"url": base, "token": token, "typed": bool(address and address.strip())}


def rest_target(
    app_id: str, address: str | None, api_key: str | None
) -> tuple[str, dict[str, Any]]:
    """The reference and the stored record of a FreeKiosk reached by its REST
    API, from what the admin typed. Raises Invalid in the admin's words."""
    if app_id != "freekiosk":
        raise Invalid("Only FreeKiosk can be added through a REST API.")
    parsed = parse_address(address)
    if parsed is None:
        raise Invalid(BAD_ADDRESS)
    base, ref = parsed
    return ref, {"url": base, "key": (api_key or "").strip()}


def check_ref(app_id: str, ref: str) -> str:
    """The reference as stored, or Invalid in the admin's words."""
    app = apps.get(app_id)
    if app is None or app_id not in apps.ADOPTED:
        raise Invalid("Choose one of the screen apps Homeframe can adopt.")
    ref = ref.strip().strip("/")
    if is_rest_ref(ref):
        raise Invalid("Choose the REST API way in, and give the tablet's address.")
    if app.transport == "mqtt" and "/" not in ref:
        # The id alone, under the app's default prefix: `lobby` -> `freekiosk/lobby`.
        ref = f"{app.topic_prefix}/{ref}"
    try:
        Panel(id="check", name="check", kind="kiosk", kiosk_app=app_id, kiosk_ref=ref)
    except ValueError:
        raise Invalid(
            "That is not a topic or device Homeframe can use. Give the app's topic, "
            "for example freekiosk/lobby, without + or #."
        ) from None
    return ref


def _status_public(status: KioskStatus) -> dict[str, Any]:
    out = asdict(status)
    # The page it is on carries whatever token it holds; say only whether it has one.
    out.pop("current_url", None)
    return out


def found(ctx: AppContext) -> dict[str, Any]:
    adopted = {
        (panel.kiosk_app, panel.kiosk_ref)
        for panel in ctx.panels.list()
        if panel.kind == "kiosk"
    }
    entries: list[dict[str, Any]] = []
    for root, app_id in sorted(ctx.kiosk_mqtt.roots().items()):
        if (app_id, root) in adopted:
            continue
        entries.append(
            {"app": app_id, "ref": root, "name": root.split("/")[-1], "detail": root}
        )
    if ctx.kiosk_ha.connected:
        from homeframe.kiosk import kiosk_satellite as ks

        for device_id, kiosk in sorted(ks.satellites(ctx.kiosk_ha).items()):
            if ("kiosk_satellite", device_id) in adopted or kiosk.screen is None:
                continue
            entries.append(
                {
                    "app": "kiosk_satellite",
                    "ref": device_id,
                    "name": kiosk.name or "Kiosk Satellite",
                    "detail": kiosk.screen,
                    "address": ks.remote_base(ctx.kiosk_ha, kiosk),
                }
            )
        for device_id, panel in sorted(ctx.kiosk_ha.panels().items()):
            if ("panel_assistant", device_id) in adopted or panel.screen is None:
                continue
            entries.append(
                {
                    "app": "panel_assistant",
                    "ref": device_id,
                    "name": panel.name or "Panel Assistant panel",
                    "detail": panel.screen,
                }
            )
    return {
        "found": entries,
        "mqtt_connected": ctx.kiosk_mqtt.connected,
        "ha_connected": ctx.kiosk_ha.connected,
    }


async def test(
    ctx: AppContext,
    app_id: str,
    ref: str,
    *,
    password: str | None = None,
    address: str | None = None,
    rest: bool = False,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Never raises: always a message, like Fully's and Frigate's tests.

    With `rest`, a FreeKiosk is asked through its REST API at `address`.

    For Kiosk Satellite with its remote admin password, the login is tried
    too; the token it gives is not kept.
    """
    remote = None
    try:
        if rest:
            ref, remote = rest_target(app_id, address, api_key)
        else:
            ref = check_ref(app_id, ref)
    except Invalid as exc:
        return {"ok": False, "error": str(exc)}
    if app_id == "kiosk_satellite" and password:
        try:
            remote = await remote_login(ctx, ref, password, address)
        except KioskError as exc:
            return {"ok": False, "error": str(exc)}
    adapter = build_adapter(ctx, app_id, ref, remote=remote)
    if adapter is None:
        return {"ok": False, "error": "Homeframe cannot reach that app."}
    if apps.APPS[app_id].transport == "mqtt" and not rest:
        ctx.kiosk_mqtt.follow(app_id, ref)
    try:
        status = await adapter.status()
    except KioskError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - a test button must not 500
        return {"ok": False, "error": f"Unexpected failure: {type(exc).__name__}"}
    return {
        "ok": status.online,
        "error": None if status.online else status.reason,
        "ref": ref,
        "status": _status_public(status),
        "sets_page": adapter.can("set_url"),
    }


async def adopt(
    ctx: AppContext,
    *,
    panel_id: str,
    name: str,
    app_id: str,
    ref: str,
    room_id: str | None,
    dashboard_id: str | None,
    screen: ScreenPolicy,
    base_url: str,
    actor: str,
    request: Any,
    password: str | None = None,
    address: str | None = None,
    rest: bool = False,
    api_key: str | None = None,
) -> tuple[Panel, str, str, str | None]:
    """Make the screen record and point the app at it.

    Returns the panel, its token, its kiosk URL, and why the app could not be
    pointed at it yet (None when it was, or when the app cannot be: Panel
    Assistant shows Home Assistant dashboards only, and Kiosk Satellite
    without its remote admin password has its page set by hand).
    """
    from homeframe.api.dashboards import require_window_board

    rest_remote = None
    if rest:
        ref, rest_remote = rest_target(app_id, address, api_key)
    else:
        ref = check_ref(app_id, ref)
    require_window_board(ctx, dashboard_id)
    if any(p.kind == "kiosk" and (p.kiosk_app, p.kiosk_ref) == (app_id, ref)
           for p in ctx.panels.list()):
        raise Conflict("That screen is already on the Screens page.")
    try:
        panel, token = ctx.panels.create(
            panel_id,
            name,
            room_id=room_id,
            dashboard_id=dashboard_id,
            screen=screen,
            kind="kiosk",
            kiosk_app=app_id,
            kiosk_ref=ref,
        )
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    if apply_to_walls(ctx):
        panel = ctx.panels.get(panel.id) or panel

    url = kiosk_url(base_url, token)
    ctx.kiosks.store_url(panel.id, url)

    device_error: str | None = None
    if rest_remote is not None:
        ctx.secrets.set(remote_key(panel.id), rest_record(rest_remote["url"], rest_remote["key"]))
    if app_id == "kiosk_satellite" and password:
        from homeframe.kiosk.kiosk_satellite import remote_record

        try:
            remote = await remote_login(ctx, ref, password, address)
        except KioskError as exc:
            device_error = str(exc)
        else:
            ctx.secrets.set(
                remote_key(panel.id),
                remote_record(remote["url"], remote["token"], typed=remote["typed"]),
            )
    ctx.kiosks.watch(panel)

    adapter = adapter_for_panel(ctx, panel)
    if device_error is None and adapter is not None and adapter.can("set_url"):
        try:
            await ctx.kiosks.point(panel)
        except KioskError as exc:
            device_error = str(exc)

    ctx.mqtt.announce(panel)
    ctx.screens.refresh_watched_soon()
    ctx.audit.record(
        actor=actor, action="panel.kiosk.adopt", target=panel.id, request=request,
        detail={"app": app_id},
    )
    return panel, token, url, device_error


async def set_remote(
    ctx: AppContext,
    panel: Panel,
    *,
    password: str,
    address: str | None,
    actor: str,
    request: Any,
) -> str | None:
    """Give an adopted Kiosk Satellite screen its remote admin, then send it
    its page. Returns why the page could not be sent yet (None when it was).
    Raises Invalid in the admin's words when the login fails."""
    from homeframe.kiosk.kiosk_satellite import remote_record

    if panel.kind != "kiosk" or panel.kiosk_app != "kiosk_satellite" or not panel.kiosk_ref:
        raise Invalid("Only a screen that runs Kiosk Satellite has a remote admin to give.")
    try:
        remote = await remote_login(ctx, panel.kiosk_ref, password, address)
    except KioskError as exc:
        raise Invalid(str(exc)) from None
    ctx.secrets.set(
        remote_key(panel.id), remote_record(remote["url"], remote["token"], typed=remote["typed"])
    )
    ctx.audit.record(
        actor=actor, action="panel.kiosk.remote", target=panel.id, request=request,
        detail={"app": panel.kiosk_app},
    )
    try:
        await ctx.kiosks.point(panel)
    except KioskError as exc:
        return str(exc)
    return None


async def set_rest(
    ctx: AppContext,
    panel: Panel,
    *,
    address: str | None,
    api_key: str | None,
    actor: str,
    request: Any,
) -> tuple[Panel, str | None]:
    """Change where an adopted FreeKiosk's REST API is, or its key (#263).

    A blank address keeps the one in use; `api_key` None keeps the key, and an
    empty one means the tablet has none now. The tablet is asked for its status
    with the new pair first, and nothing is saved unless it answers. Returns the
    screen and why its page could not be sent yet (None when it was). Raises
    Invalid in the admin's words.
    """
    from homeframe.kiosk.freekiosk_rest import FreeKioskRestAdapter

    if panel.kind != "kiosk" or panel.kiosk_app != "freekiosk" or not is_rest_ref(panel.kiosk_ref):
        raise Invalid("Only a FreeKiosk screen added through its REST API has these to change.")
    current = stored_remote(ctx, panel.id, rest=True)
    if address and address.strip():
        parsed = parse_address(address)
        if parsed is None:
            raise Invalid(BAD_ADDRESS)
        base, ref = parsed
    elif current is not None:
        base, ref = current["url"], panel.kiosk_ref or ""
    else:
        raise Invalid("Homeframe no longer has this tablet's address. Give it again.")
    key = (current or {}).get("key", "") if api_key is None else api_key.strip()
    if any(
        p.id != panel.id and p.kind == "kiosk" and (p.kiosk_app, p.kiosk_ref) == ("freekiosk", ref)
        for p in ctx.panels.list()
    ):
        raise Conflict("Another screen on the Screens page already uses that address.")

    status = await FreeKioskRestAdapter({"url": base, "key": key}).status()
    if not status.online:
        raise Invalid(status.reason or "FreeKiosk did not answer at that address.")

    ctx.secrets.set(remote_key(panel.id), rest_record(base, key))
    moved = ref != panel.kiosk_ref
    if moved:
        panel = ctx.panels.update(panel.id, {"kiosk_ref": ref})
    ctx.audit.record(
        actor=actor, action="panel.kiosk.rest", target=panel.id, request=request,
        detail={"app": panel.kiosk_app, "address_changed": moved,
                "key_changed": key != (current or {}).get("key", "")},
    )
    try:
        await ctx.kiosks.point(panel)
    except KioskError as exc:
        return panel, str(exc)
    return panel, None
