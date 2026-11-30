"""Serving the panel runtime — FR-SEC-2, NFR-2.

`/dashboards/<id>` is what a kiosk points at. The response is the built runtime
`index.html` with a small config blob injected, not a server-rendered
dashboard: the dashboard itself arrives over the WebSocket, so one cached
bundle serves every panel and a publish does not invalidate it (§7½).

Two things this deliberately does *not* do:

- It does not embed the dashboard JSON. That would make the HTML uncacheable
  and would serve stale layouts from a proxy.
- It does not embed any credential. FR-SEC-3 has no exceptions, and the config
  blob is visible in view-source on every panel.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from homeframe.api.pages import icon_links, page_html
from homeframe.api.panels import PANEL_TOKEN_COOKIE, _authenticate_panel
from homeframe.api.service_worker import service_worker_source
from homeframe.auth.csrf import CSRF_COOKIE_NAME, generate_token
from homeframe.auth.deps import current_user, get_context
from homeframe.auth.ingress import ingress_path
from homeframe.auth.router import secure_cookies
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.settings import Settings, get_settings
from homeframe.packages.staging import staging_of
from homeframe.rules.presence import classify_network, guest_reach, viewer_key

log = get_logger(__name__)

router = APIRouter(tags=["runtime"])

CONFIG_PLACEHOLDER = '<script type="module"'


def build_id(settings: Settings) -> str:
    """A fingerprint of the frontend bundle currently on disk.

    Vite emits hash-named assets, so `index.html` references change exactly when
    the bundle does — which makes a digest of it a build identity that costs
    nothing to compute and cannot drift from what is actually being served.
    `__version__` cannot do this job: it is a constant, and every deploy of the
    same version produces a different bundle.

    The panel compares this across reconnects and reloads itself when it moves.
    Without it a deploy left every wall showing the previous bundle until
    somebody published a dashboard or power-cycled a panel, so a fix could be
    live on the server and absent from the screen for hours. Reported as "make
    sure when we make changes in the backend they apply to the front end".

    Unreadable is not fatal: an empty id disables the check rather than putting
    the panel into a reload loop, which is the worse failure by a distance.
    """
    index = settings.resolved_runtime_dir / "index.html"
    try:
        return hashlib.sha256(index.read_bytes()).hexdigest()[:16]
    except OSError as exc:
        log.warning("build_id_unavailable", error=str(exc))
        return ""


_EMPTY_ICON = re.compile(r'<link rel="?icon"? href="?data:,"?\s*/?>')


def root_assets(html: str, prefix: str = "") -> str:
    """The shell's asset paths, rooted where it is served. The build emits
    them relative (`./assets/…`, vite `base`), so the same bundle works under
    Home Assistant's ingress prefix (auth/ingress.py), which is also named for
    the page's own scripts (frontend/src/core/base.js)."""
    html = html.replace('"./assets/', f'"{prefix}/assets/')
    # The source declares an empty icon so a dev server never asks for
    # /favicon.ico; served, it gets the real one (a phone's home screen uses it).
    html = _EMPTY_ICON.sub(lambda _: icon_links(prefix), html, count=1)
    if prefix:
        html = html.replace("<head>", f'<head><meta name="hf-base" content="{prefix}">', 1)
    return html


def runtime_available(settings: Settings | None = None) -> bool:
    directory = (settings or get_settings()).resolved_runtime_dir
    return (directory / "index.html").is_file()


def mount_runtime_assets(app, settings: Settings) -> None:
    """Mount the hashed asset bundle.

    Filenames carry a content hash, so these are immutable and safe to cache
    hard — which is what keeps a Pi from re-downloading the runtime on every
    boot (§7½ "cached aggressively").
    """
    assets = settings.resolved_runtime_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="runtime-assets")


def _network_side(request: Request, ctx: AppContext):
    """local / remote / None-for-unknown, from the socket's peer address.

    Deliberately `request.client.host` and never a forwarded header: an
    attacker-controlled `X-Forwarded-For` claiming to be the LAN is exactly
    how an anonymous fallback becomes an open door. Behind a reverse proxy
    every request classifies as the proxy's address — configure the CIDRs
    accordingly or not at all.
    """
    host = request.client.host if request.client else None
    return classify_network(host, ctx.settings.trusted_local_networks)


