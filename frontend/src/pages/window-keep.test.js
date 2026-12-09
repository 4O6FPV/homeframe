// @vitest-environment jsdom
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { layerOf } from '../core/layer.js';
import { setResting } from '../core/rest.js';
import { createKeep, keepCap, mountCap, prebuilds } from './window-keep.js';
import { createParking, PRIME_MS } from './window-park.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';
import { kitchen } from './kitchen.js';
import { musicPart } from './music-lazy.js';
import { mediaCenterPart } from '../widgets/media-center-lazy.js';

// Meals, Recipes, Find music and Watch are loaded on demand (./kitchen.js,
// ./music-lazy.js, widgets/media-center-lazy.js); a panel has them by the time
// its menu builds ahead or anybody opens one (core/lazy.js prefetchParts).
beforeAll(() => Promise.all([kitchen.load(), musicPart.load(), mediaCenterPart.load()]));

// One arbiter per test (core/surface-manager.js): a board a test leaves open must not stand in front of the next.
beforeEach(() => _resetSurfaceManager());

const WEEK = {
  start: '2026-11-02',
  end: '2026-11-08',
  days: [{ date: '2026-11-02', meals: [{ id: 1, slot: 'dinner', date: '2026-11-02', title: 'Chili', recipe: { slug: 'chili', name: 'Chili', image: '/img/chili.jpg' } }] }],
};

/** A window board with the menu's data behind it, and an activity clock to drive by hand. */
async function board({ activity = null } = {}) {
  const { default: widget } = await import('./window.js');
  const api = {
    mealWeek: vi.fn(async () => WEEK),
    recipeSearch: vi.fn(async () => ({ items: [{ slug: 'chili', name: 'Chili', image: '/img/chili.jpg' }] })),
    mediaRecent: vi.fn(async () => ({ items: [] })),
  };
  const root = widget.render({
    states: {},
    config: { tiles: [], meals: false },
    api,
    activity,
    callService: () => {},
  });
  document.body.append(root);
  const chip = (label) => [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === label);
  const open = (label) => {
    root.querySelector('.hd-win__more').click();
    chip(label).click();
  };
  // The open sheet: not one fading out, not one parked (window-park.js).
  const OPEN = '.hd-win__overlay:not(.is-closing):not(.is-under):not(.is-parked)';
  const sheet = () => root.querySelector(`${OPEN} .hd-win__sheet`);
  const close = () => {
    root.querySelector(`${OPEN} .hd-win__close`).click();
    vi.advanceTimersByTime(200);
  };
  return { root, api, open, sheet, close, chip, OPEN };
}

/** An activity clock whose idle moment the test chooses (core/activity.js's shape). */
function fakeActivity() {
  const waits = new Map();
  return {
    waits,
    whenIdle: vi.fn((key, fn, options) => {
      waits.set(key, { fn, options });
      return () => waits.delete(key);
    }),
    idle(key = 'window-prebuild') {
      const wait = waits.get(key);
      waits.delete(key);
      wait?.fn({ overdue: false });
    },
  };
}

const flush = async () => {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
};

/** A page's first-ever open: built, parked until its sheet is still (its
 *  reads answered), then two frames, then the slide (window-open.js openUnbuilt). */
const firstOpen = async () => {
  for (let i = 0; i < 8; i += 1) {
    await flush();
    vi.advanceTimersByTime(100);
  }
  await flush();
};

