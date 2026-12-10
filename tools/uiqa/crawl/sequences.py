"""Scripted rapid sequences: the re-entry a crawl never makes.

The crawl presses one control and waits over a second; a wall is pressed twice
in 80 ms and reopened while it still fades. Each sequence here is a few taps at
fixed gaps (by selector, on the glass as it is at that moment) or, where the
race is a few milliseconds wide, clicks scheduled inside the page; then the
glass settles and two things are judged:

  where   the screen it ends on (engine SIG's title), when the sequence says
  inv     the invariants (invariants.js), the between-settles watch included

Every sequence starts from the board (Crawl.close_all) and goes back there.
"""
from __future__ import annotations

import json
import time

# The top layer's own controls: not parked, not closing, not under another page.
TOP = ".hd-win__overlay:not(.is-parked):not(.is-closing):not(.is-under):not(.is-covered) > .hd-win__sheet"
MORE = ".hd-win__more"
CLOSE = f"{TOP} > .hd-win__close"
BACK = f"{TOP} > .hd-win__back"


def entry(key: str) -> str:
    return f"{TOP} [data-entry='{key}']"


# Where a selector's element is, if it is on the glass and the top thing under its center.
AT = r"""((sel) => {
  const hidden = (e) => e.closest('[hidden], [inert], .is-parked, .is-closing');
  for (const e of document.querySelectorAll(sel)) {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height || hidden(e)) continue;
    const x = r.x + r.width / 2, y = r.y + r.height / 2;
    const hit = document.elementFromPoint(x, y);
    if (hit && (e.contains(hit) || hit.contains(e))) return [x, y];
  }
  return null;
})(%s)"""


def _title(sig: str) -> str:
    """'House#2' -> 'House'; 'board' stays."""
    return sig.split(" / ")[-1].split("#")[0]


# name -> (prelude, steps, expect): a prelude is settled taps (selector, wait s);
# a step is (selector | ("same",), wait ms after it); `expect` is the title the
# glass ends on. ("same",) taps where the previous step tapped: a double tap's
# second half, landing on whatever has appeared there by then.
# The gaps respect two deliberate guards of the arbiter (core/surface-manager.js):
# a second tap within 400 ms and 40 px of the last is the same tap again (the
# House page's Close sits where ⋮ was), and a tap made on a layer while it moves
# is swallowed (a push 280 ms, a Back 100 ms). So re-entry is timed just past
# them: Close 450 ms after ⋮, a reopen 105 ms after Back, inside the 120 ms
# before the Back's own clean-up runs (window-nav.js POP_MS + 20).
#
# The reopen's touch must come down after the Back's 100 ms and its click (on
# the lift) land before 120 ms: a 20 ms window in emulation (wider on a loaded
# Pi, whose timers run late). A step is (selector, ms after it[, hold s]); the
# sweep tries the window at 4 ms steps, each from a fresh prelude.
def _back_reopen(key, title):
    pre = [(MORE, 1.0), (entry(key), 1.4)]
    seqs = {
        f"back-reopen:{key}": (pre, [(BACK, 100, 0.005), (entry(key), 0, 0.005)], title),
        # The reopen inside the Back's clean-up is the race; the second Back
        # comes once that reopen has landed (it was a fixed 330 ms).
        f"back-reopen-back:{key}": (pre, [(BACK, 100, 0.005), (entry(key), still(330), 0.005), (BACK, 0)], "House"),
    }
    # The same race to the millisecond: clicks scheduled in the page (CLICKS),
    # past the tap guard (a script's click is not a finger's), at each point of
    # the Back's 120 ms clean-up. What it tests is the page's own timers.
    for gap in (60, 90, 110):
        seqs[f"back-reopen-timed:{key}@{gap}"] = (pre, {"clicks": [(BACK, 0), (entry(key), gap)]}, title)
    return seqs


