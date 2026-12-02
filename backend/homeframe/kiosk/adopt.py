"""Adopting a screen that already runs a kiosk app: find it, test it, add it.

- **Found.** FreeKiosk, TouchKio and WallPanel on the house's broker, from
  their own retained topics (kiosk/mqtt.py); Panel Assistant panels, from
  the entities its integration put in Home Assistant. Screens already
  adopted are left out. Fully Kiosk tablets are found by the network sweep
  (provision/sweep.py, its port 2323), as before.
- **Test.** Ask the app for its status with what the admin typed, saving
  nothing.
- **Add.** An ordinary screen record (room, board, screen schedule) of kind
  `kiosk`, its token issued, its kiosk URL (`/panel?token=…`) kept in the
  encrypted store and sent to the app, which opens it and is paired by it:
  nothing to type on the screen. An app that is off right now is sent it when
  it answers.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from homeframe.core.errors import Conflict, Invalid
from homeframe.core.screensavers import apply_to_walls
from homeframe.kiosk import apps
from homeframe.kiosk.adapter import KioskAdapter, KioskError, KioskStatus
from homeframe.models.panel import Panel, ScreenPolicy
from homeframe.panels.auth import kiosk_url

if TYPE_CHECKING:
    from homeframe.core.context import AppContext


def build_adapter(ctx: AppContext, app_id: str, ref: str) -> KioskAdapter | None:
    """The adapter for an app and its reference (topic root or HA device id)."""
    if app_id == "panel_assistant":
        from homeframe.kiosk.panel_assistant import PanelAssistantAdapter

        return PanelAssistantAdapter(ctx.kiosk_ha, ref)
    from homeframe.kiosk.mqtt import adapter_for

    return adapter_for(app_id, ctx.kiosk_mqtt, ref)


def adapter_for_panel(ctx: AppContext, panel: Panel) -> KioskAdapter | None:
    if panel.kind != "kiosk" or not panel.kiosk_app or not panel.kiosk_ref:
        return None
    return build_adapter(ctx, panel.kiosk_app, panel.kiosk_ref)


def check_ref(app_id: str, ref: str) -> str:
    """The reference as stored, or Invalid in the admin's words."""
    app = apps.get(app_id)
    if app is None or app_id not in apps.ADOPTED:
        raise Invalid("Choose one of the screen apps Homeframe can adopt.")
    ref = ref.strip().strip("/")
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


async def test(ctx: AppContext, app_id: str, ref: str) -> dict[str, Any]:
    """Never raises: always a message, like Fully's and Frigate's tests."""
    try:
        ref = check_ref(app_id, ref)
    except Invalid as exc:
        return {"ok": False, "error": str(exc)}
    adapter = build_adapter(ctx, app_id, ref)
    if adapter is None:
        return {"ok": False, "error": "Homeframe cannot reach that app."}
    if apps.APPS[app_id].transport == "mqtt":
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
) -> tuple[Panel, str, str, str | None]:
    """Make the screen record and point the app at it.

    Returns the panel, its token, its kiosk URL, and why the app could not be
    pointed at it yet (None when it was, or when the app cannot be: Panel
    Assistant shows Home Assistant dashboards only).
    """
    from homeframe.api.dashboards import require_window_board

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
    ctx.kiosks.watch(panel)

    device_error: str | None = None
    if "set_url" in apps.APPS[app_id].can:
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
