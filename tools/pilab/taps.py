#!/usr/bin/env python3
"""Does a tap on a tile still reach it? (#189, "taps do nothing")

Drives a panel page in a Chromium that is already running with a debugging
port, the way a 5-inch touch panel would: 800x480, touch only. For each state
it puts the page in (a theme, a reload refused by the reload limit, rest and
wake) it taps a light tile with real touch events and reports, per tap:

- which element the tap landed on (elementFromPoint at the tile's center);
- which of pointerdown / touchstart / touchend / click reached the page's own
  handlers, and which were canceled before them (a capture listener
  swallowing the gesture);
- whether the page sent a service call over its socket.

    taps.py --server http://127.0.0.1:8080 --cdp 127.0.0.1:9222 \
            --screen living-room --token <the screen's token>

Stdlib only; the CDP client is tools/uiqa/cdp.py.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "uiqa"))
import cdp  # noqa: E402

# Installed before any page script: listeners on `window`, capture phase first
# (sees every event), and bubble phase last (sees only what nothing stopped).
PROBE = r"""
(() => {
  if (window.__pilab) return;
  const log = [];
  window.__pilab = { log, sent: [] };
  for (const name of ['pointerdown', 'pointerup', 'touchstart', 'touchend', 'click']) {
    window.addEventListener(name, (e) => {
      const t = e.target;
      log.push({ phase: 'capture', type: name, t: Date.now(),
        target: t && t.tagName ? (t.tagName.toLowerCase() + (t.className && t.className.baseVal === undefined ? '.' + String(t.className).split(' ').filter(Boolean).slice(0, 3).join('.') : '')) : String(t) });
    }, { capture: true });
    window.addEventListener(name, (e) => {
      log.push({ phase: 'bubble', type: name, t: Date.now(), prevented: e.defaultPrevented });
    }, { capture: false });
  }
  const Native = window.WebSocket;
  const send = Native.prototype.send;
  Native.prototype.send = function (data) {
    try { if (typeof data === 'string') window.__pilab.sent.push({ t: Date.now(), data: data.slice(0, 400) }); } catch {}
    return send.apply(this, arguments);
  };
})();
"""

# The first tile that is a light switch someone can press, by what a person
# sees: its accessible name or text mentions the wanted words.
FIND_TILE = r"""
((want) => {
  const words = want.toLowerCase();
  const seen = new Set();
  const all = [];
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) walk(el.shadowRoot);
      all.push(el);
    }
  };
  walk(document);
  const label = (el) => ((el.getAttribute && (el.getAttribute('aria-label') || '')) + ' ' + (el.textContent || '')).toLowerCase();
  const pressable = (el) => el.matches && el.matches('button, [role=button], [role=switch], [tabindex], a');
  let best = null;
  for (const el of all) {
    if (seen.has(el) || !pressable(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 24 || r.height < 24 || r.bottom <= 0 || r.top >= innerHeight) continue;
    const l = label(el);
    if (!l.includes(words)) continue;
    if (!best || r.width * r.height < best.area) best = { el, area: r.width * r.height, r, l };
  }
  if (!best) return null;
  const vis = { left: Math.max(0, best.r.left), top: Math.max(0, best.r.top), right: Math.min(innerWidth, best.r.right), bottom: Math.min(innerHeight, best.r.bottom) };
  const x = Math.round((vis.left + vis.right) / 2), y = Math.round((vis.top + vis.bottom) / 2);
  const shown = Math.round(100 * ((vis.right - vis.left) * (vis.bottom - vis.top)) / (best.r.width * best.r.height));
  let top = document.elementFromPoint(x, y);
  while (top && top.shadowRoot && top.shadowRoot.elementFromPoint(x, y) && top.shadowRoot.elementFromPoint(x, y) !== top) top = top.shadowRoot.elementFromPoint(x, y);
  const name = (el) => el ? el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ').filter(Boolean).slice(0, 3).join('.') : '') : null;
  const inside = top && (best.el === top || best.el.contains(top) || (top.getRootNode().host && best.el.contains(top.getRootNode().host)));
  return { x, y, tile: name(best.el), label: best.l.trim().replace(/\s+/g, ' ').slice(0, 60), top: name(top), covered: !inside, shown,
           rect: [Math.round(best.r.left), Math.round(best.r.top), Math.round(best.r.width), Math.round(best.r.height)],
           pressed: best.el.getAttribute('aria-pressed') ?? best.el.getAttribute('aria-checked') };
})
"""

# The open sheet (a modal dialog), with a switch in it and its close button.
DIALOG = r"""
(() => {
  // What is on top in the middle of the screen, if that is a dialog.
  const top = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
  const d = top && top.closest('[role=dialog]');
  if (!d) return null;
  const mid = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); return r.width ? [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)] : null; };
  const r = d.getBoundingClientRect();
  const seen = (el) => !el.hidden && el.getBoundingClientRect().width > 0;
  const sw = [...d.querySelectorAll('[role=switch], [class*="switch"]')].find(seen);
  const close = [...d.querySelectorAll('[aria-label=Close]')].find(seen);
  return { name: d.getAttribute('aria-label'), rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
           switch: mid(sw), close: mid(close) };
})()
"""

STATE = r"""
(() => {
  const html = document.documentElement;
  const q = (s) => !!document.querySelector(s);
  return {
    world: html.dataset.world ?? html.getAttribute('data-theme-world') ?? null,
    theme: html.dataset.theme ?? null,
    attrs: Object.fromEntries([...html.attributes].map((a) => [a.name, a.value.slice(0, 40)])),
    saver: q('.hd-saver, .hd-screensaver, [data-saver]'),
    reloads: (() => { try { return JSON.parse(localStorage.getItem('hd.reloads') || '[]').length; } catch { return -1; } })(),
    ready: document.readyState,
  };
})()
"""


class Admin:
    """The admin API, signed in as the demo's admin."""

    def __init__(self, base: str, user: str, password: str) -> None:
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        out = self.call("POST", "/api/auth/login", {"username": user, "password": password})
        self.csrf = out["csrf_token"]

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode())
        req.add_header("Content-Type", "application/json")
        if getattr(self, "csrf", None):
            req.add_header("X-CSRF-Token", self.csrf)
        try:
            with self.opener.open(req, timeout=30) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path}: {e.code} {e.read()[:300]!r}") from None


