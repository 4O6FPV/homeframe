"""Pairing a screen by code (panels/pairing.py) — the device's three calls and the admin's two.

The device, unauthenticated (it has nothing yet):

  GET  /pair               the page a browser shows the code on (homeframe/pages/pair.*)
  POST /api/pair/start     {kind, label?, use?, form?, platform?, invite?}
                           → {pair_id, secret, code, expires_in, invited}
  POST /api/pair/wait      {pair_id, secret} → held up to 25 s;
                           {status: waiting | expired | paired, …}
  POST /api/pair/cancel    {pair_id, secret}

The admin:

  POST /api/pair/invite    → {invite_id, token, expires_in}: the admin's QR code (#108)
  POST /api/pair/lookup    {code} → what is showing it (kind, its own label, its address)
  POST /api/pair/claim     {code, existing? | id, name, room_id, dashboard_id} → who it became

`paired` carries the key exactly once. A browser gets it as the panel cookie,
set on that response, and is sent to `/panel` — the key is never in the
page, the address bar or a response body it can see. An app (`agent`,
`tablet`, `tv`) gets it in the body of its own wait, which only the holder of
the start's secret can make. The secret and the key travel in POST bodies,
never in a URL, so neither reaches an access log. docs/ADD-A-SCREEN.md says
what each app sends.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from homeframe.api.pages import said_for_house
from homeframe.api.panels import PANEL_TOKEN_COOKIE
from homeframe.auth.csrf import CSRF_COOKIE_NAME, generate_token
from homeframe.auth.deps import _client_ip, get_context, require_admin
from homeframe.auth.router import secure_cookies
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.discovery import discovery_secret
from homeframe.core.errors import Conflict
from homeframe.core.logging import get_logger
from homeframe.models.panel import ID_PATTERN, USER_REF, ScreenPolicy
from homeframe.panels import registry, setupkey
from homeframe.panels.pairing import PairingError, Pending, shown
from homeframe.provision.updatekey import public_pem
from homeframe.rules.presence import classify_network

log = get_logger(__name__)

router = APIRouter(tags=["pairing"])


class SetupOffer(BaseModel):
    """A screen from an image: its setup key's nonce and commitment (hex)."""

    nonce: str = Field(min_length=32, max_length=32)
    commit: str = Field(min_length=64, max_length=64)
    #: The address the screen dialed to reach this server.
    url: str = Field(min_length=1, max_length=200)
    #: The screen's own IPv4 address on its route to `url` ("" when unknown).
    src: str = Field(default="", max_length=15)


class StartRequest(BaseModel):
    kind: str = Field(default="browser", max_length=16)
    # What the device calls itself ("Chrome on Linux", "SM-T220"); shown to
    # the admin beside the code, as the device's own words.
    label: str | None = Field(default=None, max_length=200)
    setup: SetupOffer | None = None
    #: The Homeframe app: what it was chosen for on its first screen, "room"
    #: or "personal" (#90). A hint for the admin; the claim decides.
    use: str | None = Field(default=None, max_length=16)
    #: The Homeframe app: "phone" or "tablet", for the name the admin suggests.
    form: str | None = Field(default=None, max_length=16)
    #: The Homeframe app: "android" or "ios" (the iPhone and iPad app). None is Android,
    #: as every app before said nothing; a word we do not know is ignored.
    platform: str | None = Field(default=None, max_length=16)
    #: The token from the admin's QR code (#108), when the app scanned it.
    invite: str | None = Field(default=None, max_length=64)


class DeviceRequest(BaseModel):
    pair_id: str = Field(min_length=1, max_length=64)
    secret: str = Field(min_length=1, max_length=128)
    #: A Pi: whether its kiosk is showing the code (adopt.py).
    shown: bool | None = None
    #: A Pi whose browser has the code and whose screen still cannot show it:
    #: why, as the agent's short reason (onscreen.py, #189).
    why_not: str | None = Field(default=None, max_length=64)


class LookupRequest(BaseModel):
    code: str = Field(min_length=1, max_length=16)


class ClaimRequest(BaseModel):
    code: str = Field(min_length=1, max_length=16)
    # An existing screen (or TV) this device replaces: it gets a new key and
    # whatever showed it before stops.
    existing: str | None = Field(default=None, pattern=ID_PATTERN)
    # Or a new one.
    id: str | None = Field(default=None, pattern=ID_PATTERN)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    room_id: str | None = Field(default=None, max_length=64)
    dashboard_id: str | None = Field(default=None, max_length=64)
    #: Make it a Frame: photos full screen, nothing to touch (core/frames.py).
    #: Not for a TV, which has its own screensaver.
    frame: bool = False
    #: What a screen from an image shows under its code (panels/setupkey.py).
    setup_key: str | None = Field(default=None, max_length=16)
    #: The admin saw that the screen reached this server through another
    #: address (lookup's `relayed`) and says it is theirs.
    confirm_address: bool = False
    #: The Homeframe app only (#90): a screen for a room, or someone's own
    #: app. "personal" needs `user_id`, the account it belongs to, and has no
    #: room or board of its own: it shows its person's (panels/personal.py).
    use: Literal["room", "personal"] | None = None
    user_id: str | None = Field(default=None, pattern=USER_REF)


