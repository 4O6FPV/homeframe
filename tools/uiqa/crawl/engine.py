"""The crawl: every surface a board reaches by navigation, every way in judged.

Drives one page over DevTools (tools/uiqa/cdp.py), real Chromium or a device's
WebView. From the board it presses every control on a navigation whitelist
(`kind`), depth-first; for each surface it audits the top layer (audit.js: fit,
touch, text), and for each press it records:

  feedback_ms   touch -> the pressed control's own look changed (its style, read
                every frame from the touch: the shared pressed layer, :active...)
  changed       whether the screen went anywhere (a press that opens must)
  long_ms       the longest main-thread task while it opened (PerformanceObserver)
  back          the way back (Back, else Close, else the card's backdrop) and
                whether it landed exactly where the press was made
  leave_ms      on a way back: touch -> the last leaving layer (closing, leaving)
                no longer drawn (opacity 0 or out of the page)
  left_on       on a way back: layers still drawn that should not be (a closed
                sheet left half-faded, a parked one drawn over the board)
  repainted     on a way back: whether the whole glass was drawn again after the
                layer left (core/glass.js; the Pi walls keep a left layer on the
                glass otherwise, the ghost menu of 2026-11-27)
  frames        optional (trace=True): uiqa's frame verdict, flashes and blank
                frames included (needs ffmpeg)

Nothing that acts on a house is pressed: no switch, slider, scene, cover,
timer, play, volume or "Watch on"; locks and alarms not even opened.
"""
from __future__ import annotations

import os
import re
import time

from .. import panel as P
from .. import report as R
from . import a11y as A11Y

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT = open(os.path.join(HERE, "audit.js")).read()
INVARIANTS = open(os.path.join(HERE, "invariants.js")).read()
# A tail of frames still running is looked at again this many seconds (check()).
# The fault is a tail that never ends, so a longer look costs only when it
# fires: at load 40 on 8 cores frames stalled for 6.5 s (issue 94).
TAIL_RECHECKS = 10
# A way back read while what it closes is still on its way: read again once it
# has gone, waiting this long at most (Crawl.press still=True).
LEAVE_WAIT_S = 4.0
# Frame by frame between settles: a sheet that grew, a placeholder drawn, a
# picture popping in, the palette switched mid-slide, a scroll that jumped.
GLITCHES = open(os.path.join(HERE, "glitches.js")).read()
# Settled: nothing finite still animating (or this long has passed), then the invariants.
# Between settles: a layer that was closing and is drawn again with nothing
# having opened it (its fade undone by a timer meant for an earlier close,
# window-nav.js; M1 in the 2026-11-27 audit). Read by invariants.js.
WATCH = r"""(() => {
  if (window.__hfWatch) return true;
  const seen = [];
  const has = (o, c) => o.classList.contains(c);
  new MutationObserver((records) => {
    for (const r of records) {
      const o = r.target;
      if (!(o instanceof Element) || !has(o, 'hd-win__overlay')) continue;
      if (!/\bis-closing\b/.test(r.oldValue || '') || has(o, 'is-closing')) continue;
      if (!o.isConnected || has(o, 'is-parked') || has(o, 'is-entering') || has(o, 'is-swap')) continue;
      seen.push(['LAYER-UNCLOSED', `${String(o.className).split(' ').slice(0, 4).join('.')} lost is-closing, neither reopened nor parked`]);
    }
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['class'], attributeOldValue: true });
  (__GLITCHES__)((v) => seen.push(v));
  window.__hfWatch = { take: () => seen.splice(0) };
  return true;
})()""".replace("__GLITCHES__", GLITCHES.strip())
SETTLE = r"""(() => (document.getAnimations ? document.getAnimations() : [])
  .filter((a) => a.playState === 'running' && a.effect?.getTiming?.().iterations !== Infinity).length)()"""

# Nothing on the glass on its way: no finite animation running, no layer opening
# or closing, and the arbiter's transition window shut (core/surface-manager.js).
# What a wait for "landed" waits on, instead of a fixed time a busy host outruns.
STILL = r"""(() => {
  const running = (document.getAnimations ? document.getAnimations() : [])
    .some((a) => a.playState === 'running' && a.effect?.getTiming?.().iterations !== Infinity);
  const moving = document.querySelector('.hd-win__overlay.is-closing, .hd-win__overlay.is-leaving, .hd-win__overlay.is-entering, .hd-detail.is-closing');
  return !running && !moving && !window.__hf?.surfaces?.transitioning?.();
})()"""

