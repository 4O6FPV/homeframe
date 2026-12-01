"""The sign-off's "real phone" checks (docs/UI-SIGNOFF.md), as far as WebKit
emulation reaches: Playwright's WebKit (Safari's engine) at iPhone glasses.

  python3 -m tools.uiqa.crawl.webkit_phone OUT --harness DIR [--server URL] [--checks 1,2,3,4,5,6]

Two targets, each only for what needs it:

  --harness DIR   the crawl page (scripts/uiqa-crawl.sh builds it): the fixture
                  house, nothing sent anywhere. Checks 3, 4 and 6.
  --server URL    a real Homeframe with the demo house (deploy/Dockerfile
                  `--target demo`): its own sign-in, its socket, its network
                  traffic. Checks 1, 2, 4 (the served pages) and 5. Reached
                  through tools/uiqa/crawl/authgate.py, a stand-in for
                  Authelia behind the proxy and for the phone's network.

The checks (each failure printed as `WK-<n> <device> <variant>: ...`):

  WK-1  Session lapse. Signed in, then the sign-in ends while the page is up:
        (a) Homeframe's own session revoked elsewhere, (b) the proxy's
        session lapsed, (c) both. Back on screen, the page must reach a
        sign-in page within SIGNIN_S, never say "Offline since" and never
        show JSON; signing in lands on the board again.
  WK-2  Resume after 10+ minutes in the background. Hidden (visibilitychange,
        pagehide, freeze), the network gone, the clock frozen and then 10.5
        minutes later; the network back and the page shown. The pill must
        never say "Offline since" once it is shown, it must be connected and
        hear a fresh state snapshot within FRESH_S. Variants: the socket
        dropped while away, the socket left open with nothing behind it (a
        phone that changed networks), timers first or the page shown first,
        and a back-forward cache restore.
  WK-3  The keyboard over a field (Recipes search, Find music search, Send a
        photo caption). The field focused, the keyboard is emulated as the
        bottom 45% of the glass: a layout viewport 55% tall, the field brought
        into view in its scroller as Safari does on focus. The field and its
        button must be wholly on what is left, nothing behind it scrolled, and
        the field still focused and typing. (iOS keeps the layout and pans the
        visual viewport instead: not emulated.)
  WK-4  Pinch-zoom. WebKit here cannot pinch (no visual-viewport scale
        control without the iOS shell): what is checked is what decides
        whether a page comes back to 100 %: the meta viewport lets a person
        zoom and asks for initial-scale=1, no field a person types into is
        under 16 px (iOS zooms on focus and never zooms back), focusing each
        one leaves visualViewport.scale at 1, and no big surface turns
        pinch off with touch-action.
  WK-5  Cellular / Low Data Mode. A slow cellular link (authgate throttle) and
        Wi-Fi: requests and bytes in the first 5 minutes of the board (the
        clock run forward), and none of the music library, recipes or
        posters before they are opened. Safari tells a page nothing about
        the link (no navigator.connection, no Save-Data, no
        prefers-reduced-data), so this is judged for what the page does
        without being told.
  WK-6  Landscape. Recipes (the list, a recipe) and music mode (now playing,
        the queue, the rooms) on an iPhone on its side, the notch's safe-area
        insets emulated by rewriting env(safe-area-inset-*) in every stylesheet
        and inline style: nothing cut, nothing under the notch or the home
        bar, and Close wholly inside the safe area and the top element at its
        center.

Exit 1 on any WK line. Writes OUT/webkit-phone.json and screenshots.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

from . import phone_music as PM
from .authgate import AuthGate

HERE = os.path.dirname(os.path.abspath(__file__))

IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
# CSS viewports with Safari's bars, and the safe-area insets of the glass.
DEVICES = {
    # iPhone 15 / 16 (393 x 852 screen), portrait, Safari's bars up.
    "iphone15": {"w": 393, "h": 659, "dpr": 3, "safe": {"top": 0, "right": 0, "bottom": 0, "left": 0}},
    # On its side: the island's side 59 px, the home bar 21 px.
    "iphone15-landscape": {"w": 734, "h": 343, "dpr": 3, "safe": {"top": 0, "right": 59, "bottom": 21, "left": 59}},
    # iPhone SE (2nd/3rd gen, 375 x 667), Safari's bars up: no notch.
    "iphone-se": {"w": 375, "h": 548, "dpr": 2, "safe": {"top": 0, "right": 0, "bottom": 0, "left": 0}},
}

PHONE_USER, PHONE_PASSWORD = "sam", "homeframe-demo"  # the demo house's public phone account (demo/seed.py)
SIGNIN_S = 6.0     # "within a few seconds"
FRESH_S = 2.0      # "current within a second or two"
AWAY_MS = 10.5 * 60 * 1000
KEYBOARD = 0.45    # the share of the glass an iPhone keyboard (with its bar) covers
HEAVY = {"library": r"/api/music/(library|search)", "recipes": r"/api/mealie/(recipes|mealplan|suggest)",
         "posters": r"/api/media/(poster|recent|watch)|/api/tv-hub/(seasons|posters)"}

TOP = ".hd-win__overlay:not(.is-parked):not(.is-closing):not(.is-under):not(.is-covered) > .hd-win__sheet"

# What the socket hears and what the pill says, kept by the page itself: a
# MutationObserver, so it sees a text painted between two polls and works
# while the clock is paused. visibilityState is the test's to set.
INIT = r"""(() => {
  let vis = 'visible';
  Object.defineProperty(Document.prototype, 'visibilityState', { configurable: true, get() { return vis; } });
  Object.defineProperty(Document.prototype, 'hidden', { configurable: true, get() { return vis === 'hidden'; } });
  let seq = 0;
  window.__wk = { msgs: [], pill: [], shown: [], id: Math.random().toString(36).slice(2), seq: () => seq };
  window.__wkShow = (on) => {
    vis = on ? 'visible' : 'hidden';
    window.__wk.shown.push([++seq, on]);
    if (!on) {
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }));
      document.dispatchEvent(new Event('freeze'));
    } else {
      document.dispatchEvent(new Event('resume'));
      window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
      document.dispatchEvent(new Event('visibilitychange'));
    }
  };
  const WS = window.WebSocket;
  window.WebSocket = class extends WS {
    constructor(...a) {
      super(...a);
      this.addEventListener('message', (e) => {
        let t = '';
        try { t = JSON.parse(e.data).type || ''; } catch {}
        window.__wk.msgs.push([++seq, t]);
      });
    }
  };
  const note = () => {
    const s = document.querySelector('.hd-status');
    if (!s) return;
    const txt = s.hidden ? '' : (s.textContent || '');
    const st = s.dataset.state || '';
    const stale = document.documentElement.dataset.stale === 'true';
    const last = window.__wk.pill[window.__wk.pill.length - 1];
    if (!last || last[1] !== txt || last[2] !== st || last[3] !== stale) window.__wk.pill.push([++seq, txt, st, stale]);
  };
  new MutationObserver(note).observe(document, { subtree: true, childList: true, characterData: true, attributes: true,
    attributeFilter: ['hidden', 'data-state', 'data-stale'] });
  addEventListener('pageshow', (e) => { try { sessionStorage.setItem('wk.pageshow', String(e.persisted)); } catch {} });
})();"""

# env(safe-area-inset-*) with the glass's insets, in stylesheets and inline styles.
SAFE_RE = re.compile(r"env\(\s*safe-area-inset-(top|right|bottom|left)\s*(?:,[^()]*(?:\([^()]*\)[^()]*)*)?\)")
SAFE_INIT = r"""((safe) => {
  const re = /env\(\s*safe-area-inset-(top|right|bottom|left)\s*(?:,[^()]*(?:\([^()]*\)[^()]*)*)?\)/g;
  const fix = (v) => typeof v === 'string' ? v.replace(re, (_, side) => safe[side] + 'px') : v;
  const set = CSSStyleDeclaration.prototype.setProperty;
  CSSStyleDeclaration.prototype.setProperty = function (name, value, prio) { return set.call(this, name, fix(value), prio); };
  const fixSheets = () => document.querySelectorAll('style').forEach((s) => {
    if (s.dataset.wkSafe !== '1' && re.test(s.textContent)) { s.textContent = fix(s.textContent); s.dataset.wkSafe = '1'; }
    re.lastIndex = 0;
  });
  new MutationObserver(fixSheets).observe(document, { subtree: true, childList: true });
})(%s)"""

# Everything a person reads or presses on the top layer, against the safe
# area. Inside a scroller only the sides are judged (content scrolls under the
# home bar by design); each scroller is then scrolled to its end, where its
# last control must clear the home bar.
UNSAFE = r"""((safe) => {
  const vw = innerWidth, vh = innerHeight, out = [];
  const L = safe.left, R = vw - safe.right, T = safe.top, B = vh - safe.bottom;
  const live = (e) => e && e.getBoundingClientRect().width && !e.closest('[hidden], [inert], .is-parked, .is-closing');
  const top = [...document.querySelectorAll('.hd-detail--musicmode')].filter(live).pop()
    || [...document.querySelectorAll('.hd-win__overlay:not(.is-parked):not(.is-closing):not(.is-under):not(.is-covered) > .hd-win__sheet')].filter(live).pop()
    || document.body;
  const shown = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.opacity !== '0' && !e.closest('[hidden], [inert], .is-parked'); };
  const scrollerOf = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
    const cs = getComputedStyle(p); if (/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight + 1) return p; } return null; };
  const sel = 'button, a[href], input, [role=button], [role=tab], h1, h2, h3, p, .hd-mm__title, .hd-mm__art, .hd-mm__progress';
  const name = (e) => e.tagName.toLowerCase() + '.' + String(e.className).split(' ')[0];
  const label = (e) => (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 30);
  const scrollers = new Set();
  for (const e of top.querySelectorAll(sel)) {
    if (!shown(e)) continue;
    const r = e.getBoundingClientRect();
    if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) continue;
    const sc = scrollerOf(e);
    if (sc) {
      scrollers.add(sc);
      const c = sc.getBoundingClientRect();
      if (r.bottom <= c.top || r.top >= c.bottom) continue;
      if (r.left < L - 1 || r.right > R + 1) out.push(['side', name(e), label(e), Math.round(r.left), Math.round(r.right)]);
      continue;
    }
    if (r.left < L - 1 || r.right > R + 1 || r.bottom > B + 1 || r.top < T - 1)
      out.push(['fixed', name(e), label(e), Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]);
  }
  for (const sc of scrollers) {
    const was = sc.scrollTop;
    sc.scrollTop = sc.scrollHeight;
    const last = [...sc.querySelectorAll(sel)].filter(shown).pop();
    if (last) {
      const r = last.getBoundingClientRect();
      if (r.bottom > B + 1) out.push(['end', name(last), label(last), Math.round(r.bottom), Math.round(B)]);
    }
    sc.scrollTop = was;
  }
  return out.slice(0, 12);
})(%s)"""

REACH = r"""((sel, safe) => {
  const e = [...document.querySelectorAll(sel)].find((x) => x.getBoundingClientRect().width && !x.closest('[hidden], [inert], .is-parked, .is-closing'));
  if (!e) return { found: false };
  const r = e.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const hit = document.elementFromPoint(x, y);
  return { found: true, box: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
    inside: r.left >= safe.left - 1 && r.right <= innerWidth - safe.right + 1 && r.top >= safe.top - 1 && r.bottom <= innerHeight - safe.bottom + 1,
    hit: !!hit && (hit === e || e.contains(hit)) };
})(%s, %s)"""


class Phone:
    """One WebKit page at an iPhone's glass."""

    def __init__(self, pw, device, out, *, clock=False, safe=False, log=print):
        d = DEVICES[device]
        self.device, self.d, self.out, self.log = device, d, out, log
        self.browser = pw.webkit.launch()
        self.ctx = self.browser.new_context(viewport={"width": d["w"], "height": d["h"]}, device_scale_factor=d["dpr"],
                                            is_mobile=True, has_touch=True, user_agent=IOS_UA, timezone_id="UTC")
        if clock:
            self.ctx.clock.install()
        self.ctx.add_init_script(INIT)
        if safe:
            self.ctx.add_init_script(SAFE_INIT % json.dumps(d["safe"]))

            def css(route):
                resp = route.fetch()
                body = SAFE_RE.sub(lambda m: f"{d['safe'][m.group(1)]}px", resp.text())
                route.fulfill(response=resp, body=body)
            self.ctx.route(re.compile(r".*\.css(\?.*)?$"), css)
        self.page = self.ctx.new_page()
        # The page's own account of itself (console.warn 'homeframe: ...').
        self.console = []
        self.page.on("console", lambda m: self.console.append(m.text[:160])
                     if m.type in ("warning", "error") and "Failed to load resource" not in m.text else None)

    def close(self):
        try:
            self.browser.close()
        except Exception:  # noqa: BLE001
            pass

    def ev(self, js):
        return self.page.evaluate(js)

    def wait(self, s):
        time.sleep(s)

    def shot(self, name):
        os.makedirs(self.out, exist_ok=True)
        try:
            self.page.screenshot(path=os.path.join(self.out, f"{self.device}-{name}.png"))
        except Exception:  # noqa: BLE001
            pass

    def tap(self, sel, settle=0.6):
        box = self.ev(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(sel)})]
          .find((x) => x.getBoundingClientRect().width && !x.closest('[hidden], [inert], .is-parked, .is-closing'));
          if (!e) return null; e.scrollIntoView({{ block: 'nearest' }}); const r = e.getBoundingClientRect();
          return [r.x + r.width / 2, r.y + r.height / 2]; }})()""")
        if not box:
            return False
        self.page.touchscreen.tap(box[0], box[1])
        time.sleep(settle)
        return True

    # -- the server's board --------------------------------------------------
    def sign_in_homeframe(self, timeout=15):
        self.page.wait_for_selector("#u", timeout=timeout * 1000)
        self.page.fill("#u", PHONE_USER)
        self.page.fill("#p", PHONE_PASSWORD)
        self.page.click("#go")

    def url(self):
        """Where the page is: the page's own location (Playwright's page.url
        lagged a navigation behind in WebKit 26 after a location.assign)."""
        try:
            return self.ev("location.href")
        except Exception:  # noqa: BLE001 - mid-navigation
            return self.page.url

    def connected(self):
        try:
            return self.ev("document.querySelector('.hd-status')?.dataset.state") == "connected"
        except Exception:  # noqa: BLE001
            return False

    def wait_board(self, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if "/dashboards/" in self.url() and self.connected():
                return True
            time.sleep(0.2)
        return False


def _where(ph, variant):
    return f"{ph.device} {variant}"


# --- WK-1 --------------------------------------------------------------------
def check_session(pw, server, out, log):
    up = _hostport(server)
    rows, fails = [], []
    for variant in ("homeframe", "proxy", "both"):
        gate = AuthGate(up).start()
        gate.require_auth = variant != "homeframe"
        ph = Phone(pw, "iphone15", out, log=log)
        where = _where(ph, f"session-{variant}")
        try:
            pg = ph.page
            pg.goto(gate.url + "/panel")
            if gate.require_auth:
                pg.wait_for_selector("#wk-proxy-go", timeout=10000)
                pg.click("#wk-proxy-go")
            ph.sign_in_homeframe()
            if not ph.wait_board():
                fails.append(f"WK-1 {where}: never reached the board after signing in ({ph.url()})")
                continue
            time.sleep(2)
            # The sign-in ends while the page is up.
            if variant in ("homeframe", "both"):
                other = ph.ctx.new_page()
                other.goto(gate.url + "/pages/manifest.json")
                status = other.evaluate("""() => fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin',
                  headers: { 'X-CSRF-Token': (document.cookie.match(/hadash_csrf=([^;]+)/) || [])[1] || '' } }).then((r) => r.status)""")
                other.close()
                log(f"  {where}: Homeframe sign-out elsewhere -> {status}")
            if variant in ("proxy", "both"):
                gate.lapse()
            # In the pocket, and back: the socket is gone with the network.
            ph.ev("window.__wkShow(false)")
            gate.down()
            time.sleep(1.0)
            gate.up()
            t0 = time.time()
            ph.ev("window.__wkShow(true)")
            seen, landed, texts = [], None, set()
            while time.time() - t0 < SIGNIN_S + 4:
                try:
                    url = ph.url()
                    body = ph.ev("document.body ? document.body.innerText.slice(0, 400) : ''")
                except Exception:  # noqa: BLE001 - mid-navigation
                    time.sleep(0.1)
                    continue
                texts.add(body[:80])
                if '{"detail"' in body or body.strip().startswith("{"):
                    fails.append(f"WK-1 {where}: raw JSON on the glass at {url}: {body[:80]!r}")
                    break
                if "Offline since" in body:
                    fails.append(f"WK-1 {where}: 'Offline since' at {url}")
                    break
                kind = "proxy" if url.startswith(gate.auth_url) else "login" if "/login" in url else None
                if kind:
                    landed = (kind, round(time.time() - t0, 2))
                    break
                seen.append(url)
                time.sleep(0.1)
            if not landed:
                fails.append(f"WK-1 {where}: no sign-in page within {SIGNIN_S + 4:.0f} s (still at {ph.url()})")
                ph.shot(f"session-{variant}-stuck")
                continue
            if landed[1] > SIGNIN_S:
                fails.append(f"WK-1 {where}: the sign-in page took {landed[1]} s")
            ph.shot(f"session-{variant}-signin")
            path = [landed[0]]
            # Sign in again: the proxy first when it asks, then Homeframe when it asks.
            if landed[0] == "proxy":
                pg.click("#wk-proxy-go")
                pg.wait_for_load_state()
                time.sleep(1.0)
            if "/login" in ph.url():
                if path[-1] != "login":
                    path.append("login")
                ph.sign_in_homeframe()
            ok = ph.wait_board(timeout=20)
            ph.shot(f"session-{variant}-back")
            if not ok:
                fails.append(f"WK-1 {where}: not back on the board after signing in ({ph.url()})")
            rows.append({"variant": variant, "signin": landed[0], "signin_s": landed[1], "path": path,
                         "back_on_board": ok, "requests": len(gate.log)})
            log(f"  {where}: sign-in page ({landed[0]}) after {landed[1]} s, {' -> '.join(path)} -> board: {ok}")
        finally:
            ph.close()
    return rows, fails


def _hostport(server):
    m = re.match(r"https?://([^:/]+):?(\d+)?", server)
    return (m.group(1), int(m.group(2) or 80))


# --- WK-2 --------------------------------------------------------------------
def check_resume(pw, server, out, log):
    up = _hostport(server)
    rows, fails = [], []
    # half-open-2min is under the resume check's 5 minutes (runtime/reroute.js
    # RESUME_MIN_HIDDEN_MS), so the page is not loaded again: what the socket
    # itself does. Reported, not judged: the sign-off asks about 10+ minutes.
    for variant in ("dropped", "dropped-shown-first", "half-open", "bfcache", "half-open-2min"):
        away = 2 * 60 * 1000 if variant.endswith("2min") else AWAY_MS
        gate = AuthGate(up).start()
        gate.require_auth = False
        ph = Phone(pw, "iphone15", out, clock=True, log=log)
        where = _where(ph, f"resume-{variant}")
        try:
            pg = ph.page
            pg.goto(gate.url + "/panel")
            ph.sign_in_homeframe()
            if not ph.wait_board():
                fails.append(f"WK-2 {where}: never reached the board")
                continue
            # Locked 3 s after the board answered: inside the tier's frame-rate
            # sample (runtime/boot-connection.js verifies 4 s after hello).
            time.sleep(3)
            tier_before = ph.ev("document.documentElement.dataset.tier")
            now = ph.ev("Date.now()")
            if variant == "bfcache":
                # Away to another page and back after 10 minutes: Safari's
                # back-forward cache restores the page as it was, or loads it again.
                mark, page_id = ph.ev("[window.__wk.seq(), window.__wk.id]")
                ph.ev("sessionStorage.removeItem('wk.pageshow')")
                pg.goto(gate.auth_url + "/")
                gate.down()
                time.sleep(0.5)
                ph.ctx.clock.fast_forward(int(away))
                gate.up()
                t0 = time.time()
                pg.go_back()
                restored = ph.ev("sessionStorage.getItem('wk.pageshow')")

            else:
                ph.ev("window.__wkShow(false)")
                ph.ctx.clock.pause_at(now + 200)
                if variant == "half-open":
                    gate.stall()          # the old socket stays open, nothing behind it
                else:
                    gate.down()           # the socket is gone
                time.sleep(1.0)
                if variant == "dropped-shown-first":
                    gate.up()
                    mark, page_id = ph.ev("[window.__wk.seq(), window.__wk.id]")
                    t0 = time.time()
                    ph.ev("window.__wkShow(true)")
                    ph.ctx.clock.fast_forward(int(away))
                else:
                    ph.ctx.clock.fast_forward(int(away))   # the timers due while away run first
                    gate.up()
                    mark, page_id = ph.ev("[window.__wk.seq(), window.__wk.id]")
                    t0 = time.time()
                    ph.ev("window.__wkShow(true)")
                ph.ctx.clock.resume()
                restored = None
            # Back on screen: poll what a person sees.
            reloaded = False
            connected_at = fresh_at = None
            offline_seen = []
            shown_texts = []
            first_text = None
            while time.time() - t0 < 8:
                try:
                    if ph.ev("window.__wk.id") != page_id:
                        reloaded, mark, page_id = True, 0, ph.ev("window.__wk.id")
                    st = ph.ev("""(() => { const s = document.querySelector('.hd-status');
                      return [s?.dataset.state, s && !s.hidden ? s.textContent : '', document.documentElement.dataset.stale === 'true',
                              window.__wk.msgs.filter((m) => m[1] === 'hello' || m[1] === 'states' || m[1] === 'state_snapshot').length]; })()""")
                except Exception:  # noqa: BLE001
                    time.sleep(0.05)
                    continue
                el = round(time.time() - t0, 2)
                if first_text is None:
                    first_text = st[1]
                if st[1] and st[1] not in shown_texts:
                    shown_texts.append(st[1])
                if "Offline since" in (st[1] or "") and connected_at is None:
                    offline_seen.append(el)
                if st[0] == "connected" and connected_at is None:
                    connected_at = el
                if connected_at is not None and fresh_at is None and st[3] > 0 and _fresh_since(ph, mark):
                    fresh_at = el
                if connected_at is not None and fresh_at is not None:
                    break
                time.sleep(0.05)
            # What the page painted between polls, from its own log.
            painted = ph.ev(f"window.__wk.pill.filter((p) => p[0] > {mark}).map((p) => p.slice(1))")
            between = [p[0] for p in painted if "Offline since" in p[0]]
            ph.shot(f"resume-{variant}")
            time.sleep(4.5)  # the tier's sample, if it was due, has run
            tier_after = ph.ev("document.documentElement.dataset.tier")
            row = {"variant": variant, "connected_s": connected_at, "fresh_s": fresh_at, "first_pill": first_text,
                   "tier": [tier_before, tier_after],
                   "reloaded": reloaded, "console": ph.console[:10],
                   "pill_texts": shown_texts, "painted": painted[:8], "bfcache_restored": restored}
            rows.append(row)
            log(f"  {where}: connected {connected_at} s, fresh {fresh_at} s, pill {shown_texts or 'none'}"
                + (", the page loaded again" if reloaded else "") + (f", console {ph.console[:4]}" if ph.console else "")
                + (f", restored from bfcache: {restored}" if variant == "bfcache" else ""))
            red = []
            if offline_seen or between:
                red.append(f"WK-2 {where}: 'Offline since' on the glass after coming back ({(offline_seen or between)[:2]})")
            if connected_at is None or connected_at > FRESH_S:
                red.append(f"WK-2 {where}: connected after {connected_at} s (> {FRESH_S} s)")
            if fresh_at is None or fresh_at > FRESH_S:
                red.append(f"WK-2 {where}: a fresh state after {fresh_at} s (> {FRESH_S} s)")
            if tier_after != tier_before:
                red.append(f"WK-2 {where}: the tier went {tier_before} -> {tier_after} over the time away")
            if variant.endswith("2min"):
                row["not_judged"] = red
            else:
                fails += red
        finally:
            ph.close()
    return rows, fails


def _fresh_since(ph, mark):
    """A state snapshot heard after the page came back (the socket's log)."""
    return ph.ev(f"window.__wk.msgs.some((m) => m[0] > {mark} && m[1] === 'states')")


# --- WK-3 / WK-4 / WK-6 on the harness ----------------------------------------
FIELDS = {
    # (how to open it, the field, the button that goes with it)
    "recipes": ([".hd-win__more", f"{TOP} [data-entry='recipes']"], f"{TOP} .hd-search__field", f"{TOP} .hd-search"),
    "find-music": ([".hd-win__more", f"{TOP} [data-entry='music']"], f"{TOP} .hd-search__field", f"{TOP} .hd-search"),
    "send-photo": ([".hd-win__more", f"{TOP} [data-entry='photo']"], f"{TOP} .hd-win__photo-caption", None),
}

BOX = r"""((sel) => { const e = [...document.querySelectorAll(sel)].find((x) => x.getBoundingClientRect().width && !x.closest('[hidden], [inert], .is-parked, .is-closing'));
  if (!e) return null; const r = e.getBoundingClientRect();
  return { top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right),
           font: parseFloat(getComputedStyle(e).fontSize), text: (e.textContent || e.placeholder || '').trim().slice(0, 30) }; })(%s)"""

SCROLLS = r"""(() => { const out = { win: Math.round(scrollY), root: Math.round(-document.getElementById('hd-root').getBoundingClientRect().top) };
  const sheet = [...document.querySelectorAll('.hd-win__overlay:not(.is-parked):not(.is-closing) > .hd-win__sheet')].pop();
  out.sheetTop = sheet ? Math.round(sheet.getBoundingClientRect().top) : null;
  return out; })()"""

SEND_BUTTON = f"{TOP} .hd-win__photo .hd-chip--solid, {TOP} button.is-solid, {TOP} .hd-chip.is-solid"


def _harness_open(ph, port, extra=""):
    ph.page.goto(f"http://127.0.0.1:{port}/crawl/index.html?board=phone&touch=44{extra}")
    ph.page.wait_for_function("window.__crawlReady === true", timeout=30000)
    time.sleep(1.5)


def _send_button(ph):
    """The photo page's Send: the chip whose words are Send."""
    return ph.ev(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(TOP + ' button')})]
      .find((b) => b.textContent.trim() === 'Send' && b.getBoundingClientRect().width);
      if (!e) return null; e.dataset.wkSend = '1'; return true; }})()""") and f"{TOP} button[data-wk-send='1']"


def check_keyboard(pw, port, out, log):
    rows, fails = [], []
    for device in ("iphone15", "iphone-se"):
        for name, (opens, field_sel, button_sel) in FIELDS.items():
            ph = Phone(pw, device, out, log=log)
            where = _where(ph, f"keyboard-{name}")
            try:
                _harness_open(ph, port)
                if not all(ph.tap(s, 1.2) for s in opens):
                    fails.append(f"WK-3 {where}: could not open it")
                    continue
                if name == "send-photo":
                    pic = os.path.join(out, "wk-photo.png")
                    ph.page.screenshot(path=pic)
                    ph.page.set_input_files(f"{TOP} .hd-win__photo-input", pic)
                    time.sleep(1.0)
                    button_sel = _send_button(ph)
                fld = ph.ev(BOX % json.dumps(field_sel))
                if not fld:
                    fails.append(f"WK-3 {where}: no field")
                    continue
                # The field brought into view the way a person would (a scroll of the sheet), then focused.
                ph.ev(f"document.querySelector({json.dumps(field_sel)})?.scrollIntoView({{ block: 'nearest' }})")
                ph.tap(field_sel, 0.5)
                ph.ev(f"document.querySelector({json.dumps(field_sel)})?.focus()")
                time.sleep(0.4)
                before = ph.ev(SCROLLS)
                f0 = ph.ev(BOX % json.dumps(field_sel))
                b0 = ph.ev(BOX % json.dumps(button_sel)) if button_sel else None
                line = round(ph.d["h"] * (1 - KEYBOARD))
                # Where they sit before the keyboard (reported: below the line,
                # iOS scrolls the sheet or pans the visual viewport to them).
                low = [n for n, b in (("field", f0), ("button", b0)) if b and b["bottom"] > line]
                # The keyboard up: the glass left is the top 55 %, and the
                # browser brings the focused field into view in its scroller,
                # as Safari does on focus.
                ph.page.set_viewport_size({"width": ph.d["w"], "height": line})
                time.sleep(0.5)
                ph.ev(f"document.querySelector({json.dumps(field_sel)})?.scrollIntoView({{ block: 'nearest' }})")
                time.sleep(0.4)
                f1 = ph.ev(BOX % json.dumps(field_sel))
                b1 = ph.ev(BOX % json.dumps(button_sel)) if button_sel else None
                after = ph.ev(SCROLLS)
                focused = ph.ev(f"document.activeElement === document.querySelector({json.dumps(field_sel)})")
                ph.page.keyboard.type("ab")
                time.sleep(0.4)
                typed = ph.ev(f"document.querySelector({json.dumps(field_sel)})?.value")
                ph.shot(f"keyboard-{name}")
                ph.page.set_viewport_size({"width": ph.d["w"], "height": ph.d["h"]})
                off = [n for n, b in (("field", f1), ("button", b1)) if b and (b["top"] < 0 or b["bottom"] > line)]
                row = {"device": device, "field": name, "line": line, "field_box": f0, "button_box": b0,
                       "resized_field": f1, "resized_button": b1, "scroll_before": before, "scroll_after": after,
                       "focused": focused, "typed": typed, "below_keyboard_line": low}
                rows.append(row)
                log(f"  {where}: field {f0 and (f0['top'], f0['bottom'])} button {b0 and (b0['top'], b0['bottom'])}"
                    f" keyboard line {line}; resized: off {off or 'none'}, scroll {before} -> {after}, typed {typed!r}")
                if off:
                    fails.append(f"WK-3 {where}: the keyboard up and the field brought into view, {', '.join(off)} not wholly above it ({f1}, {b1})")
                if after["win"] != before["win"] or after["root"] != before["root"]:
                    fails.append(f"WK-3 {where}: the page behind moved {before} -> {after}")
                if not focused or typed != "ab":
                    fails.append(f"WK-3 {where}: the field lost the keyboard (focused {focused}, value {typed!r})")
                if button_sel and not b0:
                    fails.append(f"WK-3 {where}: no button beside the field")
            finally:
                ph.close()
    return rows, fails


VIEWPORT_META = r"""(() => { const m = document.querySelector('meta[name=viewport]'); return m ? m.content : null; })()"""
INPUTS = r"""(() => [...document.querySelectorAll('input:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio]):not([type=range]), textarea, select')]
  .filter((e) => e.getBoundingClientRect().width && !e.closest('[hidden], [inert], .is-parked'))
  .map((e) => [String(e.className).split(' ')[0] || e.id || e.name, parseFloat(getComputedStyle(e).fontSize)]))()"""
TOUCH_ACTION = r"""(() => { const out = [];
  for (const e of [document.documentElement, document.body, ...document.querySelectorAll('#hd-root, .hd-canvas, .hd-win__sheet, .hd-detail, .hd-mm')]) {
    if (!e) continue; const ta = getComputedStyle(e).touchAction; const r = e.getBoundingClientRect();
    if (r.width * r.height > innerWidth * innerHeight * 0.3 && /none|pan-x|pan-y/.test(ta) && !/pinch-zoom|manipulation|auto/.test(ta))
      out.push([String(e.className).split(' ')[0] || e.tagName, ta]); }
  return out; })()"""


def _meta_ok(meta):
    if not meta:
        return "no meta viewport"
    m = meta.replace(" ", "").lower()
    if "user-scalable=no" in m or "user-scalable=0" in m:
        return f"pinch turned off ({meta})"
    mx = re.search(r"maximum-scale=([\d.]+)", m)
    if mx and float(mx.group(1)) < 2:
        return f"maximum-scale {mx.group(1)} ({meta})"
    if "initial-scale=1" not in m:
        return f"no initial-scale=1 ({meta})"
    return None


def check_zoom(pw, port, server, out, log):
    rows, fails = [], []
    ph = Phone(pw, "iphone15", out, log=log)
    where = _where(ph, "zoom")
    try:
        pages = []
        _harness_open(ph, port)
        pages.append(("board", ph.ev(VIEWPORT_META), ph.ev(INPUTS), ph.ev(TOUCH_ACTION)))
        for name, (opens, field_sel, _) in FIELDS.items():
            _harness_open(ph, port)
            if not all(ph.tap(s, 1.2) for s in opens):
                continue
            ph.tap(field_sel, 0.5)
            time.sleep(0.3)
            scale = ph.ev("visualViewport.scale")
            ph.ev("document.activeElement?.blur()")
            time.sleep(0.3)
            pages.append((name, ph.ev(VIEWPORT_META), ph.ev(INPUTS), ph.ev(TOUCH_ACTION)))
            if scale != 1:
                fails.append(f"WK-4 {where}: focusing {name}'s field left the scale at {scale}")
        if server:
            gate = AuthGate(_hostport(server)).start()
            gate.require_auth = False
            ph.page.goto(gate.url + "/panel")
            pages.append(("login", ph.ev(VIEWPORT_META), ph.ev(INPUTS), []))
            ph.sign_in_homeframe()
            if ph.wait_board():
                time.sleep(1.5)
                pages.append(("served board", ph.ev(VIEWPORT_META), ph.ev(INPUTS), ph.ev(TOUCH_ACTION)))
        for name, meta, inputs, touch in pages:
            bad = _meta_ok(meta)
            small = [i for i in inputs if i[1] < 16]
            rows.append({"page": name, "meta": meta, "inputs": inputs, "touch_action": touch})
            log(f"  {where} {name}: meta {meta!r}, fields {inputs}, touch-action {touch or 'pinch allowed'}")
            if bad:
                fails.append(f"WK-4 {where} {name}: {bad}")
            if small:
                fails.append(f"WK-4 {where} {name}: field under 16 px (iOS zooms on focus, never back): {small}")
            if touch:
                fails.append(f"WK-4 {where} {name}: pinch turned off by touch-action {touch}")
    finally:
        ph.close()
    return rows, fails


def check_landscape(pw, port, out, log):
    rows, fails = [], []
    device = "iphone15-landscape"
    safe = DEVICES[device]["safe"]
    views = {
        "recipes": (["", [".hd-win__more", f"{TOP} [data-entry='recipes']"]], f"{TOP} > .hd-win__back, {TOP} > .hd-win__close"),
        "recipe": (["", [".hd-win__more", f"{TOP} [data-entry='recipes']", f"{TOP} .hd-recipecard"]],
                   f"{TOP} > .hd-win__back, {TOP} > .hd-win__close"),
        "music-now": (["&photo=1&mm=two", "music"], ".hd-mm__close"),
        "music-queue": (["&photo=1&mm=longqueue", "music", ".hd-mm__tab[aria-controls='hd-mm-pane-queue']"], ".hd-mm__close"),
        "music-rooms": (["&photo=1&mm=two", "music", ".hd-mm__roomsbtn"], ".hd-mm__close"),
    }
    for view, ((extra, *steps), close_sel) in views.items():
        ph = Phone(pw, device, out, safe=True, log=log)
        where = _where(ph, f"landscape-{view}")
        try:
            _harness_open(ph, port, extra)
            env = ph.ev("getComputedStyle(document.documentElement).getPropertyValue('--hd-safe-left')")
            opened = True
            flat = []
            for s in steps:
                flat += s if isinstance(s, list) else [s]
            for s in flat:
                if s == "music":
                    ph.ev("window.scrollTo(0, 240)")
                    time.sleep(0.3)
                    if not (ph.tap(".hd-ph-mini__open", 1.0) or (ph.tap(".hd-win__more", 1.0) and ph.tap("[data-entry='music-mode']", 1.2))):
                        opened = False
                elif not ph.tap(s, 1.2):
                    opened = False
            time.sleep(0.6)
            if not opened:
                fails.append(f"WK-6 {where}: could not open it")
                ph.shot(f"landscape-{view}-unopened")
                continue
            ph.shot(f"landscape-{view}")
            unsafe = ph.ev(UNSAFE % json.dumps(safe))
            audit = PM.Phone.audit(ph, f"{device} {view}")
            reach = ph.ev(REACH % (json.dumps(close_sel), json.dumps(safe)))
            rows.append({"view": view, "safe": safe, "unsafe": unsafe, "audit": audit, "close": reach, "env_left": env})
            log(f"  {where}: under the notch/home bar {unsafe or 'nothing'}; audit {audit or 'clean'}; close {reach}")
            if unsafe:
                fails.append(f"WK-6 {where}: under the notch or the home bar {json.dumps(unsafe)[:300]}")
            fails += [f.replace("MM-AUDIT", "WK-6") for f in audit]
            if not reach.get("found"):
                fails.append(f"WK-6 {where}: no Close/Back ({close_sel})")
            elif not reach["inside"] or not reach["hit"]:
                fails.append(f"WK-6 {where}: Close not reachable {reach}")
        finally:
            ph.close()
    return rows, fails


# --- WK-5 ----------------------------------------------------------------------
def check_data(pw, server, out, log, minutes=5):
    up = _hostport(server)
    rows, fails = [], []
    for link, (rtt, kbps) in (("wifi", (0, 0)), ("cellular-3g", (300, 750))):
        gate = AuthGate(up).start()
        gate.require_auth = False
        ph = Phone(pw, "iphone15", out, clock=True, log=log)
        where = _where(ph, f"data-{link}")
        try:
            pg = ph.page
            pg.goto(gate.url + "/panel")
            ph.sign_in_homeframe()
            gate.log.clear()
            gate.throttle(rtt, kbps)
            t0 = time.time()
            ok = ph.wait_board(timeout=60)
            board_s = round(time.time() - t0, 1)
            # Five minutes of the board, the clock run forward in 5 s steps.
            for _ in range(minutes * 12):
                ph.ctx.clock.run_for(5000)
                time.sleep(0.15)
            time.sleep(2)
            log_ = list(gate.log)
            total = sum(e.get("bytes", 0) for e in log_)
            heavy = {k: [e["path"] for e in log_ if re.search(rx, e["path"])] for k, rx in HEAVY.items()}
            by_path = {}
            for e in log_:
                key = re.sub(r"\?.*", "", e["path"])
                by_path[key] = by_path.get(key, 0) + e.get("bytes", 0)
            top = sorted(by_path.items(), key=lambda kv: -kv[1])[:10]
            ph.shot(f"data-{link}")
            row = {"link": link, "board_s": board_s, "reached_board": ok, "requests": len(log_), "bytes": total,
                   "heavy_before_open": heavy, "largest": top, "connection_api": ph.ev("typeof navigator.connection"),
                   "save_data_query": ph.ev("matchMedia('(prefers-reduced-data: reduce)').media")}
            rows.append(row)
            log(f"  {where}: board in {board_s} s; {len(log_)} requests, {total / 1024:.0f} KiB in {minutes} min;"
                f" heavy before opening: { {k: len(v) for k, v in heavy.items()} }; largest {top[:4]}")
            for k, v in heavy.items():
                if v:
                    fails.append(f"WK-5 {where}: {k} fetched before it was opened: {sorted(set(v))[:4]}")
        finally:
            ph.close()
    return rows, fails


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--harness", default=None)
    ap.add_argument("--server", default=None, help="a Homeframe with the demo house, e.g. http://127.0.0.1:8080")
    ap.add_argument("--checks", default="1,2,3,4,5,6")
    ap.add_argument("--minutes", type=int, default=5)
    args = ap.parse_args(argv)
    checks = set(args.checks.split(","))
    os.makedirs(args.out, exist_ok=True)
    from playwright.sync_api import sync_playwright

    port = None
    if args.harness:
        from .gate import serve
        _srv, port = serve(args.harness)
    log = lambda s: print(s, flush=True)  # noqa: E731
    report, fails = {}, []
    plan = [
        ("1", "session lapse", lambda pw: check_session(pw, args.server, args.out, log), "server"),
        ("2", "resume after 10+ min", lambda pw: check_resume(pw, args.server, args.out, log), "server"),
        ("3", "keyboard over a field", lambda pw: check_keyboard(pw, port, args.out, log), "harness"),
        ("4", "pinch-zoom", lambda pw: check_zoom(pw, port, args.server, args.out, log), "harness"),
        ("5", "cellular / Low Data Mode", lambda pw: check_data(pw, args.server, args.out, log, args.minutes), "server"),
        ("6", "landscape", lambda pw: check_landscape(pw, port, args.out, log), "harness"),
    ]
    with sync_playwright() as pw:
        for key, name, fn, needs in plan:
            if key not in checks:
                continue
            if (needs == "server" and not args.server) or (needs == "harness" and port is None):
                print(f"== WK-{key} {name}: skipped (needs --{needs})", flush=True)
                report[key] = {"name": name, "skipped": f"needs --{needs}"}
                continue
            t0 = time.time()
            print(f"== WK-{key} {name}", flush=True)
            try:
                rows, red = fn(pw)
            except Exception as error:  # noqa: BLE001 - one check's crash is that check's failure
                rows, red = [], [f"WK-{key}: the check itself failed: {error!r}"[:400]]
            report[key] = {"name": name, "rows": rows, "fails": red, "seconds": round(time.time() - t0)}
            for f in red:
                print(f"   {f}", flush=True)
            fails += red
    report["engine"] = "webkit"
    json.dump(report, open(os.path.join(args.out, "webkit-phone.json"), "w"), indent=1, default=str)
    print("WEBKIT-PHONE " + ("RED" if fails else "GREEN"), flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