def _refuse(exc: PairingError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status_code=exc.status, detail=str(exc), headers=headers)


def _no_store(response: Any) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return response


# --- the device ------------------------------------------------------------------


@router.get("/pair", response_class=HTMLResponse, include_in_schema=False)
def pair_page(ctx: AppContext = Depends(get_context)) -> HTMLResponse:
    """The page a new screen opens, in the house's language. Holds nothing:
    the code arrives by fetch."""
    return _no_store(HTMLResponse(said_for_house("pair.html", ctx)))


@router.post("/api/pair/start")
def start(
    body: StartRequest, request: Request, ctx: AppContext = Depends(get_context)
) -> JSONResponse:
    ip = _client_ip(request)
    # Over the internet nobody is standing at the screen: a code is for the
    # house's own network (Setup → Network's trusted networks, when set). An
    # app that scanned the admin's QR code was in front of the admin's page.
    if classify_network(
        ip, ctx.settings.trusted_local_networks
    ) == "remote" and not ctx.pairing.invited(body.invite):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Pair a screen from the home network.")
    try:
        offer = (
            (body.setup.nonce, body.setup.commit, body.setup.url, body.setup.src)
            if body.setup
            else None
        )
        pending, secret = ctx.pairing.start(
            body.kind, body.label, ip, setup=offer, use=body.use, form=body.form,
            invite=body.invite, platform=body.platform,
        )
    except PairingError as exc:
        raise _refuse(exc) from exc
    answer = {
        "pair_id": pending.id,
        "secret": secret,
        "code": shown(pending.code),
        "expires_in": round(pending.expires - pending.created),
        "invited": pending.invite is not None,
    }
    if pending.setup_commit:
        # A screen from a Homeframe image: what it says it found. Its key
        # comes only with the adoption, tagged with its setup key.
        answer["server_name"] = (request.url.hostname or "")[:63]
    return _no_store(JSONResponse(answer))


@router.post("/api/pair/wait")
async def wait(
    body: DeviceRequest, request: Request, ctx: AppContext = Depends(get_context)
) -> JSONResponse:
    result = await ctx.pairing.wait(
        body.pair_id, body.secret, shown=body.shown, why_not=body.why_not
    )
    if result["status"] != "paired":
        return _no_store(JSONResponse(result))
    if result.get("kind") == "browser":
        # The key goes straight into the cookie the wall's pages read, on this
        # very response; the page only learns where to go.
        token = result.pop("token")
        response = JSONResponse(
            {"status": "paired", "panel_id": result["panel_id"], "next": "/panel"}
        )
        secure = secure_cookies(request, ctx.settings)
        response.set_cookie(
            PANEL_TOKEN_COOKIE, token, max_age=10 * 365 * 24 * 3600, httponly=True,
            samesite="lax", secure=secure, path="/",
        )
        if not request.cookies.get(CSRF_COOKIE_NAME):
            response.set_cookie(
                CSRF_COOKIE_NAME, generate_token(), max_age=10 * 365 * 24 * 3600,
                httponly=False, samesite="lax", secure=secure, path="/",
            )
        return _no_store(response)
    return _no_store(JSONResponse(result))


@router.post("/api/pair/cancel")
def cancel(body: DeviceRequest, ctx: AppContext = Depends(get_context)) -> dict:
    ctx.pairing.cancel(body.pair_id, body.secret)
    return {"ok": True}


# --- the admin -------------------------------------------------------------------


def _who(admin: User, request: Request) -> str:
    return f"{admin.id}:{_client_ip(request)}"


