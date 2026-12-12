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

import html
import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from homeframe.auth.deps import get_context
from homeframe.core.context import AppContext
from homeframe.core.languages import direction
from homeframe.core.locale import house_locale
from homeframe.eink.words import WORDS, language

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


#: The words of the pages that are said in the house's language (eink/words.py):
#: the ones in the page's markup, and the ones its script says (handed to it
#: in `data-words`; the script keeps the English for itself).
PAGE_WORDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "pair.html": (
        ("pair_title", "pair_new", "pair_sub", "pair_asking", "pair_basic"),
        ("pair_waiting", "pair_refused", "pair_unreachable", "pair_retry", "pair_paired",
         "pair_lost", "pair_too_old"),
    ),
    "unsupported.html": (
        ("old_title", "old_this", "old_sub", "old_needs", "old_newer", "old_older",
         "old_android", "old_after"),
        (),
    ),
}


def said(name: str, locale: str | None) -> str:
    """One of PAGE_WORDS' pages in the language of `locale`.

    The file is the English page, whole and working as it is (the demo site
    serves the pairing page's markup as a plain file). For another language
    each English run in it gives way to that language's, the longest first (a
    title can begin a sentence), and `<html>` says the language and the way it
    is written. The words are Homeframe's own, markup included: nothing a
    person typed is ever put in.
    """
    page = page_html(name)
    lang = language(locale)
    if lang == "en":
        return page
    in_markup, in_script = PAGE_WORDS[name]
    table = WORDS[lang]
    for key in sorted(in_markup, key=lambda k: -len(WORDS["en"][k])):
        page = page.replace(WORDS["en"][key], table.get(key) or WORDS["en"][key])
    words = {key: table[key] for key in in_script if key in table}
    opening = f'<html lang="{html.escape(lang, quote=True)}" dir="{direction(locale)}"'
    if words:
        opening += f' data-words="{html.escape(json.dumps(words, ensure_ascii=False), quote=True)}"'
    return page.replace('<html lang="en"', opening, 1)


def said_for_house(name: str, ctx: AppContext) -> str:
    """`said` in the house's own language: these pages are for a screen that
    is not paired yet, so there is no screen's or person's choice to ask."""
    try:
        locale = house_locale(ctx.appearance.get())
    except Exception:  # noqa: BLE001 - the page must be served without the record
        locale = "en-US"
    return said(name, locale)


@router.get("/pages/unsupported.html", response_class=HTMLResponse)
def unsupported_page(ctx: AppContext = Depends(get_context)) -> Response:
    """The "too old" page, in the house's language (the file is the English one)."""
    return HTMLResponse(
        said_for_house("unsupported.html", ctx), headers={"Cache-Control": "no-store"}
    )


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
    # After the router, so /pages/font.css and /pages/unsupported.html are
    # answered above rather than looked for on disk.
    app.mount("/pages", StaticFiles(directory=PAGES_DIR), name="pages")