# The frames the browser drew while a sequence ran (its steps, to the settle):
# the cadence a failure is weighed against (judge, run).
FRAMES_START = r"""(() => { const f = window.__seqFrames = { at: [], stop: false }; let last = null;
  const tick = (ts) => { if (last !== null) f.at.push(ts - last); last = ts; if (!f.stop && f.at.length < 2000) requestAnimationFrame(tick); };
  requestAnimationFrame(tick); return true; })()"""
FRAMES_READ = r"""(() => { const f = window.__seqFrames; if (!f) return null; f.stop = true;
  const fr = f.at.slice().sort((a, b) => a - b);
  const q = (x) => (fr.length ? Math.round(fr[Math.min(fr.length - 1, Math.floor(x * fr.length))] * 10) / 10 : null);
  return { n: fr.length, p50: q(0.5), p90: q(0.9), max: q(1) }; })()"""


# Clicks at exact offsets, each on the selector's element as it is at that moment.
CLICKS = r"""((plan) => {
  const hidden = (e) => e.closest('[hidden], [inert], .is-parked, .is-closing');
  const t0 = performance.now();
  window.__seqClicks = [];
  for (const [sel, at] of plan) setTimeout(() => {
    const e = [...document.querySelectorAll(sel)].find((x) => !hidden(x) && x.getBoundingClientRect().width);
    window.__seqClicks.push([sel.slice(-30), Math.round(performance.now() - t0), Boolean(e)]);
    e?.click();
  }, at);
  return true;
})(%s)"""


class still:  # noqa: N801 - reads as a wait in the tables below
    """A step's wait that is for something to land, not a race's gap: at least
    `min_ms`, then until nothing on the glass is on its way (engine STILL), up
    to `max_ms`. A fixed 330 ms after a reopen was outrun by the push itself on
    a loaded host, and the Back after it came in mid-push (back-reopen-back,
    issue 94)."""

    def __init__(self, min_ms: int, max_ms: int = 4000):
        self.min_ms, self.max_ms = min_ms, max_ms

    def __repr__(self):
        return f"still({self.min_ms})"


def _wait(crawl, wait) -> None:
    if isinstance(wait, still):
        crawl.wait_still(wait.min_ms / 1000, wait.max_ms / 1000)
    else:
        time.sleep(wait / 1000)


# In the page, as a step or a prelude entry: ("js", code, wait) -- wait in ms
# for a step, in s for a prelude entry.
def js(code, wait):
    return ("js", code, wait)


TOP_BODY = f"document.querySelector({json.dumps(TOP)})"
# The crawl's own scroll, marked so the frame watch (glitches.js SCROLL-JUMP)
# does not count it as a jump.
def scroll_to(y):
    return f"window.__hfScrollBy = performance.now(); {TOP_BODY}.scrollTop = {y}"


# Music mode built ahead on a press (frontend pages/music-mode/intent.js,
# screen.js): a finger still on its entry for 50 ms builds the screen parked
# and inert; the click shows THAT screen; a drag, a cancel or a lift with no
# click lets it go. A step ("press", sel, hold s, dy px, cancel) holds a finger
# on sel, then drags it dy px (0: none) and lifts it (or the browser cancels it).
def press(sel, hold, dy=0, cancel=False, wait=0):
    return ("press", sel, hold, dy, cancel, wait)


# Judged in the page after the glass settles: the sentences returned are failures.
MM_OPEN = r"""(() => { const all = [...document.querySelectorAll('.hd-detail--musicmode')]; const out = [];
  if (all.length !== 1) out.push(`${all.length} music mode screens in the document`);
  for (const d of all) { if (d.matches('.is-parked, [inert]')) out.push(`music mode shown ${d.className} inert=${d.hasAttribute('inert')}`);
    if (+getComputedStyle(d).opacity < 0.99) out.push(`music mode at opacity ${getComputedStyle(d).opacity}`);
    if (!d.querySelector('.hd-mm__player, .hd-mm__start')) out.push('music mode shown half built'); }
  return out; })()"""