@router.post("/api/pair/invite")
def invite(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> JSONResponse:
    """A one-time invite for the QR code on Add a screen (#108). The page puts
    it after its own address (`<origin>/pair?invite=<token>`); the Homeframe
    app scans that, and the device it starts is marked with `invite_id` in
    the waiting list, so this page can offer it at once."""
    # Not audited: an invite binds nothing; the claim it leads to is.
    made, token = ctx.pairing.invite()
    return _no_store(
        JSONResponse(
            {
                "invite_id": made.id,
                "token": token,
                "expires_in": round(made.expires - ctx.pairing.now()),
            }
        )
    )


@router.post("/api/pair/lookup")
def lookup(
    body: LookupRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """What is showing this code, before anything is bound to it."""
    try:
        pending = ctx.pairing.find(body.code, _who(admin, request))
    except PairingError as exc:
        _audit_failure(ctx, admin, request, exc)
        raise _refuse(exc) from exc
    # `setup_key: true`: a screen from an image, and Adopt asks for its key;
    # `screen_url`: the address it reached this server at, for the admin to see.
    return pending.public(ctx.pairing.now())


@router.post("/api/pair/claim")
async def claim(
    body: ClaimRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Bind the code to a screen and hand the device its key."""
    try:
        pending = ctx.pairing.begin_claim(body.code, _who(admin, request))
    except PairingError as exc:
        _audit_failure(ctx, admin, request, exc)
        raise _refuse(exc) from exc
    derived = None
    if pending.public(0).get("relayed") and not body.confirm_address:
        ctx.pairing.abandon_claim(pending)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This screen reached Homeframe through another address. Check the address, "
            "and confirm it is your Homeframe before adopting it.",
        )
    if pending.setup_commit and pending.setup_nonce:
        # Slow on purpose (scrypt): off the event loop.
        try:
            derived = await asyncio.to_thread(
                setupkey.check,
                body.setup_key,
                pending.setup_nonce,
                pending.setup_commit,
                pending.setup_url or "",
                pending.setup_src or "",
            )
        except BaseException:
            ctx.pairing.abandon_claim(pending)
            raise
        if derived is None:
            exc = ctx.pairing.wrong_setup_key(pending, _who(admin, request))
            ctx.audit.record(
                actor=admin.id,
                action="pair.claim",
                outcome=f"failed {exc.status}",
                detail={"why": "wrong setup key"},
                request=request,
            )
            raise _refuse(exc)
    try:
        if pending.kind == "tv":
            bound, delivery = await _bind_tv(ctx, body, pending)
        else:
            bound, delivery = _bind_panel(ctx, body, pending, admin, request)
        if derived is not None:
            # The screen pins this key only with this tag: proof that whoever
            # adopted it saw its setup key.
            pem = public_pem(ctx.secrets).decode()
            delivery["update_key"] = pem
            delivery["pin_tag"] = setupkey.pin_tag(derived, pem, pending.setup_url or "")
            # The key and the proof the server knows the screen go in plain;
            # the token and the discovery secret only sealed.
            hidden = {
                k: delivery.pop(k)
                for k in ("token", "discovery_secret", "ha_token")
                if k in delivery
            }
            delivery["sealed"] = setupkey.seal(
                derived, json.dumps(hidden).encode(), secrets.token_bytes(16)
            )
    except BaseException:
        # Nothing was bound: the code stays live for another try.
        ctx.pairing.abandon_claim(pending)
        raise
    ctx.pairing.complete(pending, delivery=delivery, bound=bound)
    ctx.audit.record(
        actor=admin.id,
        action="pair.claim",
        target=bound["id"],
        detail={
            "kind": pending.kind,
            "device": pending.label,
            "address": pending.ip,
            "new": bound["new"],
        },
        request=request,
    )
    made = None
    if pending.kind != "tv" and body.frame:
        from homeframe.core import frames

        frames.make(ctx, bound["id"])
        bound["frame"] = True
    elif pending.kind != "tv" and bound.get("new") and not bound.get("personal"):
        # A screen that would show nothing gets its room's starter board, or the
        # house board when it is in no room (core/starter.py).
        from homeframe.core import starter

        made = await starter.ensure_for_panel(
            ctx, bound["id"], admin=admin, request=request, house=True
        )
    return {"ok": True, "kind": pending.kind, **bound, **({"starter": made} if made else {})}


def _audit_failure(ctx: AppContext, admin: User, request: Request, exc: PairingError) -> None:
    ctx.audit.record(
        actor=admin.id,
        action="pair.claim",
        outcome=f"failed {exc.status}",
        detail={"why": "rate limited" if exc.status == 429 else "no such code"},
        request=request,
    )


def _use_for(
    ctx: AppContext, body: ClaimRequest, pending: Pending
) -> dict[str, Any] | None:
    """The app's use as claimed (#90): the fields to set, or None for none said."""
    if body.use is None:
        return None
    if pending.kind != "tablet":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Only the Homeframe app can be someone's own; this is a screen for a room.",
        )
    if body.use == "room":
        return {"use": "room"}
    if not body.user_id or ctx.users.get(body.user_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose whose app this is."
        )
    if body.frame:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Someone's own app cannot be a Frame."
        )
    return {"use": "personal", "user_id": body.user_id}


def _bind_panel(
    ctx: AppContext, body: ClaimRequest, pending: Pending, admin: User, request: Request
) -> tuple[dict[str, Any], dict[str, Any]]:
    use = _use_for(ctx, body, pending)
    personal = bool(use and use["use"] == "personal")
    if body.existing:
        panel = ctx.panels.get(body.existing)
        if panel is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such screen")
        if panel.kind == "fully":
            raise Conflict(
                "That screen is a Fully Kiosk tablet: its address is kept by Fully. "
                "Pair this device as a new screen, or switch the tablet to the Homeframe app."
            )
        if panel.kind == "kiosk":
            # The guided switch from an adopted kiosk app (docs/ADOPT-KIOSKS.md):
            # the Homeframe app, opened on the same screen, takes it over. The
            # record keeps its room, board and schedule and becomes an agent
            # screen; the app's driver lets go and its stored page is shredded.
            ctx.kiosks.remove(panel)
            panel = ctx.panels.update(
                panel.id,
                {"kind": "agent", "kiosk_app": None, "kiosk_ref": None, "kiosk_health": None},
            )
            ctx.audit.record(
                actor=admin.id, action="panel.kiosk.switch", target=panel.id, request=request
            )
        panel, token = ctx.panels.rotate_token(panel.id)
        new = False
    else:
        if not body.id or not body.name:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the new screen an id and a name."
            )
        panel, token = registry.create(
            ctx,
            panel_id=body.id,
            name=body.name,
            # Someone's own app shows its person's board, from no room.
            room_id=None if personal else (body.room_id or None),
            dashboard_id=None if personal else (body.dashboard_id or None),
            performance_tier="auto",
            screen=ScreenPolicy(),
            actor=admin.id,
            request=request,
        )
        new = True
    if pending.kind == "tablet" and panel.android is None:
        # The Homeframe app: known as one from the start, so the admin offers
        # what an app can be before its first report (#90).
        # The iOS app says it is one, so nothing Android-only is offered.
        use = {**(use or {}), "android": {"platform": pending.platform or "android"}}
    if pending.kind == "tablet" and pending.form:
        # A phone or a tablet, as the app said (#108): the admin calls it so.
        use = {**(use or {}), "form": pending.form}
    if use is not None:
        panel = ctx.panels.update(panel.id, use)
    delivery: dict[str, Any] = {"kind": pending.kind, "panel_id": panel.id, "token": token}
    if pending.kind == "tablet":
        # What the app is for now, so it opens the right way at once (#90).
        delivery["use"] = panel.use
    if pending.kind in ("agent", "tablet"):
        # What the installer and the ADB guide hand an app beside its key: the
        # proof it asks of a server it finds on the network (core/discovery.py).
        delivery["discovery_secret"] = discovery_secret(ctx.secrets)
    bound = {"id": panel.id, "name": panel.name, "new": new}
    if personal:
        bound["personal"] = True
    return bound, delivery


