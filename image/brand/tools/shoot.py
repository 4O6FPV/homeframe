"""Pictures of the setup screens and the boot pictures, in a headless Chromium.

    python3 shoot.py BRAND_DIR OUT_DIR screens|boot

Run by shoot.sh inside the Playwright image. Serves setup-ui on a local port
(the strings are fetched, which a file: page may not do), opens each mock state
at each glass size, checks nothing runs off the glass, and saves a PNG.
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = [(800, 480), (1280, 800), (1920, 1080)]
#: A few states at other glass: a panel on its side, and 4K.
EXTRA_SIZES = [(480, 800), (1080, 1920), (3840, 2160)]
EXTRA_STATES = ["welcome", "language", "keyboard-layout", "wifi-list", "wifi-password", "disk-many", "confirm-erase", "installing", "done", "failed"]
#: Right-to-left, wordier strings and Arabic, at the smallest and a middle glass.
VARIANTS = [("rtl", "dir=rtl"), ("long", "long=1"), ("ar", "lang=ar")]
VARIANT_STATES = ["welcome", "language", "keyboard-layout", "wifi-list", "wifi-wrong-password", "disk-many", "confirm-erase", "installing", "done", "failed"]
VARIANT_SIZES = [(800, 480), (480, 800), (1280, 800)]

#: Things a finger is asked to hit, and how small they may be (CSS px).
TOUCH = "button, input, [role=checkbox], [role=radio]"
TOUCH_MIN = 47.5

CHECK = """
([touchSel, touchMin]) => {
  const out = [];
  const W = innerWidth, H = innerHeight;
  const doc = document.documentElement;
  if (doc.scrollWidth > W + 1) out.push(`page wider than the glass: ${doc.scrollWidth} > ${W}`);
  if (doc.scrollHeight > H + 1) out.push(`page taller than the glass: ${doc.scrollHeight} > ${H}`);
  const scrollers = new Set([...document.querySelectorAll('.list, .log, .view--confirm .view__body')]);
  const inScroller = (el) => { for (let p = el.parentElement; p; p = p.parentElement) if (scrollers.has(p)) return true; return false; };
  for (const el of document.querySelectorAll('#stage *, .top *')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || inScroller(el)) continue;
    if (r.left < -0.5 || r.top < -0.5 || r.right > W + 0.5 || r.bottom > H + 0.5) {
      out.push(`off the glass: ${el.tagName.toLowerCase()}.${el.className && el.className.baseVal === undefined ? el.className : ''} ${Math.round(r.left)},${Math.round(r.top)} ${Math.round(r.right)},${Math.round(r.bottom)}`);
    }
    if (!scrollers.has(el) && el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== 'visible' && el.tagName !== 'INPUT') {
      out.push(`clipped sideways: ${el.tagName.toLowerCase()}.${el.className}`);
    }
  }
  for (const el of document.querySelectorAll(touchSel)) {
    const r = el.getBoundingClientRect();
    if (!r.width || el.closest('.field') && el.tagName === 'INPUT') continue;
    if (r.width < touchMin || r.height < touchMin) {
      out.push(`small target ${Math.round(r.width)}x${Math.round(r.height)}: ${el.getAttribute('data-key') || el.textContent.trim().slice(0, 24)}`);
    }
  }
  // A view squeezed past what it can give: its fixed parts overlap or are cut.
  const view = document.querySelector('.view');
  if (view) {
    const kids = [...view.children].filter((k) => k.getBoundingClientRect().height);
    for (let i = 1; i < kids.length; i++) {
      const a = kids[i - 1].getBoundingClientRect(), b = kids[i].getBoundingClientRect();
      if (b.top < a.bottom - 1 && b.left < a.right - 1 && a.left < b.right - 1) out.push(`overlap: ${kids[i - 1].className} over ${kids[i].className}`);
    }
    for (const k of kids) {
      if (!scrollers.has(k) && !k.querySelector('.list, .log') && k.scrollHeight > k.clientHeight + 1 && getComputedStyle(k).overflowY !== 'visible' && !k.matches('.view--confirm .view__body')) out.push(`cut short: ${k.className}`);
    }
  }
  return out;
}
"""


def serve(root: Path) -> int:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def states(brand: Path) -> list[str]:
    block = re.search(r"var STATES = \{(.*?)\n  \};", (brand / "setup-ui" / "mock.js").read_text(encoding="utf-8"), re.S)
    assert block, "mock.js: no STATES"
    return re.findall(r"^    '([a-z0-9-]+)': function", block.group(1), re.M)


def screens(brand: Path, out: Path) -> int:
    port = serve(brand / "setup-ui")
    names = states(brand)
    jobs: list[tuple[str, str, int, int]] = []
    for w, h in SIZES:
        jobs += [(n, "", w, h) for n in names]
    for w, h in EXTRA_SIZES:
        jobs += [(n, "", w, h) for n in EXTRA_STATES]
    for tag, query in VARIANTS:
        for w, h in VARIANT_SIZES:
            jobs += [(n, f"{tag}:{query}", w, h) for n in VARIANT_STATES]
    problems: dict[str, list[str]] = {}
    written: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, variant, w, h in jobs:
            tag, _, query = variant.partition(":")
            page = browser.new_page(viewport={"width": w, "height": h}, reduced_motion="reduce")
            errors: list[str] = []
            page.on("pageerror", lambda e, errors=errors: errors.append(f"script error: {e}"))
            page.on("console", lambda m, errors=errors: errors.append(f"console: {m.text}") if m.type == "error" else None)
            page.goto(f"http://127.0.0.1:{port}/index.html?mock={name}" + (f"&{query}" if query else ""))
            page.wait_for_selector(f"body[data-screen]:not([data-screen=loading])")
            page.evaluate("document.fonts.ready")
            if name == "lost-contact":
                page.wait_for_selector("#lost:not([hidden])", timeout=15000)
            page.wait_for_timeout(150)
            found = errors + page.evaluate(CHECK, [TOUCH, TOUCH_MIN])
            folder = out / (f"{w}x{h}" + (f"-{tag}" if tag else ""))
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{name}.png"
            page.screenshot(path=str(target))
            written.append(str(target.relative_to(out)))
            if found:
                problems[str(target.relative_to(out))] = found
            page.close()
        walked = walk(browser, port, out)
        if walked:
            problems["walk"] = walked
        browser.close()
    (out / "report.json").write_text(json.dumps({"pictures": written, "problems": problems}, indent=2) + "\n", encoding="utf-8")
    print(f"shoot: {len(written)} pictures, {len(problems)} with problems")
    for where, found in problems.items():
        for line in found[:6]:
            print(f"  {where}: {line}")
    return 1 if problems else 0


def walk(browser, port: int, out: Path) -> list[str]:
    """The whole flow against the mock, by tapping: the keyboard layout by
    touch, the language by keys alone (into Arabic and back), the keyboard, a
    refused password, the erase tick, the install through to Done."""
    page = browser.new_page(viewport={"width": 800, "height": 480}, has_touch=True)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(f"script error: {e}"))

    def on(screen: str, timeout: int = 8000) -> None:
        page.wait_for_selector(f"body[data-screen={screen}]", timeout=timeout)

    def keys(text: str) -> None:
        for ch in text:
            if ch.isdigit():
                page.tap(".kb [data-key=numbers]")
                page.tap(f".kb [data-key='{ch}']")
                page.tap(".kb [data-key=letters]")
            else:
                page.tap(f".kb [data-key='{ch}']")

    try:
        page.goto(f"http://127.0.0.1:{port}/index.html?mock=flow")
        on("welcome")
        # A plugged-in keyboard's layout, by touch alone.
        page.tap(".chip[data-focus=keyboard]")
        on("keyboard-layout")
        page.tap(".row--choice >> text=Deutsch")
        on("welcome")
        page.wait_for_selector(".chip[data-focus=keyboard] >> text=Deutsch")

        # The language, by keys alone: Tab to it, Enter, an arrow, Enter.
        def tab_to(focus: str) -> None:
            for _ in range(6):
                page.keyboard.press("Tab")
                if page.evaluate("document.activeElement.getAttribute('data-focus')") == focus:
                    return
            raise AssertionError(f"Tab never reached {focus}")

        tab_to("language")
        page.keyboard.press("Enter")
        on("language")
        assert page.evaluate("document.activeElement.getAttribute('data-focus')") == "choice:en", "the chosen language is not where the keys start"
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        on("welcome")
        page.wait_for_selector("html[lang=ar][dir=rtl]")
        page.wait_for_selector(".chip[data-focus=language] >> text=العربية")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "walk-arabic.png"))
        tab_to("language")
        page.keyboard.press("Enter")
        on("language")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        on("welcome")
        page.wait_for_selector("html[lang=en][dir=ltr]")
        page.tap("text=Get started")
        on("wifi-list")
        page.tap(".row >> nth=0")
        on("wifi-password")
        assert page.is_disabled(".btn--primary"), "Connect is live with no password"
        keys("wrongpass")
        assert page.input_value("#field") == "wrongpass", page.input_value("#field")
        page.tap(".btn--primary")
        on("wifi-connecting")
        on("wifi-password")
        page.wait_for_selector(".problem")
        for _ in range(4):
            page.tap(".kb [data-key=backspace]")
        page.tap(".kb [data-key=shift]")
        keys("x42")
        assert page.input_value("#field") == "wrongX42", page.input_value("#field")
        page.tap("text=Show")
        assert page.get_attribute("#field", "type") == "text"
        page.keyboard.type("!")          # a keyboard plugged in types too
        page.keyboard.press("Enter")     # and Enter sends it
        on("wifi-connecting")
        on("wifi-connected")
        page.tap("text=Continue")
        on("disk-one")
        page.tap("text=Continue")
        on("confirm")
        assert page.is_disabled(".btn--danger"), "Erase is live before the tick"
        page.tap(".agree")
        page.wait_for_selector(".btn--danger:not([disabled])")
        page.tap(".btn--danger")
        on("installing")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "walk-installing.png"))
        on("done", timeout=40000)
        page.screenshot(path=str(out / "walk-done.png"))
    except Exception as exc:  # noqa: BLE001 - reported, with the screen it stopped on
        errors.append(f"walk stopped on {page.get_attribute('body', 'data-screen')}: {(str(exc) or type(exc).__name__).splitlines()[0]}")
        page.screenshot(path=str(out / "walk-stopped.png"))
    page.close()
    return errors


def boot(brand: Path, out: Path) -> int:
    port = serve(brand)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=1)
        page.goto(f"http://127.0.0.1:{port}/boot/render.html")
        page.wait_for_load_state("networkidle")
        count = 0
        for el in page.query_selector_all("[data-png]"):
            target = out / "boot" / el.get_attribute("data-png")
            target.parent.mkdir(parents=True, exist_ok=True)
            # The element's own pixels and no more: a box that starts between
            # two pixels would otherwise gain a see-through row, which GRUB
            # stretches into a dark strip inside the chosen entry.
            box = el.bounding_box()
            clip = {"x": round(box["x"]), "y": round(box["y"]),
                    "width": round(box["width"]), "height": round(box["height"])}
            page.screenshot(path=str(target), omit_background=True, clip=clip)
            count += 1
        browser.close()
    print(f"shoot: {count} boot pictures")
    return 0 if count else 1


if __name__ == "__main__":
    brand_dir, out_dir, mode = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    sys.exit(boot(brand_dir, out_dir) if mode == "boot" else screens(brand_dir, out_dir))
