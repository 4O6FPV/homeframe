/**
 * Renderer — FR-HA-3 (only affected widgets update), FR-W-6, FR-B-2/B-3.
 *
 * FR-HA-3's criterion is explicitly instrumented: "widgets for unrelated
 * entities do not re-render (instrumented)". The renderer exposes counters for
 * exactly that.
 *
 * Every page a screen shows is the window alone, so these boards are window
 * pages: one widget, of type `window`. The window itself is pages/window.js and
 * has its own suite; here it is a stand-in that counts what the renderer asks
 * of it.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DashboardRenderer, collectEntityIds, isHeld, isWindowPage, phaseShape, showsInPhase, widgetsForPhase,
} from './renderer.js';
import { _resetRegistry, registerWidget } from '../widgets/registry.js';
import fallbackWidget from '../widgets/fallback.js';

/** A stand-in window that records how often it is rendered, updated and destroyed. */
function countingWindow(counters, log = []) {
  return {
    type: 'window',
    displayName: 'Window',
    category: 'system',
    defaultSize: { w: 1, h: 1 },
    supportedDomains: [],
    configSchema: [],
    render(ctx) {
      counters.renders += 1;
      const node = document.createElement('div');
      node.dataset.entity = ctx.config?.entity_id ?? '';
      // A real widget paints the state it was rendered with, and this one has
      // to as well: if only `update` set it, "stale after reuse" and "never
      // painted at all" would look identical.
      node.dataset.state = ctx.state?.state ?? '';
      node._destroy = () => log.push(`destroyed:${node.dataset.entity}`);
      return node;
    },
    update(element, ctx) {
      counters.updates += 1;
      element.dataset.state = ctx.state?.state ?? '';
    },
  };
}

const PROFILE = {
  width: 1920,
  height: 1080,
  orientation: 'landscape',
  scale: 1,
  grid: { columns: 24, row_height: 40, gap: 8 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
};

function windowInstance(id, entityId, extra = {}) {
  return {
    id, type: 'window', x: 0, y: 0, w: 1, h: 1,
    config: { entity_id: entityId },
    actions: {},
    visibility: [],
    ...extra,
  };
}

/** A window page: the window alone. */
const page = (id, instance) => ({ id, name: id, layout: 'grid', grid_columns: 1, grid_rows: 1, widgets: [instance] });

function makeRenderer(container) {
  return new DashboardRenderer(container, {
    makeContext: (instance, widget, states) => ({
      config: instance.config ?? {},
      actions: instance.actions ?? {},
      state: states?.[instance.config?.entity_id] ?? null,
      states: states ?? {},
      mode: 'runtime',
      callService: vi.fn(),
      notify: vi.fn(),
    }),
  });
}

/** rAF is async; flush it so assertions see the coalesced update. */
function flushFrames() {
  return new Promise((resolve) => setTimeout(resolve, 40));
}

let counters;
let log;

beforeEach(() => {
  counters = { renders: 0, updates: 0 };
  log = [];
  _resetRegistry();
  registerWidget(fallbackWidget, { isFallback: true });
  registerWidget(countingWindow(counters, log));
});

describe('mounting', () => {
  it('mounts the window and sizes the canvas to the profile (FR-B-2/B-3)', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});

    expect(container.style.getPropertyValue('--hd-scale')).toBe('1');
    expect(container.style.getPropertyValue('--hd-gap')).toBe('8px');
    const placed = container.querySelector('[data-widget-id="w1"]');
    expect(placed.dataset.widgetType).toBe('window');
    // Nothing places it: the window takes the whole glass itself (window.css).
    expect(placed.style.gridColumn).toBe('');
    expect(counters.renders).toBe(1);
  });

  it('renders a broken placeholder when the window throws (FR-HA-9)', () => {
    _resetRegistry();
    registerWidget(fallbackWidget, { isFallback: true });
    registerWidget({
      type: 'window',
      displayName: 'Explodes',
      category: 'system',
      defaultSize: { w: 1, h: 1 },
      configSchema: [],
      render() {
        throw new Error('boom');
      },
    });
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    vi.spyOn(console, 'error').mockImplementation(() => {});

    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'x.y'))] }, PROFILE, {});

    // The panel survives; the failure is local, visible and counted for the
    // heartbeat's publish watch.
    expect(container.textContent).toContain('Widget failed to render');
    expect(renderer.stats.failed).toBe(1);
    expect(renderer.stats.lastError).toContain('window render: boom');
  });

  it('handles a dashboard with no pages', () => {
    const container = document.createElement('div');
    makeRenderer(container).mount({ id: 'd', pages: [] }, PROFILE, {});
    expect(container.textContent).toContain('no pages');
  });
});