@router.get("/sw.js", include_in_schema=False)
def service_worker(ctx: AppContext = Depends(get_context)) -> Response:
    """The panel's service worker (see `service_worker.py`). Public: it is code,
    holds nothing, and a browser fetches it without credentials. Stamped with
    the build id and never cached, so a deploy is a new worker."""
    return Response(
        service_worker_source(build_id(ctx.settings)),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@router.get("/panel", response_class=HTMLResponse)
def serve_assigned(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> HTMLResponse:
    """Whatever this caller should see right now, decided here rather than there.

    A kiosk URL naming a dashboard puts a decision on the device. Reassigning from
    the admin works while the panel is up — the directive switches the page live —
    but the URL the browser boots to is on disk, so a reboot returns it to whatever
    was written months ago and the admin's change turns out not to have been
    durable. On this house that meant `~/.xinitrc` held `/dashboards/desk`, and the
    only way to change it for good was an SSH session.

    Pointing a kiosk at `/panel` removes the decision from the device entirely:
    the panel says who it is, the server says what it shows. ENDPOINT-CONTRACT.md
    is the rule this follows — an endpoint holds only what it cannot be told.

    Since #75 "who it is" has three rungs, in strict order — the most specific
    identity wins, and each rung is only consulted when the one above is absent:

    1. a **panel device token** — the wall panel's assignment;
    2. a **signed-in user with an entry board** — their personal/mobile board;
    3. an **anonymous request from the trusted LAN** — the guest board, if one
       is configured. Anonymous remote is refused, as everything anonymous
       always was.

    Whatever rung answers, the entry board is then resolved through its own
    `presence_rules` (`PresenceResolver.resolve` documents that precedence).
    A board with no rules resolves to itself, so rung 1 with no rules is
    byte-for-byte the pre-#75 redirect.

    A redirect rather than serving the shell directly, so the address bar and the
    runtime's own config agree about which dashboard is loaded. `303` because the
    result of this GET is somewhere else, and it must not be cached: the answer
    changes when the assignment — or the household — does.
    """
    panel = _authenticate_panel(request, ctx)
    network = _network_side(request, ctx)

    token = None
    if panel is not None:
        # The one rule: its own board, else its room's (rules/presence.py).
        dashboard_id = ctx.presence.choose_for_panel(panel, network=network).board_id
        if not dashboard_id:
            if "text/html" in (request.headers.get("accept") or ""):
                return _no_board_page(ctx, panel.name)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Screen {panel.name!r} has no board: pick one for it, or for its room, "
                    "under Screens in the admin."
                ),
            )
        ctx.presence.note_shown(panel.id, dashboard_id)
        # The token rides along only when it arrived that way — on a first boot,
        # before the cookie exists. Otherwise the cookie carries it and keeping
        # it out of the URL is the whole point of FR-SEC-3.
        token = request.query_params.get("token")
    elif user is not None and user.dashboard_id:
        dashboard_id = ctx.presence.choose_for_user(user, network).board_id
        ctx.presence.note_shown(viewer_key(user.id), dashboard_id)
    elif network == "local" and ctx.access.get().guest_dashboard_id:
        # Rung 3: the coarse signal for a phone that is not signed in.
        dashboard_id = ctx.presence.choose_for_guest(
            ctx.access.get().guest_dashboard_id, network
        ).board_id
    else:
        # Everyone else gets exactly the refusal this route has always given.
        # (A signed-in user with no entry board lands here too, unless the
        # guest rung caught them — being signed in never grants less than
        # being anonymous on the same network.)
        #
        # With one repair for the person, not the machine: `/panel` is the URL
        # a phone bookmarks, and an anonymous *browser* landing here was shown
        # `{"detail": "A panel device token is required"}` as a page — a dead
        # end with no form anywhere on it. Same pattern as `/admin`
        # (admin.py): a browser is sent to the sign-in form and comes back
        # through the signed-in rung; an API client keeps its 401, because an
        # HTML page arriving where JSON was expected is a different bug.
        # Browsers only when there is no identity at all — a signed-in user
        # with no entry board must keep the refusal, or `/login` (which sends
        # signed-in callers straight on to `next`) would bounce them here
        # forever.
        if user is None and "text/html" in (request.headers.get("accept") or ""):
            response = RedirectResponse(url="/login?next=/panel", status_code=307)
            # Never cached: the answer changes the moment they sign in.
            response.headers["Cache-Control"] = "no-store"
            return response
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A panel device token is required",
        )

    target = f"/dashboards/{dashboard_id}"
    # Carried when the cookie is absent *or* is not the token that just worked.
    #
    # The old test was "does a cookie exist", and a stale one made this drop the
    # good token from the redirect — so the dashboard was reached carrying only
    # the cookie that had already failed, and refused. Together with the
    # first-that-exists bug in `_authenticate_panel`, that is how the Living
    # Room tablet ended up stuck on "A panel device token is required" with a
    # perfectly valid token in its own URL.
    if token and request.cookies.get(PANEL_TOKEN_COOKIE) != token:
        target = f"{target}?token={quote(token, safe='')}"

    response = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    # A body a browser only ever sees when following the redirect failed. The desk's
    # Pi booted with its Wi-Fi still settling (2026-11-02): the 303 arrived, the
    # follow-up never left, and Chromium sat on the empty redirect document at
    # /panel — a white screen the agent's homing (blank tab, error page) did not
    # recognise. This page asks again in five seconds, so the screen heals itself.
    response.body = _REDIRECT_FALLBACK.format(target=html.escape(target, quote=True)).encode()
    response.headers["Content-Length"] = str(len(response.body))
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    return response