describe('the keep', () => {
  it('drops the least recently used past its cap, and stops what it drops', () => {
    let cap = 2;
    const keep = createKeep({ cap: () => cap });
    const page = () => ({ node: document.createElement('div'), destroy: vi.fn() });
    const a = keep.put('a', page());
    keep.put('b', page());
    keep.take('a');
    const c = keep.put('c', page());
    expect(keep.keys()).toEqual(['a', 'c']);
    // Never the page on the glass.
    a.shown = true;
    cap = 1;
    keep.trim();
    expect(keep.keys()).toEqual(['a']);
    expect(c.destroy).toHaveBeenCalled();
    keep.clear();
    expect(a.destroy).toHaveBeenCalled();
    expect(a.node.isConnected).toBe(false);
  });

  it('never drops the page it was just given (the desk: two kept, one pinned, one shown)', () => {
    const keep = createKeep({ cap: () => 2 });
    const page = () => ({ node: document.createElement('div'), destroy: vi.fn() });
    const music = keep.put('music', page());
    music.pinned = true;
    const house = keep.put('house', page());
    house.shown = true;
    const watch = keep.put('watch', page());
    // Over the cap for now (nothing else may go), but the new page is there to open.
    expect(keep.take('watch')).toBe(watch);
    expect(watch.destroy).not.toHaveBeenCalled();
  });

  it('keeps three pages and builds none ahead on the low tier', () => {
    expect(keepCap('low')).toBe(3);
    expect(prebuilds('low')).toBe(false);
    expect(keepCap('standard')).toBeGreaterThan(2);
    expect(prebuilds('high')).toBe(true);
  });

  it('builds nothing ahead on mobile data, a slow link or with the data saver on', () => {
    expect(prebuilds('standard', { type: 'cellular', effectiveType: '4g' })).toBe(false);
    expect(prebuilds('standard', { effectiveType: '3g' })).toBe(false);
    expect(prebuilds('standard', { effectiveType: 'slow-2g' })).toBe(false);
    expect(prebuilds('standard', { effectiveType: '4g', saveData: true })).toBe(false);
    expect(prebuilds('standard', { type: 'wifi', effectiveType: '4g' })).toBe(true);
    expect(prebuilds('standard', null)).toBe(true);
  });

  it('a phone builds nothing ahead where the browser does not say what the link is (Safari, WK-5)', () => {
    expect(prebuilds('standard', null, { handheld: true })).toBe(false);
    expect(prebuilds('high', undefined, { handheld: true })).toBe(false);
    // Where it does say, a phone on Wi-Fi builds ahead as a wall does.
    expect(prebuilds('standard', { type: 'wifi', effectiveType: '4g' }, { handheld: true })).toBe(true);
    expect(prebuilds('standard', { type: 'cellular', effectiveType: '4g' }, { handheld: true })).toBe(false);
  });
});

