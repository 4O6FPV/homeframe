"""The basic face's three routes (panels/basic_face.py, docs/BASIC-FACE.md, #77).

  GET  /basic            the page (homeframe/pages/basic.*), for a paired screen
  GET  /api/basic/face   its model, asked again every 20 seconds
  POST /api/basic/tile   {key, on, pin?}: a tap on one of the page's own tiles
  POST /api/basic/scene  {key, pin?}: a tap on one of the page's own scenes

`pin` is what was typed on the page's pad for a tile or a scene the board
guards: checked by the server against the stored hash, never kept or logged.

All of them are the screen's own: its device token (the pairing's cookie), or
its Home Screen icon's own key (panels/home_link.py: the icon's first opening
spends the pass in its address for that key, a cookie of the icon's browser),
and nothing of another screen. The board editor, a person's session and a guest
have the full screens; without a screen's token the page is the one that says
what an old browser can do (pages/unsupported.html).

Who is sent here is decided in the browser, by what it can do, as #63's check
was (pages/wall-boot.js, pages/pair.js): a browser that runs the boards never
asks for any of this.
"""

from __future__ import annotations

import html
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from homeframe.api.pages import page_html
from homeframe.api.panels import authenticate_panel_async
from homeframe.api.runtime import _set_csrf_cookie, _set_panel_cookies
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.auth.deps import get_context, require_csrf
from homeframe.auth.ingress import ingress_path
from homeframe.auth.router import secure_cookies
from homeframe.core.context import AppContext
from homeframe.core.languages import direction
from homeframe.core.locale import house_locale
from homeframe.core.logging import get_logger
from homeframe.eink.words import word
from homeframe.models.panel import Panel
from homeframe.panels import home_link
from homeframe.panels.basic_face import build, faces_of

log = get_logger(__name__)

router = APIRouter(tags=["basic"])


class TileTap(BaseModel):
    #: The tile's key on the screen's board (core/arrange.py `tile_keys`), as
    #: the model gave it. Never an entity: the server decides what it reaches.
    key: str = Field(min_length=1, max_length=200)
    on: bool
    pin: str | None = Field(default=None, max_length=12)


class SceneTap(BaseModel):
    #: The scene's key as the model gave it. The server decides what it reaches.
    key: str = Field(min_length=1, max_length=270)
    pin: str | None = Field(default=None, max_length=12)