describe('a retired grid board', () => {
  /* Grid boards are retired: nothing lays one out. One still assigned somewhere
   * (a phone's entry board, a presence rule's target) says so on the glass
   * rather than drawing its tiles as a heap. */
  const grid = {
    id: 'phone',
    pages: [{
      id: 'away',
      layout: 'grid',
      grid_rows: 4,
      widgets: [
        { id: 'cam', type: 'camera', x: 0, y: 0, w: 2, h: 2, config: {}, actions: {}, visibility: [] },
        { id: 'lock', type: 'lock', x: 2, y: 0, w: 1, h: 1, config: {}, actions: {}, visibility: [] },
      ],
    }],
  };

  it('says it is retired and mounts none of its tiles', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(grid, PROFILE, {});
    expect(container.textContent).toContain('This board is retired');
    expect(container.querySelector('[data-widget-id]')).toBeNull();
    expect(renderer.mounted.size).toBe(0);
  });

  it('lets go of the window it replaced', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});
    renderer.mount(grid, PROFILE, {});
    expect(log).toEqual(['destroyed:light.a']);
  });

  it('tells a window page from anything else', () => {
    expect(isWindowPage(page('home', windowInstance('w1', 'light.a')))).toBe(true);
    expect(isWindowPage(grid.pages[0])).toBe(false);
    expect(isWindowPage({ id: 'empty', widgets: [] })).toBe(false);
    // The window with tiles beside it is a grid page that happens to hold one.
    expect(isWindowPage({ id: 'mixed', widgets: [windowInstance('w1', 'light.a'), grid.pages[0].widgets[0]] }))
      .toBe(false);
  });
});

describe('FR-HA-3: only affected widgets update', () => {
  const twoPages = {
    id: 'd',
    pages: [page('one', windowInstance('w1', 'light.kitchen')), page('two', windowInstance('w2', 'sensor.bedroom'))],
  };

  it('updates the window on screen for its entity and leaves a hidden page alone', async () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages, PROFILE, {}, 'one');
    renderer.mount(twoPages, PROFILE, {}, 'two');
    const baseline = counters.updates;

    // Page one is kept, hidden: not in the live index.
    renderer.onStatesChanged(['light.kitchen'], { 'light.kitchen': { state: 'on', attributes: {} } });
    await flushFrames();
    expect(counters.updates).toBe(baseline);

    renderer.onStatesChanged(['sensor.bedroom'], { 'sensor.bedroom': { state: '21', attributes: {} } });
    await flushFrames();
    expect(counters.updates).toBe(baseline + 1);
  });

  it('ignores entities no widget is bound to', async () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});

    const baseline = counters.updates;
    renderer.onStatesChanged(['sensor.unrelated', 'light.other'], {});
    await flushFrames();

    expect(counters.updates).toBe(baseline);
    expect(renderer.stats.skipped).toBe(2);
  });

  it('flushes a widget that watches the whole house with every batch', async () => {
    _resetRegistry();
    registerWidget(fallbackWidget, { isFallback: true });
    registerWidget({ ...countingWindow(counters, log), watchesEverything: true });
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});

    const baseline = counters.updates;
    renderer.onStatesChanged(['lock.front_door'], { 'lock.front_door': { state: 'unlocked' } });
    await flushFrames();
    expect(counters.updates).toBe(baseline + 1);
  });

  it('coalesces a burst of changes into one update', async () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});

    const baseline = counters.updates;
    for (let i = 0; i < 50; i += 1) {
      renderer.onStatesChanged(['light.a'], { 'light.a': { state: i % 2 ? 'on' : 'off' } });
    }
    await flushFrames();

    // 50 changes, one repaint — the §7½ batching requirement.
    expect(counters.updates - baseline).toBe(1);
  });

  it('updates in place rather than re-rendering', async () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});
    const rendersAfterMount = counters.renders;

    renderer.onStatesChanged(['light.a'], { 'light.a': { state: 'on' } });
    await flushFrames();

    expect(counters.renders).toBe(rendersAfterMount);
  });
});