MM_GONE = r"""(() => { const all = [...document.querySelectorAll('.hd-detail')]; const out = [];
  if (all.length) out.push(`${all.length} screen(s) left in the document: ${all.map((d) => d.className).join(' | ')}`);
  if (document.documentElement.classList.contains('hd-has-detail')) out.push('hd-has-detail left on');
  return out; })()"""
MM_SEQUENCES = {
    # Press, still, lift: the open is the screen built on the press.
    "mm-press-open": ([(MORE, 1.0)], [press(entry("music-mode"), 0.12, wait=900)], {"probe": MM_OPEN}),
    # Press, still (built), then a scroll: nothing left anywhere, the menu where it was.
    "mm-press-scroll": ([(MORE, 1.0)], [press(entry("music-mode"), 0.12, dy=-200, wait=700)], {"where": "House", "probe": MM_GONE}),
    # Press, still, then the browser takes the touch (a pan): let go.
    "mm-press-cancel": ([(MORE, 1.0)], [press(entry("music-mode"), 0.12, cancel=True, wait=700)], {"where": "House", "probe": MM_GONE}),
    # A drag that starts before the hold: nothing was ever built.
    "mm-drag-early": ([(MORE, 1.0)], [press(entry("music-mode"), 0.02, dy=-200, wait=700)], {"where": "House", "probe": MM_GONE}),
    # Scrolled away, then tapped: the kept build is shown, whole.
    "mm-scroll-then-tap": ([(MORE, 1.0)], [press(entry("music-mode"), 0.12, dy=-200, wait=300),
                                           press(entry("music-mode"), 0.1, wait=900)], {"probe": MM_OPEN}),
    # A tap too quick to build ahead (and a key's click): opened in the tap, as before.
    "mm-quick-tap": ([(MORE, 1.0)], [press(entry("music-mode"), 0.01, wait=900)], {"probe": MM_OPEN}),
}

SEQUENCES = {
    **MM_SEQUENCES,
    "house-reentry": ([], [(MORE, 450), (CLOSE, 80), (MORE, 0)], "House"),
    # The palette switched by a state batch while the menu slides in and while
    # it fades out (window.js applyNight: it waits for the layers to land).
    # The palette is asked for 60 ms into the slide and 40 ms into the fade
    # (the race); each step after waits for the glass to land (it was 700 ms).
    "night-midslide": ([], [(MORE, 60), js("__hf.setNight(true)", still(700)), (CLOSE, 40),
                           js("__hf.setNight(false)", still(700)), (MORE, 0)], "House"),
    # Pictures that arrive late (gate.py /__slow/): the greeting's face and a
    # photo sent from a phone, never drawn before they are decoded (MOT-9).
    "greet-photo": ([], [js("__hf.greet()", 1500), js("document.querySelector('.hd-win__greet')?.click()", 0)], "board"),
    "photo-card": ([], [js("__hf.photo()", 1500)], None),
    "more-double": ([], [(MORE, 60), (("same",), 0)], "House"),
    # A quiet spell with a page open, scrolled (runtime/home-return.js): the
    # glass goes back to the board, every layer off (issue #56).
    "home-quiet": ([(MORE, 1.0), (entry("cameras"), 1.4), js(scroll_to(40), 0.2)],
                   [js("__hf.goHome()", 800)], "board"),
    # Music mode stays open through it by default (models/stay_open.py), and
    # is closed like anything else where the screen did not ask for that.
    "home-quiet-musicmode": ([(MORE, 1.0), (entry("music-mode"), 1.6)],
                             [js("__hf.goHome()", 800)], {"probe": MM_OPEN}),
    "home-quiet-musicmode-off": ([(MORE, 1.0), (entry("music-mode"), 1.6)],
                                 [js("__hf.goHome([])", 800)], {"probe": MM_GONE}),
    **_back_reopen("recipes", "Recipes"),
    **_back_reopen("meals", "Meals"),
    **_back_reopen("music", "Find music"),
}
FAST = ["house-reentry", "more-double", "home-quiet", "home-quiet-musicmode", "home-quiet-musicmode-off", "back-reopen:recipes", "back-reopen-back:recipes",
        *[f"back-reopen-timed:{k}@{g}" for k in ("recipes", "meals", "music") for g in (60, 90, 110)],
        "night-midslide", "greet-photo", "photo-card", *MM_SEQUENCES]

