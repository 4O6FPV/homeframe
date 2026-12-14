"""Adopting screens that already run a kiosk app (#51, #84, kiosk/adopt.py).

The admin's "Add a kiosk app": the apps and what each can do, what was found
on the broker and in Home Assistant, a test that saves nothing, and the
adoption itself. Fully Kiosk tablets keep their own endpoints
(api/panels.py, `/panels/fully`).
"""

from __future__ import annotations

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.screen_url import screen_base
from homeframe.kiosk import adopt, apps, freekiosk_find
from homeframe.models.panel import ID_PATTERN, ScreenPolicy

router = APIRouter(prefix="/api", tags=["panels"])

AdoptedApp = str


class KioskTestRequest(BaseModel):
    app: AdoptedApp = Field(
        pattern=r"^(freekiosk|kiosk_satellite|panel_assistant|touchkio|wallpanel)$"
    )
    # A topic root (`freekiosk/lobby`) or the id alone, or a Home Assistant
    # device id. Checked by kiosk/adopt.py `check_ref`.
    ref: str = Field(default="", max_length=200)
    # Kiosk Satellite only: its remote admin password, used once to log in
    # (the token is what is kept), and its address when Home Assistant does
    # not say it. Never stored, logged or echoed.
    password: str | None = Field(default=None, max_length=256)
    address: str | None = Field(default=None, max_length=256)


    # FreeKiosk only: reach it through its REST API at `address` (then `ref` is
    # not used) with its API key, kept encrypted, never echoed or logged.
    transport: str = Field(default="mqtt", pattern=r"^(mqtt|rest)$")
    api_key: str | None = Field(default=None, max_length=256)


class KioskRemoteRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    address: str | None = Field(default=None, max_length=256)


class KioskRestRequest(BaseModel):
    # Blank or absent: keep the address in use.
    address: str | None = Field(default=None, max_length=256)
    # Absent: keep the key. Empty: the tablet has no key now. Never echoed or logged.
    api_key: str | None = Field(default=None, max_length=256)


class AdoptKioskRequest(KioskTestRequest):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    room_id: str | None = Field(default=None, max_length=64)
    dashboard_id: str | None = Field(default=None, max_length=64)
    screen: ScreenPolicy = Field(default_factory=ScreenPolicy)


@router.get("/panels/kiosk/apps")
def kiosk_apps(_admin: User = Depends(require_admin)) -> dict:
    """Every app Homeframe can adopt, and what each can and cannot do."""
    return {"apps": apps.catalog()}


@router.get("/panels/kiosk/found")
def kiosk_found(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Kiosk apps heard on the broker or seen in Home Assistant, not yet adopted."""
    return adopt.found(ctx)


class FreeKioskLookRequest(BaseModel):
    # FreeKiosk's REST port, as set in its Advanced settings (8080 unless changed).
    port: int = Field(default=freekiosk_find.PORT, ge=1024, le=65535)


@router.post("/panels/kiosk/freekiosk/look")
async def freekiosk_look(
    body: FreeKioskLookRequest,
    _admin: User = Depends(require_admin),
) -> dict:
    """FreeKiosk tablets on the server's own networks (kiosk/freekiosk_find.py), when asked."""
    try:
        return await to_thread.run_sync(lambda: freekiosk_find.look(port=body.port))
    except freekiosk_find.TooSoon as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Looked just now; try again in a minute."
        ) from exc


@router.post("/panels/kiosk/test")
async def kiosk_test(
    body: KioskTestRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Ask the app how its screen is, saving nothing. Never an error status."""
    return await adopt.test(
        ctx, body.app, body.ref, password=body.password or None, address=body.address,
        rest=body.transport == "rest", api_key=body.api_key,
    )


@router.post("/panels/kiosk", status_code=status.HTTP_201_CREATED)
async def kiosk_adopt(
    body: AdoptKioskRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Add the screen, and point its app at the screen's own page."""
    panel, token, kiosk_url, device_error = await adopt.adopt(
        ctx,
        panel_id=body.id,
        name=body.name,
        app_id=body.app,
        ref=body.ref,
        room_id=body.room_id,
        dashboard_id=body.dashboard_id,
        screen=body.screen,
        base_url=screen_base(request, ctx),
        actor=admin.id,
        request=request,
        password=body.password or None,
        address=body.address,
        rest=body.transport == "rest",
        api_key=body.api_key,
    )
    from homeframe.core import starter

    made = (
        await starter.ensure_for_panel(ctx, panel.id, admin=admin, request=request)
        if body.room_id
        else None
    )
    app = apps.APPS[body.app]
    adapter = adopt.adapter_for_panel(ctx, panel)
    sets_page = adapter is not None and adapter.can("set_url")
    if "set_url" not in app.can:
        note = (
            f"{app.name} keeps showing Home Assistant. Homeframe manages its screen; "
            "switch it to the Homeframe app to show a board."
        )
    elif not sets_page:
        note = (
            f"{app.name} runs this screen's schedule from Homeframe now. To show its "
            f"board, add the address below in {app.name} as a custom page and pick it "
            "as the default dashboard, or give its remote admin password on the "
            "screen's page."
        )
        if device_error:
            note = f"{device_error} {note}"
    elif device_error is None:
        note = f"{app.name} has been sent this screen's page, which pairs it."
    else:
        note = (
            f"{app.name} could not be sent its page yet; Homeframe sends it again "
            "when the app answers."
        )
    return {
        **({"starter": made} if made else {}),
        "panel": panel.public(),
        "token": token,
        "kiosk_url": kiosk_url,
        "device_configured": device_error is None and sets_page,
        "device_error": device_error,
        "note": note,
    }


@router.post("/panels/{panel_id}/kiosk/remote")
async def kiosk_remote(
    panel_id: str,
    body: KioskRemoteRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Give a Kiosk Satellite screen its remote admin, and send it its page.

    The password logs in once; the token it gives is kept, encrypted.
    """
    from homeframe.panels import registry

    panel = registry.get(ctx, panel_id)
    device_error = await adopt.set_remote(
        ctx, panel, password=body.password, address=body.address,
        actor=admin.id, request=request,
    )
    return {
        "ok": True,
        "device_configured": device_error is None,
        "device_error": device_error,
        "note": (
            "Kiosk Satellite has been sent this screen's page."
            if device_error is None
            else f"{device_error} Homeframe sends the page again when it answers."
        ),
    }


@router.post("/panels/{panel_id}/kiosk/rest")
async def kiosk_rest(
    panel_id: str,
    body: KioskRestRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Change an adopted FreeKiosk's REST address or API key (#263).

    The tablet is asked with the new pair first; nothing is saved unless it
    answers (422 with FreeKiosk's reason otherwise). The key is never returned.
    """
    from homeframe.panels import registry

    panel = registry.get(ctx, panel_id)
    panel, device_error = await adopt.set_rest(
        ctx, panel, address=body.address, api_key=body.api_key,
        actor=admin.id, request=request,
    )
    return {
        "ok": True,
        "panel": panel.public(),
        "device_configured": device_error is None,
        "device_error": device_error,
        "note": (
            "FreeKiosk answered and has been sent this screen's page."
            if device_error is None
            else f"Saved. {device_error} Homeframe sends the page again when it answers."
        ),
    }
