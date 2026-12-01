"""The in-browser demo boots (docs/DEMO.md, "In-browser demo"): a headless
browser opens the built demo the way GitHub Pages serves it, and checks that
each device's screen draws the demo house and answers a tap, that the landing
page switches devices and themes, that the admin opens on the demo house, and
that nothing tried to reach any network.

    python3 smoke.py SITE_DIR [OUT_DIR]

SITE_DIR is the build's output (`npm run build:demo`, its demo/ folder inside).
Served here under /homeframe/, as Pages serves the project site, with Pages'
own rule that `/x` answers `x.html`. OUT_DIR gets a screenshot per check.
Exit status: nonzero on any failure.
"""

from __future__ import annotations

import functools
import http.server
import os
import sys
import threading
from pathlib import Path

for extra in ("/pylib",):
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

from playwright.sync_api import Page, sync_playwright  # noqa: E402

PREFIX = "/homeframe"


class PagesHandler(http.server.SimpleHTTPRequestHandler):
    """A static server that answers as GitHub Pages does, under PREFIX."""

    def translate_path(self, path: str) -> str:
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if not clean.startswith(f"{PREFIX}/"):
            return "/nonexistent"
        local = super().translate_path(clean[len(PREFIX):])
        if os.path.isdir(local):
            return os.path.join(local, "index.html")
        if not os.path.exists(local) and os.path.exists(f"{local}.html"):
            return f"{local}.html"
        return local

    def log_message(self, *args) -> None:  # noqa: D102 - quiet
        pass


def serve(site: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(PagesHandler, directory=str(site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}{PREFIX}"


class Checks:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.failures: list[str] = []

    def check(self, ok: bool, what: str) -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.failures.append(what)


def watch(page: Page, origin: str, errors: list[str], outside: list[str]) -> None:
    page.on("pageerror", lambda e: errors.append(f"{page.url}: {e}"))
    page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))

    def request(req) -> None:
        if not req.url.startswith(origin) and not req.url.startswith(("data:", "blob:")):
            outside.append(req.url)

    page.on("request", request)


def main(site: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    server, base = serve(site)
    origin = base.split(PREFIX)[0]
    checks = Checks(out)
    errors: list[str] = []
    outside: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # Each device's screen, straight (no landing page).
        sizes = {"wall": (1920, 1080), "tablet": (1280, 800), "phone": (393, 852), "tv": (1920, 1080)}
        for device, (w, h) in sizes.items():
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            watch(page, origin, errors, outside)
            board = "kitchen-window" if device == "tablet" else "livingroom-window"
            page.goto(f"{base}/demo/dashboards/{board}?as={device}&theme=artifact&device="
                      f"{'tv' if device == 'tv' else 'phone' if device == 'phone' else 'wall'}")
            try:
                # A locator, not wait_for_function: the demo's CSP forbids eval.
                page.locator(".hd-canvas > *").first.wait_for(timeout=15000)
                drawn = True
            except Exception:  # noqa: BLE001
                drawn = False
            checks.check(drawn, f"{device}: the board draws")
            page.wait_for_timeout(1500)
            text = page.inner_text("body")
            checks.check("Living Room" in text or "Kitchen" in text or "Ceiling" in text,
                         f"{device}: the demo house's names are on the glass")
            misses = page.evaluate("() => window.__demo?.misses ?? ['no demo server']")
            checks.check(not [m for m in misses if not m.startswith("GET ")],
                         f"{device}: no refused change while booting ({misses[:5]})")
            page.screenshot(path=str(out / f"screen-{device}.png"))
            if device == "wall":
                # A tap, the whole way: the tile opens its sheet, the switch goes over
                # the socket to the stand-in house, and the house answers.
                before = page.evaluate("() => window.__demo.house.states['light.living_room_ceiling'].state")
                page.locator(".hd-win__tile--light:visible").first.click()
                page.locator(".hd-win__switch:visible").first.click()
                page.wait_for_timeout(800)
                after = page.evaluate("() => window.__demo.house.states['light.living_room_ceiling'].state")
                checks.check(before != after, f"wall: tapping a light switches it ({before} -> {after})")
            ctx.close()

        # The landing page: devices, themes, day and night.
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        watch(page, origin, errors, outside)
        page.goto(f"{base}/demo/")
        checks.check(page.get_by_text("nothing is real", exact=False).count() > 0,
                     "landing: says this is a demo and nothing is real")
        frame = page.frame_locator("#frame")
        try:
            frame.locator(".hd-canvas > *").first.wait_for(timeout=15000)
            checks.check(True, "landing: the wall screen draws in its frame")
        except Exception:  # noqa: BLE001
            checks.check(False, "landing: the wall screen draws in its frame")
        themes = page.locator("[data-theme-id]").count()
        checks.check(themes == 11, f"landing: all 11 themes offered ({themes})")
        page.locator("[data-device='phone']").click()
        page.wait_for_timeout(4000)
        checks.check("as=phone" in (page.locator("#frame").get_attribute("src") or ""),
                     "landing: the phone switch loads the phone")
        page.locator("[data-theme-id='linen']").click()
        page.locator("[data-phase='night']").click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "landing.png"))
        ctx.close()

        # The admin, on the demo house.
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        watch(page, origin, errors, outside)
        page.goto(f"{base}/demo/admin/#/screens")
        try:
            page.get_by_text("Kitchen wall").first.wait_for(timeout=15000)
            ok = True
        except Exception:  # noqa: BLE001
            ok = False
        checks.check(ok, "admin: Screens lists the demo house's screens")
        page.screenshot(path=str(out / "admin-screens.png"))
        for route in ("/home", "/screens/add", "/design/themes", "/features", "/household/chores"):
            page.goto(f"{base}/demo/admin/#{route}")
            page.wait_for_timeout(2000)
            text = page.locator("body").inner_text()
            bad = [w for w in ("Could not", "went wrong", "is not valid JSON") if w in text]
            checks.check(text.count("\n") > 10 and not bad, f"admin: {route} opens without an error {bad or ''}")
        # The writes a visitor may make: a theme for the house.
        page.goto(f"{base}/demo/admin/#/design/themes")
        page.get_by_role("button", name="Use for the house").first.click()
        page.wait_for_timeout(1500)
        text = page.locator("body").inner_text()
        worn = page.evaluate("() => window.__demo.misses.filter((m) => !m.startsWith('GET '))")
        checks.check("Could not" not in text and not worn and page.locator("#admin-root *").count() > 50,
                     f"admin: a theme for the house is taken ({worn[:3]})")
        page.screenshot(path=str(out / "admin-theme.png"))
        ctx.close()
        browser.close()
    server.shutdown()

    real = [e for e in errors if "favicon" not in e]
    for e in real[:20]:
        print(f"  error: {e}")
    checks.check(not real, f"no page errors ({len(real)})")
    for u in outside[:20]:
        print(f"  outside: {u}")
    checks.check(not outside, f"no request left the demo ({len(outside)})")
    print("demo-smoke: " + ("green" if not checks.failures else f"red ({len(checks.failures)} failed)"))
    return 0 if not checks.failures else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else "demo-smoke")))
