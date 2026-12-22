"""`/send`: "Send to a screen", for any phone's browser, no app needed.

A YouTube or YouTube Music link (pasted, or shared from Android's share sheet:
the manifest's `share_target`, pages/manifest.json), or words to search for,
then where: a wall screen that plays YouTube, or the house's speakers through
music mode where Music Assistant has YouTube Music. The page is the runtime's
own bundle (frontend/src/pages/send/), so it speaks the screens' words and
calls the same routes they do: `/api/media/youtube/*` for a screen (the
profile's `media` rule), music mode's start and play for the speakers (its
music levels, a Kid's hours, a guest's "queue only"), all enforced by the
server as for anything else (permissions/http.py).

Who may open it is who may open a board on a phone: a signed-in person, or a
screen by its device token. Anybody else is sent to sign in and brought back
with what they shared.
"""

from __future__ import annotations

import json
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from homeframe.api.panels import _authenticate_panel
from homeframe.api.runtime import (
    CONFIG_PLACEHOLDER,
    _set_csrf_cookie,
    _set_panel_cookies,
    build_id,
    root_assets,
    runtime_available,
)
from homeframe.auth.deps import current_user, get_context
from homeframe.auth.ingress import ingress_path
from homeframe.auth.users import User
from homeframe.core.context import AppContext

router = APIRouter(tags=["send"], include_in_schema=False)

#: What a share brings (the manifest's `share_target.params`), kept to these.
_SHARED = ("title", "text", "url")


@router.get("/send", response_class=HTMLResponse, response_model=None)
def send_page(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> Response:
    panel = _authenticate_panel(request, ctx)
    if panel is None and user is None:
        shared = {k: request.query_params[k][:2000] for k in _SHARED if request.query_params.get(k)}
        back = "/send" + (f"?{urlencode(shared)}" if shared else "")
        return RedirectResponse(f"/login?next={quote(back, safe='')}", status_code=307)
    token = request.query_params.get("token")
    if panel is not None and token:
        # The phone app opens this with its device token in the address (as
        # `/panel`): moved into a cookie, and the address given back without it.
        shared = {k: request.query_params[k][:2000] for k in _SHARED if request.query_params.get(k)}
        response = RedirectResponse("/send" + (f"?{urlencode(shared)}" if shared else ""),
                                    status_code=status.HTTP_303_SEE_OTHER)
        response.headers["Cache-Control"] = "no-store"
        winner = ctx.panels.authenticate(token, allow_legacy=True)
        if winner is not None and winner.id == panel.id:
            _set_panel_cookies(response, request, ctx, token)
        return response
    if not runtime_available(ctx.settings):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Runtime bundle is not built")
    page = (ctx.settings.resolved_runtime_dir / "index.html").read_text(encoding="utf-8")
    config = {"surface": "send", "panel_id": panel.id if panel else None,
              "build": build_id(ctx.settings)}
    blob = f'<script type="application/json" id="hd-config">{json.dumps(config)}</script>\n    '
    page = page.replace(CONFIG_PLACEHOLDER, blob + CONFIG_PLACEHOLDER, 1)
    page = root_assets(page, ingress_path(request.scope))
    # Its own manifest (pages/send-manifest.json): installed from here, it is
    # the app Android's share sheet offers, and the boards' manifest (and
    # what a screen's Home Screen icon does) stays as it was.
    page = page.replace("/pages/manifest.json", "/pages/send-manifest.json", 1)
    page = page.replace("<title>Dashboard</title>", "<title>Send to a screen</title>", 1)
    response = HTMLResponse(page, headers={"Cache-Control": "no-store"})
    _set_csrf_cookie(response, request, ctx)
    return response
