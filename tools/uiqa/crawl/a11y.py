"""The accessibility audit of a surface (engine.py Crawl.record; gate.py judges
A11Y and FOCUS). Two parts, both on the top layer only (the open detail screen,
else the top sheet, else the board), as audit.js judges fit and touch:

  axe    axe-core's WCAG 2.0/2.1 A and AA rules (names, roles, labels, ARIA,
         contrast where axe can be sure). axe-core comes from the frontend's
         node_modules (scripts/uiqa-crawl.sh mounts it; UIQA_AXE names the file)
         and is put in the page over DevTools, never fetched: a wall has no
         internet and the crawl reaches nothing outside the host.
  focus  what axe does not judge: the keyboard. Tab is pressed (a real key
         event, so :focus-visible applies) through the top layer, and for each
         stop the crawl asks whether the focus is still in the top layer (a
         sheet over the board keeps it: FOCUS-ESCAPE) and whether the focused
         control looks focused (FOCUS-INVISIBLE): its look is compared with a
         clone of it laid beside it, never focused (outline, ring, ground, edge,
         ink, underline, both pseudo-elements). The controls a finger can press
         and Tab never reached are FOCUS-UNREACHABLE (a click on a <div>).

The walk changes nothing in the house: Tab only moves focus. On a screen a field
reached by Tab ends the walk (it brings up the on-screen keys): what is past the
first field of a page is not judged unreachable, a known limit. The admin's walk
goes on past fields (`past_fields`). The walk ends with the focus put back where it was and
every scroller back where it was.
"""

from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
# The WCAG levels judged: anything else axe knows (best practice) is advice.
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
# Tab stops walked per surface (a 30-light room is longer: the rest is unread).
MAX_TABS = 60


def axe_source() -> str | None:
    """axe.min.js, from UIQA_AXE or the checkout's node_modules; None when absent."""
    for path in (os.environ.get("UIQA_AXE"), "/axe/axe.min.js",
                 os.path.join(HERE, "..", "..", "..", "frontend", "node_modules", "axe-core", "axe.min.js")):
        if path and os.path.isfile(path):
            with open(path) as f:
                return f.read()
    return None


ROOT = r"""(() => {
  const hu = (e) => e.closest('[hidden], [inert], .is-parked, .is-covered, .is-closing');
  const det = [...document.querySelectorAll('.hd-detail')].filter((d) => d.getBoundingClientRect().width && !hu(d)).pop();
  const ov = [...document.querySelectorAll('.hd-win__overlay')].filter((o) => o.getBoundingClientRect().width && !hu(o)).pop();
  return det || ov || document.querySelector('.hd-win') || document.querySelector('.hd-canvas') || document.body;
})()"""

AXE = r"""(async () => {
  if (!window.axe) return null;
  const root = __ROOT__;
  axe.configure({ reporter: 'v1' });
  const r = await axe.run(root, { runOnly: { type: 'tag', values: __TAGS__ }, resultTypes: ['violations'] });
  const why = (n) => (((n.any[0] || n.all[0] || n.none[0] || {}).message || '') + ' | ' + (n.html || '')).replace(/\s+/g, ' ').slice(0, 220);
  // A key that names the node, not where it sits (axe's selector moves when an
  // unrelated node with its class appears): tag, first class, role, name.
  const keyOf = (n) => { const e = document.querySelector(n.target[n.target.length - 1]);
    if (!e) return n.target.join(' ');
    const c = String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).split(' ')[0];
    const name = (e.getAttribute('aria-label') || e.textContent || e.getAttribute('placeholder') || '').replace(/\s+/g, ' ').trim().slice(0, 40);
    return `${e.tagName.toLowerCase()}${c ? '.' + c : ''}${e.getAttribute('role') ? '[' + e.getAttribute('role') + ']' : ''} "${name}"`; };
  return r.violations.map((v) => [v.id, v.impact, v.nodes.length,
    v.nodes.slice(0, __CAP__).map((n) => [n.target.join(' ').slice(-70), why(n), keyOf(n)])]);
})()""".replace("__ROOT__", ROOT)