describe('FR-W-6: conditional visibility', () => {
  it('hides and shows a widget as its condition entity changes', async () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    const instance = windowInstance('w1', 'light.a', {
      visibility: [{ entity_id: 'input_boolean.kids_asleep', state: 'on' }],
    });

    renderer.mount(
      { id: 'd', pages: [page('home', instance)] },
      PROFILE,
      { 'input_boolean.kids_asleep': { state: 'on', attributes: {} } },
    );
    const wrapper = container.querySelector('[data-widget-id="w1"]');
    expect(wrapper.hidden).toBe(false);

    renderer.onStatesChanged(['input_boolean.kids_asleep'], {
      'input_boolean.kids_asleep': { state: 'off', attributes: {} },
    });
    await flushFrames();
    expect(wrapper.hidden).toBe(true);

    renderer.onStatesChanged(['input_boolean.kids_asleep'], {
      'input_boolean.kids_asleep': { state: 'on', attributes: {} },
    });
    await flushFrames();
    expect(wrapper.hidden).toBe(false);
  });
});

describe('collectEntityIds', () => {
  it('mirrors the backend scope: config, actions, and visibility', () => {
    const instance = windowInstance('w1', 'light.a', {
      actions: {
        tap: { action: 'toggle', entity_id: 'script.b' },
        hold: { action: 'call-service', target: { entity_id: ['light.c'] } },
      },
      visibility: [{ entity_id: 'input_boolean.d', state: 'on' }],
    });
    expect(collectEntityIds(instance).sort()).toEqual(
      ['input_boolean.d', 'light.a', 'light.c', 'script.b'],
    );
  });

  it('ignores strings that merely contain a dot', () => {
    const instance = windowInstance('w1', 'light.a');
    instance.config.title = 'Not. An. Entity';
    expect(collectEntityIds(instance)).toEqual(['light.a']);
  });

  it('walks the window config the way the server scopes it', () => {
    /* The window's tiles, people and locks use the standard keys on purpose:
     * they are what the server reads a board's entities from, and a panel is
     * only sent the states its board mentions. */
    const instance = windowInstance('w1', null, {
      config: {
        tiles: [{ kind: 'light', entity: 'light.kitchen', entities: ['light.a', 'light.b'] }],
        locks: { entities: ['lock.front_door'] },
        status_entity: 'binary_sensor.car_charging',
      },
    });
    expect(collectEntityIds(instance).sort()).toEqual([
      'binary_sensor.car_charging', 'light.a', 'light.b', 'light.kitchen', 'lock.front_door',
    ]);
  });
});

// --- pages -----------------------------------------------------------------