describe('the menu\'s heavy pages are kept between opens (2026-11-02)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    document.body.replaceChildren();
    delete document.documentElement.dataset.tier;
  });
  afterEach(() => {
    vi.useRealTimers();
    delete document.documentElement.dataset.tier;
  });

  it('reopening Meals shows the same page at once, with no loading text, and reads the plan under it', async () => {
    const { root, api, open, sheet, close } = await board();
    open('Meals');
    // Never built: built before it is shown, parked and primed for two frames,
    // then opened from its parking. Never an empty placeholder swapped for the
    // page under the eye (crawl GLITCH PLACEHOLDER-DRAWN).
    expect(root.querySelector('.is-pending')).toBeNull();
    const built = root.querySelector('.hd-win__overlay.is-parked.is-priming .hd-mealshost');
    expect(built).not.toBeNull();
    vi.advanceTimersByTime(240);
    await flush();
    const page = sheet().querySelector('.hd-mealshost');
    expect(page.textContent).toContain('Chili');
    // Into the planner, then away.
    page.querySelector('.hd-meals__change').click();
    expect(page.querySelector('.hd-meals__planner').hidden).toBe(false);
    close();
    // Parked, not gone: its sheet waits in the window, unseen and out of reach.
    const overlay = page.closest('.hd-win__overlay:not(.is-closing):not(.is-under)');
    expect(overlay.classList.contains('is-parked')).toBe(true);
    expect(overlay.hasAttribute('inert')).toBe(true);

    api.mealWeek.mockImplementation(() => new Promise(() => {}));
    open('Meals');
    // Off-stage while still parked, let go the next frame (core/layer.js show).
    vi.advanceTimersByTime(60);
    const again = sheet().querySelector('.hd-mealshost');
    expect(again).toBe(page);
    expect(sheet().querySelector('.is-pending')).toBeNull();
    // Back to the week, the old plan standing while the new one is read.
    expect(page.querySelector('.hd-meals__planner').hidden).toBe(true);
    expect(page.querySelector('.hd-meals__week').hidden).toBe(false);
    const week = page.querySelector('.hd-meals__week');
    expect(week.textContent).toContain('Chili');
    expect(week.textContent).not.toContain('Loading');
    // A second fade over the sheet's own rise was the "flash, then settle".
    expect(page.classList.contains('hd-win__arrive')).toBe(false);
    // Read again once the sheet has risen (its slide landed, a frame after),
    // not under the rise.
    await flush();
    expect(api.mealWeek).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(240);
    await flush();
    expect(api.mealWeek).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(40);
    await flush();
    vi.advanceTimersByTime(40);
    await flush();
    expect(api.mealWeek).toHaveBeenCalledTimes(2);
    root._destroy();
  });

  it('a kept page whose sheet closed a frame ago stays in the sheet that took it', async () => {
    const { root, open, sheet } = await board();
    open('Recipes');
    await firstOpen();
    const page = sheet().querySelector('.hd-recipeshost');
    // Back to the menu and straight in again: the old sheet's teardown runs after.
    root.querySelector('.hd-win__back').click();
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === 'Recipes').click();
    vi.advanceTimersByTime(50);
    expect(sheet().querySelector('.hd-recipeshost')).toBe(page);
    expect(page.textContent).not.toContain('Loading your recipes');
    root._destroy();
  });

  it('Back on a page with a recipe open goes to the book first, then to the menu (uiqa crawl 2026-11-27)', async () => {
    const { root, open, sheet, OPEN } = await board();
    open('Recipes');
    await firstOpen();
    sheet().querySelector('.hd-recipecard').click();
    await flush();
    const recipeView = () => !sheet().querySelector('.hd-recipes__browse').hidden;
    expect(recipeView()).toBe(false);
    root.querySelector(`${OPEN} .hd-win__back`).click();
    // Still on Recipes, the grid again.
    expect(sheet().querySelector('.hd-recipes__browse').hidden).toBe(false);
    expect(root.querySelector(`${OPEN} .hd-win__house`)).toBeNull();
    root.querySelector(`${OPEN} .hd-win__back`).click();
    vi.advanceTimersByTime(200);
    expect(root.querySelector(`${OPEN} .hd-win__house`)).not.toBeNull();
    root._destroy();
  });

  it('Back from the recipe book inside Meals returns to the week, then to the menu', async () => {
    const { root, open, sheet, OPEN } = await board();
    open('Meals');
    await firstOpen();
    sheet().querySelector('.hd-meals__recipes').click();
    await flush();
    expect(sheet().querySelector('.hd-meals__book').hidden).toBe(false);
    root.querySelector(`${OPEN} .hd-win__back`).click();
    expect(sheet().querySelector('.hd-meals__book').hidden).toBe(true);
    expect(root.querySelector(`${OPEN} .hd-win__house`)).toBeNull();
    root.querySelector(`${OPEN} .hd-win__back`).click();
    vi.advanceTimersByTime(200);
    expect(root.querySelector(`${OPEN} .hd-win__house`)).not.toBeNull();
    root._destroy();
  });

  it('builds the menu\'s pages ahead only when the panel is idle, one per idle slice', async () => {
    const activity = fakeActivity();
    const { root, api, open, sheet } = await board({ activity });
    // Not while the board itself is still arriving.
    expect(activity.whenIdle).not.toHaveBeenCalled();
    vi.advanceTimersByTime(5000);
    expect(activity.whenIdle).toHaveBeenCalledWith('window-prebuild', expect.any(Function), { quietMs: 4000 });
    // Asked, not yet idle: nothing is built.
    expect(api.mealWeek).not.toHaveBeenCalled();
    // The house menu first (every way in is through it), then the meal plan.
    activity.idle();
    expect(root.querySelector('.hd-win__overlay.is-parked .hd-win__house')).not.toBeNull();
    expect(api.mealWeek).not.toHaveBeenCalled();
    activity.idle();
    expect(api.mealWeek).toHaveBeenCalledTimes(1);
    expect(api.recipeSearch).not.toHaveBeenCalled();
    activity.idle();
    expect(api.recipeSearch).toHaveBeenCalledTimes(1);
    await flush();

    // The first open attaches the built page: no placeholder, no wait (a frame to leave its parking).
    open('Meals');
    vi.advanceTimersByTime(60);
    expect(sheet().querySelector('.is-pending')).toBeNull();
    const page = sheet().querySelector('.hd-mealshost');
    expect(page.textContent).toContain('Chili');
    expect(page.textContent).not.toContain('Loading');
    // The week's pictures were loading while it was built, not lazily on the glass.
    expect(page.querySelector('.hd-meals__thumb img').getAttribute('loading')).toBeNull();
    root._destroy();
    expect(activity.waits.size).toBe(0);
  });

  it('a person\'s phone (a finger for a pointer, no screen token) builds nothing ahead where the browser does not say the link (WK-5)', async () => {
    const was = globalThis.matchMedia;
    globalThis.matchMedia = (query) => ({ matches: query === '(pointer: coarse)', media: query, addEventListener() {}, removeEventListener() {} });
    try {
      const activity = fakeActivity();
      const { root, api } = await board({ activity });
      vi.advanceTimersByTime(10_000);
      expect(activity.whenIdle).not.toHaveBeenCalled();
      expect(api.mealWeek).not.toHaveBeenCalled();
      expect(api.recipeSearch).not.toHaveBeenCalled();
      root._destroy();
    } finally {
      globalThis.matchMedia = was;
    }
  });

  it('on the low tier a page opened for the first time is built before it is shown (no empty page)', async () => {
    document.documentElement.dataset.tier = 'low';
    const { root, open, sheet } = await board();
    open('Recipes');
    // No placeholder waiting for a rise that does not happen here.
    expect(sheet().querySelector('.is-pending')).toBeNull();
    expect(sheet().querySelector('.hd-recipeshost')).not.toBeNull();
    root._destroy();
  });

  it('builds nothing ahead on the low tier, and keeps only the last two it opened', async () => {
    document.documentElement.dataset.tier = 'low';
    const activity = fakeActivity();
    const { root, api, open, sheet, close } = await board({ activity });
    vi.advanceTimersByTime(10_000);
    expect(activity.whenIdle).not.toHaveBeenCalled();
    expect(api.mealWeek).not.toHaveBeenCalled();
    const visit = async (label) => {
      open(label);
      vi.advanceTimersByTime(240);
      await flush();
      const page = sheet().querySelector('.hd-win__hosted, .hd-win__findmusic:not(.is-pending)');
      close();
      return page;
    };
    const meals = await visit('Meals');
    await visit('Recipes');
    await visit('Watch');
    // Meals was the oldest of three: dropped, its face stopped.
    expect(meals._face._state.destroyed).toBe(true);
    // Opened again it is built anew, before it is shown: never an empty page here.
    open('Meals');
    expect(sheet().querySelector('.is-pending')).toBeNull();
    expect(sheet().querySelector('.hd-win__hosted')).not.toBe(meals);
    close();
    // Recipes is still kept.
    open('Recipes');
    expect(sheet().querySelector('.is-pending')).toBeNull();
    root._destroy();
  });

  it('the board\'s teardown stops every kept page', async () => {
    const { root, open, sheet, close } = await board();
    open('Meals');
    await firstOpen();
    const page = sheet().querySelector('.hd-mealshost');
    close();
    root._destroy();
    expect(page._face._state.destroyed).toBe(true);
  });
});