# Before the walk: where focus and the scrollers were, so the walk leaves no trace.
FOCUS_START = r"""(() => {
  window.__hfScrollBy = performance.now();
  const scrolled = [];
  for (const e of document.querySelectorAll('*')) if (e.scrollTop || e.scrollLeft) scrolled.push([e, e.scrollTop, e.scrollLeft]);
  window.__a11yWalk = { scrolled, was: document.activeElement, seen: new Set() };
  // Start from the top of the page: the first Tab goes to the first stop. A
  // blur alone leaves Chromium's starting point at the control last pressed.
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  const start = document.createElement('span');
  start.tabIndex = -1;
  start.className = 'a11y-walk-start';
  document.body.prepend(start);
  start.focus({ preventScroll: true });
  return true;
})()"""

FOCUS_STEP = r"""(() => {
  window.__hfScrollBy = performance.now();
  const walk = window.__a11yWalk;
  document.querySelector('.a11y-walk-start')?.remove();
  const root = __ROOT__;
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return { end: 'body' };
  // A date or time field takes Tab from part to part (hours, minutes, AM/PM)
  // before it lets go: the same stop again, not a loop.
  if (el === walk.last && el.tagName === 'INPUT' && /^(date|time|datetime-local|month|week)$/.test(el.type)) return { again: true };
  if (walk.seen.has(el)) return { end: 'loop' };
  walk.seen.add(el);
  walk.last = el;
  const cls = (e) => String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).split(' ')[0].slice(0, 40) || e.tagName.toLowerCase();
  const label = (e) => (e.getAttribute('aria-label') || e.textContent || e.getAttribute('placeholder') || '').replace(/\s+/g, ' ').trim().slice(0, 36);
  const field = /^(INPUT|TEXTAREA)$/.test(el.tagName) && !/^(button|checkbox|radio|range|submit|reset)$/.test(el.type || '');
  const inside = root.contains(el) || !!el.closest('.hd-kbd');
  // The look, focused and not: the clone has the classes and the place, never the focus.
  const look = (e) => {
    const sig = (cs) => [cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0 ? cs.outlineStyle + cs.outlineWidth + cs.outlineColor : '',
      cs.boxShadow, cs.backgroundColor, cs.backgroundImage.slice(0, 80), cs.borderColor, cs.borderWidth, cs.color, cs.textDecorationLine,
      cs.transform, cs.filter, cs.opacity].join('|');
    // And its first children: a ring may be drawn on what it holds (the admin's Beta pill).
    return [sig(getComputedStyle(e)), sig(getComputedStyle(e, '::before')), sig(getComputedStyle(e, '::after')),
      ...[...e.children].slice(0, 4).map((c) => sig(getComputedStyle(c)))].join('#');
  };
  // A focus ring that fades in is judged where it ends, not on its first frame.
  for (const a of el.getAnimations({ subtree: true })) if (a.effect?.getTiming?.().iterations !== Infinity) a.finish();
  const twin = el.cloneNode(true);
  twin.removeAttribute('id');
  twin.setAttribute('aria-hidden', 'true');
  twin.tabIndex = -1;
  el.after(twin);
  const plain = look(twin);
  twin.remove();
  // Or a container that shows it (:focus-within: a search box rings, its field does not):
  // up to three levels, each against a shallow copy of itself, which holds no focus.
  let shown = look(el) !== plain;
  for (let p = el.parentElement, i = 0; !shown && p && p !== root && i < 3; p = p.parentElement, i++) {
    const copy = p.cloneNode(false);
    copy.removeAttribute('id');
    copy.setAttribute('aria-hidden', 'true');
    p.after(copy);
    shown = look(copy) !== look(p);
    copy.remove();
  }
  const r = el.getBoundingClientRect();
  return { cls: cls(el), label: label(el), inside, shown, field, w: Math.round(r.width), h: Math.round(r.height) };
})()""".replace("__ROOT__", ROOT)