describe('page transitions', () => {
  const board = (id = 'd', revision = 1) => ({
    id,
    revision,
    pages: [
      page('home', windowInstance('w-home', 'light.a')),
      page('house', windowInstance('w-house', 'light.b')),
      page('away', windowInstance('w-away', 'light.c')),
    ],
  });
  const enter = (container) => container.querySelector('.hd-surface:not([hidden])')?.dataset.enter ?? null;
  const instant = (container) =>
    Boolean(container.querySelector('.hd-surface:not([hidden])')?.classList.contains('hd-surface--instant'));

  it('cuts between pages in both directions, and never slides', () => {
    /* USER-REPORTED three times over — "flashing", "it resizes or moves",
     * "still like jitters" — and measured on the kitchen wall: `hd-page-in`
     * translated the whole surface 18px sideways over 230ms on every tab tap.
     * A page change is a cut, and the surface never carries `data-enter`. */
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(board(), PROFILE, {}, 'home');
    expect(enter(container)).toBe(null);
    renderer.mount(board(), PROFILE, {}, 'away');
    expect(enter(container), 'moving right must not slide').toBe(null);
    renderer.mount(board(), PROFILE, {}, 'house');
    expect(enter(container), 'and moving left must not either').toBe(null);
  });

  it('mounts the first page when asked for one the board no longer has', () => {
    const renderer = makeRenderer(document.createElement('div'));
    renderer.mount(board(), PROFILE, {}, 'removed-in-a-republish');
    expect(renderer.pageId).toBe('home');
  });

  it('animates a board arriving, and no page after it', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(board('kitchen'), PROFILE, {}, 'home');
    expect(instant(container), 'the board arriving animates').toBe(false);
    renderer.mount(board('kitchen'), PROFILE, {}, 'away');
    expect(instant(container), 'a page change does not').toBe(true);
    renderer.mount(board('bedroom'), PROFILE, {}, 'home');
    expect(instant(container), 'a different board arrives again').toBe(false);
    renderer.mount(board('bedroom', 2), PROFILE, {}, 'house');
    expect(instant(container), 'and so does a republish').toBe(false);
  });

  it('settles a widget wrapper as its own entrance finishes', () => {
    /* `fill: both` keeps a finished animation applied forever, and a retained
     * identity transform makes the wrapper a containing block for
     * `position: fixed` descendants — the window card is one. */
    const container = document.createElement('div');
    makeRenderer(container).mount(board(), PROFILE, {}, 'home');
    const wrapper = container.querySelector('.hd-widget');
    expect(wrapper.classList.contains('hd-widget--settled')).toBe(false);
    wrapper.dispatchEvent(new Event('animationend', { bubbles: true }));
    expect(wrapper.classList.contains('hd-widget--settled')).toBe(true);
  });
});

