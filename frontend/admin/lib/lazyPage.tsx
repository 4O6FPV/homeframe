/**
 * A page of the admin loaded on demand.
 *
 * The admin's bundle has a budget (issue 192, scripts/check-bundle-budget.mjs):
 * what its index.html names is what every visit pays for before anything
 * shows. A page reached by going somewhere (one screen's own page, one theme's
 * editor) is a chunk of its own instead, so the first load does not carry it.
 *
 * Opened, it should still be there at once: every page is fetched ahead, in
 * idle time after the admin first shows (`prefetchPages`), one at a time. Only
 * a visit that beats the fetch (a bookmark straight to the page, a click in
 * the first moments) waits for the chunk, and shows nothing in the page's
 * place until it is in. A failed fetch is forgotten: the next visit asks again.
 */

import { lazy, Suspense, type ComponentType } from 'react';

/** Every page's loader, in the order they are fetched ahead. */
const loaders: Array<() => Promise<unknown>> = [];

/**
 * @param load the dynamic `import()`, resolving to the page's component
 * @returns a component that takes the page's own props
 */
export function lazyPage<P extends object>(load: () => Promise<ComponentType<P>>): ComponentType<P> {
  let pending: Promise<{ default: ComponentType<P> }> | null = null;
  const once = () => {
    pending ??= load().then((component) => ({ default: component }), (error: unknown) => {
      pending = null;
      throw error;
    });
    return pending;
  };
  loaders.push(once);
  const Page = lazy(once) as unknown as ComponentType<P>;
  return function LazyPage(props: P) {
    return <Suspense fallback={null}><Page {...props} /></Suspense>;
  };
}

/** Longest a prefetch waits for an idle moment before it fetches anyway. */
const PREFETCH_TIMEOUT_MS = 2000;

let prefetching = false;

/** Fetch every page ahead, each in an idle moment of its own. Once per visit; a second call does nothing. */
export function prefetchPages(): void {
  if (prefetching) return;
  prefetching = true;
  const idle = (fn: () => void) => {
    if (typeof window.requestIdleCallback === 'function') window.requestIdleCallback(fn, { timeout: PREFETCH_TIMEOUT_MS });
    else window.setTimeout(fn, 50);
  };
  let at = 0;
  const next = () => {
    const load = loaders[at];
    at += 1;
    if (!load) return;
    load().catch(() => undefined).finally(() => idle(next));
  };
  idle(next);
}