# Pictures of the glass taken when an invariant is broken (Crawl.evidence_shot), at most.
EVIDENCE_SHOTS = 6
# Where nothing is open: the board, or the room's media stage over it.
ROOTS = ("board", "stage")
DENY = re.compile(r"\b(unlock|lock|locks|garage|alarm|good ?night|announce|disarm|arm)\b", re.I)
# Menu entries never pressed, by their `data-entry` (any language): "dinner"
# tells the household and closes the menu, with no page to go back from.
DENY_ENTRIES = ("dinner",)
# A phone's music mode has its own head: its close (a chevron) goes back to where it was opened.
BACKS = ("hd-recipe__back", "hd-detail__back", "hd-win__back", "hd-mm__close")
CLOSES = ("hd-win__close", "hd-detail__close")
# Before a Back on a phone: the page in front back to its top, where its Back
# is. Only that page: the one under it keeps its place, as a person left it, so
# a Back that loses the place shows as SCROLL-JUMP (glitches.js). Scrolling the
# page under too was the crawl's own jump, read as the board's under load
# (2026-11-28: Weather, Hallway, Big window on the phone).
BACK_TO_TOP = ("window.__hfScrollBy = performance.now(); "
               "[...document.querySelectorAll('.hd-win__overlay:not(.is-parked):not(.is-under) > .hd-win__sheet, .hd-detail__body')]"
               ".forEach((s) => { s.scrollTop = 0; })")
NAV_CLASSES = ("hd-win__more", "hd-win__pill", "hd-win__face", "hd-win__camcell", "hd-win__row-open",
               "hd-recipecard", "hd-meals__recipes", "hd-ph__room-open", "hd-ph__cam", "hd-win__alarm")


def kind(k: dict) -> str | None:
    """'nav' (opens something), 'swap' (changes in place), 'kbd' (a field), or None (never pressed)."""
    cls, lab = k["cls"], k["label"]
    first = cls.split(" ")[0]
    if DENY.search(lab) and first != "hd-win__pill":
        return None
    if k.get("entry") in DENY_ENTRIES:
        return None
    if first in NAV_CLASSES:
        return "nav"
    if first == "hd-win__tile":
        return None if "hd-win__tile--scene" in cls else "nav"
    if first == "hd-win__chip":
        if k.get("entry") or "hd-win__house" in k["path"] or lab in ("Alarms", "Sleep sounds"):
            return "nav"
        # A speaker's and the media stage's ways on: each opens a page, none plays.
        if lab in ("Find music", "Music mode", "Music mode…", "Watch something"):
            return "nav"
        if k.get("camera"):
            return "swap"
        return None
    if first == "hd-chores__person" or "hd-meals__nav" in cls:
        return "swap"
    # Find music's "More rooms" / "Fewer rooms" opens its rest of the rooms in
    # place (aria-expanded): a change of the page, not a page (it read as OPEN:
    # nothing changed on the living room tablet, 2026-11-28).
    if "hd-roomchip--more" in cls:
        return "swap"
    if "hd-musicface__mode" in cls or "hd-mc__music" in cls:
        return "nav"
    if lab in ("Find music", "Music mode…") and k["tag"] == "BUTTON":
        return "nav"
    if first in ("hd-search__field", "hd-search__keys", "hd-todo__input") or "hd-mc__input" in cls:
        return "kbd"
    return None


CONTROLS = r"""(() => {
  const vw = innerWidth, vh = innerHeight;
  const hiddenUp = (e) => e.closest('[hidden], [inert], .is-parked, .is-covered, [aria-hidden=true], .is-closing');
  const els = [...document.querySelectorAll('button, [role=button], [role=switch], [role=slider], [data-control], a[href], .hd-win__chip, input')]
    .filter((e) => { const r = e.getBoundingClientRect(); if (!r.width || !r.height || hiddenUp(e) || e.disabled) return false;
      const cs = getComputedStyle(e); return cs.visibility !== 'hidden' && cs.display !== 'none'; });
  const top = els.filter((e) => !els.some((o) => o !== e && o.contains(e)));
  return top.map((e, i) => { const r = e.getBoundingClientRect();
    const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
    const on = cx >= 0 && cy >= 0 && cx < vw && cy < vh;
    const hit = on ? document.elementFromPoint(cx, cy) : null;
    const path = []; for (let p = e; p && p !== document.body && path.length < 6; p = p.parentElement) path.push(String(p.className).split(' ')[0]);
    return { i, cls: String(e.className), tag: e.tagName, label: (e.getAttribute('aria-label') || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50),
      entry: e.dataset.entry || null, camera: e.dataset.camera || null, x: Math.round(cx), y: Math.round(cy), w: Math.round(r.width), h: Math.round(r.height),
      onScreen: on, hittable: !!(hit && e.contains(hit)), path: path.join('<') }; });
})()"""