_REDIRECT_FALLBACK = (
    '<!doctype html><meta charset="utf-8"><title>Homeframe</title>'
    '<meta http-equiv="refresh" content="5;url={target}">'
    '<body style="background:#000"></body>'
)


@router.get("/dashboards/{dashboard_id}", response_class=HTMLResponse)
def serve_runtime(
    dashboard_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> HTMLResponse:
    """Serve the runtime shell for a panel.

    FR-SEC-2: "Hitting `/dashboards/kitchen` without a token/session is denied;
    tokens are per-panel and revocable."

    Two accepted identities. A provisioned panel presents its device token —
    normally in the kiosk URL on first load, after which the runtime holds it in
    a cookie. A session also works — the operator needs to open a dashboard in
    a normal browser to check it, and a signed-in viewer's phone is the same
    shape (#75).

    Plus one narrow anonymous case: a request from the trusted LAN may load the
    configured guest board (and that board's own rule targets, nothing else) —
    the serve half of `/panel`'s rung 3. With no guest board configured this
    path does not exist, which is the pre-#75 behaviour.
    """
    panel = _authenticate_panel(request, ctx)
    if panel is None and user is None:
        allowed_anonymous = _network_side(request, ctx) == "local" and dashboard_id in (
            guest_reach(ctx.access, ctx.dashboards)
        )
        if not allowed_anonymous:
            if "text/html" in (request.headers.get("accept") or ""):
                return _signed_out_page(request, dashboard_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="A panel device token or admin session is required",
            )

    if not runtime_available(ctx.settings):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Runtime bundle is not built. Run `npm run build` in frontend/.",
        )

    # The board editor's frame loads `?draft=1` (frontend runtime/preview-pins.js):
    # an admin's session, never a panel, may open a board that has only a draft.
    draft = (
        request.query_params.get("draft") == "1"
        and panel is None
        and user is not None
        and user.role == "admin"
        and (
            ctx.dashboards.get_draft(dashboard_id) is not None
            # An import's preview (packages/staging.py): never stored, never a screen's.
            or staging_of(ctx).preview_board(dashboard_id) is not None
        )
    )
    # Existence is checked here so a mistyped URL is a 404 rather than an empty
    # dashboard that looks broken.
    published = ctx.dashboards.get_published(dashboard_id)
    if not draft and published is None:
        if "text/html" in (request.headers.get("accept") or ""):
            return _missing_board_page()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No published dashboard {dashboard_id!r}",
        )

    # A token in the URL is moved into a cookie and the URL is *replaced*: a
    # kiosk URL containing a credential ends up in history, in screenshots, in
    # the agent's journal and in any error page the browser renders, and the
    # runtime's own `hello` would otherwise leave the page sitting on it for
    # the life of the session. `303` so the browser re-requests the bare path
    # with the cookie it was just handed (security-7). Only the token that
    # actually authenticated is minted: a stale URL token beside a working
    # cookie must not overwrite the cookie with the dead one.
    query_token = request.query_params.get("token")
    if panel is not None and query_token and published is not None:
        # The stored board's own id, not the one in the request: the place this
        # sends the browser is always one of this server's boards.
        response = RedirectResponse(
            f"/dashboards/{quote(published.id, safe='')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
        response.headers["Cache-Control"] = "no-store"
        winner = ctx.panels.authenticate(query_token, allow_legacy=True)
        if winner is not None and winner.id == panel.id:
            _set_panel_cookies(response, request, ctx, query_token)
        return response

    html = (ctx.settings.resolved_runtime_dir / "index.html").read_text(encoding="utf-8")
    config = {
        # Hosts the iframe widget may embed (FR-SEC-6 allowlist). Server-owned,
        # so a dashboard author cannot widen it by editing dashboard JSON.
        "allowed_embed_hosts": ctx.settings.allowed_embed_hosts_list,
        # The panel learns its own identity so it can heartbeat and so a
        # reactive directive can be addressed to it (FR-P-6, FR-R-1).
        "panel_id": panel.id if panel else None,
        # The bundle this shell loads, so a page on a shell the service worker
        # kept (a slow network just after a deploy) learns from its first hello
        # that it is behind, rather than adopting the server's build as its own.
        "build": build_id(ctx.settings),
        # The features the house switched off (homeframe/features/gates.py):
        # their tiles are not drawn (frontend/src/core/features.js).
        "features_off": _features_off(request, ctx),
    }
    blob = (
        f'<script type="application/json" id="hd-config">'
        f"{json.dumps(config)}</script>\n    "
    )
    html = html.replace(CONFIG_PLACEHOLDER, blob + CONFIG_PLACEHOLDER, 1)
    # The board's last photo as the page's own ground, before the stylesheet
    # or a line of the app has run: a reload (every update, every reconnect)
    # painted a blank theme screen, then the board without its photo, then
    # the photo (recorded on the kitchen Pi). runtime/backgrounds.js keeps the
    # key; only our own wallpaper URLs are ever honoured.
    # A file from this origin (homeframe/pages/wall-boot.js), stamped with the build
    # so a deploy is never served a stale copy; the service worker keeps it for
    # a cold boot without the server.
    prefix = ingress_path(request.scope)
    boot_src = f"{prefix}/pages/wall-boot.js?v={build_id(ctx.settings)}"
    boot = f'<script src="{boot_src}"></script>\n  </head>'
    html = html.replace("</head>", boot, 1)
    html = root_assets(html, prefix)

    response = HTMLResponse(html)
    # The shell embeds per-install config and sits behind auth, so it must not
    # be cached by an intermediary. The hashed assets it references are.
    response.headers["Cache-Control"] = "no-store"

    if panel is not None:
        _set_csrf_cookie(response, request, ctx)
    return response


# A screen whose device token was refused: a page that says so and looks
# again every minute (a token put back in the admin works without anyone at
# the screen), dark, never the JSON refusal.
_SIGNED_OUT_HTML = (
    "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<meta http-equiv=\"refresh\" content=\"60\"><title>Not signed in</title>"
    "<style>html,body{margin:0;height:100%;background:#0b0f14;color:#c9d1d9;"
    "font:20px/1.5 system-ui,sans-serif;display:grid;place-items:center;text-align:center}"
    "p{max-width:32em;padding:0 1em}small{color:#8b949e}</style></head>"
    "<body><p>This screen is not signed in to Homeframe.<br>"
    "<small>Add it again in Homeframe's admin (Screens). It looks again every minute.</small></p>"
    "</body></html>"
)


_MISSING_BOARD_HTML = (
    "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<meta http-equiv=\"refresh\" content=\"60\"><title>Board not published</title>"
    "<style>html,body{margin:0;height:100%;background:#0b0f14;color:#c9d1d9;"
    "font:20px/1.5 system-ui,sans-serif;display:grid;place-items:center;text-align:center}"
    "p{max-width:32em;padding:0 1em}small{color:#8b949e}</style></head>"
    "<body><p>This board isn't published.<br>"
    "<small>Publish it in Homeframe's admin. This screen looks again every minute.</small></p>"
    "</body></html>"
)


def _missing_board_page() -> Response:
    """What a browser gets at a board that is not published (unpublished in the
    admin, or a mistyped address): a plain dark page that looks again every
    minute, so a wall or a tablet comes back by itself once it is published.
    It was the JSON refusal, white on a tablet's screen, for good (UI sign-off)."""
    response = HTMLResponse(_MISSING_BOARD_HTML, status_code=status.HTTP_404_NOT_FOUND)
    response.headers["Cache-Control"] = "no-store"
    return response


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _no_board_page(ctx: AppContext, name: str) -> Response:
    """What a screen with no board shows (its own, or its room's): a designed
    page in the house's face and accent that says where to pick one, and looks
    again every 30 seconds at the same address. It was the JSON refusal
    `{"detail": "... has no board ..."}`, raw on the glass. Still a 409: the
    screen has nothing to show yet, and an API caller keeps its answer."""
    try:
        look = ctx.appearance.get()
        face = look.face if look.face in ("artifact", "bloom") else "artifact"
        accents = [(var, value) for var, value in (
            ("--hd-accent-day", look.accent_light), ("--hd-accent-dark", look.accent_dark),
        ) if isinstance(value, str) and _HEX.match(value)]
    except Exception:  # noqa: BLE001 - the page must paint without the record
        log.warning("no_board_page_appearance_unreadable")
        face, accents = "artifact", []
    body = (
        page_html("no-board.html")
        .replace("__FACE__", face)
        .replace("__ACCENTS__", "; ".join(f"{var}: {value}" for var, value in accents))
        .replace("__NAME__", html.escape(name or "this screen"))
    )
    response = HTMLResponse(body, status_code=status.HTTP_409_CONFLICT)
    response.headers["Cache-Control"] = "no-store"
    return response


def _signed_out_page(request: Request, dashboard_id: str) -> Response:
    """What a browser gets at a board it may not see (FR-SEC-2 still holds:
    nothing of the board is in it). A person's browser, with no device token
    in the URL, is sent to sign in and back, as `/panel` and `/admin` do: a
    phone whose session lapsed was shown the JSON refusal on every reload.
    A screen whose token was refused gets a plain page, not a sign-in form."""
    if not request.query_params.get("token"):
        response: Response = RedirectResponse(
            url=f"/login?next=/dashboards/{quote(dashboard_id)}", status_code=307
        )
    else:
        response = HTMLResponse(_SIGNED_OUT_HTML, status_code=status.HTTP_401_UNAUTHORIZED)
    response.headers["Cache-Control"] = "no-store"
    return response


def _set_panel_cookies(response, request: Request, ctx: AppContext, token: str) -> None:
    """The device token as a cookie, plus the CSRF token a panel needs."""
    response.set_cookie(
        PANEL_TOKEN_COOKIE,
        token,
        max_age=10 * 365 * 24 * 3600,
        httponly=True,
        samesite="lax",
        # Per-request, not the global bool: wall panels load this page
        # over bare LAN HTTP and a Secure cookie would never come back
        # from them, while the same page reached through the TLS proxy
        # must not mint a cookie the browser will also send over HTTP.
        secure=secure_cookies(request, ctx.settings),
        path="/",
    )
    _set_csrf_cookie(response, request, ctx)


def _set_csrf_cookie(response, request: Request, ctx: AppContext) -> None:
    """A panel needs a CSRF token too, and only an admin login was minting one.

    The device token lives in a cookie, so the browser attaches it to any
    request a page can cause — which is exactly the ambient authority CSRF
    exists to defend, and the defence has to work for panels as well. Without
    this every mutating call from a panel got a 403 from `require_csrf`,
    including WebRTC negotiation: cameras then fell all the way down the
    transport ladder to MJPEG and still showed a picture, so the panel looked
    fine while using the most expensive path on the list (NFR-3).
    """
    if request.cookies.get(CSRF_COOKIE_NAME):
        return
    response.set_cookie(
        CSRF_COOKIE_NAME,
        generate_token(),
        max_age=10 * 365 * 24 * 3600,
        httponly=False,  # the runtime must read it to echo it back
        samesite="lax",
        secure=secure_cookies(request, ctx.settings),
        path="/",
    )


def _features_off(request: Request, ctx: AppContext) -> list[str]:
    """Never fails the page: unknown means nothing is off."""
    try:
        from homeframe.api.features import enabled_ids
        from homeframe.features import registry

        on = set(enabled_ids(request, ctx))
        return sorted(f for f in registry.load().features if f not in on)
    except Exception:  # noqa: BLE001 - a wall must still paint
        log.exception("features_off_unreadable")
        return []