describe('a page change reconciles instead of demolishing', () => {
  /* #175, and the flash fix (renderer `_hosts`): a page you leave is hidden,
   * not destroyed, so coming back is the very same element — and a rebuild
   * still destroys what it leaves behind. A reconciler that keeps everything
   * is a leak, and one that keeps nothing is what we had. */
  const twoPages = (config = {}) => ({
    id: 'recon',
    revision: 1,
    pages: [
      page('one', windowInstance('w1', 'light.a', { config: { entity_id: 'light.a', ...config } })),
      page('two', windowInstance('w2', 'light.b')),
    ],
  });
  const shown = (container, id) =>
    container.querySelector(`.hd-surface:not([hidden]) .hd-widget[data-widget-id="${id}"]`);
  const anywhere = (container, id) => container.querySelector(`.hd-widget[data-widget-id="${id}"]`);

  it('keeps a page you left alive, and shows the very same element on return', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    const first = shown(container, 'w1');

    renderer.mount(twoPages(), PROFILE, {}, 'two');
    expect(shown(container, 'w1'), 'page one is not on screen').toBeNull();
    expect(anywhere(container, 'w1'), 'but it is kept, hidden').toBe(first);
    expect(log, 'and nothing was destroyed').toEqual([]);

    renderer.mount(twoPages(), PROFILE, {}, 'one');
    expect(shown(container, 'w1'), 'the SAME node, not a new one').toBe(first);
    expect(renderer.stats.shown, 'coming back is a show, not a mount').toBe(1);
  });

  it('a hidden page is inert, so it cannot take a touch', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    renderer.mount(twoPages(), PROFILE, {}, 'two');
    const surfaces = [...container.querySelectorAll('.hd-surface')];
    expect(surfaces).toHaveLength(2);
    expect(surfaces.filter((s) => s.hidden && s.inert)).toHaveLength(1);
  });

  it('refreshes a page as it is shown rather than showing it stale', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, { 'light.a': { state: 'off' } }, 'one');
    expect(shown(container, 'w1').firstChild.dataset.state).toBe('off');
    renderer.mount(twoPages(), PROFILE, { 'light.a': { state: 'on' } }, 'two');
    renderer.mount(twoPages(), PROFILE, { 'light.a': { state: 'on' } }, 'one');
    expect(shown(container, 'w1').firstChild.dataset.state,
      'the kept page must show the state it was shown with').toBe('on');
  });

  it('builds a page ahead without showing it, so the first visit is a flip', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    let after = 0;
    renderer.afterMount = () => { after += 1; };

    renderer.mount(twoPages(), PROFILE, {}, 'one');
    const onScreen = shown(container, 'w1');
    expect(renderer.prebuild('two', {}), 'built').toBe(true);
    expect(renderer.pageId, 'still on page one').toBe('one');
    expect(shown(container, 'w1'), 'page one never left the screen').toBe(onScreen);
    expect(anywhere(container, 'w2'), 'page two exists, hidden').toBeTruthy();
    expect(after, 'a prebuild is not a mount anyone asked for').toBe(1);
    expect(renderer.prebuild('two', {}), 'and is built once').toBe(false);

    const built = anywhere(container, 'w2');
    renderer.mount(twoPages(), PROFILE, {}, 'two');
    expect(shown(container, 'w2'), 'the visit shows the prebuilt page').toBe(built);
  });

  it('never prebuilds into a board that has moved on — the page on screen stays', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    renderer.phase = 'evening'; // the phase moved; no remount yet
    expect(renderer.prebuild('two', {})).toBe(false);
    expect(shown(container, 'w1'), 'page one is still on screen').toBeTruthy();
  });

  it('still destroys what a rebuild leaves behind', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    renderer.mount(twoPages(), PROFILE, {}, 'two');

    renderer.mount({ ...twoPages(), revision: 2 }, PROFILE, {}, 'two');
    expect(anywhere(container, 'w1'), 'the kept page went with the old board').toBeNull();
    expect(log, 'and its window was destroyed, not merely detached').toContain('destroyed:light.a');
    expect(container.querySelectorAll('.hd-surface')).toHaveLength(1);
  });

  it('reuses the window across a rebuild that did not change it', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    const before = shown(container, 'w1');
    renderer.mount({ ...twoPages(), revision: 2 }, PROFILE, {}, 'one');
    expect(shown(container, 'w1')).toBe(before);
    expect(renderer.stats.reused).toBe(1);
  });

  it('rebuilds rather than reuses when the config changed under it', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages({ glance: 'full' }), PROFILE, {}, 'one');
    const before = shown(container, 'w1');
    renderer.mount({ ...twoPages({ glance: 'short' }), revision: 2 }, PROFILE, {}, 'one');
    expect(shown(container, 'w1'), 'a changed config must not be reused').not.toBe(before);
    expect(log).toContain('destroyed:light.a');
  });

  it('rebuilds the window when the board\'s arrangement changed (#121)', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    const before = shown(container, 'w1');
    renderer.mount({ ...twoPages(), arrange: { order: ['light'], tiles: {} } }, PROFILE, {}, 'one');
    expect(shown(container, 'w1'), 'the window reads the arrangement as it renders').not.toBe(before);
    const arranged = shown(container, 'w1');
    renderer.mount({ ...twoPages(), arrange: { order: ['light'], tiles: {} }, revision: 3 }, PROFILE, {}, 'one');
    expect(shown(container, 'w1'), 'the same arrangement keeps it').toBe(arranged);
  });

  it('destroys everything when the renderer is torn down for real', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.mount(twoPages(), PROFILE, {}, 'one');
    renderer.mount(twoPages(), PROFILE, {}, 'two');
    log.length = 0;
    renderer.unmount();
    expect(log.sort()).toEqual(['destroyed:light.a', 'destroyed:light.b']);
  });
});