SCROLL_TO = CONTROLS.replace("return top.map((e, i) => {",
                             "const t = top[%d]; window.__hfScrollBy = performance.now(); if (t) t.scrollIntoView({ block: 'center', inline: 'nearest' }); return !!t; return top.map((e, i) => {")

SIG = r"""(() => {
  const hiddenUp = (e) => e.closest('[hidden], [inert], .is-parked, [aria-hidden=true], .is-closing');
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !hiddenUp(e) && getComputedStyle(e).display !== 'none'; };
  const ovs = [...document.querySelectorAll('.hd-win__overlay')].filter(vis);
  const top = ovs.filter((o) => !o.classList.contains('is-covered')).pop();
  const title = (n) => (n?.querySelector('.hd-win__section-title, h1, h2')?.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40);
  const dets = [...document.querySelectorAll('.hd-detail, .hd-win__attn')].filter(vis).map((d) => String(d.className).split(' ')[0] + ':' + title(d));
  const rec = [...document.querySelectorAll('.hd-recipe')].filter(vis).filter((d) => !d.closest('.is-covered')).pop();
  if (rec) dets.push('recipe:' + (rec.querySelector('.hd-recipe__name')?.textContent || '').trim().slice(0, 30));
  const rest = document.documentElement.classList.contains('hd-rest-window');
  // The room's media stage (window-playing.js: now playing and the TV's remote,
  // the board hidden under it) is a root of its own, as the board is.
  const stage = document.querySelector('.hd-win.is-media > .hd-win__stage');
  const root = stage && vis(stage) ? 'stage' : 'board';
  return { rest, key: (rest ? 'REST ' : '') + (dets.length ? dets.join('+') + ' / ' : '') + (top ? title(top) + '#' + ovs.length : root) };
})()"""

