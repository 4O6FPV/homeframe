"""Serving the builder and the widget plugin directory — FR-B-*, FR-W-16.

Two things live here:

- **`/admin`**, the React builder. Admin session required; unlike the runtime
  there is no device-token path, because a panel has no business loading it.
- **`/plugins`**, the widget SDK's drop directory. FR-W-16 requires "a sample
  third-party widget dropped into the plugins dir appears in the palette and
  works" — so the directory is listed and served, and the *contract validation*
  that decides whether a plugin is usable happens client-side at registration
  (§5.3), where the widget object actually exists.

Serving arbitrary operator-supplied JavaScript is a real capability, so the
listing is constrained: only `.js` files, only from the configured directory,
with names that cannot traverse out of it.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from homeframe.api.pages import icon_links, page_html
from homeframe.auth.deps import current_user, get_context
from homeframe.auth.ingress import ingress_path
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.settings import Settings
from homeframe.system.server_update import install_path

log = get_logger(__name__)

router = APIRouter(tags=["admin"])

PLUGIN_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}\.js$")


def admin_dir(settings: Settings) -> Path:
    return settings.resolved_admin_dir


def admin_available(settings: Settings) -> bool:
    return (admin_dir(settings) / "index.html").is_file()


def mount_admin_assets(app, settings: Settings) -> None:
    from fastapi.staticfiles import StaticFiles

    # Mount the asset subdirectory only. Mounting the whole build output would
    # serve `index.html` through a static route, which has no auth dependency —
    # quietly undoing the check on `/admin` above.
    assets = admin_dir(settings) / "admin-assets"
    if assets.is_dir():
        app.mount("/admin-assets", StaticFiles(directory=assets), name="admin-assets")


@router.get("/", include_in_schema=False, response_model=None)
def root(ctx: AppContext = Depends(get_context)) -> HTMLResponse | RedirectResponse:
    """A bare hostname should land somewhere useful.

    Whoever types the server's address into a browser is an operator, not a
    panel — a panel is pointed at its dashboard URL explicitly. A 404 at the
    root is a working system that looks broken.

    The try-it demo (docs/DEMO.md) is the exception: its visitor is not an
    operator and has no account in mind, and a sign-in form told them nothing.
    They get a "Start here" page: a wall screen, a phone and the admin, each
    one press away with the demo's public accounts (pages/demo-start.html).
    """
    if install_path() == "demo":
        response = HTMLResponse(page_html("demo-start.html"))
        response.headers["Cache-Control"] = "no-store"
        return response
    return RedirectResponse(url="/admin", status_code=307)


# `response_model=None`: the return is a union of two Response types, and
# FastAPI would otherwise try to build a Pydantic model out of it.
@router.get("/admin", response_class=HTMLResponse, response_model=None)
@router.get("/admin/{path:path}", response_class=HTMLResponse, response_model=None)
def serve_admin(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> HTMLResponse | RedirectResponse:
    """FR-SEC-1: unauthenticated access to /admin is denied.

    With one deliberate exception. On a genuinely fresh install there is no
    admin account yet, so requiring one to reach `/admin` locks the setup
    wizard (NFR-8) behind a credential that can only be created *through* the
    setup wizard. `docker compose up` then yields a system you can configure
    only with curl, which is not "a working system from a clean host".

    Serving the shell here is safe precisely because the instance is empty:
    `is_first_run` is false the instant an account exists, and the SPA is a
    static bundle with no data in it. Every API it calls still enforces auth
    on its own — this opens the door to the wizard, not to anything behind it.
    """
    if user is None and not ctx.is_first_run:
        # Still denied — the bundle is never served to an unauthenticated
        # caller, which is what FR-SEC-1 is about. But a browser was getting
        # `{"detail": "Authentication required"}` as a page, and there was no
        # form anywhere in the product to act on it: the API had `/api/auth/
        # login` from the start and nothing ever called it. So the only way
        # into a configured instance was curl.
        #
        # An API client still gets its 401; only a browser is redirected, on
        # the `Accept` header. Redirecting XHR would turn every expired
        # session into an HTML page arriving where JSON was expected.
        if "text/html" in (request.headers.get("accept") or ""):
            return RedirectResponse(url="/login?next=/admin", status_code=307)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    if user is not None and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required"
        )
    if not admin_available(ctx.settings):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Builder is not built. Run `npm run build:admin` in frontend/.",
        )

    html = (admin_dir(ctx.settings) / "index.html").read_text(encoding="utf-8")
    html = shell_for(html, ingress_path(request.scope))
    response = HTMLResponse(html)
    response.headers["Cache-Control"] = "no-store"
    return response


def shell_for(html: str, prefix: str) -> str:
    """The admin's shell for the path it is opened under: its assets and icons
    rooted there, and the prefix named for the app (frontend/admin/lib/base.ts).
    The build emits asset paths relative (`./admin-assets/…`, vite `base`),
    which would break under `/admin/<anything>`; they are rooted here."""
    html = html.replace('"./admin-assets/', f'"{prefix}/admin-assets/')
    html = html.replace("</head>", icon_links(prefix) + "</head>", 1)
    if prefix:
        meta = f'<meta name="hf-base" content="{prefix}">'
        html = html.replace("<head>", f"<head>{meta}", 1)
    return html


@router.get("/api/server/address")
def server_address(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> dict:
    """The address screens should open: this page's own origin, except inside
    Home Assistant (ingress), where the browser's origin is Home Assistant's
    and a screen needs the server's own address on the home network."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    if ingress_path(request.scope):
        from homeframe.announce import lan_addresses

        addresses = lan_addresses()
        if addresses:
            return {"origin": f"http://{addresses[0]}:{ctx.settings.port}", "ingress": True}
        return {"origin": None, "ingress": True}
    return {"origin": str(request.base_url).rstrip("/"), "ingress": False}


@router.get("/api/server/ports")
def server_ports(user: User | None = Depends(current_user)) -> dict:
    """The ports this server could not have and what it used instead
    (homeframe/listen.py), for the admin's home page. Empty when every port
    was free."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    from homeframe import listen

    return {"moved": listen.notices()}


@router.get("/api/plugins")
def list_plugins(
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> dict:
    """List widget plugins available to load (FR-W-16)."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )

    directory = ctx.settings.resolved_plugins_dir
    if not directory.is_dir():
        return {"plugins": []}

    plugins = []
    for path in sorted(directory.glob("*.js")):
        if not PLUGIN_NAME_RE.match(path.name):
            log.warning("plugin_name_rejected", name=path.name)
            continue
        plugins.append({"name": path.stem, "url": f"/plugins/{path.name}"})
    return {"plugins": plugins}


@router.get("/plugins/{name}")
def serve_plugin(
    name: str,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> FileResponse:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    # The name pattern forbids separators and dot segments, so a resolved path
    # cannot escape the plugins directory. Checked again after resolution
    # because a symlink inside the directory could still point outward.
    if not PLUGIN_NAME_RE.match(name):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Unknown plugin"
        )

    directory = ctx.settings.resolved_plugins_dir.resolve()
    path = (directory / name).resolve()
    if not path.is_file() or directory not in path.parents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Unknown plugin"
        )

    return FileResponse(
        path,
        media_type="text/javascript",
        headers={"Cache-Control": "no-store"},
    )
