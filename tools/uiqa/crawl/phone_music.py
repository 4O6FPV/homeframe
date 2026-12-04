"""Music mode on a phone, and every phone sheet's hold on the page under it.

  python3 -m tools.uiqa.crawl.phone_music HARNESS_DIR OUT [--set fast|full] [--shots]

Run by the gate (gate.py, the phone board) and on its own for screenshots. The
crawl harness (frontend/src/harness/crawl-harness.js) runs a stand-in music
session (`?mm=`, pages/music-mode/mock.js): every press here lands on that
stand-in, nothing on a house.

What fails (each one line, as the gate prints them):

  MM-FIT    now playing does not fit one glass: the art, the title, the bar, the
            transport and the volume each wholly on it, with nothing to scroll
  MM-HEAD   the header's controls (close, the rooms chip, the menu) not wholly on
            the glass, or the rooms chip's words cut
  MM-NEST   more than one scroller in music mode (a list scrolling inside a page
            that scrolls)
  MM-TABS   a tab off the glass or its label cut
  MM-ROW    a queue row whose text has under half the row, or more than one
            button beside it (the grip and its menu)
  MM-END    "End music mode" not reachable from the menu, or ending without the
            confirm, or "Keep playing" ending it
  MM-AUDIT  the crawl's own audit (audit.js) on any music mode view: cut, off the
            glass, overlapping, covered, under the touch floor, under 11 px
  LEAK      a touch scroll inside an open sheet or screen, past its end and back,
            moved the page under it; or closing it did not put the page back
  SHEET     a phone sheet with a box scrolling inside it (the sheet scrolls), or
            its title under its Back or Close
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT = open(os.path.join(HERE, "audit.js")).read()

SAFARI = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")
CHROME_ANDROID = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")

# CSS viewports: the screen, and what Safari or Chrome leaves of it with their bars.
DEVICES = {
    "iphone13-safari": {"w": 390, "h": 664, "dpr": 3, "ua": SAFARI},
    "iphone13": {"w": 390, "h": 844, "dpr": 3, "ua": SAFARI},
    "promax-safari": {"w": 430, "h": 740, "dpr": 3, "ua": SAFARI},
    "promax": {"w": 430, "h": 932, "dpr": 3, "ua": SAFARI},
    "small": {"w": 375, "h": 667, "dpr": 2, "ua": SAFARI},
    "small-safari": {"w": 375, "h": 548, "dpr": 2, "ua": SAFARI},
    "android": {"w": 412, "h": 915, "dpr": 2.625, "ua": CHROME_ANDROID},
    "android-chrome": {"w": 412, "h": 839, "dpr": 2.625, "ua": CHROME_ANDROID},
    # A small Android (the sign-off's 360x640).
    "android-small": {"w": 360, "h": 640, "dpr": 3, "ua": CHROME_ANDROID},
    # On its side, Safari's bars up (FIT-8).
    "iphone13-landscape": {"w": 750, "h": 340, "dpr": 3, "ua": SAFARI},
}
# Where every phone sheet is opened and checked (check_sheets).
SHEET_DEVICES = ("iphone13-safari", "android-small")
STATES = ["start", "one", "two", "many", "long", "empty", "longqueue"]
PANES = ["queue", "rooms", "search", "playlists"]
SETS = {
    # scripts/ci.sh (about a minute a state): Safari's glass on the common iPhone
    # in the states that break layouts, the smallest glass and an Android in one each.
    "fast": {"iphone13-safari": ["start", "two", "long", "longqueue"], "small-safari": ["long"], "android-chrome": ["many"],
             "android-small": []},
    "sheets": {d: [] for d in SHEET_DEVICES},
    "landscape": {"iphone13-landscape": ["two", "long", "longqueue"]},
    "full": {**{d: STATES for d in DEVICES if "landscape" not in d and d != "android-small"},
             "android-small": ["two"], "iphone13-landscape": ["two", "long"]},
}

SCROLLERS = r"""(() => {
  const d = [...document.querySelectorAll('.hd-detail')].pop();
  if (!d) return [];
  return [d, ...d.querySelectorAll('*')].filter((e) => {
    if (!e.getBoundingClientRect().width || e.closest('[hidden]')) return false;
    const cs = getComputedStyle(e);
    return /(auto|scroll)/.test(cs.overflowY) && e.scrollHeight > e.clientHeight + 1;
  }).map((e) => [String(e.className).split(' ')[0], e.clientHeight, e.scrollHeight]);
})()"""

# Each named part's box, or null when it is not drawn.
BOXES = r"""((sels) => {
  const out = {};
  for (const [name, sel] of Object.entries(sels)) {
    const e = [...document.querySelectorAll(sel)].find((x) => x.getBoundingClientRect().width && !x.closest('[hidden]'));
    if (!e) { out[name] = null; continue; }
    const r = e.getBoundingClientRect();
    out[name] = { top: r.top, left: r.left, bottom: r.bottom, right: r.right, cut: e.scrollWidth > e.clientWidth + 1,
      text: (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 40) };
  }
  return out;
})(%s)"""

NOW_PARTS = {
    "art": ".hd-mm__art", "title": ".hd-mm__title", "progress": ".hd-mm__progress",
    "shuffle": ".hd-mm__transport .hd-mm__btn:first-child", "play": ".hd-mm__play",
    "repeat": ".hd-mm__transport .hd-mm__btn:last-child", "volume": ".hd-mm__volrow",
    "tabs": ".hd-mm__tabs",
}
HEAD_PARTS = {"close": ".hd-mm__close", "rooms": ".hd-mm__roomsbtn", "menu": ".hd-mm__menubtn"}

ROWS = r"""(() => [...document.querySelectorAll('.hd-mm__queue > .hd-mm__row')].slice(0, 12).map((row) => {
  const t = row.querySelector('.hd-mm__rowtext');
  const buttons = row.querySelectorAll(':scope > button, :scope > .hd-mm__rowacts button').length;
  return [Math.round(t.getBoundingClientRect().width), Math.round(row.getBoundingClientRect().width), buttons, row.querySelector('.hd-mm__rowtext b').textContent.slice(0, 30)];
}))()"""


def _inside(b, vw, vh):
    return b and b["top"] >= -1 and b["left"] >= -1 and b["bottom"] <= vh + 1 and b["right"] <= vw + 1


class Phone:
    def __init__(self, pw, port, device, shots=None, log=print):
        self.port, self.device, self.shots, self.log = port, device, shots, log
        d = DEVICES[device]
        self.vw, self.vh = d["w"], d["h"]
        self.browser = pw.chromium.launch()
        self.ctx = self.browser.new_context(viewport={"width": d["w"], "height": d["h"]}, device_scale_factor=d["dpr"],
                                            has_touch=True, is_mobile=True, user_agent=d["ua"], timezone_id="UTC")
        # Covers (/api/media/cover) drawn here: no network, no house.
        self.ctx.route("**/api/media/cover**", lambda route: route.fulfill(
            status=200, content_type="image/svg+xml", body=_cover(route.request.url)))
        self.page = None
        self.cdp = None

    def close(self):
        self.browser.close()

    def open(self, state, board="phone"):
        if self.page:
            self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(f"http://127.0.0.1:{self.port}/crawl/index.html?board={board}&touch=44&photo=1&mm={state}")
        self.page.wait_for_function("window.__crawlReady === true", timeout=30000)
        time.sleep(1.2)
        self.cdp = self.ctx.new_cdp_session(self.page)

    def ev(self, js):
        return self.page.evaluate(js)

    def tap_sel(self, sel):
        box = self.ev(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(sel)})]
          .find((x) => x.getBoundingClientRect().width && !x.closest('[hidden], [inert]'));
          if (!e) return null; e.scrollIntoView({{ block: 'nearest' }}); const r = e.getBoundingClientRect();
          return [r.x + r.width / 2, r.y + r.height / 2]; }})()""")
        if not box:
            return False
        self.page.touchscreen.tap(box[0], box[1])
        time.sleep(0.5)
        return True

    def swipe(self, x, y, dy, steps=12):
        """A finger's drag at (x, y): dy > 0 drags the content up (scrolls down).
        Real touch events (CDP), so the browser scrolls, chains and overscrolls
        as under a finger; a synthesized gesture did not scroll a pane at all."""
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for i in range(1, steps + 1):
            yy = max(1, min(self.vh - 1, y - dy * i / steps))
            self.cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": yy}]})
            time.sleep(0.016)
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        time.sleep(0.6)

    def shot(self, name):
        if self.shots:
            os.makedirs(self.shots, exist_ok=True)
            self.page.screenshot(path=os.path.join(self.shots, f"{self.device}-{name}.png"))

    def audit(self, where):
        a = self.ev(AUDIT)
        fails = []
        for what in ("sideways", "hardCut", "overlap", "covered", "small"):
            if a.get(what):
                fails.append(f"MM-AUDIT {where}: {what} {json.dumps(a[what])[:200]}")
        side = [o for o in a.get("offscreen", []) if o[2] < -1 or o[3] > a["vw"] + 1 or o[4] > a["vh"] + 1]
        if side:
            fails.append(f"MM-AUDIT {where}: off the glass {json.dumps(side)[:200]}")
        tiny = [t for t in a.get("tinyText", []) if t[2] < 11]
        if tiny:
            fails.append(f"MM-AUDIT {where}: under 11px {json.dumps(tiny)[:160]}")
        return fails

    # --- the background stays put --------------------------------------------
    def board_y(self):
        """Where the page is on the glass: read from the page itself, so a body
        pinned by the lock (scrollY 0, top -y) reads where it is seen."""
        return self.ev("Math.round(-document.getElementById('hd-root').getBoundingClientRect().top)")

    def held(self):
        return self.ev("document.documentElement.classList.contains('hd-scroll-locked')")

    def leak(self, where, x=None, y=None):
        """Scroll inside what is open past both ends; the page under it must not move."""
        before = self.board_y()
        x = self.vw / 2 if x is None else x
        y = self.vh / 2 if y is None else y
        # Past the end and past the top, from the middle and from the head
        # (where nothing scrolls, the drag that chained into the page on iOS).
        for yy, dy in ((y, 500), (y, 500), (y, -500), (y, -500), (y, -500), (30, 300)):
            self.swipe(x, yy, dy)
        after = self.board_y()
        fails = [] if after == before else [f"LEAK {where}: the page under it moved {before} -> {after}"]
        if not self.held():
            fails.append(f"LEAK {where}: the page is not held while it is open")
        return fails


