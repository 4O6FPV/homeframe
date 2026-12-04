/**
 * The page holds still under what covers it (a phone's sheets and screens).
 *
 * On a phone the document itself scrolls (pages/window-phone.js), and a
 * screen or a sheet over it is fixed to the glass. A finger that scrolled a
 * fixed layer past its end, or dragged on a part of it with nothing to
 * scroll, scrolled the page behind instead: the board moved under music mode,
 * and iOS rubber-banded it (2026-11-28). `overflow: hidden` on the root does
 * not hold iOS Safari, which scrolls the document anyway, so the body itself
 * is pinned: `position: fixed` at minus where the page was, and put back
 * there, to the pixel, when the last lock is let go.
 *
 * Counted: a screen opened over a sheet holds one more, and the page moves
 * again only when both have gone. Only where the page scrolls (`hd-phone`);
 * a wall's document never scrolls and is left alone.
 */

let holders = 0;
let saved = null;

/* Where the page is, as its scroll events last said (trackPageScroll). Read
 * from `scrollY` as a sheet goes up, it was asked in the task that had just
 * put the sheet in: the browser styled and laid out the whole page there and
 * then to answer, a forced flush in the middle of a camera's first open on a
 * phone (issue 114). Kept from the events instead, it costs nothing to read. */
const tracked = new WeakMap();

/**
 * Follow where `doc`'s page is scrolled, from its scroll events (passive), so a
 * lock reads it without laying the page out. Once per document; a phone's face
 * calls it as it mounts.
 */
export function trackPageScroll(doc = globalThis.document) {
  const win = doc?.defaultView;
  if (!win || tracked.has(doc)) return;
  const at = { x: win.scrollX || 0, y: win.scrollY || 0 };
  tracked.set(doc, at);
  // Pinned, the page reads 0: what it was is the lock's, and it is put back by the release.
  win.addEventListener('scroll', () => {
    if (holders > 0) return;
    at.x = win.scrollX || 0;
    at.y = win.scrollY || 0;
  }, { passive: true });
}

/** True while something holds the page. */
export function pageScrollLocked() {
  return holders > 0;
}

/** Hold the page still; returns the release (safe to call twice). */
export function lockPageScroll(doc = globalThis.document) {
  const html = doc?.documentElement;
  if (!html?.classList.contains('hd-phone') && !holders) return () => {};
  if (holders === 0) {
    const win = doc.defaultView ?? globalThis;
    const body = doc.body;
    const known = tracked.get(doc);
    const y = known ? known.y : win.scrollY || 0;
    const x = known ? known.x : win.scrollX || 0;
    const pin = { position: 'fixed', top: `${-y}px`, left: `${-x}px`, right: '0', width: '100%' };
    // Only what the pin sets is put back; anything else on the body is not ours.
    saved = { y, x, doc, before: Object.fromEntries(Object.keys(pin).map((k) => [k, body.style[k]])) };
    Object.assign(body.style, pin);
    html.classList.add('hd-scroll-locked');
  }
  holders += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    holders -= 1;
    if (holders > 0 || !saved) return;
    const { y, x, before } = saved;
    const target = saved.doc;
    saved = null;
    Object.assign(target.body.style, before);
    target.documentElement.classList.remove('hd-scroll-locked');
    (target.defaultView ?? globalThis).scrollTo?.({ top: y, left: x, behavior: 'instant' });
    // Back where it was, before the scroll event that says so: a lock in between reads this.
    const known = tracked.get(target);
    if (known) Object.assign(known, { x, y });
  };
}