describe('heavy sheets stay parked in the window while closed (window-park.js)', () => {
  let raf;
  beforeEach(() => {
    vi.useFakeTimers();
    document.body.replaceChildren();
    delete document.documentElement.dataset.tier;
    delete document.documentElement.dataset.parking;
    // A frame every 16 ms, on the fake clock.
    raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => setTimeout(() => fn(Date.now()), 16);
  });
  afterEach(() => {
    globalThis.requestAnimationFrame = raf;
    vi.useRealTimers();
    setResting(false);
    delete document.documentElement.dataset.tier;
    delete document.documentElement.dataset.parking;
  });

  /** A board with the menu's pages built ahead and parked. */
  async function warmed() {
    const activity = fakeActivity();
    const b = await board({ activity });
    vi.advanceTimersByTime(5000);
    for (let i = 0; i < 5; i += 1) { activity.idle(); await flush(); }
    return { ...b, activity };
  }
  const parked = (root) => [...root.querySelectorAll('.hd-win__overlay.is-parked')];
  const overlayOf = (root, host) => root.querySelector(host).closest('.hd-win__overlay:not(.is-closing):not(.is-under)');

  it('builds Meals and Recipes ahead into sheets parked in the window, inert and out of reach', async () => {
    const { root } = await warmed();
    // The house menu, Meals, Recipes, Watch (no speakers on this board, so no Find music).
    expect(parked(root)).toHaveLength(4);
    for (const overlay of parked(root)) {
      expect(overlay.isConnected).toBe(true);
      expect(overlay.hasAttribute('inert')).toBe(true);
    }
    expect(overlayOf(root, '.hd-mealshost').classList.contains('is-parked')).toBe(true);
    // Nothing reads as open: the activity clock and the note's placement ask this.
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under):not(.is-parked)')).toBeNull();
    root._destroy();
  });

  it('opening a parked sheet inserts nothing: it only changes classes', async () => {
    const { root, chip } = await warmed();
    const overlay = overlayOf(root, '.hd-mealshost');
    root.querySelector('.hd-win__more').click();
    const inserted = [];
    const watch = new MutationObserver((records) => records.forEach((r) => inserted.push(...r.addedNodes)));
    watch.observe(root, { subtree: true, childList: true });
    chip('Meals').click();
    await flush();
    // Unparked in the tap's own task: it waited off-stage (window.css), so its
    // slide starts from there with no start frame.
    expect(overlay.classList.contains('is-parked')).toBe(false);
    expect(overlay.classList.contains('is-off')).toBe(false);
    expect(overlay.classList.contains('is-entering')).toBe(true);
    // Reachable only once its rise has started.
    expect(overlay.hasAttribute('inert')).toBe(true);
    vi.advanceTimersByTime(60);
    watch.disconnect();
    expect(inserted).toEqual([]);
    expect(overlay.classList.contains('is-parked')).toBe(false);
    // From the menu: a page pushed over it (window-nav.js), in from the side.
    expect(overlay.classList.contains('is-page')).toBe(true);
    expect(overlay.classList.contains('is-stacked')).toBe(true);
    vi.advanceTimersByTime(40);
    expect(overlay.hasAttribute('inert')).toBe(false);
    expect(overlay.classList.contains('is-off')).toBe(false);
    root._destroy();
  });

  it('keeps one sheet open at a time: Back, a swap and a close park it again', async () => {
    const { root, chip, OPEN } = await warmed();
    root.querySelector('.hd-win__more').click();
    chip('Meals').click();
    const meals = overlayOf(root, '.hd-mealshost');
    vi.advanceTimersByTime(300);
    // Back is the menu at once (it was kept under Meals); Meals slides out, then is parked.
    meals.querySelector('.hd-win__back').click();
    expect(root.querySelectorAll(OPEN)).toHaveLength(1);
    expect(root.querySelector(`${OPEN} .hd-win__house`)).not.toBeNull();
    expect(meals.classList.contains('is-leaving')).toBe(true);
    vi.advanceTimersByTime(260);
    expect(meals.classList.contains('is-parked')).toBe(true);
    expect(meals.hasAttribute('inert')).toBe(true);
    // Menu → Recipes → close: the close fades for 170 ms, then parks, never removes.
    chip('Recipes').click();
    vi.advanceTimersByTime(60);
    const recipes = overlayOf(root, '.hd-recipeshost');
    expect(root.querySelectorAll(OPEN)).toHaveLength(1);
    expect(root.querySelector(OPEN)).toBe(recipes);
    vi.advanceTimersByTime(300);
    recipes.querySelector('.hd-win__close').click();
    expect(recipes.classList.contains('is-closing')).toBe(true);
    vi.advanceTimersByTime(170);
    expect(recipes.classList.contains('is-parked')).toBe(true);
    expect(recipes.isConnected).toBe(true);
    expect(root.querySelector(OPEN)).toBeNull();
    // Reopened while it fades: the fade's end does not park it under the finger.
    root.querySelector('.hd-win__more').click();
    chip('Recipes').click();
    recipes.querySelector('.hd-win__close').click();
    root.querySelector('.hd-win__more').click();
    chip('Recipes').click();
    vi.advanceTimersByTime(200);
    expect(recipes.classList.contains('is-parked')).toBe(false);
    expect(root.querySelector(OPEN)).toBe(recipes);
    root._destroy();
  });

  it('the attention card comes over an open kept page once it has landed, and hands it back', async () => {
    const alerts = await import('../core/alerts.js');
    const { offerAttention } = await import('../core/attention.js');
    alerts.resetAlerts();
    const { root, chip, OPEN } = await warmed();
    // With nothing open a note sits at the top: a parked sheet is not open.
    expect(offerAttention({ type: 'toast', message: 'Dinner is ready', tone: 'info' })).toBe(true);
    expect(root.querySelector('.hd-win__note').classList.contains('is-low')).toBe(false);
    root.querySelector('.hd-win__more').click();
    chip('Meals').click();
    const meals = overlayOf(root, '.hd-mealshost');
    alerts.setAlerts([{ rule_id: 'garage_open', entity_id: 'cover.garage', name: 'Garage', text: 'Garage is open', severity: 'critical', seconds: 700 }]);
    // Not mid-slide: the card waits for Meals to land (core/surface-manager.js).
    expect(root.querySelector(`${OPEN} .hd-win__attn`)).toBeNull();
    vi.advanceTimersByTime(320);
    expect(root.querySelector(`${OPEN} .hd-win__attn`)).not.toBeNull();
    // Meals is covered, not closed: kept on the glass under the card, out of reach.
    expect(meals.classList.contains('is-parked')).toBe(false);
    expect(meals.classList.contains('is-suspended')).toBe(true);
    expect(meals.hasAttribute('inert')).toBe(true);
    // The alert clears: the card goes and Meals is back as it was.
    alerts.setAlerts([]);
    vi.advanceTimersByTime(200);
    expect(root.querySelector(`${OPEN} .hd-win__attn`)).toBeNull();
    expect(meals.classList.contains('is-suspended')).toBe(false);
    expect(meals.hasAttribute('inert')).toBe(false);
    alerts.resetAlerts();
    root._destroy();
  });

  it('rest closes an open parked sheet, and parked sheets are never shown at rest', async () => {
    const { root, chip, OPEN } = await warmed();
    root.querySelector('.hd-win__more').click();
    chip('Meals').click();
    const meals = overlayOf(root, '.hd-mealshost');
    setResting(true);
    vi.advanceTimersByTime(15_000);
    expect(meals.classList.contains('is-parked')).toBe(true);
    expect(root.querySelector(OPEN)).toBeNull();
    root._destroy();
    const css = readRuntimeCss();
    // Never drawn at rest, not even primed; never display: none (a relayout at wake).
    expect(css).toMatch(/:root\.hd-rest-window \.hd-win__overlay\.is-parked \{ opacity: 0; \}/);
    expect(css).toMatch(/:root\.hd-rest-window \.hd-win__overlay:not\(\.is-attention\):not\(\.is-parked\) \{ display: none; \}/);
    expect(css).toMatch(/\.hd-win__overlay\.is-parked \{ opacity: 0; pointer-events: none; animation: none; transition: none; \}/);
  });

  it('the board\'s teardown removes every parked sheet and stops its page', async () => {
    const { root, activity } = await warmed();
    const pages = [...root.querySelectorAll('.hd-win__hosted')];
    expect(pages.length).toBeGreaterThan(0);
    root._destroy();
    vi.advanceTimersByTime(500);
    expect(root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under)')).toHaveLength(0);
    for (const page of pages) expect(page._face._state.destroyed).toBe(true);
    expect(activity.waits.size).toBe(0);
  });

  it('rasters a parked sheet ahead in idle time: drawn at .001 for a moment, then not drawn', async () => {
    const { root, activity } = await warmed();
    expect(activity.waits.has('window-prime')).toBe(true);
    activity.idle('window-prime');
    const priming = root.querySelectorAll('.hd-win__overlay.is-priming');
    expect(priming).toHaveLength(1);
    vi.advanceTimersByTime(PRIME_MS);
    expect(priming[0].classList.contains('is-priming')).toBe(false);
    // One sheet per idle slice, until every changed one is done.
    for (let i = 0; i < 3; i += 1) {
      activity.idle('window-prime');
      vi.advanceTimersByTime(PRIME_MS);
    }
    expect(activity.waits.has('window-prime')).toBe(false);
    expect(root.querySelectorAll('.hd-win__overlay.is-priming')).toHaveLength(0);
    // A change to a parked page (its own refresh landing) asks for it again.
    root.querySelector('.hd-mealshost').append(document.createElement('i'));
    await flush();
    expect(activity.waits.has('window-prime')).toBe(true);
    // Not at rest: waking asks again.
    setResting(true);
    activity.idle('window-prime');
    expect(root.querySelectorAll('.hd-win__overlay.is-priming')).toHaveLength(0);
    root._destroy();
  });

  it('parks hidden on the low tier: built on its first open, kept in the document, never primed', async () => {
    document.documentElement.dataset.tier = 'low';
    const { root, chip, OPEN } = await warmed();
    // Nothing is built ahead here: the first open builds it, and keeps it.
    expect(root.querySelectorAll('.hd-win__overlay')).toHaveLength(0);
    root.querySelector('.hd-win__more').click();
    chip('Meals').click();
    vi.advanceTimersByTime(240);
    await flush();
    root.querySelector(`${OPEN} .hd-win__close`).click();
    vi.advanceTimersByTime(200);
    expect(root.querySelectorAll('.hd-win__overlay:not(.is-parked)')).toHaveLength(0);
    // Parked, not detached (window.css hides it whole: content-visibility),
    // and never drawn to be rastered ahead.
    const parked = [...root.querySelectorAll('.hd-win__overlay.is-parked')];
    expect(parked.some((o) => o.querySelector('.hd-mealshost'))).toBe(true);
    expect(root.querySelectorAll('.hd-win__overlay.is-priming')).toHaveLength(0);
    root.querySelector('.hd-win__more').click();
    const inserted = [];
    const watch = new MutationObserver((records) => records.forEach((r) => inserted.push(...r.addedNodes)));
    watch.observe(root, { subtree: true, childList: true });
    chip('Meals').click();
    await flush();
    watch.disconnect();
    // Opened from its parking: nothing inserted, the page as it was left.
    expect(inserted.filter((n) => n.classList?.contains('hd-win__overlay'))).toHaveLength(0);
    expect(root.querySelector(`${OPEN} .hd-mealshost`)).not.toBeNull();
    expect(root.querySelector(`${OPEN} .is-pending`)).toBeNull();
    root.querySelector(`${OPEN} .hd-win__close`).click();
    vi.advanceTimersByTime(200);
    expect(root.querySelectorAll('.hd-win__overlay:not(.is-parked)')).toHaveLength(0);
    root._destroy();
  });

  it('`data-parking="detached"` switches parking off for an A/B, like the low tier', async () => {
    document.documentElement.dataset.parking = 'detached';
    expect(mountCap('standard')).toBe(0);
    const { root } = await warmed();
    expect(root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under)')).toHaveLength(0);
    root._destroy();
  });
});