def _cover(url):
    seed = sum(map(ord, url)) % 360
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="hsl({seed},55%,55%)"/><stop offset="1" stop-color="hsl({(seed + 70) % 360},45%,25%)"/></linearGradient></defs>'
            f'<rect width="600" height="600" fill="url(#g)"/><circle cx="300" cy="300" r="170" fill="none" stroke="rgba(255,255,255,.35)" stroke-width="18"/></svg>')


def open_music_mode(ph: Phone, state: str) -> bool:
    """From the page as a person does it: the mini player, else the house menu."""
    ph.ev("window.scrollTo(0, 240)")
    time.sleep(0.3)
    if state != "start" and ph.tap_sel(".hd-ph-mini__open"):
        pass
    elif not (ph.tap_sel(".hd-win__more") and ph.tap_sel("[data-entry='music-mode']")):
        return False
    time.sleep(0.6)
    return bool(ph.ev("!!document.querySelector('.hd-detail.hd-detail--musicmode')"))


def check_state(ph: Phone, state: str) -> list[str]:
    where = f"{ph.device} {state}"
    fails = []
    ph.open(state)
    if not open_music_mode(ph, state):
        return [f"MM-END {where}: music mode did not open"]
    page_y = ph.board_y()
    ph.shot(f"{state}-now")
    fails += ph.audit(f"{where} now")
    fails += ph.leak(f"{where} now")
    scrollers = ph.ev(SCROLLERS)
    if state == "start":
        if len(scrollers) > 1:
            fails.append(f"MM-NEST {where}: {scrollers}")
    else:
        if scrollers:
            fails.append(f"MM-FIT {where}: now playing scrolls {scrollers}")
        boxes = ph.ev(BOXES % json.dumps({**NOW_PARTS, **HEAD_PARTS}))
        for name in NOW_PARTS:
            if not _inside(boxes.get(name), ph.vw, ph.vh):
                fails.append(f"MM-FIT {where}: {name} not wholly on the glass {boxes.get(name)}")
        art = boxes.get("art")
        if art and ph.vh > ph.vw and (art["bottom"] - art["top"]) > 0.5 * ph.vh:
            fails.append(f"MM-FIT {where}: art {round(art['bottom'] - art['top'])} px of {ph.vh}")
        for name in HEAD_PARTS:
            b = boxes.get(name)
            if not _inside(b, ph.vw, ph.vh):
                fails.append(f"MM-HEAD {where}: {name} not wholly on the glass {b}")
            elif b["cut"] and name != "rooms":
                fails.append(f"MM-HEAD {where}: {name} cut")
        tabs = ph.ev(BOXES % json.dumps({f"tab{i}": f".hd-mm__tab:nth-child({i + 1})" for i in range(4)}))
        for k, b in tabs.items():
            if not _inside(b, ph.vw, ph.vh) or b["cut"]:
                fails.append(f"MM-TABS {where}: {k} {b}")
        # Every pane: fits, one scroller, no leak.
        for pane in PANES:
            if not ph.tap_sel(f".hd-mm__tab[aria-controls='hd-mm-pane-{pane}']"):
                fails.append(f"MM-TABS {where}: no {pane} tab")
                continue
            if pane == "search":
                ph.ev("""(() => { const f = document.querySelector('.hd-mm__search .hd-search__field');
                  if (!f) return; f.value = 'harbor'; f.dispatchEvent(new Event('input', { bubbles: true }));
                  f.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); f.blur(); })()""")
                time.sleep(0.8)
            if pane == "playlists":
                time.sleep(0.4)
            ph.shot(f"{state}-{pane}")
            fails += ph.audit(f"{where} {pane}")
            sc = ph.ev(SCROLLERS)
            if len(sc) > 1:
                fails.append(f"MM-NEST {where} {pane}: {sc}")
            fails += ph.leak(f"{where} {pane}")
            if pane == "queue":
                for title_w, row_w, buttons, text in ph.ev(ROWS):
                    if title_w < 0.5 * row_w or buttons > 2:
                        fails.append(f"MM-ROW {where}: '{text}' title {title_w}/{row_w} px, {buttons} buttons")
                        break
                if state == "longqueue":
                    for _ in range(3):
                        ph.swipe(ph.vw / 2, ph.vh * 0.7, 300)
                    if not ph.ev("document.querySelector('.hd-mm__panel').scrollTop"):
                        fails.append(f"MM-NEST {where}: a finger does not scroll up next")
                    ph.shot(f"{state}-queue-scrolled")
                    fails += ph.audit(f"{where} queue scrolled")
                # The row's menu: its verbs in a sheet, on the glass.
                if ph.tap_sel(".hd-mm__queue .hd-mm__rowmore"):
                    ph.shot(f"{state}-rowmenu")
                    fails += ph.audit(f"{where} row menu")
                    ph.tap_sel(".hd-mm__sheet .hd-mm__sheetcancel")
                elif state not in ("empty",):
                    fails.append(f"MM-ROW {where}: no row menu")
        ph.tap_sel(".hd-mm__tab[aria-controls='hd-mm-now']")
        # The rooms chip opens the rooms.
        if ph.tap_sel(".hd-mm__roomsbtn"):
            open_pane = ph.ev("document.querySelector('.hd-mm')?.dataset.pane")
            if open_pane != "rooms":
                fails.append(f"MM-HEAD {where}: the rooms chip opened {open_pane}")
            ph.tap_sel(".hd-mm__tab[aria-controls='hd-mm-now']")
        # End: behind the menu and a confirm; Keep playing keeps it.
        if not ph.tap_sel(".hd-mm__menubtn"):
            fails.append(f"MM-END {where}: no menu")
        else:
            ph.shot(f"{state}-menu")
            fails += ph.audit(f"{where} menu")
            if not ph.tap_sel(".hd-mm__sheet [data-act='end']"):
                fails.append(f"MM-END {where}: no End music mode in the menu")
            else:
                shown = ph.ev("!!document.querySelector('.hd-mm__confirm:not([hidden])')")
                if not shown:
                    fails.append(f"MM-END {where}: ended without a confirm")
                else:
                    ph.shot(f"{state}-confirm")
                    fails += ph.audit(f"{where} confirm")
                    ph.tap_sel(".hd-mm__confirm:not([hidden]) .hd-mm__textbtn")
                    if not ph.ev("window.__hf.music.state.active"):
                        fails.append(f"MM-END {where}: Keep playing ended it")
    # Close: the page is where it was.
    ph.tap_sel(".hd-mm__close") or ph.tap_sel(".hd-detail__close")
    time.sleep(0.5)
    if ph.ev("!!document.querySelector('.hd-detail')"):
        fails.append(f"MM-END {where}: close left music mode open")
    elif ph.board_y() != page_y:
        fails.append(f"LEAK {where}: closed onto the page at {ph.board_y()}, not {page_y}")
    return fails