# Armed before a press: when the touched control's own look first changes, and
# the longest task from the touch on (window.__crawlProbe).
PROBE = r"""(() => {
  // The control and what it draws with (a face's circle, a card's picture).
  const one = (e) => { const cs = getComputedStyle(e);
    return [cs.backgroundColor, cs.backgroundImage.slice(0, 60), cs.filter, cs.boxShadow, cs.outlineStyle, cs.outlineColor,
      cs.transform, cs.opacity, cs.color, cs.borderColor].join('|'); };
  const look = (c) => [c, ...c.querySelectorAll(':scope > *, :scope > * > *')].slice(0, 12).map(one).join('#');
  const probe = { press: null, long: 0, t0: null };
  window.__crawlProbe = probe;
  if (!window.__crawlLong) {
    window.__crawlLong = [];
    try { new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__crawlLong.push([e.startTime, e.duration]); })
      .observe({ type: 'longtask', buffered: false }); } catch (e) { /* not supported */ }
  }
  if (!window.__crawlGlass) {
    window.__crawlGlass = { n: 0 };
    new MutationObserver((recs) => { for (const r of recs) for (const n of r.addedNodes)
      if (n.classList?.contains('hd-glass-refresh')) window.__crawlGlass.n += 1; })
      .observe(document.body, { childList: true });
  }
  probe.glass0 = window.__crawlGlass.n;
  probe.asked0 = window.__homeframeGlass?.asked() ?? 0;
  probe.lv0 = (window.__hfLayerViolations || []).length;
  document.addEventListener('pointerdown', (event) => {
    // How long what leaves stays drawn: every frame for 3 s from the touch. And
    // the frames themselves, as the browser drew them: the cadence a timing is
    // judged against (gate.py: a starved renderer draws late, a janky page too).
    const leaving = () => [...document.querySelectorAll('.hd-win__overlay.is-closing, .hd-win__overlay.is-leaving, .hd-detail.is-closing')]
      .some((o) => o.isConnected && parseFloat(getComputedStyle(o).opacity) > 0.01);
    probe.leave = null; probe.frames = []; const t1 = performance.now(); let last = null;
    const watch = (ts) => { const now = performance.now() - t1; if (leaving()) probe.leave = now; else if (probe.leave === null) probe.leave = 0;
      if (last !== null) probe.frames.push(ts - last); last = ts;
      if (now < 3000) requestAnimationFrame(watch); };
    requestAnimationFrame(watch);
    const c = event.target instanceof Element ? event.target.closest('button, [role=button], [data-control], input, textarea, .hd-win__chip') : null;
    probe.t0 = performance.now();
    if (!c) return;
    const before = look(c); let frames = 0;
    const tick = () => { if (look(c) !== before) { probe.press = performance.now() - probe.t0; return; }
      if (++frames < 30) requestAnimationFrame(tick); else probe.press = -1; };
    requestAnimationFrame(tick);
  }, { capture: true, once: true });
  return true;
})()"""
PROBE_READ = r"""(() => { const p = window.__crawlProbe || {}; const t0 = p.t0 ?? 0;
  const long = (window.__crawlLong || []).filter(([s]) => s >= t0 - 5).reduce((m, [, d]) => Math.max(m, d), 0);
  // Drawn and not meant to be: anything over the board but the top layer.
  const drawn = (o) => { const cs = getComputedStyle(o); return o.isConnected && cs.display !== 'none' && cs.visibility !== 'hidden'
    && parseFloat(cs.opacity) > 0.01 && !o.classList.contains('is-covered') && !o.classList.contains('is-under'); };
  const ovs = [...document.querySelectorAll('.hd-win__overlay')];
  const parkedDrawn = ovs.filter((o) => o.classList.contains('is-parked') && drawn(o));
  const open = ovs.filter((o) => !o.classList.contains('is-parked') && drawn(o));
  const name = (o) => (o.querySelector('.hd-win__section-title, h2')?.textContent || String(o.className)).trim().slice(0, 30);
  const left_on = [...parkedDrawn.map((o) => 'parked:' + name(o)), ...open.slice(0, -1).map((o) => 'under:' + name(o)),
    ...[...document.querySelectorAll('.hd-win__overlay.is-closing, .hd-win__overlay.is-leaving')].filter(drawn).map((o) => 'closing:' + name(o))];
  // The frames drawn since the touch: how many, their median, 90th and longest interval.
  const fr = (p.frames || []).slice().sort((a, b) => a - b);
  const q = (x) => (fr.length ? Math.round(fr[Math.min(fr.length - 1, Math.floor(x * fr.length))] * 10) / 10 : null);
  const frames = { n: fr.length, p50: q(0.5), p90: q(0.9), max: q(1) };
  return { press: p.press, long, leave: p.leave ?? null, left_on: [...new Set(left_on)], open: open.length, frames,
           layers: (window.__hfLayerViolations || []).slice(p.lv0 ?? 0).slice(0, 5),
           repainted: (window.__crawlGlass?.n ?? 0) > (p.glass0 ?? 0) || (window.__homeframeGlass?.asked() ?? 0) > (p.asked0 ?? 0) }; })()"""


