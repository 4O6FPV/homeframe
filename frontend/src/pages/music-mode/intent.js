/**
 * Music mode — what a press on a way in says before its click does.
 *
 * A finger that comes down on a way into music mode (the house menu's entry,
 * a speaker sheet's chip, the music face's button, the dock's chip, a phone's
 * player bar) and stays put for PRESS_HOLD_MS is a tap on its way: the screen
 * is built ahead (./screen.js prepareMusicMode) while the finger is still
 * down, and the click shows it (openMusicMode commits what was built); its
 * DOM at once, its first drawing (style, layout, raster) once the finger has
 * stayed still for RENDER_HOLD_MS. One
 * that moves past PRESS_SLOP_PX, is cancelled (the browser took it for a
 * scroll), leaves the control, or is lifted with no click after it within
 * RELEASE_GRACE_MS was something else: what was built leaves the document at
 * once (./screen.js cancelMusicMode).
 *
 * Every listener is passive and none of them changes anything on the glass:
 * the press's own look stays pages/window-parts.js pressFeedback's, and a
 * scroll that starts on the control is never held up. A way in without a
 * press (a key, the remote, voice, a script's click) opens as it always did.
 */

import { cancelMusicMode, prepareMusicMode } from './screen.js';

/** A finger still this long is a tap on its way. */
export const PRESS_HOLD_MS = 50;
/** Further than this from where it came down, it is a drag (pressFeedback lets go at 12). */
export const PRESS_SLOP_PX = 10;
/**
 * Still down and still this long, the screen is drawn ahead too (style,
 * layout, paint, raster). Its first drawing is one ~40 ms main-thread frame
 * and ~70 ms of GPU raster on a Pi 5: a lift that lands in it waits for it
 * (the click came 25-75 ms late, kitchen traces 2026-11-28), and a scroll
 * that starts in it shares the GPU. A quick tap (60-120 ms) is built ahead
 * only (its DOM and JS, the tap's long task gone); a press held longer is
 * shown from its parking, already rastered.
 */
export const RENDER_HOLD_MS = 150;
/** "Still" for drawing ahead: a finger that has moved further than this may be starting a scroll. */
export const STILL_PX = 4;
/** Lifted, the click comes in the same few milliseconds; past this none is coming. */
export const RELEASE_GRACE_MS = 500;

/**
 * Wire a way in. `request()` answers what its click will open, as
 * `[ctx, options]` (openMusicMode's arguments), or null for nothing.
 * Returns a function that takes the listeners off again.
 *
 * @param {HTMLElement} node
 * @param {() => [object, object] | null} request
 * @param {object} [hooks] for tests: prepare / cancel
 */
export function musicModePress(node, request, { prepare = prepareMusicMode, cancel = cancelMusicMode } = {}) {
  if (!node?.addEventListener) return () => {};
  let press = null;
  const doc = globalThis.document;

  const clear = () => {
    if (!press) return;
    clearTimeout(press.hold);
    clearTimeout(press.grace);
    doc?.removeEventListener('scroll', onScroll, { capture: true });
    doc?.removeEventListener('pointerup', onElsewhere, { capture: true });
    doc?.removeEventListener('pointercancel', onElsewhere, { capture: true });
    const { built } = press;
    press = null;
    return built;
  };
  /** The press was something else: whatever it built goes. */
  const abort = () => {
    if (clear()) cancel();
  };
  // A scroll of what the control is in (not some other moving part of the board).
  const onScroll = (event) => {
    const t = event.target;
    if (t === doc || t === doc?.documentElement || t?.contains?.(node)) abort();
  };
  /* The lift or cancel seen by the document: one the control itself will hear
   * is its own (below); one it never will (it was taken out of the document
   * under the finger, a re-render) ends the press here, so nothing built for
   * it stays parked. */
  const onElsewhere = (event) => {
    if (!same(event) || press.up) return;
    if (node.isConnected && node.contains?.(event.target)) return;
    abort();
  };

  const onDown = (event) => {
    abort();
    if (event.isPrimary === false || (event.button !== undefined && event.button > 0) || node.disabled) return;
    const now = () => Date.now();
    press = { id: event.pointerId, x: event.clientX, y: event.clientY, at: now(), up: false, moved: false, built: false, hold: 0, grace: 0 };
    const mine = press;
    const steady = () => press === mine && !mine.up && !mine.moved && now() - mine.at >= RENDER_HOLD_MS;
    doc?.addEventListener('scroll', onScroll, { capture: true, passive: true });
    doc?.addEventListener('pointerup', onElsewhere, { capture: true, passive: true });
    doc?.addEventListener('pointercancel', onElsewhere, { capture: true, passive: true });
    press.hold = setTimeout(() => {
      if (press !== mine || mine.up || doc?.hidden || node.isConnected === false) return;
      let args = null;
      try {
        args = request();
      } catch (error) {
        console.error('homeframe: music mode press', error);
      }
      if (!args) return;
      const [ctx, options = {}] = args;
      mine.built = prepare(ctx, { ...options, origin: options.origin ?? null }, { steady }) !== false;
    }, PRESS_HOLD_MS);
  };
  const same = (event) => press && (press.id === undefined || event.pointerId === undefined || event.pointerId === press.id);
  const onMove = (event) => {
    if (!same(event) || press.up) return;
    const far = Math.hypot(event.clientX - press.x, event.clientY - press.y);
    if (far > PRESS_SLOP_PX) abort();
    else if (far > STILL_PX) press.moved = true;
  };
  const onUp = (event) => {
    if (!same(event)) return;
    clearTimeout(press.hold);
    press.up = true;
    if (!press.built) {
      clear();
      return;
    }
    // The click is next; a lift that is not followed by one let the build go.
    const mine = press;
    press.grace = setTimeout(() => { if (press === mine) abort(); }, RELEASE_GRACE_MS);
  };
  const onLeave = (event) => {
    // A touch's lift sends its leave after the up: only a leave while still down ends it.
    if (same(event) && !press.up) abort();
  };
  // Runs after the control's own click handler (added before this): the open
  // has taken the build by now, or it was not this screen that opened.
  const onClick = () => {
    if (clear()) cancel();
  };

  const opts = { passive: true };
  node.addEventListener('pointerdown', onDown, opts);
  node.addEventListener('pointermove', onMove, opts);
  node.addEventListener('pointerup', onUp, opts);
  node.addEventListener('pointercancel', abort, opts);
  node.addEventListener('pointerleave', onLeave, opts);
  node.addEventListener('lostpointercapture', onLeave, opts);
  node.addEventListener('click', onClick);
  return () => {
    abort();
    node.removeEventListener('pointerdown', onDown, opts);
    node.removeEventListener('pointermove', onMove, opts);
    node.removeEventListener('pointerup', onUp, opts);
    node.removeEventListener('pointercancel', abort, opts);
    node.removeEventListener('pointerleave', onLeave, opts);
    node.removeEventListener('lostpointercapture', onLeave, opts);
    node.removeEventListener('click', onClick);
  };
}
