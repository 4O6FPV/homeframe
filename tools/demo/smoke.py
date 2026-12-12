"""The in-browser demo boots (docs/DEMO.md, "In-browser demo"): a headless
browser opens the built demo the way GitHub Pages serves it, and checks that
each device's screen draws the demo house and answers a tap, that the landing
page shows every kind of screen, keeps every view in its link, runs the
guided tour, the living house's events, the setup walk-through and Build a
board, works at a phone's size and with the keyboard, that the admin opens on
the demo house, and that nothing tried to reach any network. A desktop
visitor's mouse is moved and clicked over the screens (mouse_checks): the
pointer shows, and a click reaches what is under it. A second pass in
WebKit (Safari's engine) opens the landing page at an iPhone's size.

    python3 smoke.py SITE_DIR [OUT_DIR]

SITE_DIR is the build's output (`npm run build:demo`, its demo/ folder inside).
Served here under /homeframe/, as Pages serves the project site, with Pages'
own rule that `/x` answers `x.html`. OUT_DIR gets a screenshot per check.
Exit status: nonzero on any failure.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

for extra in ("/pylib",):
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

from playwright.sync_api import Page, sync_playwright  # noqa: E402

PREFIX = "/homeframe"
SITE = ""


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
    # A file the demo asked for and does not have: said by its address, not only "404".
    page.on("response", lambda r: r.status == 404 and errors.append(f"404: {r.url}"))


LIVE = ":not(.is-next):not(.is-leaving)"


def until(fn, timeout: float = 15) -> bool:
    """Poll `fn` (the demo's CSP forbids the eval wait_for_function needs)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:  # noqa: BLE001 - a frame mid-swap
            pass
        time.sleep(0.25)
    return False


def frame_of(page: Page, selector: str = "#frame"):
    """The content frame of an iframe on the landing page, once it is there."""
    page.locator(selector).first.wait_for(timeout=20000)
    return page.locator(selector).first.element_handle().content_frame()


def wait_ready(page: Page, timeout: float = 20) -> bool:
    """The landing page says every pane on its stage has drawn (window.demoStage.ready)."""
    for _ in range(int(timeout * 4)):
        if page.evaluate("() => Boolean(window.demoStage && window.demoStage.ready)"):
            return True
        page.wait_for_timeout(250)
    return False


def has(frame, selector: str, timeout: int = 8000) -> bool:
    try:
        frame.locator(selector).first.wait_for(timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


# How long a tap on a light may take to reach the stand-in house and come back.
# A fixed loop of 4 s failed on GitHub's runner (on -> on, 52bfb16) and passed on
# the rerun: the wait is for the change itself, the ceiling only for a tap lost.
LIGHT_WAIT_S = 15


def switch_light(page, before: str) -> tuple[str, int]:
    """Tap the open sheet's first switch and wait for the house's light to change:
    (its state after, taps made). The switch's own look turns at once (the
    optimistic press); if it never turned, the tap was not taken (a sheet still
    arriving swallows taps meant for it) and it is tapped once more."""
    switch = page.locator(".hd-win__switch:visible").first
    after = before
    for tries in (1, 2):
        was_on = "is-on" in (switch.get_attribute("class") or "")
        switch.click()
        deadline = time.monotonic() + LIGHT_WAIT_S
        while time.monotonic() < deadline:
            after = page.evaluate("() => window.__demo.house.states['light.living_room_ceiling'].state")
            if after != before:
                return after, tries
            page.wait_for_timeout(100)
        # The switch took the tap (its look turned) and the house never answered:
        # a second tap would only switch it back.
        if ("is-on" in (switch.get_attribute("class") or "")) != was_on:
            return after, tries
    return after, 2


# What a mouse is over, read inside a screen's frame: the innermost hovered
# element's cursor, and whether the page was taken for a wall panel.
HOVERED = """() => {
  const over = document.querySelectorAll(':hover');
  const el = over[over.length - 1];
  const root = document.documentElement;
  return { cursor: el ? getComputedStyle(el).cursor : null, tag: el ? el.tagName : null,
           device: root.hasAttribute('data-device'), root: getComputedStyle(root).cursor };
}"""
# The landing page's controls (the screens' frames among them) that the shown
# toast's box overlaps, plus any 'Make something happen' button whose middle is
# not itself at the top: both empty when the toast covers nothing.
TOAST_COVERS = """() => {
  const toast = document.getElementById('toast').getBoundingClientRect();
  const sel = 'button, a[href], input, select, textarea, iframe, summary, [role="radio"], [role="button"], [tabindex]:not([tabindex="-1"])';
  const name = (e) => `${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}${e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : ''} ${(e.textContent || '').trim().slice(0, 24)}`;
  const out = [];
  for (const e of document.querySelectorAll(sel)) {
    if (e.closest('#toast') || e.closest('[hidden]')) continue;
    const r = e.getBoundingClientRect();
    const style = getComputedStyle(e);
    if (!r.width || !r.height || style.visibility === 'hidden' || Number(style.opacity) === 0) continue;
    if (r.right > toast.left && r.left < toast.right && r.bottom > toast.top && r.top < toast.bottom) out.push(name(e));
  }
  for (const b of document.querySelectorAll('.happen-button')) {
    const r = b.getBoundingClientRect();
    if (!r.width) continue;
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (top && !b.contains(top)) out.push(`under ${name(top)}: ${name(b)}`);
  }
  return out;
}"""

LIGHTS = """() => JSON.stringify(Object.fromEntries(Object.entries(window.__demo.house.states)
  .filter(([id]) => id.startsWith('light.')).map(([id, s]) => [id, [s.state, s.attributes?.brightness ?? null]])))"""


def mouse_checks(browser, base, out: Path, checks: Checks, errors, outside, origin) -> None:
    """A desktop visitor's mouse on the landing page's screens (no touch): the
    pointer shows over every part of a screen, wears the hand over what can be
    pressed, and a click at a tile's place on the page reaches the tile.

    Everything here goes through `page.mouse` at page coordinates, the way a
    hand moves a mouse: a locator's click would scroll, wait and aim for itself,
    and would pass with the cursor hidden (it was hidden on every screen: the
    runtime took the demo for a wall panel, `data-device`)."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    watch(page, origin, errors, outside)

    def top_hit(x: float, y: float) -> str:
        return page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y);"
                             " return e ? `${e.tagName.toLowerCase()}#${e.id}` : 'nothing'; }", [x, y])

    def move_to(target):
        """Move the mouse onto an element inside the screen; where it went, or None."""
        box = target.bounding_box()
        if not box:
            return None
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y, steps=4)
        page.wait_for_timeout(150)
        return x, y

    def press(frame, selector: str, what: str):
        """Hover, then click, something on the screen with the mouse. True when the
        mouse was really over it (nothing of the landing page in the way), it wore
        the hand, and the click was made."""
        target = frame.locator(selector).first
        try:
            target.wait_for(state="visible", timeout=10000)
        except Exception:  # noqa: BLE001
            checks.check(False, f"mouse: {what} is on the screen ({selector})")
            return False
        at = move_to(target)
        if not at:
            checks.check(False, f"mouse: {what} has a place on the page")
            return False
        hit = top_hit(*at)
        over = target.evaluate("e => e.matches(':hover')")
        cursor = target.evaluate("e => getComputedStyle(e).cursor")
        checks.check(hit == "iframe#frame" and over, f"mouse: the pointer reaches {what} (the page's element there: {hit})")
        checks.check(cursor == "pointer", f"mouse: the pointer is a hand over {what} ({cursor})")
        page.mouse.click(*at)
        return True

    def sweep(frame, name: str) -> None:
        """Across the whole screen: the pointer is never hidden, and the page is not a wall panel."""
        box = page.locator("#frame").bounding_box()
        seen: list[str] = []
        blocked: list[str] = []
        state = {}
        for fy in (0.08, 0.3, 0.5, 0.7, 0.92):
            for fx in (0.06, 0.28, 0.5, 0.72, 0.94):
                x, y = box["x"] + box["width"] * fx, box["y"] + box["height"] * fy
                page.mouse.move(x, y)
                page.wait_for_timeout(40)
                hit = top_hit(x, y)
                if hit != "iframe#frame":
                    blocked.append(hit)
                    continue
                state = frame.evaluate(HOVERED)
                seen.append(str(state["cursor"]))
        hidden = [c for c in seen if c in ("none", "None")]
        checks.check(len(seen) >= 20 and not blocked, f"mouse: {name}: the mouse reaches the whole screen ({len(seen)}/25, in the way: {sorted(set(blocked))})")
        checks.check(bool(seen) and not hidden, f"mouse: {name}: the pointer shows over the screen (hidden at {len(hidden)} of {len(seen)} places)")
        checks.check(bool(state) and not state.get("device") and state.get("root") != "none",
                     f"mouse: {name}: the screen is not taken for a wall panel")

    # A wall, a tablet, a phone and the bedside screen: the pointer, then a light,
    # tile to sheet to switch to the stand-in house and back.
    lights = {
        "wall": ("?device=wall&time=day", ".hd-win__tile--light:visible"),
        "tablet": ("?device=tablet&room=kitchen&time=day", ".hd-win__tile--light:visible"),
        "bedside": ("?device=bedside&room=bedroom&time=day", ".hd-win__tile--light:visible"),
        "phone": ("?device=phone&time=day", ".hd-ph__tile:visible"),
    }
    for name, (query, tile) in lights.items():
        page.goto(f"{base}/demo/{query}")
        ready = wait_ready(page) and has(frame_of(page), ".hd-canvas > *")
        checks.check(ready, f"mouse: {name}: the screen draws")
        if not ready:
            continue
        page.wait_for_timeout(1500)
        frame = frame_of(page)
        sweep(frame, name)
        if not press(frame, tile, f"the {name}'s tile"):
            continue
        opened = has(frame, ".hd-win__sheet:visible, .hd-detail:visible", 8000)
        checks.check(opened, f"mouse: {name}: a click on a tile opens it")
        page.screenshot(path=str(out / f"mouse-{name}.png"))
        if name == "phone" or not opened:
            continue
        page.wait_for_timeout(700)   # the sheet arrives: a click during its move is not taken
        before = frame.evaluate(LIGHTS)
        switched = False
        for _ in (1, 2):   # once more if the sheet was still arriving, as switch_light does
            if (press(frame, ".hd-win__switch:visible", f"the {name}'s light switch")
                    and until(lambda f=frame, was=before: f.evaluate(LIGHTS) != was, LIGHT_WAIT_S / 2)):
                switched = True
                break
        checks.check(switched, f"mouse: {name}: a click on a light's switch switches the light")

    # The timer tile, in the kitchen.
    page.goto(f"{base}/demo/?device=tablet&room=kitchen&time=day")
    if wait_ready(page) and has(frame_of(page), ".hd-win__tile--timer"):
        frame = frame_of(page)
        page.wait_for_timeout(1500)
        press(frame, ".hd-win__tile--timer:visible", "the timer tile")
        checks.check(has(frame, ".hd-win__sheet:visible", 8000), "mouse: a click on the timer tile opens the timer")
    else:
        checks.check(False, "mouse: the kitchen has its timer tile")

    # A chore, checked off with the mouse: the check sticks.
    page.goto(f"{base}/demo/?device=wall&room=kitchen&time=day&event=chores")
    wait_ready(page)
    frame = frame_of(page)
    if has(frame, ".hd-chores__item:not(.is-done):not(.hd-chores__item--step)", 12000):
        page.wait_for_timeout(1200)
        ticked = frame.locator(".hd-chores__item.is-done")
        was = ticked.count()
        press(frame, ".hd-chores__item:not(.is-done):not(.hd-chores__item--step):visible", "a chore")
        checks.check(until(lambda: ticked.count() > was, 8), f"mouse: a click on a chore checks it off ({was} -> {ticked.count()})")
        page.screenshot(path=str(out / "mouse-chore.png"))
    else:
        checks.check(False, "mouse: the chore chart has a chore to do")

    # Make something happen, with the mouse: the toast that says what happened
    # covers no control (it once sat on the row of buttons it answers), and the
    # next button is still the thing under the mouse.
    page.goto(f"{base}/demo/?device=wall&room=kitchen&time=day")
    if wait_ready(page) and has(page, ".happen-button"):
        page.wait_for_timeout(1500)
        buttons = page.locator(".happen-button:visible")
        for index in range(min(3, buttons.count())):
            button = buttons.nth(index)
            label = (button.text_content() or "").strip()
            box = button.bounding_box()
            if not box:
                checks.check(False, f"mouse: the happen button {label!r} has a place on the page")
                continue
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            if not has(page, ".toast.is-on", 15000):
                checks.check(False, f"mouse: {label!r} says what happened")
                continue
            page.wait_for_timeout(300)   # its arrival: in place
            under = page.evaluate(TOAST_COVERS)
            checks.check(not under, f"mouse: the toast after {label!r} covers no control (it covers: {under})")
            page.screenshot(path=str(out / f"mouse-toast-{index}.png"))
            page.wait_for_timeout(3200)  # gone before the next press
    else:
        checks.check(False, "mouse: the landing page has its 'Make something happen' buttons")

    # A first visit, the tour up and pointing at the screen: the screen under it still takes the mouse.
    ctx.close()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    watch(page, origin, errors, outside)
    page.goto(f"{base}/demo/")
    if wait_ready(page) and has(page, ".tour") and has(frame_of(page), ".hd-win__tile--light"):
        frame = frame_of(page)
        page.wait_for_timeout(1500)
        press(frame, ".hd-win__tile--light:visible", "the light the tour points at")
        checks.check(has(frame, ".hd-win__sheet:visible", 8000), "mouse: with the tour open, a click on the light it points at opens the light")
    else:
        checks.check(False, "mouse: a first visit shows the tour over a screen with a light")
    ctx.close()


def landing_checks(browser, base, out: Path, checks: Checks, errors, outside, origin) -> None:
    """The landing page: the tour, the links, every screen, the living house, setup and Build a board."""
    themes_json = json.loads((Path(SITE) / "demo/themes.json").read_text())

    def new_page(width=1440, height=900, **kw):
        ctx = browser.new_context(viewport={"width": width, "height": height}, **kw)
        page = ctx.new_page()
        watch(page, origin, errors, outside)
        page.on("dialog", lambda d: d.accept())
        return ctx, page

    # A first visit: the tour starts on its own, pinned to the screen, and every step has a link.
    ctx, page = new_page()
    page.goto(f"{base}/demo/")
    checks.check(page.get_by_text("nothing is real", exact=False).count() > 0,
                 "landing: says this is a demo and nothing is real")
    try:
        page.locator(".tour").wait_for(timeout=20000)
        toured = True
    except Exception:  # noqa: BLE001
        toured = False
    checks.check(toured, "tour: starts on a first visit")
    checks.check(has(frame_of(page), ".hd-canvas > *"), "landing: the wall screen draws in its frame")
    checks.check("phase=day" in (page.locator("#frame").get_attribute("src") or ""),
                 "landing: a first visit opens at Day, whatever the hour")
    checks.check(page.locator(".tour-ring").count() == 1, "tour: points at a real element (its ring is on the page)")
    page.screenshot(path=str(out / "tour-1.png"))
    page.locator("[data-tour=next]").click()
    page.wait_for_timeout(2500)
    checks.check("tour=2" in page.url, f"tour: each step has its own link ({page.url.split('?')[-1]})")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    checks.check(page.locator(".tour").count() == 0, "tour: Escape ends it")
    page.reload()
    page.wait_for_timeout(3000)
    checks.check(page.locator(".tour").count() == 0, "tour: not again once ended")
    page.goto(f"{base}/demo/?tour=5")
    page.wait_for_timeout(2500)
    checks.check("5 of" in (page.locator(".tour-count").text_content() or ""), "tour: ?tour=5 opens step 5")
    ctx.close()

    # Every state has a link, and "Copy link to this view" gives it.
    ctx, page = new_page()
    page.goto(f"{base}/demo/?device=tablet&room=office&theme=linen&time=night&text=larger&ha=1")
    wait_ready(page)
    src = page.locator("#frame").get_attribute("src") or ""
    checks.check(all(part in src for part in ("office-window", "as=tablet", "theme=linen", "phase=night", "text=larger")),
                 f"links: a deep link opens that view ({src.split('/')[-1][:90]})")
    checks.check(page.locator("button[data-device=tablet][aria-checked=true]").count() == 1
                 and page.locator("[data-theme-id=linen][aria-checked=true]").count() == 1,
                 "links: the switches show the linked view")
    said = []
    page.on("dialog", lambda d: said.append(d.default_value))
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator("#copy-link").click()
    page.wait_for_timeout(500)
    copied = said[0] if said else page.evaluate("() => navigator.clipboard.readText().catch(() => '')")
    checks.check("device=tablet" in copied and "theme=linen" in copied and "time=night" in copied,
                 f"links: Copy link gives this view ({copied.split('?')[-1][:80]})")
    page.goto(f"{base}/demo/?device=wall&ha=0")
    wait_ready(page)
    checks.check("standalone-window" in (page.locator("#frame").get_attribute("src") or ""),
                 "links: ha=0 shows the house without Home Assistant")
    themes = page.locator("[data-theme-id]").count()
    checks.check(themes == 11, f"landing: all 11 themes offered ({themes})")
    page.locator("[data-theme-id=cinema]").click()
    worn = until(lambda: frame_of(page).evaluate("() => document.documentElement.dataset.thWorld") == "cinema", 8)
    checks.check(worn, "themes: a theme reaches the screen without a reload")
    ctx.close()

    gallery_checks(new_page, base, out, checks)

    # Every kind of screen, as it really looks.
    ctx, page = new_page()
    for device in ("wall", "tablet", "bedside", "phone"):
        page.goto(f"{base}/demo/?device={device}&time=day")
        checks.check(wait_ready(page) and has(frame_of(page), ".hd-canvas > *"), f"devices: the {device} draws in its frame")
        checks.check(page.locator(f".device--{device}").count() == 1, f"devices: the {device} stands in its own frame")
        page.screenshot(path=str(out / f"landing-{device}.png"))
    page.goto(f"{base}/demo/?device=bedside&time=night")
    wait_ready(page)
    checks.check(has(frame_of(page), ".hd-win--bedside.is-night", 10000), "devices: the bedside night face (dim, red)")
    page.screenshot(path=str(out / "landing-bedside-night.png"))
    page.goto(f"{base}/demo/?device=tv")
    wait_ready(page)
    shots = page.locator(".tv-app img")
    checks.check(shots.count() >= 3 and page.locator(".tv-badge").count() == 1,
                 f"devices: the TV shows the TV app's own screens, labeled ({shots.count()})")
    page.screenshot(path=str(out / "landing-tv.png"))
    page.locator("[data-tv-mode=web]").click()
    wait_ready(page)
    checks.check("as=tv" in (page.locator("#frame").get_attribute("src") or ""), "devices: the TV's browser layout, switched")
    page.goto(f"{base}/demo/?device=eink")
    page.wait_for_timeout(1500)
    if themes_json.get("eink"):
        size = page.evaluate("() => { const i = document.querySelector('.eink-picture'); return i ? [i.naturalWidth, i.naturalHeight] : null; }")
        checks.check(size == [800, 480], f"devices: e-ink shows the server's 800x480 render ({size})")
        page.locator("[data-eink-levels='4']").click()
        page.wait_for_timeout(1200)
        checks.check("-4" in (page.locator(".eink-picture").get_attribute("src") or ""), "devices: e-ink in 4 grays")
    else:
        checks.check(False, "devices: e-ink has the server's render (capture.json `eink` is empty)")
    page.screenshot(path=str(out / "landing-eink.png"))
    ctx.close()

    # The living house: each event reaches the screen's own parts.
    ctx, page = new_page()
    events = {
        "doorbell": ("wall", ".hd-intercom__door-cam"),
        "timer": ("wall", ".hd-win__attn-stop"),
        "reminder": ("wall", ".hd-win__attn-row"),
        "music": ("wall", ".hd-detail"),
        "chores": ("wall", ".hd-chores__body"),
        "dinner": ("wall", "text=Told Alex and Jamie."),
        "night": ("bedside", ".hd-win--bedside.is-night"),
        "okwake": ("bedside", ".hd-okwake[data-stage]"),
    }
    for name, (_device, selector) in events.items():
        page.goto(f"{base}/demo/?device=wall&time=day")
        wait_ready(page)
        page.locator(f"[data-event={name}]").click()
        page.wait_for_timeout(1500)
        wait_ready(page)
        checks.check(has(frame_of(page), selector, 12000), f"events: {name} shows on the screen ({selector})")
        page.screenshot(path=str(out / f"event-{name}.png"))
    page.goto(f"{base}/demo/?device=wall&time=day")
    wait_ready(page)
    page.locator("[data-event=note]").click()
    page.locator("#note-text").fill("Smoke test says hi")
    page.locator("#note-form button[type=submit]").click()
    reached = until(lambda: "kitchen-window" in (page.locator("#frame").get_attribute("src") or "")
                    and frame_of(page).locator("text=Smoke test says hi").count() > 0, 20)
    checks.check(reached, "events: a note reaches the kitchen screen")
    page.goto(f"{base}/demo/?device=wall&event=timer")
    wait_ready(page)
    checks.check(has(frame_of(page), ".hd-win__attn-stop", 12000), "events: ?event=timer starts it from the link")
    ctx.close()

    # Setup, simulated: a code on a new screen, adopted in the admin.
    ctx, page = new_page()
    page.goto(f"{base}/demo/?device=setup&setup=pair")
    wait_ready(page)
    code = ""

    def shown_code() -> bool:
        nonlocal code
        for frame in page.frames:
            if frame.url.rstrip("/").endswith("/pair"):
                code = (frame.locator("#code").text_content() or "").strip()
        return bool(re.fullmatch(r"[A-Z0-9]{3}-[A-Z0-9]{3}", code))

    until(shown_code, 15)
    checks.check(bool(re.fullmatch(r"[A-Z0-9]{3}-[A-Z0-9]{3}", code)), f"setup: the new screen shows a pairing code ({code})")
    until(lambda: page.locator(".browser iframe" + LIVE).first.element_handle().content_frame()
          .get_by_role("button", name="Adopt").count() > 0, 15)
    page.evaluate("() => window.demoStage.typeCode({ all: true })")
    paired = until(lambda: page.locator(".pane.is-arrived").count() == 1
                   and any("/dashboards/kitchen-window" in f.url for f in page.frames), 20)
    checks.check(paired, "setup: adopted in the admin, the screen appears with its board")
    page.screenshot(path=str(out / "setup-pair.png"))
    for step, words in (("ha", "Do you use Home Assistant?"), ("have", "What else do you have?"), ("starter", "Use this board")):
        page.goto(f"{base}/demo/?device=setup&setup={step}")
        wait_ready(page)

        def admin_text() -> str:
            return page.locator(".browser iframe" + LIVE).first.element_handle().content_frame().locator("body").inner_text()

        seen = until(lambda: words in admin_text(), 15)
        checks.check(seen and "Not in the demo house" not in admin_text(), f"setup: {step} shows the guide's own step ({words!r})")
        page.screenshot(path=str(out / f"setup-{step}.png"))
    ctx.close()

    # Build a board: the room editor in memory, the screens beside it follow.
    ctx, page = new_page()
    page.goto(f"{base}/demo/?device=build&room=living_room")
    wait_ready(page)

    def wall_tiles() -> int:
        return page.locator(".pane--wall iframe" + LIVE).first.element_handle().content_frame().locator(".hd-win__tile").count()

    until(lambda: wall_tiles() > 0, 15)
    before = wall_tiles()
    admin = page.locator(".browser iframe" + LIVE).first.element_handle().content_frame()
    removed = False
    try:
        # The room editor's own rows: its tiles table, under the room's drawer.
        editor = admin.locator("table:has(button[aria-label='Move up'])").first
        editor.get_by_role("button", name="Remove").first.click(timeout=15000)
        admin.get_by_role("button", name=re.compile("Publish changes|Create and publish")).first.click(timeout=5000)
        removed = True
    except Exception:  # noqa: BLE001
        pass
    until(lambda: wall_tiles() == before - 1, 20)
    after = wall_tiles()
    checks.check(removed and after == before - 1, f"build: a tile removed and published reaches the wall ({before} -> {after})")
    checks.check(page.locator(".previews iframe").count() >= 3, "build: live previews on a wall, a tablet and a phone")
    page.screenshot(path=str(out / "build.png"))
    ctx.close()

    # A phone: the stage first, nothing wider than the screen, the phone by default.
    ctx, page = new_page(390, 844, is_mobile=True, has_touch=True, device_scale_factor=2)
    page.goto(f"{base}/demo/?time=day")
    wait_ready(page)
    if page.locator("[data-tour=skip]").count():
        page.locator("[data-tour=skip]").click()
    wide = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    checks.check(wide <= 1, f"phone: no sideways scroll ({wide}px)")
    checks.check(page.locator("button[data-device=phone][aria-checked=true]").count() == 1, "phone: opens on the phone")
    page.screenshot(path=str(out / "phone-landing.png"), full_page=True)
    ctx.close()

    # The keyboard and a screen reader: names on everything, arrows in a radio group.
    ctx, page = new_page()
    page.goto(f"{base}/demo/?device=wall")
    wait_ready(page)
    unnamed = page.evaluate("""() => [...document.querySelectorAll('button, a, select, input, iframe')]
      .filter((n) => n.offsetParent !== null)
      .filter((n) => !(n.getAttribute('aria-label') || n.title || n.textContent.trim() || n.labels?.length || n.querySelector('img[alt]')))
      .map((n) => n.outerHTML.slice(0, 80))""")
    checks.check(not unnamed, f"a11y: every control has a name ({unnamed[:3]})")
    page.locator("button[data-device=wall]").focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(300)
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(300)
    focused = page.evaluate("() => document.activeElement?.dataset?.device ?? null")
    checks.check(page.locator("button[data-device=bedside][aria-checked=true]").count() == 1 and focused == "bedside",
                 f"a11y: arrow keys move through the screens, focus kept ({focused})")
    ctx.close()


#: The day paper of the gallery theme the checks below publish: no shipped theme has it.
GALLERY_PAPER = "#123456"


def gallery_checks(new_page, base, out: Path, checks: Checks) -> None:
    """A gallery entry (?gallery=<id>, the docs site's "Try in the demo"): a board
    in its closest room and screen, a theme worn itself. The gallery is published
    beside the demo (../gallery/, tools/gallery/gallery_index.py), not in this
    build: a stand-in is served there, its theme compiled from a shipped one."""
    compiled = json.loads((Path(SITE) / "demo/themes/linen.json").read_text())
    compiled = {**compiled, "id": "smoke-theme", "name": "Smoke theme",
                "attrs": {**compiled["attrs"], "world": "smoke-theme"},
                "stages": {**compiled["stages"], "day": {**compiled["stages"]["day"], "--hd-bg": GALLERY_PAPER}}}
    entry = {"license": "CC0-1.0", "author": "someone", "requires": [], "demo": None, "based_on": None}
    index = {"format": "homeframe-gallery-index/v1", "entries": [
        {**entry, "id": "smoke-board", "kind": "board", "title": "Counter top",
         "description": "Recipes and timers by the kitchen counter.", "devices": ["tablet", "wall"]},
        {**entry, "id": "smoke-theme", "kind": "theme", "title": "Smoke theme",
         "description": "A test theme.", "devices": ["wall"], "based_on": "linen"},
    ]}
    published = {"/gallery/index.json": index, "/gallery/smoke-theme/theme.json": compiled}

    def answer(route) -> None:
        path = route.request.url.split(PREFIX, 1)[-1].split("?", 1)[0]
        body = published.get(path)
        if body is None:
            route.fulfill(status=404, body="")
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    ctx, page = new_page()
    page.route(f"**{PREFIX}/gallery/**", answer)
    page.goto(f"{base}/demo/?gallery=smoke-board&time=day")
    wait_ready(page)
    src = page.locator("#frame").get_attribute("src") or ""
    checks.check("kitchen-window" in src and "as=tablet" in src,
                 f"gallery: a board shows in its closest room and screen ({src.split('/')[-1][:70]})")
    checks.check("gallery=smoke-board" in page.url, "gallery: the link keeps the entry")
    page.screenshot(path=str(out / "gallery-board.png"))

    page.goto(f"{base}/demo/?gallery=smoke-theme&time=day")
    wait_ready(page)
    checks.check(page.locator('[data-theme-id="gallery:smoke-theme"][aria-checked=true]').count() == 1,
                 "gallery: a theme is offered, and chosen, beside the shipped ones")
    checks.check("theme=draft" in (page.locator("#frame").get_attribute("src") or ""),
                 "gallery: the screen waits for the theme rather than wearing another first")
    paper = ""

    def worn() -> bool:
        nonlocal paper
        paper = frame_of(page).evaluate(
            "() => getComputedStyle(document.documentElement).getPropertyValue('--hd-bg').trim()")
        return paper.lower() == GALLERY_PAPER

    checks.check(until(worn, 10), f"gallery: the screen wears the theme itself ({paper})")
    checks.check("theme=" not in page.url.split("?")[-1].replace("gallery=", ""),
                 "gallery: the link names the entry, not a theme")
    page.screenshot(path=str(out / "gallery-theme.png"))
    ctx.close()


def webkit_checks(pw, base, out: Path, checks: Checks, errors, outside, origin) -> None:
    """Safari's engine, at an iPhone's size: the landing page and its phone draw."""
    try:
        browser = pw.webkit.launch()
    except Exception as error:  # noqa: BLE001
        checks.check(False, f"webkit: launches ({str(error).splitlines()[0][:80]})")
        return
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                              device_scale_factor=3)
    page = ctx.new_page()
    watch(page, origin, errors, outside)
    page.goto(f"{base}/demo/?device=phone&time=day")
    checks.check(wait_ready(page, 40) and has(frame_of(page), ".hd-canvas > *", 20000), "webkit: the phone draws on an iPhone-sized page")
    wide = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    checks.check(wide <= 1, f"webkit: no sideways scroll ({wide}px)")
    page.screenshot(path=str(out / "webkit-phone.png"))
    ctx.close()
    browser.close()


def main(site: Path, out: Path) -> int:
    global SITE  # noqa: PLW0603 - the landing checks read the built site's themes.json
    SITE = str(site)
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
                after, tries = switch_light(page, before)
                if tries > 1 and after != before:
                    print(f"  WARN: wall: the light switched on the second tap ({before} -> {after}): "
                          "the first was not taken within the wait")
                checks.check(before != after, f"wall: tapping a light switches it ({before} -> {after})")
            ctx.close()

        landing_checks(browser, base, out, checks, errors, outside, origin)
        mouse_checks(browser, base, out, checks, errors, outside, origin)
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

        webkit_checks(pw, base, out, checks, errors, outside, origin)
    server.shutdown()

    real = [e for e in errors if "favicon" not in e and "Failed to load resource" not in e]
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