def _no_store(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    return response


def _inline(model: dict | None) -> str:
    """JSON safe inside a `<script>` block: no `<`, `>` or `&` as themselves."""
    text = json.dumps(model, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _private(response: Response) -> Response:
    """For the page, whose address may carry the Home Screen pass: never kept,
    and its address is told to nobody. No `Referer` goes with anything the page
    asks for or leads to, this server's own routes included (a reverse proxy
    that logs referrers would otherwise hold the pass once per request)."""
    response.headers["Referrer-Policy"] = "no-referrer"
    return _no_store(response)


async def _screen(request: Request, ctx: AppContext) -> tuple[Panel | None, str | None]:
    """The screen asking, and how: by its key (`token`: Safari, paired), or by
    its Home Screen icon's key in the cookie the icon was given (`icon`). A pass
    opens nothing here: only the page spends one (`basic_page`)."""
    panel = await authenticate_panel_async(request, ctx)
    if panel is not None:
        return panel, "token"
    panel = home_link.panel_for_key(ctx, request.cookies.get(home_link.COOKIE))
    if panel is not None:
        home_link.seen(ctx, panel)
        return panel, "icon"
    return None, None


def _icon_cookie(response: Response, request: Request, ctx: AppContext, key: str) -> None:
    """The icon's key, for every request of the icon's own browser from now on."""
    response.set_cookie(
        home_link.COOKIE,
        key,
        max_age=10 * 365 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(request, ctx.settings),
        path="/",
    )


def _page_address(request: Request, prefix: str) -> str:
    keep = request.query_params.get("keep") == "1"
    return f"{prefix}/basic" + ("?keep=1" if keep else "")


@router.get("/basic", response_class=HTMLResponse, include_in_schema=False)
async def basic_page(request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    panel, via = await _screen(request, ctx)
    prefix = ingress_path(request.scope)
    presented = request.query_params.get(home_link.QUERY)
    if panel is None:
        # A browser with neither key: a Home Screen icon opened for the first
        # time. Its pass is spent here, once, for a key of the icon's own; the
        # same pass opens nothing after this (panels/home_link.py). An icon
        # made before #271 still holds its pass in the old cookie as well.
        for one in (presented, request.cookies.get(home_link.COOKIE)):
            redeemed = home_link.redeem(ctx, one)
            if redeemed is None:
                continue
            # The pass leaves the page's address, as a key does (below).
            response = RedirectResponse(_page_address(request, prefix), status.HTTP_303_SEE_OTHER)
            _icon_cookie(response, request, ctx, redeemed[1])
            return _private(response)
    if panel is None and presented:
        # A Home Screen icon whose pass was spent, forgotten, or whose screen
        # was deleted or paired again: the page that pairs it, not the one
        # about old browsers.
        return _private(RedirectResponse(f"{prefix}/pair", status.HTTP_303_SEE_OTHER))
    if panel is None:
        # Not a paired screen (a person's old phone, a stranger): the page that
        # says what an old browser can do, and where a screen is paired.
        return _no_store(
            RedirectResponse(f"{prefix}/pages/unsupported.html", status.HTTP_303_SEE_OTHER)
        )
    query_token = request.query_params.get("token")
    if query_token:
        # As the boards do (api/runtime.py): the key moves from the address to
        # the cookie, and only the key that worked is kept.
        response = RedirectResponse(f"{prefix}/basic", status.HTTP_303_SEE_OTHER)
        winner = ctx.panels.authenticate(query_token, allow_legacy=True)
        if winner is not None and winner.id == panel.id:
            _set_panel_cookies(response, request, ctx, query_token)
        return _private(response)

    locale = house_locale(ctx.appearance.get(), screen=panel.locale)
    # Safari's page puts this in its own address (basic.js), so "Add to Home
    # Screen" makes an icon that pairs itself the first time it is opened. The
    # icon's own page needs none: it has its key.
    home_pass = (home_link.make(ctx, panel) or "") if via == "token" else ""
    try:
        model = await faces_of(ctx).model(panel)
    except Exception:  # noqa: BLE001 - the page asks again by itself
        log.exception("basic_face_model_failed", panel_id=panel.id)
        model = None
    body = (
        page_html("basic.html")
        .replace("__LANG__", html.escape(locale, quote=True))
        .replace("__DIR__", direction(locale))
        .replace("__PREFIX__", html.escape(prefix, quote=True))
        .replace("__CSRF_COOKIE__", CSRF_COOKIE_NAME)
        .replace("__CSRF_HEADER__", CSRF_HEADER_NAME)
        .replace("__BUILD__", build())
        .replace("__TITLE__", html.escape(word(locale, "basic_title")))
        .replace("__HOME__", html.escape(home_pass, quote=True))
        # Last: a board's own words must never be read as a placeholder.
        .replace("__MODEL__", _inline(model))
    )
    response = HTMLResponse(body)
    _set_csrf_cookie(response, request, ctx)
    return _private(response)


@router.get("/api/basic/face", include_in_schema=False)
async def basic_face(request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    panel, via = await _screen(request, ctx)
    paired: str | None = None
    if panel is None:
        # An icon made before #271 whose page was open across the update: its
        # cookie holds the pass itself. Spent here once, as the page would.
        redeemed = home_link.redeem(ctx, request.cookies.get(home_link.COOKIE))
        if redeemed is not None:
            panel, paired = redeemed
    if panel is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A valid device token is required")
    model = await faces_of(ctx).model(panel)
    if via == "token" and isinstance(model, dict):
        # Safari's page keeps the current pass in its address (basic.js): once
        # an icon has spent the one it showed, the next is there within a poll.
        model = {**model, "home": home_link.make(ctx, panel) or ""}
    response = _no_store(JSONResponse(model))
    if paired is not None:
        _icon_cookie(response, request, ctx, paired)
    return response


@router.post("/api/basic/tile", include_in_schema=False)
async def basic_tile(
    body: TileTap,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _csrf: None = Depends(require_csrf),
) -> Response:
    panel, _via = await _screen(request, ctx)
    if panel is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A valid device token is required")
    return _no_store(JSONResponse(await faces_of(ctx).switch(panel, body.key, body.on, body.pin)))


@router.post("/api/basic/scene", include_in_schema=False)
async def basic_scene(
    body: SceneTap,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _csrf: None = Depends(require_csrf),
) -> Response:
    panel, _via = await _screen(request, ctx)
    if panel is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A valid device token is required")
    return _no_store(JSONResponse(await faces_of(ctx).run_scene(panel, body.key, body.pin)))