// --- the profile -------------------------------------------------------------

describe('a held device reports its own glass; a wall keeps its authored pixels', () => {
  /**
   * The `iphone` profile authors `safe_area: 59/34` — a portrait iPhone
   * 14 Pro's notch, served verbatim to every phone. The device is present, so
   * on a held profile the insets come from `env(safe-area-inset-*)`. A wall's
   * values stay the literal pixels they always were.
   */
  const board = { id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] };
  const phone = {
    ...PROFILE,
    width: 393,
    height: 852,
    orientation: 'portrait',
    device_class: 'phone',
    safe_area: { top: 59, right: 0, bottom: 34, left: 0 },
  };

  function mountOn(profile) {
    const root = document.createElement('div');
    root.className = 'hd-root';
    const canvas = document.createElement('div');
    root.append(canvas);
    document.body.append(root);
    makeRenderer(canvas).mount(board, profile, {});
    return { root, canvas };
  }

  it('publishes env()-based insets on a phone', () => {
    const { canvas } = mountOn(phone);
    expect(canvas.style.getPropertyValue('--hd-safe-top')).toBe('env(safe-area-inset-top, 0px)');
    expect(canvas.style.getPropertyValue('--hd-safe-bottom')).toBe('env(safe-area-inset-bottom, 0px)');
  });

  it('keeps the authored pixels, verbatim, on a wall', () => {
    const { canvas } = mountOn({
      ...PROFILE,
      device_class: 'pi-hdmi',
      safe_area: { top: 12, right: 0, bottom: 6, left: 0 },
    });
    expect(canvas.style.getPropertyValue('--hd-safe-top')).toBe('12px');
    expect(canvas.style.getPropertyValue('--hd-safe-bottom')).toBe('6px');
  });

  it('marks the canvas held, with the device class, only on a phone or a tablet', () => {
    expect(mountOn(phone).canvas.dataset.held).toBe('phone');
    expect(mountOn({ ...PROFILE, device_class: 'tablet' }).canvas.dataset.held).toBe('tablet');
    expect(mountOn({ ...PROFILE, device_class: 'pi-hdmi' }).canvas.dataset.held).toBeUndefined();
    expect(isHeld(phone)).toBe(true);
    expect(isHeld({ device_class: 'pi-hdmi' })).toBe(false);
  });

  it('hands the root the same insets, so the fixed chrome clears the home indicator', () => {
    const { root } = mountOn(phone);
    expect(root.style.getPropertyValue('--hd-safe-bottom')).toBe('env(safe-area-inset-bottom, 0px)');
  });

  it('takes the root insets back when the board moves to a wall', () => {
    const { root, canvas } = mountOn(phone);
    makeRenderer(canvas).mount(board, { ...PROFILE, device_class: 'pi-hdmi' }, {});
    expect(root.style.getPropertyValue('--hd-safe-bottom')).toBe('');
    expect(canvas.dataset.held).toBeUndefined();
  });

  it('hands the root the profile gap as well, on a wall as on a phone', () => {
    const wall = mountOn({ ...PROFILE, device_class: 'pi-hdmi' });
    expect(wall.root.style.getPropertyValue('--hd-gap')).toBe(`${PROFILE.grid.gap}px`);
    expect(wall.root.style.getPropertyValue('--hd-gap')).toBe(wall.canvas.style.getPropertyValue('--hd-gap'));
    expect(mountOn(phone).root.style.getPropertyValue('--hd-gap')).toBe(`${PROFILE.grid.gap}px`);
  });

  it('writes nothing for a grid or a dock band: there is no layout to reserve out of', () => {
    const { canvas } = mountOn({ ...PROFILE, device_class: 'pi-hdmi' });
    for (const name of ['--hd-columns', '--hd-rows', '--hd-row-height', '--hd-dock-h', '--hd-dock-reserve']) {
      expect(canvas.style.getPropertyValue(name), name).toBe('');
    }
    expect(canvas.dataset.fit).toBeUndefined();
  });
});