# The top sheet's vertical scrollers, and whether its title is under Back or Close.
SHEET_SHAPE = r"""(() => {
  const ov = [...document.querySelectorAll('.hd-win__overlay')].filter((o) => o.getBoundingClientRect().width
    && !o.closest('.is-parked, .is-closing, .is-covered') && !o.matches('.is-parked, .is-closing, .is-covered')).pop();
  const sheet = ov && ov.querySelector(':scope > .hd-win__sheet');
  if (!sheet) return null;
  const scrollers = [sheet, ...sheet.querySelectorAll('*')].filter((e) => {
    if (!e.getBoundingClientRect().height || e.closest('[hidden]')) return false;
    const cs = getComputedStyle(e);
    return /(auto|scroll)/.test(cs.overflowY) && e.scrollHeight > e.clientHeight + 2;
  }).map((e) => [String(e.className).split(' ')[0], e.clientHeight, e.scrollHeight]);
  const box = (e) => e && !e.hidden && e.getBoundingClientRect().width ? e.getBoundingClientRect() : null;
  const title = box(sheet.querySelector(':scope > .hd-win__section:first-of-type > .hd-win__section-title'));
  const hits = [];
  for (const sel of [':scope > .hd-win__back', ':scope > .hd-win__close']) {
    const b = box(sheet.querySelector(sel));
    if (!b || !title) continue;
    // The title's words, not its line: its text box.
    const t = sheet.querySelector(':scope > .hd-win__section:first-of-type > .hd-win__section-title');
    const r = document.createRange(); r.selectNodeContents(t); const w = r.getBoundingClientRect();
    const ox = Math.min(b.right, w.right) - Math.max(b.left, w.left), oy = Math.min(b.bottom, w.bottom) - Math.max(b.top, w.top);
    if (ox > 8 && oy > 8) hits.push(`${sel.slice(16)} ${Math.round(ox)}x${Math.round(oy)}`);
  }
  return { scrollers, hits };
})()"""