class Panel:
    def __init__(self, cdp_addr: str, url: str | None, want: str, size: tuple[int, int],
                 touch_cmd: str | None = None) -> None:
        """`url` None: the page already on the browser (a real kiosk), reloaded
        once so the probe is in it. `touch_cmd`: a command that taps the real
        (or virtual) touchscreen at {x} {y}, in place of the browser's own
        synthetic touch; the window is then left at its real size."""
        host, port = cdp_addr.rsplit(":", 1)
        self.host, self.port, self.url, self.want, self.size = host, int(port), url, want, size
        self.touch_cmd = touch_cmd
        # One tab, reused: tabs left over from an earlier run hold sockets and
        # CPU, and a tab opened behind another is throttled.
        tabs = cdp.pages(host, int(port))
        for stale in tabs[1:]:
            urllib.request.urlopen(f"http://{host}:{port}/json/close/{stale['id']}", timeout=10).close()
        if tabs:
            page = tabs[0]
        else:
            with urllib.request.urlopen(urllib.request.Request(
                    f"http://{host}:{port}/json/new?about:blank", method="PUT"), timeout=10) as r:
                page = json.load(r)
        self.c = cdp.Conn(page["webSocketDebuggerUrl"], host=host, port=self.port)
        self.console: list[str] = []
        self.c.on("Runtime.consoleAPICalled", lambda p: self.console.append(
            " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]))
        setup = [("Page.enable", {}), ("Runtime.enable", {}), ("Page.bringToFront", {}),
                 ("Page.addScriptToEvaluateOnNewDocument", {"source": PROBE})]
        if not touch_cmd:
            setup += [
                ("Emulation.setDeviceMetricsOverride",
                 {"width": size[0], "height": size[1], "deviceScaleFactor": 1, "mobile": False}),
                ("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}),
                ("Emulation.setEmitTouchEventsForMouse", {"enabled": False}),
            ]
        for method, params in setup:
            self.c.call(method, params)
        if url:
            self.c.call("Page.navigate", {"url": url})
        else:
            self.c.call("Page.reload", {})
        self.settle()

    def ev(self, expr: str):
        return self.c.evaluate(expr)

    def settle(self, seconds: float = 6.0) -> None:
        """Wait for a document that has the tile."""
        end = time.time() + 40
        time.sleep(1.0)
        while time.time() < end:
            try:
                if self.ev(f"{FIND_TILE}({json.dumps(self.want)})"):
                    break
            except Exception:  # noqa: BLE001 - mid-navigation
                pass
            time.sleep(0.5)
        time.sleep(seconds)

    def state(self) -> dict:
        return self.ev(STATE)

    def touch(self, x: int, y: int) -> dict:
        """One finger down and up at a point; what the page saw of it."""
        self.ev("window.__pilab.log.length = 0; window.__pilab.sent.length = 0; 0")
        if self.touch_cmd:
            subprocess.run(self.touch_cmd.format(x=x, y=y), shell=True, check=True, timeout=60)  # noqa: S602
            time.sleep(3.0)
        else:
            point = [{"x": x, "y": y, "radiusX": 6, "radiusY": 6, "force": 1, "id": 1}]
            self.c.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": point})
            time.sleep(0.07)
            self.c.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            time.sleep(1.5)
        got = self.ev("({log: window.__pilab.log, sent: window.__pilab.sent})")
        cap = [e["type"] for e in got["log"] if e["phase"] == "capture"]
        bub = [e["type"] for e in got["log"] if e["phase"] == "bubble"]
        target = next((e["target"] for e in got["log"] if e["phase"] == "capture"), None)
        calls = [s["data"] for s in got["sent"] if '"activity"' not in s["data"]]
        if "click" in cap and "click" not in bub:
            why = "SWALLOWED (click stopped before the page's handlers)"
        elif not cap:
            why = "NOTHING ARRIVED (the page saw no event at all)"
        elif "click" not in cap:
            why = "NO CLICK (the gesture made no click)"
        else:
            why = ""
        return {"at": [x, y], "target": target, "capture": cap, "bubble": bub, "sent": calls, "why": why}

    def dialog(self) -> dict | None:
        return self.ev(DIALOG)

    def tap(self, label: str) -> dict:
        """The whole errand: tile, the sheet it opens, a switch in it, close."""
        out: dict = {"label": label, "steps": []}

        def done(verdict: str) -> dict:
            out["verdict"] = verdict
            print(json.dumps(out), flush=True)
            return out

        if self.dialog():   # left open by an earlier failure
            self.ev("document.querySelector('[role=dialog] [aria-label=Close]')?.click(); 0")
            time.sleep(1)
        tile = self.ev(f"{FIND_TILE}({json.dumps(self.want)})")
        if not tile:
            out["state"] = self.state()
            return done("NO TILE")
        if tile["covered"] and "screensaver" in (tile["top"] or ""):
            # The screen is resting: the first touch wakes it and goes no
            # further, by design. Said, then the errand starts on the board.
            w = self.touch(tile["x"], tile["y"])
            out["woke"] = {"resting_as": tile["top"], "wake_tap": w["why"] or "delivered"}
            tile = self.ev(f"{FIND_TILE}({json.dumps(self.want)})") or tile
        out["tile"] = {k: tile[k] for k in ("tile", "rect", "shown", "top")}
        if tile["covered"]:
            return done(f"TILE COVERED by {tile['top']}")
        t = self.touch(tile["x"], tile["y"])
        out["steps"].append({"step": "tile", **{k: t[k] for k in ("at", "target", "why")}, "sent": len(t["sent"])})
        if t["why"]:
            return done(f"tile: {t['why']}")
        sheet = self.dialog()
        if not sheet:
            if t["sent"]:
                return done("ok (the tile itself sent a call)" + self._clipped(tile))
            return done("tile: CLICK DELIVERED, NOTHING HAPPENED")
        out["sheet"] = {k: sheet[k] for k in ("name", "rect")}
        if sheet.get("switch"):
            t = self.touch(*sheet["switch"])
            out["steps"].append({"step": "switch", **{k: t[k] for k in ("at", "target", "why")}, "sent": t["sent"][:1]})
            if t["why"] or not t["sent"]:
                return done(f"switch: {t['why'] or 'CLICK DELIVERED, NO SERVICE CALL'}")
        else:
            return done("sheet: NO SWITCH IN IT")
        sheet = self.dialog() or sheet
        if sheet.get("close"):
            t = self.touch(*sheet["close"])
            out["steps"].append({"step": "close", **{k: t[k] for k in ("at", "target", "why")}})
            if self.dialog():
                return done(f"close: {t['why'] or 'SHEET STILL OPEN'}")
        return done("ok" + (" after a wake tap" if "woke" in out else "") + self._clipped(tile))

    @staticmethod
    def _clipped(tile: dict) -> str:
        return "" if tile["shown"] >= 100 else f" (only {tile['shown']}% of the tile is on screen)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", required=True)
    ap.add_argument("--cdp", default="127.0.0.1:9222")
    ap.add_argument("--page-server", help="the server's address as the browser reaches it (default: --server)")
    ap.add_argument("--screen", default="living-room")
    ap.add_argument("--token", help="the screen's token (not with --attach)")
    ap.add_argument("--attach", action="store_true",
                    help="use the page the browser already shows (a real kiosk), at its real size")
    ap.add_argument("--touch-cmd", help="tap the machine's touchscreen instead of the browser's synthetic "
                    "touch: a shell command with {x} and {y}")
    ap.add_argument("--tile", default="lights", help="words in the tile's name")
    ap.add_argument("--user", default="demo")
    ap.add_argument("--password", default="homeframe-demo")
    ap.add_argument("--size", default="800x480")
    ap.add_argument("--themes", default="artifact,bloom,mono")
    ap.add_argument("--refused", default="seasons,instrument,,artifact,bloom,paper,cinema",
                    help="themes assigned after the reload limit is reached (empty = none)")
    ap.add_argument("--skip-window", action="store_true",
                    help="do not wait out the 10-minute reload limit; age the page's reload log instead")
    ap.add_argument("--sweep", help="instead: wear each of these themes in turn (comma separated; "
                    "'all' = every theme the server lists) and tap under each")
    ap.add_argument("--screen-off", action="store_true",
                    help="instead: switch the screen off from the server (as the admin's and Home "
                    "Assistant's screen switch do), then use it")
    ap.add_argument("--rest", help="instead: rest the screen (idle, 60 s) in each of these modes "
                    "(comma separated: ambient,clock,black,photos,night) and use it after each")
    args = ap.parse_args()

    admin = Admin(args.server, args.user, args.password)
    size = tuple(int(n) for n in args.size.split("x"))
    if not args.attach and not args.token:
        ap.error("--token or --attach")
    url = None if args.attach else f"{(args.page_server or args.server).rstrip('/')}/panel?token={args.token}"
    panel = Panel(args.cdp, url, args.tile, size, touch_cmd=args.touch_cmd)
    results = []

    def assign(theme: str) -> None:
        admin.call("PUT", "/api/themes/assignments",
                   {"scope": "screen", "target": args.screen, "theme": theme or None})

    st = panel.state()
    print(json.dumps({"wearing": st["attrs"].get("data-th-world"), "reloads": st["reloads"], "class": st["attrs"].get("class")}), flush=True)

    if args.screen_off:
        return report(off_and_wake(panel, admin, args.screen))
    if args.rest:
        return report(rest_and_wake(panel, admin, args.screen, args.rest.split(",")))
    if args.sweep:
        names = args.sweep.split(",")
        if args.sweep == "all":
            names = [t["id"] for t in admin.call("GET", "/api/themes")["themes"]]
        for theme in names:
            # Never held back by the reload limit: this is about the themes.
            panel.ev("localStorage.removeItem('hd.reloads'); 0")
            assign(theme)
            time.sleep(36)
            panel.settle()
            st = panel.state()
            wearing = st["attrs"].get("data-th-world")
            results.append(panel.tap(f"theme {theme or 'none'} (wearing {wearing})"))
            results.append(panel.tap(f"theme {theme or 'none'}, second tap"))
        return report(results)
    results.append(panel.tap("first load"))
    results.append(panel.tap("first load, second tap"))

    for theme in [t for t in args.themes.split(",")]:
        assign(theme)
        # A reload waits for the panel to be idle (30 s since the last touch).
        time.sleep(36)
        panel.settle()
        st = panel.state()
        print(json.dumps({"theme": theme, "wearing": st["attrs"].get("data-th-world"), "reloads": st["reloads"]}), flush=True)
        results.append(panel.tap(f"theme {theme or 'none'} (reloaded)"))
        results.append(panel.tap(f"theme {theme or 'none'}, second tap"))

    refused = args.refused.split(",") if args.refused else []
    for theme in refused:
        assign(theme)
        time.sleep(34)
        st = panel.state()
        results.append(panel.tap(f"theme {theme or 'none'} assigned, reload refused (reloads={st['reloads']}, wearing {st['attrs'].get('data-th-world')})"))
    if refused:
        if args.skip_window:
            # What ten minutes does: the reload log's entries age out.
            panel.ev("localStorage.setItem('hd.reloads', JSON.stringify(JSON.parse(localStorage.getItem('hd.reloads')||'[]').map((t) => t - 11*60*1000))); 0")
            print(json.dumps({"note": "reload log aged 11 minutes; the page's own retry timer is not shortened"}), flush=True)
            assign(refused[-1])
            time.sleep(36)
        else:
            time.sleep(10 * 60 + 5)
        panel.settle()
        st = panel.state()
        print(json.dumps({"after_window": st["attrs"].get("data-th-world"), "reloads": st["reloads"], "console": panel.console[-6:]}), flush=True)
        results.append(panel.tap(f"after the reload limit lifted (theme {refused[-1]})"))
        results.append(panel.tap("after the reload limit lifted, second tap"))

    return report(results)


def report(results: list[dict]) -> int:
    bad = [r for r in results if not r["verdict"].startswith("ok")]
    clipped = sorted({r["label"] for r in results if "on screen" in r["verdict"]})
    print(json.dumps({"errands": len(results), "not_ok": [r["label"] + ": " + r["verdict"] for r in bad],
                      "tile_partly_off_screen": clipped}, indent=1))
    return 1 if bad else 0


REST_STATE = r"""
(() => {
  const html = document.documentElement;
  const layer = document.querySelector('.hd-screensaver, .hd-night, [data-rest]');
  return { classes: html.className, phase: html.dataset.phase ?? null,
           layer: layer ? (layer.className || layer.tagName) : null,
           idle_s: Math.round((window.__hdIdleLog?.at?.(-1)?.idle_ms ?? -1000) / 1000) };
})()
"""


def off_and_wake(panel: Panel, admin: Admin, screen: str) -> list[dict]:
    """The screen switched off from the server, then a person walks up."""
    out = []
    awake = panel.ev(REST_STATE)
    admin.call("POST", f"/api/panels/{screen}/screen", {"on": False})
    time.sleep(12)
    print(json.dumps({"screen": "off", "awake": awake, "resting": panel.ev(REST_STATE),
                      "server": admin.call("GET", f"/api/panels/{screen}/screen")}), flush=True)
    try:
        for n in (1, 2, 3, 4):
            r = panel.tap(f"screen switched off: tap {n}")
            print(json.dumps({"after_tap": n, "page": panel.ev(REST_STATE)}), flush=True)
            if n > 1 or r["verdict"].startswith("ok"):
                out.append(r)
            time.sleep(8)       # past the server's next look at the screen
    finally:
        admin.call("POST", f"/api/panels/{screen}/screen", {"on": True})
    return out


def rest_and_wake(panel: Panel, admin: Admin, screen: str, modes: list[str]) -> list[dict]:
    """Let the screen rest by its own idle setting, then use it: tap, tap, tap.

    The first tap on a resting screen wakes it and goes no further, by design
    (runtime/screensaver.js); the second must do the errand. A screen that
    rests as its own board looks awake while resting, so each is reported.
    """
    out = []
    panels = admin.call("GET", "/api/panels")
    panels = panels if isinstance(panels, list) else panels.get("panels", [])
    before = next(p for p in panels if p["id"] == screen)["screen"]
    try:
        for mode in modes:
            admin.call("PATCH", f"/api/panels/{screen}", {"screen": {**before, "idle_seconds": 60, "idle_mode": mode}})
            panel.touch(5, 5)          # the idle clock starts now
            awake = panel.ev(REST_STATE)
            time.sleep(80)
            resting = panel.ev(REST_STATE)
            print(json.dumps({"rest": mode, "awake": awake, "resting": resting}), flush=True)
            for n in (1, 2, 3):
                r = panel.tap(f"rest as {mode}: tap {n} after it rested")
                if n > 1 or r["verdict"].startswith("ok"):
                    out.append(r)
    finally:
        admin.call("PATCH", f"/api/panels/{screen}", {"screen": before})
    return out


if __name__ == "__main__":
    sys.exit(main())