class Crawl:
    def __init__(self, conn_target: dict, out: str, *, max_depth: int = 5, max_steps: int = 400,
                 trace: bool = False, scroll: bool = False, invariants: bool = True, a11y: bool = False, motion: bool = False, log=print):
        self.p = P.Panel(conn_target)
        self.c = self.p.c
        self.out = out
        os.makedirs(out, exist_ok=True)
        self.max_depth, self.max_steps, self.trace, self.scroll, self.log = max_depth, max_steps, trace, scroll, log
        self.invariants = invariants
        # a11y.py on every surface (axe and the keyboard walk); axe's source, read once.
        self.a11y = a11y
        self.axe = A11Y.axe_source() if a11y else None
        # The page asked for reduced motion (gate.py REDUCED): what still moves, per surface.
        self.motion = motion
        self.surfaces: dict[str, dict] = {}
        self.edges: list[dict] = []
        # themecheck.py: a script whose result is kept with each surface.
        self.fingerprint: str | None = None
        self.n = 0

    # -- page helpers
    def ev(self, js):
        return self.c.evaluate(js)

    def sig(self):
        return self.ev(SIG)["key"]

    def controls(self):
        return self.ev(CONTROLS)

    def settle(self, max_s=4.0):
        """Until nothing finite animates (or max_s), plus a frame or two for the timers behind it.
        A ceiling, not a wait: a quiet glass returns at once (it was 2 s, which a
        loaded host's slides outran, issue 94)."""
        t0 = time.time()
        while time.time() - t0 < max_s and self.ev(SETTLE):
            time.sleep(0.05)
        time.sleep(0.25)
        return round(time.time() - t0, 2)

    def wait_still(self, min_s=0.0, max_s=4.0):
        """At least min_s, then until nothing is on its way (STILL) or max_s: the
        seconds waited. What a fixed wait for a slide or a fade stands for."""
        t0 = time.time()
        if min_s:
            time.sleep(min_s)
        while time.time() - t0 < max_s and not self.ev(STILL):
            time.sleep(0.03)
        return round(time.time() - t0, 2)

    def check(self):
        """The invariants (invariants.js) on the settled glass: [[code, detail], ...]."""
        if not self.invariants:
            return []
        self.ev(WATCH)
        self.settle()
        res = self.ev(INVARIANTS) or {}
        found = res.get("violations") or []
        # GLASS-TAIL-STUCK is a timing (a tail still running a second after the
        # last change), and a busy host starves the page's frames: it went red
        # at load 15-19 with four lanes busy and passed on the rerun (kitchen,
        # TimerStart (back), 2026-12-02). The fault it is for is a tail that
        # never ends; one that ends within a few more seconds is a slow host.
        for _ in range(TAIL_RECHECKS):
            if not any(v and v[0] == "GLASS-TAIL-STUCK" for v in found):
                break
            time.sleep(1.0)
            again = (self.ev(INVARIANTS) or {}).get("violations") or []
            if not any(v and v[0] == "GLASS-TAIL-STUCK" for v in again):
                self.log(f"  slow tail (ended within {_ + 1} s more): not stuck")
                found = [v for v in found if not (v and v[0] == "GLASS-TAIL-STUCK")]
                break
        if found:
            self.evidence_shot(found)
        return found

    def evidence_shot(self, found):
        """The glass as it is when an invariant is broken, beside the board's
        other pictures (inv-NN.jpg, at most EVIDENCE_SHOTS a crawl): which
        picture, which sheet, in what state. Taken only on a finding, so a
        green crawl pays nothing; the finding's line in the log names it."""
        self.evidence = getattr(self, "evidence", 0)
        if self.evidence >= EVIDENCE_SHOTS:
            return
        self.evidence += 1
        name = f"inv-{self.evidence:02d}.jpg"
        try:
            import base64
            os.makedirs(self.out, exist_ok=True)
            r = self.c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 55}, timeout=30)
            with open(os.path.join(self.out, name), "wb") as fh:
                fh.write(base64.b64decode(r["data"]))
            self.log(f"  evidence: {os.path.basename(self.out)}/{name} ({', '.join(str(v[0]) for v in found if v)[:120]})")
        except Exception:  # a screenshot is evidence, not a verdict
            pass

    def hittable(self):
        return [k for k in self.controls() if k["hittable"]]

    def tap(self, x, y, hold=0.06):
        self.c.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        time.sleep(hold)
        self.c.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def find(self, names):
        ks = self.hittable()
        for n in names:
            for k in ks:
                if k["cls"].split(" ")[0] == n:
                    return k
        return None

    # -- one judged press
    def press(self, k, label, after=1.2, still=False):
        """One judged press. `still` (a way back): what it closes is read once it
        has gone, or after LEAVE_WAIT_S more (a layer left on for good is still
        there then); its timings are those of the first read."""
        self.ev(PROBE)
        before = self.sig()
        info = {}
        if self.trace:
            self.n += 1
            d = os.path.join(self.out, f"{self.n:03d}")
            self.p.inputs, self.p._n = [], 0
            import threading
            self.p._done, self.p._stream, self.p._frames = threading.Event(), None, []
            self.p.start()
            try:
                self.p.tap(k["x"], k["y"], 0, label)
                time.sleep(after)
            finally:
                raw = self.p.stop()
            capd = self.p.write(d, raw)
            import json
            json.dump({"scenario": label, "surface": "chromium", "status": "ok", "expects": [], "analysis": {}, **capd},
                      open(os.path.join(d, "run.json"), "w"))
            res = R.report(d, sheet=False)
            seg = (res.get("segments") or [{}])[0]
            info["flags"] = sorted({f["kind"] for f in seg.get("flags", [])})
            info["settle_ms"] = seg.get("settle_ms")
            if os.path.exists(os.path.join(d, "trace.json")):
                os.remove(os.path.join(d, "trace.json"))
        else:
            self.tap(k["x"], k["y"])
            time.sleep(after)
        probe = self.ev(PROBE_READ)
        first = probe
        if still and (probe["left_on"] or not self.ev(STILL)):
            # Still on its way out when read: on a loaded host a fade ends late
            # ("left on closing:Kitchen lights" at load 31, 2026-12-02). Read
            # again once it has gone: the leave's own timing is GHOST's judge.
            info["still_wait_s"] = self.wait_still(0, LEAVE_WAIT_S)
            probe = self.ev(PROBE_READ)
        info.update(feedback_ms=None if first["press"] in (None, -1) else round(first["press"], 1),
                    long_ms=round(first["long"], 1), before=before, after=self.sig(),
                    leave_ms=None if probe["leave"] is None else round(probe["leave"], 1),
                    left_on=probe["left_on"], open_layers=probe["open"], repainted=probe["repainted"],
                    layer_bad=probe.get("layers") or [], frames=probe.get("frames"))
        info["changed"] = info["after"] != before
        info["inv"] = self.check()
        return info

    # -- surfaces
    def record(self, key, path):
        time.sleep(0.3)
        a = self.ev(AUDIT)
        shot = os.path.join(self.out, f"s{len(self.surfaces):03d}.jpg")
        try:
            import base64
            r = self.c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 55}, timeout=30)
            open(shot, "wb").write(base64.b64decode(r["data"]))
        except Exception:  # a screenshot is evidence, not a verdict
            shot = None
        self.surfaces[key] = {"path": [p["label"] for p in path], "audit": a, "shot": shot}
        if self.motion:
            self.surfaces[key]["a11y"] = {"motion": self.ev(A11Y.MOTION_TAKE)}
        # Not with the keys up: the walk would put them away under the Back that is judged next.
        if self.a11y and not key.endswith("[keyboard]"):
            self.surfaces[key]["a11y"] = {**self.surfaces[key].get("a11y", {}), **A11Y.audit(
                self.ev, lambda: A11Y.cdp_tab(self.c), self.axe,
                lambda src: self.c.call("Runtime.evaluate", {"expression": src, "returnByValue": True}, 60))}
        if self.fingerprint:
            self.surfaces[key]["steps"] = [dict(p) for p in path]
            self.surfaces[key]["print"] = self.ev(self.fingerprint)

    def close_all(self):
        for _ in range(8):
            if self.scroll:
                self.ev("window.__hfScrollBy = performance.now(); [...document.querySelectorAll('.hd-win__overlay:not(.is-parked) .hd-win__sheet')].forEach((s) => { s.scrollTop = 0; }); scrollTo(0, 0)")
            key = self.sig()
            if key in ROOTS:
                return True
            k = self.find(CLOSES) or self.find(BACKS)
            if k:
                self.tap(k["x"], k["y"])
            elif "hd-win__attn" in key:
                self.tap(30, self.ev("innerHeight") - 30)
            else:
                self.ev("document.activeElement && document.activeElement.blur()")
            time.sleep(0.9)
        return self.sig() in ROOTS

    def replay(self, path):
        if self.sig().startswith("REST"):
            self.tap(self.ev("innerWidth") / 2, self.ev("innerHeight") * 0.4)
            time.sleep(1.2)
        if not self.close_all():
            return False
        for step in path:
            k = self.spot(step["label"], step["cls"])
            if not k:
                return False
            self.tap(k["x"], k["y"])
            time.sleep(1.3)
        return True

    def spot(self, label: str, cls: str) -> dict | None:
        """The control with this label and class where a touch lands on it,
        brought into view first when its scroller has it out of sight (as
        explore() does before the first press, on every glass). None when it is
        not there. A retime looked only at what was already in view: on the
        phone in larger text the house menu's lower rows (People, Chores,
        Timers) were never found, every retime of them was "lost", and one
        slow try on a busy host was judged alone (issue 152)."""
        first = cls.split(" ")[0]
        same = lambda k: k["label"] == label and k["cls"].split(" ")[0] == first  # noqa: E731
        ks = [k for k in self.hittable() if same(k)]
        if not ks:
            far = [k for k in self.controls() if same(k)]
            if far:
                self.ev(SCROLL_TO % far[0]["i"])
                time.sleep(0.4)
                ks = [k for k in self.hittable() if same(k)]
        return ks[0] if ks else None

    def reach(self, edge: dict) -> dict | None:
        """The control of `edge` again, where it was pressed from: the way there
        replayed, then the control itself (spot). None when the way is lost."""
        if not self.replay(edge.get("path") or []):
            return None
        return self.spot(edge["control"], edge["cls"])

    def go_back(self, parent_key):
        """Back (or Close at the first level, or an alert card's backdrop); returns (how, landed)."""
        if self.scroll:
            self.ev(BACK_TO_TOP)
            time.sleep(0.2)
        k = self.find(BACKS)
        if not k or (parent_key in ROOTS and self.find(CLOSES)):
            k = self.find(CLOSES) or k
        if not k and not self.scroll:
            # A sheet scrolled down to its last control has its Close (at the
            # top of the sheet) out of sight: up first, as a person would (the
            # house menu on a wall in larger text, once it grew a row).
            self.ev(BACK_TO_TOP)
            time.sleep(0.3)
            k = self.find(BACKS) or self.find(CLOSES)
        if k:
            info = self.press(k, "back", after=1.0, still=True)
            return k["cls"].split(" ")[0], info, self.sig() == parent_key
        if "hd-win__attn" in self.sig():
            self.tap(30, self.ev("innerHeight") - 30)
            time.sleep(1.0)
            return "backdrop", {}, self.sig() == parent_key
        return None, {}, False

    def explore(self, path, key, depth):
        self.record(key, path)
        self.log(f"{'  ' * depth}{key}")
        if depth >= self.max_depth:
            return
        tried = set()
        for _ in range(60):
            if len(self.edges) >= self.max_steps:
                return
            if self.sig() != key and not self.replay(path):
                self.log(f"  lost at {key}")
                return
            # Hittable means the touch at its center lands on it. It counted when the
            # point hit an ancestor (the page under a row cut by its scroller's
            # edge), so a row half under the foot of a 30-light room was pressed
            # at a point that touched the page: no press, no open (edge house).
            # A control in a scroller is brought to the middle first, on every glass.
            cand = [k for k in self.controls() if kind(k)
                    and (k["cls"].split(" ")[0], k["label"]) not in tried]
            # Recipe cards: three are the same page with other words.
            cand = [k for k in cand if not (k["cls"].startswith("hd-recipecard") and
                                             sum(1 for t in tried if t[0] == "hd-recipecard") >= 3)]
            if not cand:
                return
            k = cand[0]
            tried.add((k["cls"].split(" ")[0], k["label"]))
            if not k["hittable"]:
                self.ev(SCROLL_TO % k["i"])
                time.sleep(0.4)
                k = next((x for x in self.hittable() if x["cls"] == k["cls"] and x["label"] == k["label"]), None)
                if not k:
                    continue
            what = kind(k)
            info = self.press(k, f"{key} > {k['label']}", after=1.4 if what == "nav" else 0.9)
            edge = {"from": key, "path": path, "control": k["label"], "cls": k["cls"].split(" ")[0], "kind": what,
                    "size": [k["w"], k["h"]], **{x: info.get(x) for x in ("feedback_ms", "long_ms", "changed", "after", "flags", "settle_ms", "inv", "layer_bad", "repainted", "frames")}}
            self.edges.append(edge)
            if what == "swap" or (what == "nav" and not info["changed"]):
                if what == "swap" and info["after"] not in self.surfaces and info["changed"]:
                    self.record(info["after"], path)
                if self.sig() != key:
                    self.replay(path)
                continue
            if what == "kbd":
                # The keys up, then Back: it puts them away and stays on the page.
                self.record(key + " [keyboard]", path)
                if self.find(BACKS):
                    how, back, _ = self.go_back(key)
                    # The on-screen keys, or (the device's own keyboard) a field still typing.
                    keys_up = self.ev("!!document.querySelector('.hd-kbd.is-open') || /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName || '') && !/^(button|checkbox|radio|range)$/.test(document.activeElement.type || '')")
                    edge.update(back=how, back_feedback_ms=back.get("feedback_ms"),
                                back_lands=self.sig() == key and not keys_up)
                    if not edge["back_lands"]:
                        edge["back_landed_on"] = self.sig() + (" (keys still up)" if keys_up else "")
                if self.sig() != key and not self.replay(path):
                    return
                continue
            if info["after"] not in self.surfaces:
                self.explore(path + [{"label": k["label"], "cls": k["cls"]}], info["after"], depth + 1)
            if self.sig() != key:
                how, back, landed = self.go_back(key)
                edge.update(back=how, back_feedback_ms=back.get("feedback_ms"), back_lands=landed,
                            back_leave_ms=back.get("leave_ms"), back_left_on=back.get("left_on"),
                            back_repainted=back.get("repainted"), back_to_board=key in ROOTS,
                            back_open_layers=back.get("open_layers"), back_inv=back.get("inv"),
                            back_layer_bad=back.get("layer_bad") or [], back_frames=back.get("frames"),
                            back_still_wait_s=back.get("still_wait_s"))
                if not landed:
                    edge["back_landed_on"] = self.sig()
                    if not self.replay(path):
                        return

    def retime(self, edge: dict, times: int) -> list[float] | None:
        """The same press again `times` times from where it was made: its long
        task and feedback per try (a timing taken once on a busy host is a
        sample, not a verdict). None when the way there is lost."""
        samples = []
        for _ in range(times):
            k = self.reach(edge)
            if not k:
                return None
            info = self.press(k, "retime", after=1.2)
            samples.append({"long_ms": info["long_ms"], "feedback_ms": info["feedback_ms"], "frames": info.get("frames")})
        self.close_all()
        return samples

    def retime_back(self, edge: dict, times: int) -> list[float | None] | None:
        """The way back from `edge` again `times` times: how long what left
        stayed drawn, per try (GHOST's leave, a timing like any other). None
        when the way there is lost. The Back press's own feedback per try is
        left in self.back_feedbacks (PRESS on the way back, a timing too)."""
        samples = []
        self.back_feedbacks = []
        self.back_frames = []
        for _ in range(times):
            k = self.reach(edge)
            if not k:
                return None
            self.tap(k["x"], k["y"])
            time.sleep(1.4)
            self.settle()
            _, back, _ = self.go_back(edge["from"])
            samples.append(back.get("leave_ms"))
            self.back_feedbacks.append(back.get("feedback_ms"))
            self.back_frames.append(back.get("frames"))
        self.close_all()
        return samples

    def prelude(self, what: str):
        """Put the board where a wall has been before the crawl (gate.py MATRIX).

        wake       a rest and the wake from it (the saver's onEnter, then its exit)
        heavy:K    the menu's K heaviest pages each opened and closed
        cycles:N   the house menu opened and closed N times
        """
        from .sequences import AT, BACK, CLOSE, MORE, entry
        import json as _json
        name, _, arg = what.partition(":")
        n = int(arg or 1)

        def tap(sel, wait):
            at = self.ev(AT % _json.dumps(sel))
            if at:
                self.tap(*at)
            time.sleep(wait)
            return bool(at)

        if name == "wake":
            self.ev("__hf.setRest(true)")
            time.sleep(2.0)
            self.ev("__hf.setRest(false)")
            time.sleep(1.0)
        elif name == "heavy":
            for key in ["recipes", "meals", "music", "watch", "cameras", "calendar", "people"][:n]:
                if tap(MORE, 1.0) and tap(entry(key), 1.4):
                    tap(BACK, 0.8)
                self.close_all()
        elif name == "cycles":
            for _ in range(n):
                if tap(MORE, 0.5):
                    tap(CLOSE, 0.4)
            self.close_all()
        else:
            raise ValueError(f"unknown prelude {what!r}")

    def run(self):
        if self.invariants:
            self.ev(WATCH)
        if self.motion:
            self.ev(A11Y.MOTION_WATCH)
        if self.sig().startswith("REST"):
            self.tap(self.ev("innerWidth") / 2, self.ev("innerHeight") * 0.4)
            time.sleep(1.2)
        self.close_all()
        if self.sig() == "stage":
            # The room's media stage first (its own pages: Find music, Music
            # mode, Watch), then "Back to the room", judged as a press, and the
            # board under it. Nothing on the stage that acts is pressed: the
            # TV's keys, its transport and the rooms' levels are not on the
            # whitelist (kind()).
            self.explore([], "stage", 0)
            self.close_all()
            k = self.find(CLOSES)
            if k and self.sig() == "stage":
                info = self.press(k, "stage > Back to the room", after=1.2)
                self.edges.append({"from": "stage", "path": [], "control": k["label"], "cls": k["cls"].split(" ")[0],
                                   "kind": "nav", "size": [k["w"], k["h"]],
                                   **{x: info.get(x) for x in ("feedback_ms", "long_ms", "changed", "after", "flags", "settle_ms", "inv", "layer_bad", "repainted", "frames")}})
        self.explore([], "board", 0)
        self.close_all()
        return {"surfaces": self.surfaces, "edges": self.edges}
