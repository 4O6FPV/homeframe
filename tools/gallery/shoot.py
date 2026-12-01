"""Photograph gallery entries on the in-browser demo, for their preview pictures.

    python3 shoot.py SITE_DIR GALLERY_DIR [--compiled DIR] [--only ID,...]

SITE_DIR is the built demo (`npm run build:demo`, its demo/ folder inside),
served the way GitHub Pages serves it (tools/demo/smoke.py). For each entry in
GALLERY_DIR whose gallery.json has a `demo`, a headless Chromium opens the
demo's landing page in its filming mode (`?stage=1`) on that device, room,
theme and time of day, waits for the board to draw, and photographs the
screen at its own size. A theme entry that is not one of the demo's own
themes (a remix) is worn by posting its compiled form to the screen, the way
the admin's theme gallery previews a draft (frontend/src/runtime/preview-theme.js):
`--compiled DIR` holds `<id>.compiled.json`, from the backend's
`homeframe.themes.derive.compile_theme`.

Each picture is scaled to at most 1600 px on its longest edge and written as
`preview.webp` beside the entry, with no metadata, then the entry's
gallery.json `preview` is pointed at it. Needs Playwright and Pillow
(the image mcr.microsoft.com/playwright/python has the first; pip the second).
Entries without a `demo` (e-ink) are skipped: their picture comes from the
e-ink renderer.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "demo"))
for extra in ("/pylib",):
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

from PIL import Image  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from smoke import serve  # noqa: E402 - tools/demo/smoke.py: Pages' rules

MAX_EDGE = 1600
#: Each demo device's screen, in CSS pixels (frontend/demo/landing.js DEVICES).
SIZES = {"wall": (1920, 1080), "tablet": (1280, 800), "phone": (393, 852), "tv": (1920, 1080)}
#: A viewport the landing never has to scale a screen down in (landing.js fit()).
VIEWPORT = {"width": 2400, "height": 1500}


def shoot(page, base: str, demo: dict, compiled: dict | None) -> bytes:
    query = {"stage": "1", "device": demo["device"]}
    for key in ("room", "theme", "phase"):
        if demo.get(key):
            query[key] = demo[key]
    if demo.get("solo"):
        query["solo"] = "1"
    page.goto(f"{base}/demo/?{urlencode(query)}")
    # The landing swaps the new screen forward once it has drawn (landing.js swap()).
    page.wait_for_selector("#frame:not(.is-next)", state="attached", timeout=30_000)
    page.wait_for_function("document.getElementById('frame')?.contentDocument?.readyState === 'complete'",
                           timeout=30_000)
    time.sleep(4)
    if compiled is not None:
        page.evaluate(
            "(theme) => document.getElementById('frame').contentWindow.postMessage("
            "{ type: 'homeframe:preview', theme }, window.location.origin)",
            compiled,
        )
        time.sleep(2)
    return page.locator("#frame").screenshot(animations="disabled")


def save(png: bytes, out: Path, device: str) -> tuple[int, int, int]:
    image = Image.open(io.BytesIO(png)).convert("RGB")
    # The frame's box can round a pixel past the screen: keep the screen only.
    scale = 2 if device == "phone" else 1
    width, height = (edge * scale for edge in SIZES[device])
    image = image.crop((0, 0, min(width, image.width), min(height, image.height)))
    image.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=80, method=6)
    out.write_bytes(buffer.getvalue())
    return image.width, image.height, len(buffer.getvalue())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("site", type=Path)
    parser.add_argument("gallery", type=Path)
    parser.add_argument("--compiled", type=Path)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    only = {x for x in args.only.split(",") if x}
    server, base = serve(args.site)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for folder in sorted(p for p in args.gallery.iterdir() if (p / "gallery.json").is_file()):
                entry = json.loads((folder / "gallery.json").read_text(encoding="utf-8"))
                if (only and entry["id"] not in only) or not entry.get("demo"):
                    continue
                compiled = None
                if entry["kind"] == "theme" and args.compiled:
                    path = args.compiled / f"{entry['id']}.compiled.json"
                    compiled = json.loads(path.read_text(encoding="utf-8"))
                page = browser.new_page(viewport=VIEWPORT, device_scale_factor=2 if entry["demo"]["device"] == "phone" else 1)
                png = shoot(page, base, entry["demo"], compiled)
                page.close()
                for old in folder.glob("preview.*"):
                    old.unlink()
                width, height, size = save(png, folder / "preview.webp", entry["demo"]["device"])
                entry["preview"] = "preview.webp"
                (folder / "gallery.json").write_text(
                    json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print(f"{entry['id']}: {width}x{height}, {size // 1024} KB")
            browser.close()
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
