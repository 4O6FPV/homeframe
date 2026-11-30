/**
 * Parked sheets (window-keep.js says why): a kept heavy page's own sheet, left
 * in the window while it is closed, invisible, inert and rastered ahead, so
 * opening it is a class change and a compositor animation (window-open.js).
 *
 * A parked sheet is `.hd-win__overlay.is-parked` with `inert`: opacity 0, so
 * cc draws nothing of it, and no finger, focus or reader reaches it. While it
 * is `is-priming` it is drawn at opacity 0.001 so its tiles are rastered, in
 * idle time and never at rest (runtime/css/pages/window.css).
 */

import { createLayer, layerOf } from '../core/layer.js';
import { isResting } from '../core/rest.js';
import { currentTier, mountCap, parking } from './window-keep.js';

/** How long a sheet is drawn to have its tiles rastered: a heavy page took
 *  22-48 ms of GPU raster plus its pictures' decode on the kitchen Pi 5
 *  (2026-11-02); a parked layer's tiles are required for the frame that draws
 *  it, so a few frames would do, and 600 ms is room for a slow decode. */
export const PRIME_MS = 600;
// The same quiet the menu's pages are built ahead in (window-open.js).
const PRIME_QUIET_MS = 4000;

/** `root` is the window, `keep` its kept pages, `activity()` the board's activity clock. */
export function createParking({ root, keep, activity }) {
  let stopPrime = null;
  let priming = null;

  const parks = () => mountCap(currentTier()) > 0;
  const mounted = (page) => Boolean(page?.frame?.overlay?.isConnected);

  /** A parked page whose sheet changed since its tiles were drawn, most recent first. */
  function nextDirty() {
    for (const key of keep.keys().reverse()) {
      const page = keep.peek(key);
      if (page?.dirty && !page.shown && mounted(page)) return page;
    }
    return null;
  }

  /** Watches a page's sheet: a change while parked (its own refresh landing,
   *  home() putting it back) is rastered ahead again, not in the next rise. */
  function observe(page) {
    if (page.unobserve || typeof MutationObserver !== 'function') return;
    const observer = new MutationObserver(() => {
      if (page.shown) return;
      page.dirty = true;
      primeLater();
    });
    observer.observe(page.frame.body, { subtree: true, childList: true, attributes: true, characterData: true });
    page.unobserve = () => observer.disconnect();
    // What changed while it was on the glass was drawn there.
    page.forget = () => observer.takeRecords();
  }

  /** Past the cap the least recently used parked sheets leave the document;
   *  their pages stay kept and attach on open, as before parking. */
  function settle() {
    const cap = mountCap(currentTier());
    let count = 0;
    for (const key of keep.keys().reverse()) {
      const page = keep.peek(key);
      // A pinned sheet (Find music) stays parked outside the cap: detached
      // behind four other heavy pages it took ~560 ms to come back (uiqa
      // crawl, kitchen, 2026-11-27). The Pi 5 walls have the room: 8 GB,
      // the GPU in shared memory, its process ~240 MB.
      if (!mounted(page) || page.pinned) continue;
      count += 1;
      if (count > cap && !page.shown) detach(page.frame.overlay);
    }
  }

  /** A closed (or built-ahead) page's sheet waits: parked in the window
   *  (hidden on the low tier), or detached where parking is off ('detached'). Its
   *  layer (core/layer.js) holds the classes: parked is `is-parked`, inert,
   *  nothing transient left on. */
  function park(page) {
    const { overlay } = page.frame;
    if (priming?.page === page) endPrime();
    page.forget?.();
    page.shown = false;
    page.sheet = null;
    // A pinned page (Find music) stays drawn at .001 while parked: its forty
    // covers kept rastered and decoded. Primed once and then let go, it came
    // back to the glass only once they had been rastered again, popping in
    // whole ~470 ms after the tap instead of sliding (uiqa, kitchen, 2026-11-27).
    // Never where parked sheets are hidden (the low tier): nothing is drawn there.
    const mode = parking();
    overlay.classList.toggle('is-priming', mode === 'drawn' || (Boolean(page.pinned) && mode !== 'hidden'));
    const layer = createLayer(overlay, { kind: 'page' });
    if (!parks()) {
      layer.detach();
    } else {
      if (!overlay.isConnected) page.dirty = true;
      layer.park({ host: root });
    }
    // Transient UI goes back while nobody sees it, not as the sheet next rises.
    page.home?.();
    settle();
    primeLater();
  }

  /** About to go on the glass (window-nav.js shows its layer: the classes
   *  that start its rise, nothing inserted unless it was detached, `inert`
   *  lifted a frame later and only if it is still the one in front). */
  function show(page) {
    const { overlay } = page.frame;
    if (priming?.page === page) endPrime();
    page.forget?.();
    page.shown = true;
    overlay.classList.remove('is-priming');
  }

  function primeLater() {
    if (stopPrime || priming || parking() !== 'primed' || !nextDirty()) return;
    const clock = activity();
    // The admin's preview and the tests' boards have no activity clock.
    if (!clock?.whenIdle) return;
    stopPrime = clock.whenIdle('window-prime', primeNext, { quietMs: PRIME_QUIET_MS });
  }

  function primeNext() {
    stopPrime = null;
    // At rest the window draws only what is seen (faces/rest-gate.css): waking
    // asks again (pages/window.js).
    if (isResting()) return;
    const page = nextDirty();
    if (!page) return;
    page.dirty = false;
    page.frame.overlay.classList.add('is-priming');
    priming = { page, timer: setTimeout(() => { endPrime(); primeLater(); }, PRIME_MS) };
  }

  function endPrime() {
    if (!priming) return;
    const { page, timer } = priming;
    priming = null;
    clearTimeout(timer);
    if (parking() !== 'drawn' && !page.pinned) page.frame.overlay.classList.remove('is-priming');
  }

  function release() {
    if (typeof stopPrime === 'function') stopPrime();
    stopPrime = null;
    endPrime();
  }

  return { parks, observe, park, show, settle, primeLater, release };
}

/** Out of the document: through its layer, so its model says so too. */
function detach(overlay) {
  const layer = layerOf(overlay);
  if (layer) layer.detach();
  else overlay.remove();
}

export { detach as detachOverlay };