# A phone's pages scroll their whole sheet: a page left scrolled, pushed over
# and Back again before the push landed comes back where it was left, not where
# it was the time before (window-nav.js: the scroll is the DOM's, never a
# stale copy put back).
PHONE_SEQUENCES = {
    "scroll-fast-back": (
        [(MORE, 1.0), (entry("cameras"), 1.4), js(scroll_to(40), 0.2), (f"{TOP} .hd-win__camcell", 1.2),
         (BACK, 0.8), js(scroll_to(0), 0.8)],
        {"clicks": [(f"{TOP} .hd-win__camcell", 0), (BACK, 150)]}, "Cameras"),
}
SEQUENCES.update(PHONE_SEQUENCES)

# A heavy page's first-ever open (the harness's `?cold=1`: nothing built
# ahead): it slides in whole, never an empty placeholder swapped for the page
# under the eye (window-open.js openUnbuilt).
COLD_SEQUENCES = {f"cold-open:{k}": ([(MORE, 1.0)], [(entry(k), 1200)], t)
                  for k, t in (("recipes", "Recipes"), ("meals", "Meals"), ("watch", "Watch something"), ("music", "Find music"))}
# A sheet taller than the glass (the harness's `?locks=30`: thirty doors) grows
# into a page as it opens, before its first frame is drawn, never drawn as a
# sheet and then jumping to a page's size (window-nav.js afterMount).
COLD_SEQUENCES["doors-grow"] = ([], [(".hd-win__pill", 800)], None)
SEQUENCES.update(COLD_SEQUENCES)

# The device's own keyboard (an Android user agent in the gate, the tablets
# and the phones): the page's Back with a field typing puts the keyboard away and the
# page stays; a second Back leaves (window-nav.js back, living room tablet
# 2026-11-28). From the media stage, out to the board first.
# A board without Recipes (the bedside, the desk) types in Find music's search
# instead: the first of the two on its menu ("pick"), and once Back is judged
# against the page that was open ("=").
NATIVE_SEQUENCES = {
    "native-keys-back": (
        [("opt", ".hd-win__stage > .hd-win__close", 1.0), (MORE, 1.0), ("pick", [entry("recipes"), entry("music")], 1.4),
         (f"{TOP} .hd-search__field", 0.8)],
        [(BACK, 700)], "="),
    "native-keys-back-twice": (
        [("opt", ".hd-win__stage > .hd-win__close", 1.0), (MORE, 1.0), ("pick", [entry("recipes"), entry("music")], 1.4),
         (f"{TOP} .hd-search__field", 0.8)],
        [(BACK, 700), (BACK, 0)], "House"),
}
SEQUENCES.update(NATIVE_SEQUENCES)
PHONE_FAST = [*PHONE_SEQUENCES, "mm-press-open", "mm-press-scroll", "mm-scroll-then-tap"]

