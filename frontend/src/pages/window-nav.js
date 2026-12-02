/**
 * The window's navigation stack (docs/UI-QUALITY.md §6, "One navigation model
 * per surface"): pages that slide in and out with Back, and a sheet only for a
 * shallow, one-decision action.
 *
 * The window had one sheet slot. Every level of a task (House → Rooms → a room
 * → a light) closed the sheet it stood on and built the next in its place, and
 * Back rebuilt the level it came from: its scroll, a half-typed search and a
 * half-pressed confirm were gone, a popup that took the slot never gave it
 * back, and a sheet that grew a second level kept being a sheet, cramming a
 * task with depth into a card. The household's word for it was "it crams
 * everything instead of opening a new page".
 *
 * Here a task with depth is a stack:
 *
 *   - `open(entry, { page })` puts something on the glass. From the board, a
 *     shallow thing (one light, the fan, a timer) is a **sheet**; anything with
 *     depth (the house menu, a room, Find music) is a **page**. Anything opened
 *     from what is already open is **pushed** as a page over it: it slides in,
 *     the one under it is kept, untouched, and detached once covered.
 *   - `back()` pops: the page under comes back exactly as it was left (its
 *     scroll, its search, its state) and the top slides out.
 *   - Opening a route already in the stack goes back to it rather than piling
 *     a second copy on top (a calendar saved from its event).
 *   - A sheet whose content does not fit becomes a page in place: a sheet never
 *     scrolls and never shrinks its rows below a finger (the layout rule).
 *   - The whole stack is one entry with the surface arbiter
 *     (core/surface-manager.js): a popup or an alert covers it (suspended:
 *     inert, its keyboard put away) and hands it back when it ends; the panel
 *     resting ends it. Every push and pop is a transition there, so a second
 *     tap mid-slide is swallowed and a popup waits for the slide to land.
 *
 * An entry is `{ overlay, paint?, destroy?, route?, kept? }`: its overlay is the
 * `.hd-win__overlay` the window's frames build (window-parts.js), and a kept
 * page (window-keep.js) brings `kept.show()` / `kept.putAway()` so parking stays
 * its business.
 */

import { closeKeyboard, isKeyboardOpen } from '../core/keyboard.js';
import { createLayer } from '../core/layer.js';
import { getSurfaceManager, LAYER } from '../core/surface-manager.js';

/** How long a page slides in, and out (runtime/css/pages/window.css). */
export const PUSH_MS = 280;
export const POP_MS = 100;
/** How long a closing sheet fades (window.css `.is-closing`). */
export const CLOSE_MS = 170;
/** Where nothing slides: how long a fresh page or sheet still swallows a tap meant for what was there. */
export const STILL_GUARD_MS = 250;
/** How long a sheet rises (hd-win-rise, .22 s). */
const RISE_MS = 240;
/** What a page going back, or a whole close, puts on as it goes. */
const POP_CLASSES = ['is-leaving', 'is-closing', 'is-off'];

const nextFrame = (fn) => {
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(() => fn());
  else setTimeout(fn, 0);
};

/** The scroller of a frame: its sheet body. */
const scrollerOf = (entry) => entry.overlay.querySelector(':scope > .hd-win__sheet') ?? entry.overlay;