# The controls on the top layer a finger can press that Tab never reached.
FOCUS_END = r"""(() => {
  const walk = window.__a11yWalk || { seen: new Set(), scrolled: [] };
  const root = __ROOT__;
  const hidden = (e) => e.closest('[hidden], [inert], .is-parked, .is-covered, .is-closing, [aria-hidden=true]');
  // checkVisibility: a closed <details> keeps its contents laid out (content-visibility), never drawn.
  const vis = (e) => { const r = e.getBoundingClientRect(); if (!r.width || !r.height || hidden(e)) return false;
    if (e.checkVisibility && !e.checkVisibility({ visibilityProperty: true })) return false;
    for (let p = e; p && p !== document.documentElement; p = p.parentElement) { const cs = getComputedStyle(p);
      if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity < 0.05) return false; } return true; };
  const cls = (e) => String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).split(' ')[0].slice(0, 40) || e.tagName.toLowerCase();
  const label = (e) => (e.getAttribute('aria-label') || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 36);
  const ctl = [...root.querySelectorAll('button, [role=button], [role=switch], [role=slider], [role=tab], [role=link], [role=checkbox], [role=radio], [role=menuitem], [data-control], a[href], input, select, textarea, .hd-win__chip')]
    .filter((e) => vis(e) && !e.disabled && e.getAttribute('aria-disabled') !== 'true');
  const top = ctl.filter((e) => !ctl.some((o) => o !== e && o.contains(e)));
  const reached = (e) => [...walk.seen].some((s) => s === e || e.contains(s) || s.contains(e));
  const unreachable = top.filter((e) => !reached(e)).map((e) => [cls(e), label(e)]);
  // Put back what the walk moved.
  window.__hfScrollBy = performance.now();
  const a = document.activeElement;
  if (a && a !== document.body) a.blur();
  if (walk.was && walk.was !== document.body && walk.was.isConnected) walk.was.focus({ preventScroll: true });
  for (const [e, top, left] of walk.scrolled) { e.scrollTop = top; e.scrollLeft = left; }
  for (const e of document.querySelectorAll('*')) if ((e.scrollTop || e.scrollLeft) && !walk.scrolled.some(([s]) => s === e)) { e.scrollTop = 0; e.scrollLeft = 0; }
  delete window.__a11yWalk;
  return unreachable;
})()""".replace("__ROOT__", ROOT)


# Reduced motion asked for (the reduced-motion variant): every animation and
# transition the page runs, polled every 50 ms. Under the stylesheet's own rule
# (runtime/css/tokens/preferences.css) a CSS one lasts 0.01 ms and is never
# seen; one that still runs over 100 ms, or loops, is motion nobody asked for:
# a transition the rule does not reach, or a script's own (element.animate).
MOTION_WATCH = r"""(() => {
  if (window.__hfMotion) return true;
  const seen = [];
  const known = new WeakSet();
  const cls = (e) => String(e?.className && e.className.baseVal !== undefined ? e.className.baseVal : e?.className ?? '').split(' ')[0].slice(0, 40) || String(e?.tagName || '?').toLowerCase();
  setInterval(() => {
    for (const a of document.getAnimations()) {
      if (a.playState !== 'running' || known.has(a)) continue;
      const t = a.effect?.getComputedTiming?.();
      if (!t) continue;
      const loop = t.iterations === Infinity;
      if (!(t.duration > 100 || (loop && t.duration > 0))) continue;
      known.add(a);
      const target = a.effect.target;
      if (target?.closest?.('[hidden], .is-parked')) continue;
      seen.push([cls(target) + (a.effect.pseudoElement || ''), a.animationName || a.transitionProperty || 'script', Math.round(t.duration), loop]);
    }
  }, 50);
  window.__hfMotion = { take: () => seen.splice(0) };
  return true;
})()"""
MOTION_TAKE = "window.__hfMotion ? window.__hfMotion.take() : []"


