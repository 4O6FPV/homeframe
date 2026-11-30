/**
 * A picture as a background, never before it is decoded (UI-STANDARDS MOT-9).
 *
 * Set straight to a URL still loading, a background is drawn empty and the
 * picture pops in one or several frames later: the cover art on the speaker
 * sheet, the now-playing chip, the shelf art (uiqa crawl, 2026-11-27). Here
 * the picture is loaded and decoded off-screen first and only then put on the
 * node; one this page has already decoded goes on at once. The last wish wins:
 * a newer picture asked for while an older one decodes replaces it.
 */
const decoded = new Set();
const CAP = 200;

function remember(url) {
  decoded.add(url);
  if (decoded.size > CAP) decoded.delete(decoded.values().next().value);
}

/** How long a decode may take before it counts as failed. */
export const DECODE_TIMEOUT_MS = 20000;

/**
 * `img.decode()`, given up after `ms`: a decode that never settles (a stalled
 * connection, an engine that drops it) rejects instead of hanging whatever
 * waits on it — an "advancing" flag held for good froze the photo frame.
 * No decode() (jsdom, old engines): treated as decoded.
 */
export function decodeWithin(img, ms = DECODE_TIMEOUT_MS) {
  if (typeof img?.decode !== 'function') return Promise.resolve();
  // Settled by hand rather than Promise.race(...).finally(): no extra ticks
  // between the decode and whoever awaits it.
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Object.assign(new Error('decode timed out'), { code: 'timeout' })), ms);
    img.decode().then(
      (value) => { clearTimeout(timer); resolve(value); },
      (error) => { clearTimeout(timer); reject(error); },
    );
  });
}

/** Record that `url` was decoded here by somebody else's <img> (a face, a cover). */
export function noteDecoded(url) {
  if (url) remember(url);
}

/** Whether `url` has been decoded on this page (a repaint can show it at once). */
export function isDecoded(url) {
  return decoded.has(url);
}

/**
 * Show `url` as `node`'s background once decoded (empty `url`: none).
 * Returns a promise that settles when it is on (or was given up).
 */
export function setBackground(node, url) {
  if (!node) return Promise.resolve();
  node._bgWant = url || '';
  if (!url) {
    node.style.backgroundImage = '';
    return Promise.resolve();
  }
  const css = `url("${url}")`;
  if (node.style.backgroundImage === css) return Promise.resolve();
  if (decoded.has(url) || typeof globalThis.Image !== 'function') {
    node.style.backgroundImage = css;
    return Promise.resolve();
  }
  const img = new globalThis.Image();
  img.decoding = 'async';
  img.src = url;
  const ready = typeof img.decode === 'function'
    ? decodeWithin(img)
    : new Promise((resolve, reject) => { img.onload = resolve; img.onerror = reject; });
  return ready.then(() => {
    remember(url);
    if (node._bgWant === url) node.style.backgroundImage = css;
  }, () => {
    // A picture that does not load: the node keeps its stand-in.
  });
}

/** Load and decode `url` ahead (the next track's cover, a page about to open),
 *  waiting at most `ms`. Settles either way: a picture that fails is not news. */
export function preloadPicture(url, ms = DECODE_TIMEOUT_MS) {
  if (!url || decoded.has(url) || typeof globalThis.Image !== 'function') return Promise.resolve();
  const img = new globalThis.Image();
  img.decoding = 'async';
  img.src = url;
  return decodeWithin(img, ms).then(() => remember(url), () => {});
}

/**
 * An <img> already placed (it holds its box) shown only once it is decoded:
 * `hd-decoding` keeps it transparent (motion.css) until then, so the eye sees
 * the picture whole or not at all, never drawn in over a few frames (MOT-9).
 * One this page has decoded before shows at once — a repaint never blinks it.
 * A lazy picture waits for its own load (it loads as it scrolls in); a picture
 * that fails or takes too long is shown anyway (its error handler decides).
 */
export function revealWhenDecoded(img) {
  if (!img) return img;
  const url = img.getAttribute('src') || '';
  if (!url || decoded.has(url) || typeof img.decode !== 'function') return img;
  img.classList.add('hd-decoding');
  const reveal = () => img.classList.remove('hd-decoding');
  const go = () => decodeWithin(img).then(() => { remember(url); reveal(); }, reveal);
  if (img.loading === 'lazy' && !img.complete) {
    img.addEventListener('load', go, { once: true });
    img.addEventListener('error', reveal, { once: true });
  } else {
    go();
  }
  return img;
}
