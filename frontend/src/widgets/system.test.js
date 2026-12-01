/**
 * The page tabs are chrome under a moving finger.
 *
 * The renderer calls `update` on every page change, and `update` used to run
 * `replaceChildren` even when only `is-current` moved — so the very tab being
 * pressed was detached between pointerdown and click, and the tap died. "Tab
 * taps that didn't stick" on all three panels traced here as well as to the
 * remount paths: the fix is the same discipline the tiles already follow,
 * update in place and rebuild only when the content actually changed.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { clockWidget, navigationWidget, tabsWidget } from './system.js';
import { setResting } from '../core/rest.js';

const PAGES = [
  { id: 'home', name: 'Home' },
  { id: 'media', name: 'Media' },
];

const ctx = (pageId, navigate = vi.fn(), dashboard = { pages: PAGES }) => ({
  config: {},
  dashboard,
  pageId,
  navigate,
});

describe('tabsWidget', () => {
  it('renders a button per page and marks the current one', () => {
    const root = tabsWidget.render(ctx('home'));
    const buttons = [...root.querySelectorAll('.hd-tabs__tab')];
    expect(buttons.map((button) => button.dataset.pageId)).toEqual(['home', 'media']);
    expect(buttons[0].classList.contains('is-current')).toBe(true);
    expect(buttons[0].getAttribute('aria-current')).toBe('page');
    expect(buttons[1].classList.contains('is-current')).toBe(false);
  });

  it('a page change flips classes on the same buttons — never a rebuild', () => {
    const root = tabsWidget.render(ctx('home'));
    const [home, media] = root.children;

    tabsWidget.update(root, ctx('media'));

    // Element identity is the whole point: a finger resting on this button
    // must still be resting on it after the update.
    expect(root.children[0]).toBe(home);
    expect(root.children[1]).toBe(media);
    expect(home.classList.contains('is-current')).toBe(false);
    expect(home.getAttribute('aria-current')).toBeNull();
    expect(media.classList.contains('is-current')).toBe(true);
    expect(media.getAttribute('aria-current')).toBe('page');
  });

  it('a surviving button navigates with the newest context, not its render-time one', () => {
    const stale = vi.fn();
    const live = vi.fn();
    const root = tabsWidget.render(ctx('home', stale));
    tabsWidget.update(root, ctx('home', live));

    root.querySelector('[data-page-id="media"]').click();

    expect(stale).not.toHaveBeenCalled();
    expect(live).toHaveBeenCalledWith('media');
  });

  it('an actual page-list change still rebuilds', () => {
    const root = tabsWidget.render(ctx('home'));
    const before = root.children[0];

    tabsWidget.update(
      root,
      ctx('home', vi.fn(), { pages: [...PAGES, { id: 'garden', name: 'Garden' }] }),
    );

    expect(root.children).toHaveLength(3);
    expect(root.children[0]).not.toBe(before);
  });

  it('a renamed page rebuilds too — the label is part of the list', () => {
    const root = tabsWidget.render(ctx('home'));

    tabsWidget.update(
      root,
      ctx('home', vi.fn(), { pages: [{ id: 'home', name: 'Casa' }, PAGES[1]] }),
    );

    expect(root.querySelector('[data-page-id="home"] span').textContent).toBe('Casa');
  });
});

describe('the rail centres the current pill when it overflows (RUNTIME-FIX #3)', () => {
  /**
   * "scrollable top pill rail, current room centered." The reveal used to
   * edge-align with `scrollIntoView({ inline: 'nearest' })` and, worse, ran
   * before the fresh nav was inserted — measuring a zero box, so it never fired
   * at all. It now defers a frame and centers by arithmetic. jsdom lays nothing
   * out, so the geometry is stubbed and the queued frame is flushed by hand.
   */
  const PAGES5 = [
    { id: 'house', name: 'House' }, { id: 'cameras', name: 'Cameras' },
    { id: 'living', name: 'Living' }, { id: 'kitchen', name: 'Kitchen' },
    { id: 'bedroom', name: 'Bedroom' },
  ];
  const cx = (pageId, navigate = vi.fn()) => ({
    config: {}, dashboard: { pages: PAGES5 }, pageId, navigate,
  });

  let rafQueue;
  beforeEach(() => {
    rafQueue = [];
    vi.spyOn(globalThis, 'requestAnimationFrame').mockImplementation((cb) => {
      rafQueue.push(cb);
      return rafQueue.length;
    });
    vi.spyOn(globalThis, 'cancelAnimationFrame').mockImplementation((id) => {
      rafQueue[id - 1] = null;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });
  const flushFrames = () => {
    const queued = rafQueue;
    rafQueue = [];
    for (const cb of queued) cb?.();
  };

  // jsdom returns 0 for every offset/scroll metric, so a rail's layout is
  // described directly — the browser measures it for real.
  function layout(root, { clientWidth, scrollWidth }) {
    let scrollLeft = 0;
    Object.defineProperty(root, 'clientWidth', { configurable: true, get: () => clientWidth });
    Object.defineProperty(root, 'scrollWidth', { configurable: true, get: () => scrollWidth });
    Object.defineProperty(root, 'scrollLeft', {
      configurable: true, get: () => scrollLeft, set: (v) => { scrollLeft = v; },
    });
  }
  function place(pill, { offsetLeft, offsetWidth }) {
    Object.defineProperty(pill, 'offsetLeft', { configurable: true, get: () => offsetLeft });
    Object.defineProperty(pill, 'offsetWidth', { configurable: true, get: () => offsetWidth });
  }

  it('a page-change update scrolls the active pill to centre', () => {
    const root = tabsWidget.render(cx('house'));
    document.body.append(root);
    layout(root, { clientWidth: 360, scrollWidth: 700 });
    place(root.querySelector('[data-page-id="bedroom"]'), { offsetLeft: 500, offsetWidth: 100 });

    tabsWidget.update(root, cx('bedroom'));
    flushFrames();

    // 500 - (360 - 100) / 2 = 370, and only the latest frame runs (the earlier
    // one was canceled), so the pill is centered exactly once.
    expect(root.scrollLeft).toBe(370);
  });

  it('a rail that fits leaves scrollLeft at 0 — the wall is a no-op', () => {
    const root = tabsWidget.render(cx('house'));
    document.body.append(root);
    layout(root, { clientWidth: 360, scrollWidth: 360 });
    place(root.querySelector('[data-page-id="bedroom"]'), { offsetLeft: 500, offsetWidth: 100 });

    tabsWidget.update(root, cx('bedroom'));
    flushFrames();

    expect(root.scrollLeft).toBe(0);
  });

  it('a fresh mount past the fold centres once the frame lands after layout', () => {
    // The presence-switch path: a brand-new tabs widget mounts already on a
    // later page. Its reveal is queued at render (against a zero box) and only
    // does real work once the box has a layout — which is the frame we flush.
    const root = tabsWidget.render(cx('bedroom'));
    document.body.append(root);
    layout(root, { clientWidth: 360, scrollWidth: 700 });
    place(root.querySelector('[data-page-id="bedroom"].is-current'), {
      offsetLeft: 520, offsetWidth: 120,
    });

    flushFrames();

    expect(root.scrollLeft).toBe(520 - (360 - 120) / 2);
  });
});

