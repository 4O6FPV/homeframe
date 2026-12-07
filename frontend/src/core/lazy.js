/**
 * On-demand parts of the runtime: features most screens never show at start.
 *
 * NFR-2 caps what a panel loads at start (frontend/scripts/check-bundle-budget.mjs),
 * and the runtime is one chunk on purpose: extra requests cost a Pi more than
 * the bytes they save. A feature that is only ever opened by a person (music
 * mode's screen, the kitchen's recipe book and meal plan, the generic detail
 * screen, the calendar and its event editor), or only once a camera goes live (its
 * player), is the exception: it is a dynamic `import()` of its own chunk, so
 * the start-up bundle does not carry it.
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
