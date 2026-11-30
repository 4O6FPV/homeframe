/**
 * Every frame the page draws reaches the glass: a short tail of frames after
 * the last change.
 *
 * On the Pi 5 walls (Chromium 156, ANGLE GLES on Mesa 23.2 v3d, labwc
 * scanning Chromium's linear buffers out directly) a frame's pixels land in
 * the buffer on the glass only once two more frames have followed it. Chromium
 * commits each frame and the compositor reports it presented, but the GPU work
 * that draws it is only flushed by the frames after it. So the last two frames
 * of ANY change are missing from the glass until something else draws.
 * Measured on the kitchen (2026-11-29, docs/UI-QUALITY.md "Frames that never
 * reached the glass"), with grim and with the plane's own framebuffer
 * (kmsgrab):
 *   - a finger held on a tile: the pressed state never showed (6 of 6 holds,
 *     150-400 ms);
 *   - the More button released under the House page stayed pressed on the
 *     glass for 8 s and more, then blinked as the X's close drew frames again;
 *   - a fade ended two frames short (an ease-in close sat at a quarter of its
 *     scrim, then jumped), and a layer faded out and removed stayed on the
 *     glass ("the ghost on the glass", 2026-11-27: the menu at ~40 %).
 * Any two later frames cure it, wherever they draw: two frames of a 2 px
 * change in a corner showed the press as well as a full-screen redraw did.
 * `V3D_DEBUG=always_flush` cures it in the driver, but halved the frames of
 * every open; a newer Mesa is the platform fix.
 *
 * So: whenever anything may have changed what is drawn (watchGlass: a DOM
 * mutation, a transition or animation ending, a scroll ending, a touch, a
 * picture loading) a 2x2 px dot in the corner, below one level of 8-bit
 * colour, gets a different opacity each frame for TAIL_FRAMES frames (from
 * requestAnimationFrame: one tiny style change a frame). Each of those frames
 * damages 2x2 px. Asked again while it runs, the tail is made longer, never
 * doubled.
 * Not on the low tier (software compositing has no such queue).
 *
 * `refreshGlass` (what a layer calls when it leaves, core/layer.js) keeps its
 * full-screen layer for five frames, then the tail: a leave drawn on with the
 * 2 px tail alone brought the page it left back for a frame (see below).
 */

import { currentTier } from './motion.js';

/** Frames drawn after the last change: the wall needs two (measured), four for margin. */
export const TAIL_FRAMES = 4;
/** Kept for callers and tests that count the old refresh's frames. */
export const FRAMES = TAIL_FRAMES;
const FRAME_MS = 17;
/** Below one level of 8-bit colour: never seen. */
const FROM = 0.004;
const TO = 0.007;

let dot = null;
let until = 0;
let pending = false;
let left = 0;
/** Tails asked for (started or made longer) since boot: the crawl's "was the glass drawn again". */
let asked = 0;
let lastAsk = 0;

const now = () => (globalThis.performance?.now ? globalThis.performance.now() : Date.now());

function nextFrame(fn) {
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(fn);
  else setTimeout(fn, 16);
}

function finish() {
  dot?.remove();
  pending = false;
  left = 0;
}

/**
 * Draw TAIL_FRAMES (or `frames`) more frames from now. Safe anywhere: without
 * a document, on the low tier, it does nothing.
 */
export function flushGlass(frames = TAIL_FRAMES) {
  const doc = globalThis.document;
  if (!doc?.body || currentTier(doc) === 'low') return;
  asked += 1;
  lastAsk = now();
  const want = now() + frames * FRAME_MS;
  until = Math.max(until, want);
  if (pending) {
    // Running: longer, not a second one.
    left = Math.max(left, frames);
    return;
  }
  pending = true;
  if (!dot) {
    dot = doc.createElement('div');
    // The class the crawl counts (engine.py: "the glass was drawn again").
    dot.className = 'hd-glass-refresh';
    dot.setAttribute('aria-hidden', 'true');
  }
  // Inline, so it holds whatever stylesheet a board has: fixed in a corner,
  // above everything, drawn but not seen, never under a finger.
  dot.style.cssText = `position:fixed;left:0;top:0;width:2px;height:2px;z-index:2147483647;background:#000;pointer-events:none;contain:strict;opacity:${FROM};`;
  doc.body.appendChild(dot);
  // A different opacity each frame, set from the main thread. Not a compositor
  // animation: on Find music a Web Animations opacity tail on the dot drew
  // frames that still left the press off the glass (0 of 3), while the same
  // dot stepped from requestAnimationFrame put it on (kitchen, 2026-11-29).
  left = frames;
  let n = 0;
  const step = () => {
    if (!pending) return;
    if (left > 0) {
      left -= 1;
      n += 1;
      dot.style.opacity = String(n % 2 ? TO : FROM);
      nextFrame(step);
      return;
    }
    finish();
  };
  nextFrame(step);
}