describe('the clock widget rests with the panel', () => {
  // A seconds clock is sixty DOM writes a minute; under the opaque saver
  // (2026-09-15, the kitchen) every one of them was a commit for a picture
  // nobody could see. Skipped while resting, one repaid on wake.
  afterEach(() => {
    vi.useRealTimers();
    setResting(false);
  });

  it('a seconds clock stops writing under the saver and catches up on wake', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const root = clockWidget.render({ config: { show_seconds: true } });
    document.body.append(root);
    const time = root.querySelector('.hd-clock__time');
    expect(time.textContent).toContain('6:42:12');

    setResting(true);
    vi.advanceTimersByTime(3000);
    expect(time.textContent).toContain('6:42:12');

    setResting(false);
    expect(time.textContent).toContain('6:42:15');
    vi.advanceTimersByTime(1000);
    expect(time.textContent).toContain('6:42:16');
    root._destroy();
    root.remove();
  });
});

describe('navigationWidget: a hand-rolled root comes through createTile (batch 2)', () => {
  const navCtx = (config = {}, navigate = vi.fn()) => ({
    config, dashboard: { pages: PAGES }, pageId: 'home', navigate,
    state: null, states: {}, actions: {},
  });

  it('is a tile the measurement can reach', () => {
    const root = navigationWidget.render(navCtx({ label: 'Kitchen', target: 'kitchen' }));
    // The whole reason for the migration: the bare <button> wore the tile's
    // CSS and had none of its measurement, so the renderer's re-fit broadcast
    // reached nothing and the rung was never stamped.
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(typeof root._fit?.reflow).toBe('function');
    // The name stays in the sheet, so `hd-nav-tile`'s cqw caps still resolve.
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(root.classList.contains('hd-tile')).toBe(true);
    expect(root.classList.contains('hd-tile--nav')).toBe(true);
  });

  it('has no entity, so it wears none of the entity treatment', () => {
    const root = navigationWidget.render(navCtx({ label: 'Kitchen', target: 'kitchen' }));
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-missing')).toBe(false);
    expect(root.classList.contains('is-unavailable')).toBe(false);
    expect(root.dataset.domain).toBe('none');
  });

  it('the card IS the control, so the role is on the root and it still navigates', () => {
    const navigate = vi.fn();
    const root = navigationWidget.render(navCtx({ label: 'Kitchen', target: 'kitchen' }, navigate));
    expect(root.tagName).toBe('DIV');
    expect(root.getAttribute('role')).toBe('button');
    expect(root.getAttribute('tabindex')).toBe('0');
    expect(root.getAttribute('aria-label')).toBe('Kitchen');
    root.click();
    expect(navigate).toHaveBeenCalledWith('kitchen');
    root.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(navigate).toHaveBeenCalledTimes(2);
  });

  it('keeps its body exactly as it was', () => {
    const root = navigationWidget.render(navCtx({ label: 'Kitchen', target: 'kitchen', icon: 'flash' }));
    const body = root.querySelector('.hd-nav__body');
    expect(body).not.toBeNull();
    expect(root.firstElementChild).toBe(body);
    expect(body.querySelector('.hd-nav__icon')).not.toBeNull();
    expect(body.querySelector('.hd-nav__label').textContent).toBe('Kitchen');
    // No tile header: the nav card draws its own icon and label.
    expect(root.querySelector('.hd-tile__header')).toBeNull();
  });

  it('the accessible name follows the label through an update', () => {
    const root = navigationWidget.render(navCtx({ label: 'Kitchen', target: 'kitchen' }));
    navigationWidget.update(root, navCtx({ label: 'Garage', target: 'garage' }));
    expect(root.getAttribute('aria-label')).toBe('Garage');
  });
});