def cdp_tab(c) -> None:
    """Tab, as a key a person presses (DevTools input: :focus-visible applies)."""
    key = {"key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9}
    c.call("Input.dispatchKeyEvent", {"type": "keyDown", **key})
    c.call("Input.dispatchKeyEvent", {"type": "keyUp", **key})


def audit(ev, tab, axe: str | None = None, inject=None, root: str = ROOT, keyboard: bool = True,
          cap: int = 40, past_fields: bool = False) -> dict:
    """{'axe': [...] | None, 'focus': {...}} for the settled top layer.

    ev(js) evaluates an expression in the page (promises awaited); tab() presses
    Tab; inject(src) puts axe-core in the page (when axe is given and the page
    has none yet). `root` is the expression naming what is judged; without
    `keyboard` only axe runs."""
    out: dict = {"axe": None, "focus": None}
    if axe and inject:
        if not ev("!!window.axe"):
            inject(axe)
        out["axe"] = ev(AXE.replace(ROOT, root).replace("__TAGS__", repr(TAGS)).replace("__CAP__", str(cap)))
    if not keyboard:
        return out
    ev(FOCUS_START)
    stops, end = [], "cap"
    # A date or time field's parts cost a press each but are one stop: up to MAX_TABS stops.
    for _ in range(MAX_TABS * 3):
        if len(stops) >= MAX_TABS:
            break
        tab()
        s = ev(FOCUS_STEP.replace(ROOT, root))
        if s.get("again"):
            continue
        if s.get("end"):
            end = s["end"]
            break
        stops.append(s)
        # A field ends the walk on a screen, and what is past it is not judged
        # unreachable: there it brings up the on-screen keys (core/keyboard.js),
        # whose forty keys would be the rest of the walk. The admin walks on
        # (`past_fields`): a desk has a keyboard. Its "Tab lost after a field"
        # on four pages (2026-11-30) was a date or time field, which keeps Tab
        # for its own parts (FOCUS_STEP `again`), and a button that went
        # `disabled` while the field's blur saved, out of the Tab order (now
        # `findable`, admin/components/ui/ad.tsx Button).
        if s["field"] and not past_fields:
            end = "field"
            break
    unreachable = ev(FOCUS_END.replace(ROOT, root))
    out["focus"] = {"stops": stops, "end": end,
                    # Only a walk that went all the way round knows what it never reached.
                    "unreachable": unreachable if end in ("body", "loop") else []}
    return out


def judge(key: str, a11y: dict | None) -> list[str]:
    """A surface's A11Y, FOCUS and MOTION failures, each one line."""
    if not a11y:
        return []
    fails = []
    if a11y.get("motion"):
        fails.append(f"MOTION {key}: moving with reduced motion asked for {a11y['motion'][:5]}"[:300])
    for rule, impact, n, nodes in a11y.get("axe") or []:
        where = "; ".join(f"{n[0]} ({n[1]})" if n[1] else n[0] for n in nodes[:4])
        fails.append(f"A11Y {key}: {rule} [{impact}] x{n}: {where}"[:300])
    focus = a11y.get("focus") or {}
    stops = focus.get("stops") or []
    out = [s for s in stops if not s["inside"]]
    if out:
        fails.append(f"FOCUS {key}: Tab leaves the top layer to {[(s['cls'], s['label']) for s in out[:4]]}"[:300])
    unseen = [s for s in stops if s["inside"] and not s["shown"]]
    if unseen:
        fails.append(f"FOCUS {key}: no visible focus on {[(s['cls'], s['label']) for s in unseen[:6]]}"[:300])
    if focus.get("unreachable"):
        fails.append(f"FOCUS {key}: not reachable by keyboard {focus['unreachable'][:6]}"[:300])
    return fails