# Every tile under a finger (#206): on a 5-inch 800 x 480 panel the day's lines
# pushed the tile row 23 % off the foot of the glass, and the Now Playing card
# stood over what was above it (the status, the people and the menu on a
# theme's header strip; the first tiles beside a theme's hero column). Judged
# on the board at rest, with the card up when the board's state plays music:
# each tile whole on the glass, and its center and four points a quarter in
# from its corners answered by the tile itself; the status, each person and
# the menu answered at their centers; the card whole on the glass; no tile's
# value cut to an ellipsis (#208; in the stylesheet's own look too, #216).
TILES_REACH = r"""(() => {
  const out = [], vw = innerWidth, vh = innerHeight;
  const cls = (e) => (e ? `${e.tagName.toLowerCase()}.${String(e.className.baseVal ?? e.className).split(' ').slice(0, 2).join('.')}` : 'nothing');
  const shown = (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const name = (e) => (e.getAttribute('aria-label') || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 24) || cls(e);
  const taps = (e, points, what) => {
    const r = e.getBoundingClientRect();
    if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1) {
      out.push(`${what} "${name(e)}" is not whole on the glass: ${Math.round(r.left)},${Math.round(r.top)} to ${Math.round(r.right)},${Math.round(r.bottom)} of ${vw} x ${vh}`);
      return;
    }
    for (const [fx, fy] of points) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy;
      const hit = document.elementFromPoint(x, y);
      if (hit && e.contains(hit)) continue;
      out.push(`a tap on ${what} "${name(e)}" at ${Math.round(x)},${Math.round(y)} lands on ${cls(hit?.closest('.hd-win__now, .hd-win__track, .hd-win__tile, .hd-win__overlay') ?? hit)}`);
      return;
    }
  };
  const tiles = [...document.querySelectorAll('.hd-win > .hd-win__tiles > .hd-win__tile')].filter(shown);
  if (!tiles.length) out.push('no tile on the board');
  for (const t of tiles) taps(t, [[.5, .5], [.25, .25], [.75, .25], [.25, .75], [.75, .75]], 'tile');
  for (const c of document.querySelectorAll('.hd-win__quiet .hd-win__pill, .hd-win__quiet .hd-win__face, .hd-win__quiet .hd-win__more')) if (shown(c)) taps(c, [[.5, .5]], 'the top row\'s');
  // A value cut to an ellipsis is a number nobody can read (#208): themes' bigger type at 480 px.
  // In the stylesheet's own look too (#216: "1 open" at 800 px wide), and not a playing track's
  // title, which a tile clips on purpose.
  for (const v of document.querySelectorAll('.hd-win > .hd-win__tiles > .hd-win__tile:not(.hd-win__tile--media) .hd-win__tile-value')) {
    if (shown(v) && v.scrollWidth > v.clientWidth + 1) out.push(`a tile's value "${name(v)}" is cut off: ${v.scrollWidth} px of text in ${v.clientWidth}`);
  }
  const card = document.querySelector('.hd-win__now');
  if (/[?&]music=1/.test(location.search) && !(card && shown(card))) out.push('music plays and no Now Playing card is on the glass: the tiles were not judged under it');
  if (card && shown(card)) for (const c of card.querySelectorAll('button, [role=slider]')) if (shown(c)) taps(c, [[.5, .5]], 'the Now Playing card\'s');
  return out;
})()"""
# A camera on a small glass (#245): on a 7-inch 800 x 480 panel the camera's
# sheet gave its picture a strip 160 px high in a box 700 px wide, under a
# title row and two rows of chips, and the board's camera tile was mostly its
# name's chip and the word "Live". Judged with the sheet open from the tile:
# the picture whole (nothing cropped) and as large as the glass allows (lying
# down, three quarters of its height or all of its width; upright, all of its
# width); lying down, the cameras' chips on one row; the close and every chip
# no smaller than the screen's touch floor, the close whole on the glass and
# answering; and on the board under it, the camera tile's name no more than a
# third of the tile's height with "Live" not said. From 640 px up (a card on a
# desk's or a kitchen's glass, upright or not) the picture's box has the
# picture's shape, so nothing is cropped (#250).
CAMERA_FIT = r"""(() => {
  const out = [], vw = innerWidth, vh = innerHeight, wide = vw > vh, small = vw <= 640 || vh <= 640;
  const top = document.querySelector(%s);
  const box = top?.querySelector('.hd-win__camera');
  if (!box) return ['no camera sheet on the glass'];
  const touch = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hd-touch-min')) || 48;
  const pic = [...box.querySelectorAll('.hd-camera__video, .hd-camera__still, .hd-win__camera-poster')]
    .find((e) => e.getClientRects().length && ((e.naturalWidth || e.videoWidth) > 0));
  if (!pic) out.push('the camera sheet shows no picture');
  else {
    const r = pic.getBoundingClientRect(), nw = pic.naturalWidth || pic.videoWidth, nh = pic.naturalHeight || pic.videoHeight;
    const fit = getComputedStyle(pic).objectFit, shape = nw / nh;
    const scale = fit === 'cover' ? Math.max(r.width / nw, r.height / nh) : Math.min(r.width / nw, r.height / nh);
    const w = nw * scale, h = nh * scale;
    if (w > r.width + 2 || h > r.height + 2) out.push(`the picture is cropped: ${Math.round(w)} x ${Math.round(h)} drawn in a box ${Math.round(r.width)} x ${Math.round(r.height)}`);
    const seen = [Math.min(w, r.width), Math.min(h, r.height)];
    const enough = wide ? (seen[1] >= vh * .75 || seen[0] >= vw * .98) : seen[0] >= vw * .98;
    if (small && !enough) out.push(`the picture is ${Math.round(seen[0])} x ${Math.round(seen[1])} of a ${vw} x ${vh} glass (its shape is ${shape.toFixed(2)}:1)`);
    // From 640 px up the sheet is a card: its picture's box has the picture's shape (#250), so nothing
    // is cropped and there are no bars where the box could have been narrower.
    if (!small && Math.abs(r.width / r.height - shape) > shape * .03) out.push(`the picture's box is ${Math.round(r.width)} x ${Math.round(r.height)} (${(r.width / r.height).toFixed(2)}:1) for a ${shape.toFixed(2)}:1 picture`);
    const b = box.getBoundingClientRect();
    if (b.left < -1 || b.top < -1 || b.right > vw + 1 || b.bottom > vh + 1) out.push('the picture\'s box is not whole on the glass');
  }
  const chips = [...top.querySelectorAll('.hd-win__chips > .hd-win__chip')].filter((e) => e.getClientRects().length);
  const rows = new Set(chips.map((c) => Math.round(c.getBoundingClientRect().top)));
  if (wide && rows.size > 1) out.push(`the cameras' chips are on ${rows.size} rows`);
  for (const c of chips) {
    const r = c.getBoundingClientRect();
    if (r.height < touch - 1 || r.width < touch - 1) out.push(`the chip "${c.textContent.trim()}" is ${Math.round(r.width)} x ${Math.round(r.height)} px under a ${touch} px finger`);
    if (r.top < -1 || r.bottom > vh + 1) out.push(`the chip "${c.textContent.trim()}" is off the glass`);
  }
  const close = top.querySelector(':scope > .hd-win__close');
  const cr = close?.getBoundingClientRect();
  if (!cr) out.push('the camera sheet has no close');
  else {
    if (cr.width < touch - 1 || cr.height < touch - 1) out.push(`the close is ${Math.round(cr.width)} x ${Math.round(cr.height)} px under a ${touch} px finger`);
    if (cr.left < -1 || cr.top < -1 || cr.right > vw + 1 || cr.bottom > vh + 1) out.push('the close is not whole on the glass');
    const hit = document.elementFromPoint(cr.left + cr.width / 2, cr.top + cr.height / 2);
    if (!(hit && close.contains(hit))) out.push('a tap on the close lands on something else');
  }
  // A row that scrolls says so (#250): its far edge fades while chips are out of sight there.
  const row = top.querySelector('.hd-win__chips');
  if (row && row.scrollWidth > row.clientWidth + 2) {
    const st = getComputedStyle(row), mask = st.maskImage || st.webkitMaskImage;
    if (!mask || mask === 'none') out.push('the cameras\' chips scroll but say nothing of it (no fade at the edge with more behind it)');
  }
  const tile = small ? document.querySelector('.hd-win > .hd-win__tiles > .hd-win__tile--camera') : null;
  const label = tile?.querySelector('.hd-win__tile-label'), value = tile?.querySelector('.hd-win__tile-value');
  if (small && !(tile && label)) out.push('no camera tile on the board');
  else if (small) {
    const t = tile.getBoundingClientRect(), l = label.getBoundingClientRect();
    if (l.height > t.height / 3 + 1) out.push(`the camera tile's name is ${Math.round(l.height)} px of a tile ${Math.round(t.height)} px high`);
    if (l.right > t.right + 1 || l.left < t.left - 1) out.push('the camera tile\'s name runs out of its tile');
    if (value && value.getClientRects().length) out.push(`the camera tile says "${value.textContent.trim()}" over its picture`);
  }
  return out;
})()""" % json.dumps(TOP)
SMALL_SEQUENCES = {"tiles-reach": ([], [js("0", 200)], {"where": "board", "probe": TILES_REACH})}
# The camera's own sheet, opened from its tile; the title is the camera's.
CAMERA_SEQUENCES = {"camera-fit": ([(".hd-win > .hd-win__tiles > .hd-win__tile--camera", 2.5)], [js("0", 200)], {"where": "Front door", "probe": CAMERA_FIT})}
SEQUENCES.update(CAMERA_SEQUENCES)
SEQUENCES.update(SMALL_SEQUENCES)