export function createWindowNav({
  host,
  manager = getSurfaceManager(),
  key = 'window-nav',
  still = () => false,
  onChange = () => {},
} = {}) {
  /** Bottom first. */
  const stack = [];
  let handle = null;
  let suspended = false;
  let latest = null;

  const top = () => stack.at(-1) ?? null;

  function changed() {
    // Back's depth follows the stack (core/surface-manager.js attachBack).
    handle?.update?.();
    try {
      onChange(top());
    } catch (error) {
      console.error('homeframe: nav listener threw', error);
    }
  }

  /* --- the DOM of one entry: its layer (core/layer.js) ------------------
   * One layer per overlay: a kept page's sheet objects (one per open) all
   * drive the same one, so a close's end never lands on the open after it. */

  function layerOf(entry) {
    entry.layer ??= createLayer(entry.overlay, { kind: 'page', host, still, maxMs: PUSH_MS + 20, placeClasses: ['is-stacked'],
      // A parked page's sheet waits off-stage (window.css): unparked, it slides in that frame.
      parkedAtStart: true });
    return entry.layer;
  }

  /** On the glass: `from` a class it starts from for a frame, `swap` in place. */
  function mount(entry, { before = null, from = null, enter = null, maxMs = PUSH_MS + 20, swap = false, instant = false } = {}) {
    entry.kept?.show?.();
    const layer = layerOf(entry);
    layer.hold(suspended);
    entry.risen = swap
      ? layer.swap({ host, before, maxMs: 200, instant })
      : layer.show({ host, before, from, enterClass: enter, maxMs, instant });
    return entry.risen;
  }

  /** Back under the top, as it was left: drawn again, scrolled where it was.
   *  The scroll is the DOM's own: a covered page stays in the document (only
   *  not drawn), so its every scroller is where it was left, and one that had
   *  to leave the document brings its offsets back with it (core/layer.js
   *  detach). It was a copy read when the push LANDED and put back on Back:
   *  a Back inside the slide put back the copy of the push before (a page
   *  left at the top came back scrolled where it had been the time before,
   *  a jump under the eye: crawl GLITCH SCROLL-JUMP), and only the sheet's own
   *  scroll was ever kept, never a list scrolling inside it. */
  function reveal(entry, before) {
    entry.kept?.show?.();
    const layer = layerOf(entry);
    layer.hold(suspended);
    layer.uncover({ host, before });
    // What changed while it was covered, painted once now.
    if (entry.stale && latest) {
      entry.stale = false;
      entry.paint?.(latest);
    }
  }

  /** Covered: out of reach at once (`is-under`, inert); once the top has landed
   *  (`until`, its show), not drawn (`is-covered`: visibility hidden). It stays
   *  in the document, laid out: Back is then a style change and a paint, not a
   *  relayout of the whole page (detached and reattached, a Back under load
   *  held the slide-out's first frame 200+ ms in the harness, 2026-11-26). */
  function cover(entry, until) {
    layerOf(entry).cover({
      until,
      instant: still(),
      maxMs: PUSH_MS + 20,
    });
  }

  /** Off the glass for good: kept pages are put away (parked), the rest
   *  destroyed. `leave` the classes it fades out with; none: at once. Its end
   *  is the layer's commit: never, when an open of the same overlay came first. */
  function unmount(entry, { leave = null, maxMs = POP_MS + 20 } = {}) {
    const kept = Boolean(entry.kept?.putAway);
    const instant = !leave || still();
    return layerOf(entry).hide({
      park: kept,
      leaveClass: leave,
      maxMs,
      instant,
      onCommit: () => {
        if (kept) {
          entry.kept.putAway();
          return;
        }
        // What it ran stops after a frame without it on the glass.
        if (entry.destroy) nextFrame(() => entry.destroy());
      },
    });
  }

  /* --- the arbiter's entry ---------------------------------------------- */

  function suspendDom() {
    suspended = true;
    const entry = top();
    // Inert, its field let go (the keyboard goes with it: core/keyboard.js).
    if (entry) layerOf(entry).hold(true);
  }

  function resumeDom() {
    suspended = false;
    const entry = top();
    if (!entry) return;
    layerOf(entry).hold(false);
    if (entry.stale && latest) {
      entry.stale = false;
      entry.paint?.(latest);
    }
  }

  function claim(layer) {
    if (handle && handle.status !== 'ended' && handle.status !== 'dropped') {
      handle.setPriority(LAYER[layer]);
      return;
    }
    suspended = false;
    handle = manager.request({
      key,
      layer,
      endOnRest: true,
      show: () => resumeDom(),
      suspend: () => suspendDom(),
      resume: () => resumeDom(),
      // Escape, a tablet's system Back: one level, as the Back button.
      back: () => {
        back();
        return true;
      },
      // One history entry per level, so a tablet's Back steps down the stack.
      depth: () => stack.length,
      // Ended by the manager (the panel rested, another surface took the
      // layer): off the glass at once.
      onEnd: () => {
        handle = null;
        closeAll({ instant: true });
      },
    });
    if (!handle.front) suspendDom();
  }

  function release() {
    const h = handle;
    handle = null;
    h?.end();
  }

  /* --- moving ----------------------------------------------------------- */

  /**
   * Put `entry` on the glass.
   * @param {object} entry `{ overlay, paint?, destroy?, route?, kept? }`
   * @param {object} [options]
   * @param {boolean} [options.page] a task with depth: a page even from the board
   * @param {boolean} [options.swap] in place of the top (no exit and entrance)
   */
  function open(entry, { page = false, swap = false } = {}) {
    // Going to somewhere already open is going back to it.
    const at = entry.route ? stack.findIndex((e) => e.route === entry.route) : -1;
    if (at !== -1 && at < stack.length - 1) {
      popTo(at, { replaceWith: entry });
      return entry;
    }
    // The same route on top again (a sheet that reopens itself): in place.
    const inPlace = swap || (at !== -1 && at === stack.length - 1);
    if (inPlace && stack.length) {
      const old = stack.pop();
      entry.kind = old.kind === 'page' || page ? 'page' : 'sheet';
      dress(entry, stack.length);
      // The backdrop never leaves; the body settles in (`is-swap`, taken off once settled).
      mount(entry, { before: old.overlay.parentNode === host ? old.overlay : null, swap: true, instant: still() });
      if (old.overlay !== entry.overlay) unmount(old);
      stack.push(entry);
      afterMount(entry);
      changed();
      return entry;
    }
    const depth = stack.length;
    entry.kind = depth || page ? 'page' : 'sheet';
    dress(entry, depth);
    claim(entry.kind);
    const under = top();
    stack.push(entry);
    if (entry.kind === 'page' && !still()) {
      // In from the side. A fresh frame starts sliding in the frame it is
      // inserted (`@starting-style`, window.css): no frame lost to a class
      // change. One already in the document (a kept page, parked) is put
      // off-stage for a frame, then let go.
      const fresh = !entry.overlay.isConnected;
      mount(entry, { enter: 'is-entering', from: fresh ? null : 'is-off', maxMs: PUSH_MS + 20 });
      manager.transition(PUSH_MS);
    } else {
      mount(entry, { maxMs: RISE_MS + 20, instant: still() });
      // Still (the low tier, reduced motion): no slide, but the same guard. A
      // second tap of a double tap on the desk Pi 3 landed on what had just
      // opened in its place (the menu's backdrop) and closed it again (uiqa
      // w-adv, 2026-11-27): the arbiter swallows a tap made for what was there.
      if (still()) manager.guard?.(STILL_GUARD_MS);
      else manager.transition(entry.kind === 'sheet' ? RISE_MS : PUSH_MS);
    }
    // Covered once the top has landed; until then it is what the top slides over.
    if (under) cover(under, layerOf(entry));
    if (suspended) suspendDom();
    afterMount(entry);
    changed();
    return entry;
  }

  /** The frame's classes for where it sits. */
  function dress(entry, depth) {
    entry.overlay.classList.toggle('is-page', entry.kind === 'page');
    // Which page this is, for what stays open through a quiet spell (runtime/home-return.js).
    if (entry.route) entry.overlay.dataset.hdRoute = String(entry.route);
    // Over another page: no second dimming of the photo (its own backdrop is clear).
    entry.overlay.classList.toggle('is-stacked', depth > 0);
    // Back where there is somewhere to go back to; the bottom of the stack has only its close.
    const backButton = entry.overlay.querySelector(':scope > .hd-win__sheet > .hd-win__back');
    if (backButton && backButton.hidden !== (depth === 0)) backButton.hidden = depth === 0;
  }

  /** A sheet that does not fit is a page (the layout rule): measured once it
   *  is laid out, and grown BEFORE that frame is painted. Measured two frames
   *  later (as it was), the sheet was drawn rising at its own size and then
   *  jumped to the page's, wider and its controls re-flowed, ~35 ms into the
   *  open. A ResizeObserver is told in the rendering step itself, after layout
   *  and before paint: the sheet is grown there, laid out again in the same
   *  frame, and the first frame drawn is the page (crawl GLITCH SHEET-GREW). */
  function afterMount(entry) {
    if (entry.kind !== 'sheet') return;
    const body = scrollerOf(entry);
    const measure = () => {
      if (stack.at(-1) !== entry || entry.kind !== 'sheet' || !entry.overlay.isConnected) return;
      if (body.scrollHeight > body.clientHeight + 2) promote(entry);
    };
    const RO = globalThis.ResizeObserver;
    if (typeof RO === 'function') {
      const ro = new RO(() => {
        ro.disconnect();
        measure();
      });
      ro.observe(body);
      return;
    }
    nextFrame(() => nextFrame(measure));
  }

  function promote(entry) {
    entry.kind = 'page';
    entry.overlay.classList.add('is-page', 'is-grown');
    if (stack[0] === entry) claim('page');
  }

  /** A field taking typing (the tablet's or the phone's own keyboard up for it). */
  const typingIn = (entry) => {
    const doc = globalThis.document;
    const active = doc?.activeElement;
    if (!active || active === doc.body || !entry?.overlay?.contains(active)) return null;
    if (active.isContentEditable) return active;
    if (active.tagName === 'TEXTAREA') return active;
    if (active.tagName !== 'INPUT') return null;
    const type = (active.getAttribute('type') || 'text').toLowerCase();
    return ['text', 'search', 'email', 'url', 'tel', 'password', 'number'].includes(type) ? active : null;
  };

  /* What was typing when the finger came down. The press on Back moves focus
   * to the button before its click (Chromium focuses a pressed button), so
   * at the click the field has already let go: it is read at the touch. */
  let typingAtPress = null;
  let pressAt = -Infinity;
  host?.addEventListener?.('pointerdown', () => {
    typingAtPress = typingIn(top());
    pressAt = globalThis.performance?.now?.() ?? Date.now();
  }, { capture: true, passive: true });
  const wasTyping = () => {
    const now = globalThis.performance?.now?.() ?? Date.now();
    const field = now - pressAt < 1500 ? typingAtPress : null;
    typingAtPress = null;
    return field ?? typingIn(top());
  };

  /** Back one level; the last level closes. `fromButton`: the page's own Back,
   *  pressed (not the platform's Back, whose history entry is already spent). */
  function back({ fromButton = false } = {}) {
    // A page with views of its own (a recipe open in the book) steps back
    // inside itself first: Back returns to where you were, one level a press.
    if (top()?.inner?.()) return;
    // The keys up: Back puts them away first (the way a phone's Back does),
    // and the page stays. It used to leave the page under the person's search
    // (uiqa crawl, kitchen, 2026-11-27).
    if (isKeyboardOpen()) {
      closeKeyboard();
      const active = globalThis.document?.activeElement;
      if (active && /^(INPUT|TEXTAREA)$/.test(active.tagName)) active.blur?.();
      return;
    }
    // The same with the device's own keyboard (a tablet, a phone): the page's
    // Back puts it away first and the page stays; a second Back leaves, as on
    // the walls and as Android's Back does. It left the page under the
    // person's search (living room tablet crawl, 2026-11-28). Not for the
    // platform's Back (a phone's swipe, a tablet's system Back): Android's
    // keyboard takes that one itself, and its history entry is already spent.
    const field = fromButton ? wasTyping() : null;
    if (field) {
      // Let go now (if the press had not already taken its focus): the
      // keyboard goes with it, the page stays.
      if (globalThis.document?.activeElement === field) field.blur?.();
      return;
    }
    if (stack.length <= 1) {
      closeAll();
      return;
    }
    const leaving = stack.pop();
    const under = top();
    reveal(under, leaving.overlay);
    unmount(leaving, { leave: POP_CLASSES, maxMs: POP_MS + 20 });
    if (!still()) manager.transition(POP_MS);
    if (under.kind === 'sheet' && stack.length === 1) claim('sheet');
    changed();
  }

  /** Back to `index` (kept), optionally replacing what is there with a fresh build. */
  function popTo(index, { replaceWith = null } = {}) {
    const leaving = stack.splice(index + 1);
    let target = stack[index];
    const before = leaving[0]?.overlay ?? null;
    if (replaceWith) {
      replaceWith.kind = target.kind;
      dress(replaceWith, index);
      stack[index] = replaceWith;
      // A kept page asked for again is the same overlay: it only comes back.
      if (replaceWith.overlay !== target.overlay) unmount(target);
      target = replaceWith;
    }
    reveal(target, before?.parentNode === host ? before : null);
    const front = leaving.pop();
    for (const e of leaving) unmount(e);
    if (front) {
      unmount(front, { leave: POP_CLASSES, maxMs: POP_MS + 20 });
      if (!still()) manager.transition(POP_MS);
    }
    if (target.kind === 'sheet' && stack.length === 1) claim('sheet');
    changed();
  }

  /** Everything off the glass: the top fades, and the page at the bottom with
   *  it when the top is stacked (its backdrop is the one dimming of the
   *  photo); the rest go at once. */
  function closeAll({ instant = false } = {}) {
    if (!stack.length) {
      release();
      return;
    }
    const all = stack.splice(0);
    const front = all.pop();
    const fade = !instant && !still();
    const bottom = fade && all.length ? all.shift() : null;
    for (const e of all) unmount(e);
    if (bottom) unmount(bottom, { leave: 'is-closing', maxMs: CLOSE_MS });
    if (fade) {
      unmount(front, { leave: 'is-closing', maxMs: CLOSE_MS });
      manager.transition(CLOSE_MS);
    } else unmount(front);
    suspended = false;
    release();
    changed();
  }

  /** A state batch: the top paints now; the covered ones when they are uncovered. */
  function paint(states) {
    latest = states;
    stack.forEach((entry, i) => {
      if (i === stack.length - 1 && !suspended) entry.paint?.(states);
      else entry.stale = true;
    });
  }

  return {
    open,
    back,
    popTo,
    closeAll,
    paint,
    top,
    depth: () => stack.length,
    isOpen: () => stack.length > 0,
    isSuspended: () => suspended,
    /** Where the stack is, as routes: "house/rooms/room:Kitchen". */
    path: () => stack.map((e) => e.route ?? '?').join('/'),
    entries: () => stack.slice(),
  };
}
