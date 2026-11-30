/**
 * Whatever changes on a wall reaches every buffer of its glass.
 *
 * SUPERSEDED (2026-11-29): the fault is not stale buffers but frames that reach
 * the glass only once two more follow them; core/glass.js watchGlass gives
 * every change, anywhere in the document, that tail at 2 px of damage a
 * frame (docs/UI-QUALITY.md, "Frames that never reached the glass"). Kept,
 * off, for its tests and the record of what was tried.
 *
 * The Pi 5's GPU path (ANGLE on V3D) presents from a chain of buffers, and a
 * frame repaints only its damage into one of them: a small region that
 * changes over a still background (a clock digit, a timer's countdown, a light
 * tile going on, a now-playing title, a chip, a "Stale" badge) is new in one
 * buffer and old in the others, and the glass shows old and new in turn until
 * something else repaints that corner. The kitchen's clock read "11:00 11:01
 * 11:00 11:01" at 23:00 on 2026-11-28 (UI sign-off). core/motion.js
 * `settleRepaint` and core/glass.js `refreshGlass` cure it where they are
 * called; this cures it wherever the board changes, without each writer
 * having to remember.
 *
 * A MutationObserver on the board (text, children, class) collects what
 * changed; once a frame, a faint layer over each changed element's box is
 * drawn for FRAMES frames at a different opacity each, under one level of
 * 8-bit colour, so every buffer gets that box whole. The element itself is
 * never touched (its own opacity, transitions and animations are its own).
 * Many changes in one frame (a remount, a sheet built) are one whole-glass
 * refresh instead (refreshGlass). Only on the tier that has the fault (high:
 * the Pi 5 walls); the low tier composites in software, phones and tablets
 * present differently.
 */

import { refreshGlass } from './glass.js';
import { currentTier } from './motion.js';

/** Frames each box is drawn in a row: more than the buffers in the chain. */
export const FRAMES = 5;
/** Boxes settled in one frame before it is cheaper to redraw the whole glass. */
export const MAX_BOXES = 12;
/** What is not the board's own: layers that converge the glass on their own. */
const SKIP = '.hd-win__overlay, .hd-detail, .hd-kbd, .hd-glass-refresh';
/** Something over the board: no boxes under it. */
const COVERED = '.hd-win__overlay:not(.is-parked), .hd-detail:not(.is-parked)';
const STEPS = ['0.004', '0.006', '0.005', '0.007', '0.0045', '0.0065'];
/** The largest box settled, as a share of the glass. */
export const BIG = 0.15;
/** Room round a box, for antialiased edges and descenders. */
const PAD = 2;

function nextFrame(fn) {
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(fn);
  else setTimeout(fn, 16);
}

/**
 * Watch `root` (a board) and settle what changes in it. Returns a stop
 * function. Does nothing off the high tier, or without MutationObserver.
 */
export function settleChanges(root, { doc = globalThis.document, tier = () => currentTier(doc) } = {}) {
  const Observer = globalThis.MutationObserver;
  if (!root || !doc?.body || typeof Observer !== 'function') return () => {};
  let host = null;
  const pending = new Set();
  const live = new Map(); // element -> { box, left }
  let scheduled = false;
  let stepping = false;
  let n = 0;

  const ensureHost = () => {
    if (host?.isConnected) return host;
    host = doc.createElement('div');
    host.className = 'hd-settle';
    host.setAttribute('aria-hidden', 'true');
    host.style.cssText = 'position:fixed;inset:0;z-index:2147483646;pointer-events:none;contain:strict;';
    doc.body.appendChild(host);
    return host;
  };

  const clear = () => {
    for (const entry of live.values()) entry.box.remove();
    live.clear();
    // No empty full-glass layer left over the board between settles.
    host?.remove();
    host = null;
  };

  const step = () => {
    stepping = false;
    // A page or sheet came over the board (a press that opens one): its slide
    // gets the frames, and its close redraws the glass anyway.
    if (doc.querySelector?.(COVERED)) {
      clear();
      return;
    }
    n = (n + 1) % STEPS.length;
    for (const [element, entry] of live) {
      if (entry.left <= 0) {
        entry.box.remove();
        live.delete(element);
        continue;
      }
      entry.left -= 1;
      entry.box.style.opacity = STEPS[n];
    }
    if (live.size) {
      stepping = true;
      nextFrame(step);
    } else {
      clear();
    }
  };

  const flush = () => {
    scheduled = false;
    if (tier() !== 'high') {
      pending.clear();
      return;
    }
    const targets = [...pending].filter((e) => e.isConnected);
    pending.clear();
    // A page or sheet on the glass (or on its way): the board under it is
    // covered, and its slide is the frame budget that matters (the kitchen's
    // House open dropped a 28-34 ms frame with boxes drawn under it). What
    // changed meanwhile is converged when it closes: a closing layer redraws
    // the whole glass (core/layer.js, refreshGlass).
    if (doc.querySelector?.(COVERED)) return;
    if (!targets.length) return;
    if (targets.length > MAX_BOXES) {
      refreshGlass();
      return;
    }
    const view = doc.defaultView ?? globalThis;
    const vw = doc.documentElement.clientWidth || view.innerWidth || 0;
    const vh = doc.documentElement.clientHeight || view.innerHeight || 0;
    for (const element of targets) {
      const r = element.getBoundingClientRect();
      if (!r.width || !r.height || r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) continue;
      // A big box is a whole region restyled (the board's own class at a
      // sheet's open, night): its own transition repaints it, and a box over
      // it would redraw that much of the glass five times during the slide.
      if (r.width * r.height > BIG * vw * vh) continue;
      let entry = live.get(element);
      if (!entry) {
        const box = doc.createElement('div');
        // Faint from its first frame: a box at opacity 1 would be a black flash.
        box.style.cssText = `position:absolute;background:#000;pointer-events:none;opacity:${STEPS[n]};`;
        entry = { box, left: 0 };
        live.set(element, entry);
        ensureHost().appendChild(box);
      }
      Object.assign(entry.box.style, {
        left: `${Math.floor(r.left) - PAD}px`, top: `${Math.floor(r.top) - PAD}px`,
        width: `${Math.ceil(r.width) + 2 * PAD}px`, height: `${Math.ceil(r.height) + 2 * PAD}px`,
      });
      entry.left = FRAMES;
    }
    if (live.size && !stepping) {
      stepping = true;
      nextFrame(step);
    }
  };

  const observer = new Observer((records) => {
    // A page or sheet over the board (or building to come over it): nothing to
    // settle, and its build is thousands of records the open's frames should
    // not spend a walk on (one query, not a closest() a record).
    if (tier() !== 'high' || doc.querySelector?.(COVERED)) {
      pending.clear();
      return;
    }
    for (const record of records) {
      const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
      if (!target || target === host || host?.contains(target)) continue;
      // Pages, sheets, detail screens and the keyboard are layers: they redraw
      // the glass themselves when they move (core/layer.js), and a box drawn
      // over one mid-slide would only cost the slide frames.
      if (target.closest?.(SKIP)) continue;
      pending.add(target);
    }
    if (pending.size && !scheduled) {
      scheduled = true;
      // After the page's own frame work, so the box is where the change landed.
      nextFrame(flush);
    }
  });
  observer.observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] });

  return () => {
    observer.disconnect();
    pending.clear();
    clear();
  };
}
