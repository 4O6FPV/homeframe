/**
 * A page change must not keep the page it replaced.
 *
 * The panel is reloaded only on deploy, so anything a page change retains
 * accumulates for weeks. MEASURED on the desk wall: 24 page switches took
 * jsEventListeners 104 -> 2675 and DOM nodes 443 -> 13342, and a reload put
 * both back — about one whole board's worth of DOM kept alive per tap.
 *
 * This asserts the SHAPE, not a budget: after any number of page changes,
 * exactly one surface is still reachable — the one in the document. It is a
 * reachability test, so it needs a real collector; the rung is asserted
 * first, because a test that silently degrades to "gc unavailable, pass" is
 * the one failure this file exists to prevent.
 */
import { beforeEach, describe, expect, it } from 'vitest';
import { DashboardRenderer } from './renderer.js';
import { _resetRegistry, registerWidget } from '../widgets/registry.js';
import fallbackWidget from '../widgets/fallback.js';

const PROFILE = {
  width: 1920, height: 1080, orientation: 'landscape', scale: 1,
  grid: { columns: 24, row_height: 40, gap: 8 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
};
// Window pages, the only kind a screen shows: the window alone on each.
const wi = (id, entity) => ({
  id, type: 'window', x: 0, y: 0, w: 1, h: 1,
  config: { entity_id: entity }, actions: {}, visibility: [],
});
const BOARD = { id: 'd', name: 'D', profile_id: 'p', pages: [
  { id: 'home', name: 'Home', widgets: [wi('a1', 'light.a')] },
  { id: 'away', name: 'Away', widgets: [wi('b1', 'light.c')] },
] };
const plain = {
  type: 'window', displayName: 'plain', category: 'entity', defaultSize: { w: 1, h: 1 },
  supportedDomains: [], configSchema: [{ key: 'entity_id', type: 'entity', label: 'E' }],
  render: () => document.createElement('div'),
  update: (element) => { element.dataset.t = '1'; },
};

/** A full collection, and a turn of the loop for anything queued behind it. */
async function collect() {
  for (let i = 0; i < 4; i += 1) {
    globalThis.gc();
    await new Promise((resolve) => { setTimeout(resolve, 5); });
  }
}

describe('page changes keep one surface per page, never a chain', () => {
  beforeEach(() => {
    _resetRegistry();
    registerWidget(fallbackWidget, { isFallback: true });
    registerWidget(plain);
  });

  /* Pages you leave are now kept alive on purpose (renderer `_hosts`, the
   * camera-flash fix), so the shape is one surface per page of the board —
   * bounded by the board, not by the number of taps — and a rebuild lets go
   * of all of them. */
  it('leaves one surface per page reachable, however many times you switch', async () => {
    expect(typeof globalThis.gc,
      'this test measures reachability and needs --expose-gc '
      + '(vitest.config.js: test.poolOptions.forks.execArgv)').toBe('function');

    const container = document.createElement('div');
    document.body.appendChild(container);
    const renderer = new DashboardRenderer(container, {
      makeContext: (instance) => ({
        config: instance.config ?? {}, actions: {}, state: null, states: {},
        mode: 'runtime', callService: () => {}, notify: () => {},
      }),
    });

    const surfaces = [];
    const show = (pageId) => {
      renderer.mount(BOARD, PROFILE, {}, pageId);
      // The renderer's own handle, not a query (see `count` below).
      surfaces.push(new WeakRef(renderer.surface));
    };
    show('home');
    for (let i = 0; i < 8; i += 1) show(i % 2 === 0 ? 'away' : 'home');

    await collect();

    // Counted from `children`, never `querySelectorAll`: jsdom's selector
    // engine caches the nodes a query returned, which keeps them reachable
    // and makes this test fail for a reason the panel does not have.
    const count = () => [...container.children].filter((n) => n.classList.contains('hd-surface')).length;
    const alive = (refs) => refs.filter((ref) => ref.deref() !== undefined).length;
    expect(count()).toBe(BOARD.pages.length);
    expect(new Set(surfaces.map((ref) => ref.deref())).size,
      `${surfaces.length} switches must leave one surface per page, `
      + 'not a chain of every board since boot').toBe(BOARD.pages.length);

    // A rebuild (republish) lets every kept page go.
    renderer.mount({ ...BOARD, revision: 2 }, PROFILE, {}, 'home');
    await collect();
    expect(count()).toBe(1);
    expect(alive(surfaces), "the old layout's pages are unreachable after a rebuild").toBe(0);
  });
});
