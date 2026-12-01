"""Render the Play Store graphics from the demo house (no real house's data).

    docker run -d --rm --name play-demo -p 127.0.0.1:18080:8080 ghcr.io/<owner>/homeframe-demo
    # wait for "demo: ready" in its log, then, from the repository root:
    docker run --rm --network host -v "$PWD/docs:/docs" -w /docs/store/graphics \
      mcr.microsoft.com/playwright/python:v1.49.1-jammy python3 -I make.py http://127.0.0.1:18080

Writes icon-512.png, feature-graphic-1024x500.png, tv-banner-1280x720.png and
screenshots/{phone,tablet7,tablet10}-*.png. Render between 08:00 and 17:00 UTC
with the zone left at UTC, so the boards show their day look and the demo's
calendar its normal hours (README.md). The TV app's screenshots are not made
here: they are the native app in its built-in demo house (README.md).
"""

from __future__ import annotations

import base64
import pathlib
import sys

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
BRAND = HERE.parent.parent / "brand"
BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:18080"

INK, PAPER, AMBER = "#12171d", "#eceef1", "#eda63f"
# Daylight in the pictures whatever the hour they are made: the demo container and the
# browser both run in this zone (start the demo with -e TZ=... the same).
TZ = sys.argv[2] if len(sys.argv) > 2 else "UTC"


def svg(name: str) -> str:
    return (BRAND / name).read_text()


def card(width: int, height: int, body: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
      html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:{INK};
        font-family:Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:{PAPER}}}
      .wrap{{position:relative;width:100%;height:100%}}
      img.shot{{position:absolute;border-radius:18px;box-shadow:0 18px 60px rgba(0,0,0,.55)}}
    </style></head><body><div class="wrap">{body}</div></body></html>"""


def shoot_html(page, html: str, out: pathlib.Path, width: int, height: int) -> None:
    page.set_viewport_size({"width": width, "height": height})
    page.set_content(html)
    page.wait_for_timeout(300)
    page.screenshot(path=str(out))
    print("wrote", out.relative_to(HERE))


def login(context, user: str) -> None:
    r = context.request.post(f"{BASE}/api/auth/login",
                             data={"username": user, "password": "homeframe-demo"})
    assert r.ok, f"login {user}: {r.status} {r.text()[:200]}"


def panel_token(context, name_part: str) -> str:
    csrf = next(c["value"] for c in context.cookies() if "csrf" in c["name"])
    panels = context.request.get(f"{BASE}/api/panels").json()
    panels = panels.get("panels", panels) if isinstance(panels, dict) else panels
    panel = next(p for p in panels if name_part.lower() in (p.get("name") or "").lower())
    r = context.request.post(f"{BASE}/api/panels/{panel['id']}/token", headers={"X-CSRF-Token": csrf})
    assert r.ok, f"token: {r.status} {r.text()[:200]}"
    return r.json()["token"]


def board(browser, url: str, out: pathlib.Path, width: int, height: int, scale: float,
          wake: bool = True) -> None:
    ctx = browser.new_context(viewport={"width": int(width / scale), "height": int(height / scale)},
                              device_scale_factor=scale, has_touch=True, timezone_id=TZ)
    page = ctx.new_page()
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2500)
    if wake:
        page.mouse.click(5, 5)
        page.wait_for_timeout(1500)
    page.screenshot(path=str(out))
    print("wrote", out.relative_to(HERE))
    ctx.close()


def main() -> None:
    shots = HERE / "screenshots"
    shots.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()

        # The app icon, 512×512 (Play draws its own rounded mask: full-bleed square).
        icon = svg("icon.svg").replace('rx="14"', 'rx="0"').replace('width="64" height="64"', 'width="512" height="512"')
        shoot_html(page, card(512, 512, icon), HERE / "icon-512.png", 512, 512)

        # Screenshots first: the feature graphic shows one.
        admin = browser.new_context()
        login(admin, "demo")
        token = panel_token(admin, "living")
        admin.close()
        wall = f"{BASE}/panel?token={token}"
        board(browser, wall, shots / "tablet10-living-room.png", 2560, 1600, 2)
        board(browser, wall, shots / "tablet7-living-room.png", 1920, 1200, 1.5)
        kitchen = browser.new_context()
        login(kitchen, "demo")
        ktoken = panel_token(kitchen, "kitchen")
        kitchen.close()
        board(browser, f"{BASE}/panel?token={ktoken}", shots / "tablet10-kitchen.png", 2560, 1600, 2)
        board(browser, f"{BASE}/panel?token={ktoken}", shots / "tablet7-kitchen.png", 1920, 1200, 1.5)
        phone = browser.new_context(viewport={"width": 360, "height": 640}, device_scale_factor=3, has_touch=True, timezone_id=TZ)
        login(phone, "sam")
        pp = phone.new_page()
        pp.goto(f"{BASE}/panel", wait_until="networkidle")
        pp.wait_for_timeout(2500)
        pp.screenshot(path=str(shots / "phone-room.png"))
        print("wrote screenshots/phone-room.png")
        phone.close()
        # Play wants two phone pictures at least: the kitchen's board at phone size.
        board(browser, f"{BASE}/panel?token={ktoken}", shots / "phone-kitchen.png", 1080, 1920, 3)

        lockup = svg("lockup-dark.svg")
        # Inline: a page set from a string cannot load file:// images.
        shot = "data:image/png;base64," + base64.b64encode((shots / "tablet7-living-room.png").read_bytes()).decode()
        shoot_html(page, card(1024, 500, f"""
          <div style="position:absolute;left:52px;top:140px;width:470px">
            <div style="width:330px">{lockup.replace('width="633" height="128"', 'width="330" height="67"')}</div>
            <div style="font-size:31px;line-height:1.22;font-weight:600;margin-top:26px;white-space:nowrap">Every screen in your home,<br>one calm system.</div>
            <div style="font-size:19px;color:#aab1ba;margin-top:14px">Walls, tablets and TVs, run by your own server.</div>
          </div>
          <img class="shot" src="{shot}" style="left:545px;top:70px;width:580px">
          """), HERE / "feature-graphic-1024x500.png", 1024, 500)

        shoot_html(page, card(1280, 720, f"""
          <div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center">
            <div style="width:720px">{lockup.replace('width="633" height="128"', 'width="720" height="146"')}</div>
            <div style="font-size:40px;color:{AMBER};margin-top:28px;font-weight:600;letter-spacing:.02em">for TV</div>
          </div>"""), HERE / "tv-banner-1280x720.png", 1280, 720)
        browser.close()


if __name__ == "__main__":
    main()