describe('the pad tier of the density algebra (contract §2)', () => {
  const board = { id: 'p', pages: [page('home', windowInstance('w1', 'light.a'))] };
  const padOf = (profile) => {
    const container = document.createElement('div');
    makeRenderer(container).mount(board, profile, {});
    return container.dataset;
  };

  it('calls the desk mid, and still writes the tight flag its selectors read', () => {
    // 1920 at scale 2.2 is 873 CSS px: cramped, and not a phone.
    const desk = padOf({ ...PROFILE, device_class: 'desktop', scale: 2.2 });
    expect(desk.pad).toBe('mid');
    expect(desk.tight).toBe('true');
  });

  it('calls a phone small, whatever its CSS width works out to', () => {
    const phone = padOf({ ...PROFILE, width: 393, height: 852, device_class: 'phone', scale: 1 });
    expect(phone.pad).toBe('small');
    expect(phone.tight).toBeUndefined();
  });

  it('calls a wall and a mounted tablet wall', () => {
    expect(padOf({ ...PROFILE, device_class: 'pi-hdmi' }).pad).toBe('wall');
    expect(padOf({ ...PROFILE, device_class: 'tablet', scale: 1.5 }).pad).toBe('wall');
  });
});

// --- phases ------------------------------------------------------------------

describe('phases', () => {
  const card = (id, phases) => ({
    id, type: 'window', config: {}, actions: {}, visibility: [],
    ...(phases ? { phases } : {}),
  });

  it('hides a widget that has said nothing about phases at night, and only at night', () => {
    expect(showsInPhase(card('a'), 'night')).toBe(false);
    expect(showsInPhase(card('a'), 'day')).toBe(true);
    expect(showsInPhase(card('a'), 'evening')).toBe(true);
  });

  it('keeps a widget marked for night, and only where it said', () => {
    expect(showsInPhase(card('volume', ['night']), 'night')).toBe(true);
    expect(showsInPhase(card('volume', ['night']), 'day')).toBe(false);
  });

  it('shows everything before a phase has been resolved', () => {
    expect(showsInPhase(card('a'), null)).toBe(true);
    expect(showsInPhase(card('a'), undefined)).toBe(true);
  });

  it('shows a page nobody marked for night whole, rather than emptying it', () => {
    // Every window page: the window draws its own night.
    const window = [card('window')];
    expect(widgetsForPhase(window, 'night')).toEqual(window);
  });

  it('filters a page once somebody has marked something for night', () => {
    const kept = widgetsForPhase([card('keep', ['night']), card('drop')], 'night');
    expect(kept.map((w) => w.id)).toEqual(['keep']);
  });

  it('keeps the window mounted at night', () => {
    const container = document.createElement('div');
    const renderer = makeRenderer(container);
    renderer.phase = 'night';
    renderer.mount({ id: 'd', pages: [page('home', windowInstance('w1', 'light.a'))] }, PROFILE, {});
    expect(container.querySelector('[data-widget-id="w1"]')).not.toBeNull();
  });

  it('a phase change rebuilds nothing on a window board', () => {
    const board = { pages: [page('home', windowInstance('window', 'light.a'))] };
    expect(phaseShape(board, 'day')).toBe(phaseShape(board, 'evening'));
    expect(phaseShape(board, 'day')).toBe(phaseShape(board, 'night'));
  });

  it('a board whose night mounts something else does rebuild', () => {
    const board = { pages: [{ id: 'home', widgets: [card('night-face', ['night']), card('day-face')] }] };
    expect(phaseShape(board, 'day')).not.toBe(phaseShape(board, 'night'));
    expect(phaseShape(board, 'day')).toBe(phaseShape(board, 'evening'));
  });
});