async def _bind_tv(
    ctx: AppContext, body: ClaimRequest, pending: Pending
) -> tuple[dict[str, Any], dict[str, Any]]:
    from homeframe.tv import deploy, tvs
    from homeframe.tv import platform as tv_platform

    apple = pending.platform == tv_platform.TVOS

    if body.existing:
        tv = tvs._tv(body.existing)
        token = await deploy.rotate_token(body.existing)
        tv_id, name, room, new = body.existing, tv["name"], tv["room"], False
    else:
        if not body.id or not body.name or not body.room_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the TV an id, a name and its room."
            )
        token = await tvs.create(body.id, body.room_id, body.name)
        tv_id, name, room, new = body.id, body.name, body.room_id, True
    # What the ADB deploy hands the TV app beside its key (tv/adb.py provision): this
    # server's address on the TVs' network, Home Assistant's address and the token
    # for the TV's direct fallback, and the proof a server it finds must give. An
    # empty hub_url means "the address you paired at, on the TV port". A TV whose
    # profile restricts anything gets no Home Assistant token: it goes through the
    # server, where its profile is checked (#113, tv/access.py).
    from homeframe.tv import access as tv_access

    connection = tvs._connection
    ha_token = tv_access.ha_token_for(
        getattr(ctx, "permissions", None), tv_id, connection.ha_token() if connection else "")
    # The Apple TV app only ever reaches Home Assistant through this server
    # (docs/APPLE-TV.md): it is handed neither the address nor a token.
    ha_url = connection.ha_url() if connection else ""
    if apple:
        ha_token, ha_url = "", ""
    # Known before its first hello, and corrected when a TV record is re-paired
    # with the other kind of TV (tv/platform.py).
    tv_platform.note(tv_id, tv_platform.TVOS if apple else tv_platform.ANDROID)
    return (
        {"id": tv_id, "name": name, "new": new},
        {
            "kind": "tv",
            "tv_id": tv_id,
            "room": room,
            "token": token,
            "hub_url": connection.hub_url() if connection else "",
            "ha_url": ha_url,
            "ha_token": ha_token,
            "discovery_secret": discovery_secret(ctx.secrets),
        },
    )