def sheet_shape(ph: Phone, key: str) -> list[str]:
    got = ph.ev(SHEET_SHAPE)
    if not got:
        return []
    fails = []
    # The sheet scrolls, and only the sheet: a box scrolling inside it is a
    # page in a page (Find music's 427 px window over 2603 px, 2026-11-28).
    inner = [sc for sc in got["scrollers"] if sc[0] != "hd-win__sheet"]
    if inner:
        fails.append(f"SHEET {ph.device} {key}: a box scrolls inside the sheet {inner}")
    if got["hits"]:
        fails.append(f"SHEET {ph.device} {key}: the title is under {', '.join(got['hits'])}")
    return fails


def check_sheets(ph: Phone) -> list[str]:
    """Every sheet the phone's house menu opens holds the page still."""
    fails = []
    ph.open("two")
    ph.ev("window.scrollTo(0, 240)")
    time.sleep(0.3)
    if not ph.tap_sel(".hd-win__more"):
        return ["LEAK sheets: no house menu"]
    fails += ph.leak(f"{ph.device} sheet house")
    entries = ph.ev("[...document.querySelectorAll('[data-entry]')].filter((e) => e.getBoundingClientRect().width && !e.closest('.is-parked, [hidden]')).map((e) => e.dataset.entry)")
    for key in entries:
        # Not sheets: a photo picks a file; Dinner's ready sends and closes the menu.
        if key in ("photo", "dinner"):
            continue
        ph.open("two")
        ph.ev("window.scrollTo(0, 240)")
        time.sleep(0.3)
        if not (ph.tap_sel(".hd-win__more") and ph.tap_sel(f"[data-entry='{key}']")):
            continue
        time.sleep(0.8)
        y0 = ph.board_y()
        ph.shot(f"sheet-{key}")
        fails += sheet_shape(ph, key)
        fails += ph.leak(f"{ph.device} sheet {key}")
        # Back to the page: the page where it was.
        for _ in range(3):
            if not (ph.tap_sel(".hd-mm__close") or ph.tap_sel(".hd-detail__close")
                    or ph.tap_sel(".hd-win__overlay:not(.is-parked):not(.is-closing) > .hd-win__sheet > .hd-win__close")):
                break
            time.sleep(0.4)
        if ph.board_y() != y0:
            fails.append(f"LEAK {ph.device} sheet {key}: closed onto the page at {ph.board_y()}, not {y0}")
    # A room's sheet and a camera's, from the page itself.
    for sel in (".hd-ph__room-open", ".hd-ph__cam"):
        ph.open("two")
        ph.ev(f"document.querySelector({json.dumps(sel)})?.scrollIntoView({{ block: 'center' }})")
        time.sleep(0.3)
        if ph.tap_sel(sel):
            time.sleep(0.6)
            y0 = ph.board_y()
            fails += ph.leak(f"{ph.device} sheet {sel}")
            ph.tap_sel(".hd-win__overlay:not(.is-parked):not(.is-closing) > .hd-win__sheet > .hd-win__close") or ph.tap_sel(".hd-detail__close")
            time.sleep(0.4)
            if ph.board_y() != y0:
                fails.append(f"LEAK {ph.device} sheet {sel}: closed onto the page at {ph.board_y()}, not {y0}")
    return fails


