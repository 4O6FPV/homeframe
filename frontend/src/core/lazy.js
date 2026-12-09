/**
 * On-demand parts of the runtime: features most screens never show at start.
 *
 * NFR-2 caps what a panel loads at start (frontend/scripts/check-bundle-budget.mjs),
 * and the runtime is one chunk on purpose: extra requests cost a Pi more than
 * the bytes they save. A feature that is only ever opened by a person (music
 * mode's screen, the kitchen's recipe book and meal plan, the generic detail
 * screen, the calendar and its event editor, the music page, the media center,
 * the bedside's and the menu's rarer sheets), only once a camera goes live (its
 * player), or only once a screen rests (the ambient and photo faces), is the
 * exception: it is a dynamic `import()` of its own chunk, so
 * the start-up bundle does not carry it. Its styles can stay out the same way
 * (`lazySheet`): music mode's and the kitchen pages' do (issue 201).
 *
 * Opened, it must still feel instant. So every part is fetched ahead, in idle
 * time after the board's first paint (`prefetchParts`), one at a time: by the
 * time anybody reaches for it, it is in memory and the open is the same
 * synchronous build it always was (`part.loaded`). Only an open that beats the
 * prefetch (a tap in the first moments of a boot) waits for the chunk, and its
 * caller shows that calmly (the pressed control `aria-busy`, nothing else).
 *
 * A failed fetch is forgotten, not remembered: the next ask fetches again.
 */

/** Every part, in the order they are fetched ahead. */
const parts = [];

/**
 * A part of the runtime loaded on demand.
 *
 * @param {string} name for the log
 * @param {() => Promise<object>} load the dynamic `import()`
 * @returns {{ name: string, readonly loaded: object | null, load: () => Promise<object> }}
 */
export function lazyPart(name, load) {
  let module = null;
  let pending = null;
  const part = {
    name,
    /** The module, once it is in; null before. */
    get loaded() {
      return module;
    },
    load() {
      pending ??= load().then((loaded) => {
        module = loaded;
        return loaded;
      }, (error) => {
        pending = null;
        throw error;
      });
      return pending;
    },
  };
  parts.push(part);
  return part;
}

/** Longest an open waits for a part's stylesheet before it goes ahead without it. */
export const SHEET_WAIT_MS = 3000;

/** The stylesheets linked so far, by address: one link each, however often asked. */
const sheets = new Map();

/* A page that never fetches a stylesheet (the unit tests' jsdom) has nothing
 * to wait for: its links never say `load`. */
const fetchesSheets = (doc) => !/\bjsdom\//.test(doc.defaultView?.navigator?.userAgent ?? '');

/**
 * A part's own stylesheet, linked once: rules the start-up sheet does not
 * carry (NFR-2), fetched with the code that draws them. Linked after the
 * start-up sheet, so at equal specificity its rules win over that sheet's
 * (runtime/runtime.css, "ON DEMAND").
 *
 * Resolves once the sheet applies, so a part that awaits it in its `load`
 * never draws unstyled; a sheet that fails or takes longer than
 * `SHEET_WAIT_MS` must not keep the part off the glass, so it resolves then
 * too. A browser without color-mix() runs on the build's `.legacy.css` copies
 * (backend pages/wall-boot.js, which marks the root): it gets this sheet's.
 *
 * @param {string} href the sheet's address (a `?url` import)
 * @param {object} [options]
 * @param {Document} [options.doc]
 * @param {boolean} [options.wait] false: resolve at once (tests)
 * @returns {Promise<void>}
 */
export function lazySheet(href, { doc = globalThis.document, wait = doc ? fetchesSheets(doc) : false } = {}) {
  if (!doc?.head || !href) return Promise.resolve();
  const known = sheets.get(href);
  if (known?.link.isConnected) return known.ready;
  const link = doc.createElement('link');
  link.rel = 'stylesheet';
  link.href = doc.documentElement.hasAttribute('data-legacy-css') ? href.replace(/\.css$/, '.legacy.css') : href;
  link.dataset.hdLazySheet = '';
  const ready = wait
    ? new Promise((resolve) => {
      const timer = setTimeout(resolve, SHEET_WAIT_MS);
      const done = () => { clearTimeout(timer); resolve(); };
      link.addEventListener('load', done, { once: true });
      link.addEventListener('error', done, { once: true });
    })
    : Promise.resolve();
  sheets.set(href, { link, ready });
  doc.head.append(link);
  return ready;
}

/** Longest a prefetch waits for an idle moment before it fetches anyway. */
export const PREFETCH_TIMEOUT_MS = 2000;

let prefetching = false;

/** Mark `node` busy until `promise` settles: the calm state of an open that waits for its part. */
export function busyUntil(node, promise) {
  if (!node?.setAttribute || node.getAttribute('aria-busy') === 'true') return;
  node.setAttribute('aria-busy', 'true');
  const done = () => node.removeAttribute('aria-busy');
  promise.then(done, done);
}

/**
 * Fetch every part ahead: after the next frame (the board's first paint), each
 * in an idle moment of its own. Once per page; a second call does nothing.
 */
export function prefetchParts({ timeout = PREFETCH_TIMEOUT_MS } = {}) {
  if (prefetching) return;
  prefetching = true;
  const idle = (fn) => (typeof globalThis.requestIdleCallback === 'function'
    ? globalThis.requestIdleCallback(fn, { timeout })
    : setTimeout(fn, 50));
  let at = 0;
  const next = () => {
    const part = parts[at];
    at += 1;
    if (!part) return;
    part.load().catch((error) => console.warn(`homeframe: fetching "${part.name}" ahead failed`, error)).finally(() => idle(next));
  };
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(() => idle(next));
  else idle(next);
}