describe('the parked sheets\' cap', () => {
  afterEach(() => {
    delete document.documentElement.dataset.tier;
    delete document.documentElement.dataset.parking;
  });

  /** A kept page with a sheet of its own, as window-open.js makes them. */
  const page = (key) => {
    const overlay = document.createElement('div');
    overlay.className = 'hd-win__overlay';
    const body = document.createElement('div');
    overlay.append(body);
    return { key, node: document.createElement('div'), frame: { overlay, body }, destroy: vi.fn() };
  };

  it('parks five on the Pi 5 tiers and, hidden, as many as it keeps on the low tier', () => {
    expect(mountCap('high')).toBe(5);
    expect(mountCap('standard')).toBe(5);
    expect(mountCap('low')).toBe(keepCap('low'));
    expect(mountCap('high', 'detached')).toBe(0);
  });

  it('a pinned sheet stays drawn (primed) while parked, so it is still rastered when it opens', () => {
    const root = document.body.appendChild(document.createElement('div'));
    const keep = createKeep({ cap: () => 6 });
    const parking = createParking({ root, keep, activity: () => null });
    const music = keep.put('music', Object.assign(page('music'), { pinned: true }));
    parking.park(music);
    expect(music.frame.overlay.classList.contains('is-priming')).toBe(true);
    const other = keep.put('other', page('other'));
    parking.park(other);
    expect(other.frame.overlay.classList.contains('is-priming')).toBe(false);
  });

  it('a pinned sheet (Find music) stays parked outside the cap and is never dropped', () => {
    const root = document.body.appendChild(document.createElement('div'));
    const keep = createKeep({ cap: () => 3 });
    const parking = createParking({ root, keep, activity: () => null });
    const music = keep.put('music', Object.assign(page('music'), { pinned: true }));
    parking.park(music);
    const rest = ['a', 'b', 'c', 'd', 'e'].map((key) => {
      const p = keep.put(key, page(key));
      if (keep.has(key)) parking.park(p);
      return p;
    });
    // Never the one the keep drops (cap 3), and parked outside the four mounted.
    expect(keep.has('music')).toBe(true);
    expect(music.frame.overlay.isConnected).toBe(true);
    expect(keep.size).toBe(3);
    expect(rest.filter((p) => p.frame.overlay.isConnected).length).toBeLessThanOrEqual(4);
  });

  it('past five, the least recently used parked sheet leaves the document; its page stays kept', () => {
    const root = document.body.appendChild(document.createElement('div'));
    const keep = createKeep({ cap: () => 6 });
    const parking = createParking({ root, keep, activity: () => null });
    const pages = ['a', 'b', 'c', 'd', 'e', 'f'].map((key) => {
      const p = keep.put(key, page(key));
      parking.park(p);
      return p;
    });
    expect(pages.map((p) => p.frame.overlay.isConnected)).toEqual([false, true, true, true, true, true]);
    expect(keep.has('a')).toBe(true);
    // Opening the oldest attaches it again, and the next oldest leaves when it parks.
    const a = keep.take('a');
    // The nav puts it on the glass through its layer (window-nav.js mount).
    parking.show(a);
    layerOf(a.frame.overlay).show({ host: root, instant: true });
    expect(a.frame.overlay.isConnected).toBe(true);
    expect(a.frame.overlay.classList.contains('is-parked')).toBe(false);
    parking.park(a);
    expect(pages.map((p) => p.frame.overlay.isConnected)).toEqual([true, false, true, true, true, true]);
    // The sheet on the glass is never the one that leaves.
    const b = keep.take('b');
    parking.show(b);
    layerOf(b.frame.overlay).show({ host: root, instant: true });
    keep.take('c'); keep.take('d'); keep.take('e'); keep.take('f'); keep.take('a');
    parking.settle();
    expect(b.frame.overlay.isConnected).toBe(true);
  });

  it('`drawn` parks at .001 all the time', () => {
    document.documentElement.dataset.parking = 'drawn';
    const root = document.createElement('div');
    const keep = createKeep({ cap: () => 6 });
    const parking = createParking({ root, keep, activity: () => null });
    const p = keep.put('a', page('a'));
    parking.park(p);
    expect(p.frame.overlay.classList.contains('is-priming')).toBe(true);
  });
});