def run_one(crawl, name: str) -> dict:
    pre, steps, expect = SEQUENCES[name]
    probe = None
    if isinstance(expect, dict):
        probe = expect.get("probe")
        expect = expect.get("where")
    out = {"name": name, "skipped": None, "where": None, "expect": expect, "inv": [], "probe": []}
    if not crawl.close_all():
        out["skipped"] = "could not get back to the board"
        return out
    crawl.check()  # settle, and empty the watch of whatever came before
    for item in pre:
        if item[0] == "js":
            crawl.ev(item[1])
            time.sleep(item[2])
            continue
        if item[0] == "pick":
            # The first of these on the glass; none of them is a skip.
            at = next((a for a in (crawl.ev(AT % json.dumps(sel)) for sel in item[1]) if a), None)
            if not at:
                out["skipped"] = f"prelude: none of {item[1]} on the glass"
                return out
            crawl.tap(*at)
            time.sleep(item[2])
            continue
        if item[0] == "opt":
            # Tapped only when it is there (the media stage, already dismissed or not).
            at = crawl.ev(AT % json.dumps(item[1]))
            if at:
                crawl.tap(*at)
                time.sleep(item[2])
            continue
        sel, wait = item
        at = crawl.ev(AT % json.dumps(sel))
        if not at:
            out["skipped"] = f"prelude: {sel} not on the glass"
            return out
        crawl.tap(*at)
        time.sleep(wait)
    last = None
    crawl.ev(FRAMES_START)
    if expect == "=":
        # Judged against where the prelude left it: the steps must not leave.
        expect = out["expect"] = _title(crawl.sig())
    if isinstance(steps, dict):
        plan = steps["clicks"]
        crawl.ev(CLICKS % json.dumps(plan))
        time.sleep(max(ms for _, ms in plan) / 1000 + 0.05)
        out["clicks"] = crawl.ev("window.__seqClicks")
        steps = []
    for step in steps:
        if step[0] == "js":
            crawl.ev(step[1])
            _wait(crawl, step[2])
            continue
        if step[0] == "press":
            _, sel, hold, dy, cancel, wait = step
            at = crawl.ev(AT % json.dumps(sel))
            if not at:
                out["skipped"] = f"{sel} not on the glass"
                break
            _press(crawl, at, hold, dy, cancel)
            last = at
            time.sleep(wait / 1000)
            continue
        sel, wait_ms, hold = (*step, 0.03)[:3]
        at = last if sel == ("same",) else crawl.ev(AT % json.dumps(sel))
        if not at:
            out["skipped"] = f"{sel} not on the glass"
            break
        crawl.tap(*at, hold=hold)
        last = at
        _wait(crawl, wait_ms)
    # Every close timer (170 ms) and slide (280 ms) has run: at least 0.6 s, and
    # until the glass is still (a loaded host runs them late).
    crawl.wait_still(0.6, 4.0)
    out["frames"] = crawl.ev(FRAMES_READ)
    out["inv"] = crawl.check()
    out["where"] = _title(crawl.sig())
    if probe and not out["skipped"]:
        out["probe"] = crawl.ev(probe) or []
    crawl.close_all()
    return out