def run(pw, port, which="fast", shots=None, log=print, sheets=True, devices=None, states=True) -> list[str]:
    """Every device of the set (or only `devices`), each in its own browser.
    `states=False`: the sheets alone (each opens its own state; the parallel
    gate runs a phone's sheets as a job of its own)."""
    fails = []
    for device, device_states in SETS[which].items():
        if devices is not None and device not in devices:
            continue
        if not states and not (sheets and device in SHEET_DEVICES):
            continue
        ph = Phone(pw, port, device, shots=shots, log=log)
        try:
            for state in (device_states if states else []):
                t0 = time.time()
                got = check_state(ph, state)
                log(f"[phone-music] {device} {state}: {len(got)} failures, {round(time.time() - t0)} s")
                fails += got
            if sheets and device in SHEET_DEVICES:
                got = check_sheets(ph)
                log(f"[phone-music] {device} sheets: {len(got)} failures")
                fails += got
        finally:
            ph.close()
    return fails


def main(argv=None) -> int:
    from .gate import serve
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("harness")
    ap.add_argument("out")
    ap.add_argument("--set", default="fast", choices=list(SETS))
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--no-sheets", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    srv, port = serve(args.harness)
    with sync_playwright() as pw:
        fails = run(pw, port, args.set, log=lambda s: print(s, flush=True), shots=os.path.join(args.out, "shots") if args.shots else None,
                    sheets=not args.no_sheets)
    srv.shutdown()
    for f in fails:
        print("  ", f)
    json.dump(fails, open(os.path.join(args.out, "phone-music.json"), "w"), indent=1)
    print("PHONE-MUSIC " + ("RED" if fails else "GREEN"), len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
