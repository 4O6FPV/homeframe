"""The few pages the server hands out before any bundle is involved (homeframe/pages).

Sign-in, enroll, the expired-invite page, the panel's service worker with its
"waiting for the server" page, and the wall shell's boot script. They are
plain files — markup, a stylesheet and a script each — rather than strings in
Python, so they are read, linted and edited like the rest of the frontend. They
are not built by Vite on purpose: a first-time installer whose bundle failed to
build still needs a sign-in page that works and an error they can read.

Everything here is public: it is code and markup, and holds nothing.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.staticfiles import StaticFiles

from homeframe.auth.deps import get_context
from homeframe.core.context import AppContext

PAGES_DIR = Path(__file__).resolve().parent.parent / "pages"

router = APIRouter(tags=["pages"], include_in_schema=False)


def icon_links(prefix: str = "") -> str:
    """The tab icon, home-screen icon and web manifest, rooted where the page
    is served (Home Assistant's ingress prefix, or nothing). The files live
    beside these pages (favicon.svg, favicon-32.png, apple-touch-icon.png,
    manifest.json), so they are public and there before any bundle is."""
    return (
        f'<link rel="icon" href="{prefix}/pages/favicon.svg" type="image/svg+xml">'
        f'<link rel="icon" href="{prefix}/pages/favicon-32.png" sizes="32x32" type="image/png">'
        f'<link rel="apple-touch-icon" href="{prefix}/pages/apple-touch-icon.png">'
        f'<link rel="manifest" href="{prefix}/pages/manifest.json">'
    )


@lru_cache
def page_html(name: str) -> str:
    return (PAGES_DIR / name).read_text(encoding="utf-8")


@router.get("/pages/font.css")
def font_css(ctx: AppContext = Depends(get_context)) -> Response:
    """The wall's face for these pages, when the bundle is there to serve it.

    The runtime vendors Plus Jakarta Sans and Vite emits it under `/assets/`
    with a content hash in its name, so the only honest way to name it from a
    page outside the bundle is to look. Nothing is fetched from anywhere else —
    these pages must work on a phone over a bad link — and with no bundle built
    the stylesheet is empty and the system fallback carries the page.
    """
    assets = ctx.settings.resolved_runtime_dir / "assets"
    try:
        fonts = sorted(path.name for path in assets.glob("*.woff2"))
    except OSError:
        fonts = []
    rule = (
        "@font-face { font-family: 'Plus Jakarta Sans'; font-style: normal; "
        "font-weight: 200 800; font-display: swap; "
        f"src: url('/assets/{fonts[0]}') format('woff2'); }}\n"
        if fonts else ""
    )
    return Response(rule, media_type="text/css", headers={"Cache-Control": "no-cache"})


def mount_pages(app: FastAPI) -> None:
    # After the router, so /pages/font.css is answered above rather than looked
    # for on disk.
    app.mount("/pages", StaticFiles(directory=PAGES_DIR), name="pages")