def _press(crawl, at, hold, dy, cancel):
    """A finger down at `at`, still for `hold` s, then dragged `dy` px over ~250 ms and lifted (or canceled)."""
    x, y = at
    call = crawl.c.call
    call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    time.sleep(hold)
    n = 12 if dy else 0
    for i in range(1, n + 1):
        time.sleep(0.02)
        call("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y + dy * i / n}]})
    call("Input.dispatchTouchEvent", {"type": "touchCancel" if cancel else "touchEnd", "touchPoints": []})


# A sequence is a race against the page's own timers, run on a shared host. A
# failure is run once more, but only when the frames of the failing try say the
# browser was behind: drawn late (p90 over LATE_P90_MS) or stalled (a frame
# over LATE_MAX_MS). Then a retry that passes is a WARN with both tries'
# numbers, and a retry that fails is red. A failure on frames drawn on time is
# the page's, and red at once (issue 94).
LATE_P90_MS = 25
LATE_MAX_MS = 100


def late(frames: dict | None) -> bool:
    """The browser fell behind while the sequence ran."""
    if not frames or not frames.get("n"):
        return False
    return (frames.get("p90") or 0) > LATE_P90_MS or (frames.get("max") or 0) > LATE_MAX_MS


def _frames_said(frames: dict | None) -> str:
    if not frames:
        return "frames not read"
    return f"frames p50 {frames.get('p50')} / p90 {frames.get('p90')} / max {frames.get('max')} ms over {frames.get('n')}"


def run(crawl, names) -> list[dict]:
    out = []
    for n in names:
        if n not in SEQUENCES:
            continue
        r = run_one(crawl, n)
        # A step's target not on the glass in time is a timing too (a skip in the
        # prelude returns before any frame is read, and is never retried).
        if _fails(r) and late(r.get("frames")):
            crawl.log(f"  {n}: {_fails(r)[0]} with the browser behind ({_frames_said(r.get('frames'))}): once more")
            again = run_one(crawl, n)
            again["first"] = {k: r.get(k) for k in ("where", "inv", "probe", "frames")}
            again["first"]["fails"] = _fails(r)
            r = again
        out.append(r)
    return out


def _fails(r: dict) -> list[str]:
    """One run's failures, as judge words them."""
    fails = []
    if r.get("skipped"):
        return [f"SEQ {r['name']}: skipped ({r['skipped']})"]
    if r["expect"] and r["where"] != r["expect"]:
        fails.append(f"SEQ {r['name']}: ended on {r['where']}, not {r['expect']}")
    for v in r.get("probe") or []:
        fails.append(f"SEQ {r['name']}: {v}")
    for v in r.get("inv") or []:
        fails.append(f"INV seq {r['name']}: {v[0]} {v[1]}")
    return fails


def judge(results: list[dict]) -> list[str]:
    fails = []
    for r in results:
        now = _fails(r)
        first = r.get("first")
        if first and now:
            # Behind twice and wrong twice: red, both tries' numbers with it.
            fails += [f"{f} (and at the first try, {_frames_said(first.get('frames'))}; again: {_frames_said(r.get('frames'))})"
                      for f in now]
        elif first:
            fails += [f"WARN-SEQ {r['name']}: passed on a second try; the first ({_frames_said(first.get('frames'))}): {f}"
                      for f in first["fails"]]
        else:
            fails += [f if late(r.get("frames")) or not r.get("frames") else f"{f} ({_frames_said(r.get('frames'))}: on time, not retried)"
                      for f in now]
    return fails