/* --- after something leaves: the whole glass, five frames ---------------- */

/** Frames the whole glass is drawn after a layer leaves it. */
export const LEAVE_FRAMES = 5;
/** Opacities the full-screen layer steps through, each a real raster step and all under one level of 8-bit colour. */
const STEPS = ['0.004', '0.006', '0.005', '0.007', '0.0045', '0.0065'];
let layer = null;
let layerLeft = 0;
let layerPending = false;
let layerN = 0;

/**
 * After anything leaves the glass (core/layer.js and the callers that remove
 * by hand): a layer the size of the screen, drawn for LEAVE_FRAMES frames at a
 * different opacity each, then the tail. Not the 2 px tail alone: a Back drawn
 * on with 2 px frames showed the page it left again for a frame in 5 of 15
 * Backs on the kitchen (fidelity BLINK; 0 of 12 with the whole glass). Each
 * of these frames repaints everything, so no buffer keeps a region of the page
 * that left. It runs at rest (the leave is over), where a full frame costs
 * nothing anyone sees.
 */
export function refreshGlass() {
  const doc = globalThis.document;
  if (!doc?.body || currentTier(doc) === 'low') return;
  asked += 1;
  lastAsk = now();
  layerLeft = LEAVE_FRAMES;
  if (layerPending) return;
  layerPending = true;
  if (!layer) {
    layer = doc.createElement('div');
    layer.className = 'hd-glass-refresh';
    layer.setAttribute('aria-hidden', 'true');
  }
  // Inline, so it holds whatever stylesheet a board has: fixed, the whole
  // screen, above everything, drawn but not seen, never under a finger.
  layer.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:#000;pointer-events:none;contain:strict;';
  layerN = (layerN + 1) % STEPS.length;
  layer.style.opacity = STEPS[layerN];
  doc.body.appendChild(layer);
  const step = () => {
    if (!layerPending) return;
    if (layerLeft > 0) {
      layerLeft -= 1;
      layerN = (layerN + 1) % STEPS.length;
      layer.style.opacity = STEPS[layerN];
      nextFrame(step);
      return;
    }
    layer.remove();
    layerPending = false;
    // Its own leaving is a frame too: the tail puts it on the glass.
    flushGlass();
  };
  nextFrame(step);
}

/* --- what may change the glass --------------------------------------------- */

let watching = null;

/**
 * Tail every change: DOM mutations anywhere (classes, styles, text, nodes),
 * the end of a transition, animation or scroll, a touch going down or up (a
 * pressed look that is a style rule, not a class), a picture or font landing.
 * Returns a stop function. One watcher per document.
 */
export function watchGlass(doc = globalThis.document) {
  if (!doc?.documentElement) return () => {};
  if (watching) return watching;
  const kick = () => flushGlass();
  const Observer = globalThis.MutationObserver;
  let observer = null;
  if (typeof Observer === 'function') {
    observer = new Observer((records) => {
      // Our own dot coming and going is not a change.
      for (const r of records) {
        const ours = (n) => n === dot || n === layer;
        if (ours(r.target) || (r.type === 'childList' && [...r.addedNodes, ...r.removedNodes].every(ours))) continue;
        kick();
        return;
      }
    });
    observer.observe(doc.documentElement, { subtree: true, childList: true, characterData: true, attributes: true });
  }
  const events = ['transitionend', 'transitioncancel', 'animationend', 'animationcancel', 'scrollend', 'pointerdown', 'pointerup', 'pointercancel', 'load', 'error'];
  for (const type of events) doc.addEventListener(type, kick, { capture: true, passive: true });
  const fonts = doc.fonts;
  const onFonts = () => kick();
  fonts?.addEventListener?.('loadingdone', onFonts);
  watching = () => {
    observer?.disconnect();
    for (const type of events) doc.removeEventListener(type, kick, { capture: true });
    fonts?.removeEventListener?.('loadingdone', onFonts);
    watching = null;
  };
  return watching;
}

/* Read-only, for the probes and the crawl (DevTools): is it watching, how many tails, one stuck? */
if (typeof globalThis === 'object') {
  globalThis.__homeframeGlass = {
    watching: () => Boolean(watching),
    asked: () => asked,
    // A tail still running well past the last ask: its animation never finished.
    stuck: () => (pending || layerPending) && now() - Math.max(lastAsk, until) > 1000,
  };
}

/** For tests: start clean. */
export function _resetGlass() {
  finish();
  dot = null;
  layer?.remove();
  layerPending = false;
  watching?.();
}

/** For tests: whether a tail or a whole-glass redraw is under way. */
export function isRefreshing() {
  return pending || layerPending;
}
