// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { _resetGlass, FRAMES } from '../core/glass.js';
import { _resetLayers, checkLayers, layerOf } from '../core/layer.js';
import { createSurfaceManager } from '../core/surface-manager.js';
import { CLOSE_MS, createWindowNav, POP_MS, PUSH_MS } from './window-nav.js';
import { sheetFrame } from './window-parts.js';

/** A frame as the window builds one: its Back is the stack's. */
function framed(nav, title, { route = title, kept = null } = {}) {
  const body = document.createElement('div');
  body.className = 'body';
  body.textContent = title;
  const { overlay } = sheetFrame({ children: [body], onClose: () => nav.closeAll(), onBack: () => nav.back({ fromButton: true }) });
  overlay.dataset.title = title;
  return { overlay, route, paint: vi.fn(), destroy: vi.fn(), kept };
}

const onGlass = (host) => [...host.querySelectorAll(':scope > .hd-win__overlay')]
  .filter((o) => !o.classList.contains('is-closing') && !o.classList.contains('is-under'))
  .map((o) => o.dataset.title);

describe('the window navigation stack (window-nav.js)', () => {
  let host;
  let manager;
  let nav;
  beforeEach(() => {
    vi.useFakeTimers();
    host = document.createElement('div');
    document.body.append(host);
    manager = createSurfaceManager({ frame: (fn) => setTimeout(fn, 16), log: { error: () => {} } });
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    nav = createWindowNav({ host, manager });
    _resetGlass();
    _resetLayers();
  });
  afterEach(() => {
    host.remove();
    vi.useRealTimers();
  });

  it('Back with the keys up puts them away and stays on the page (uiqa crawl 2026-11-27)', async () => {
    const { openKeyboard, isKeyboardOpen } = await import('../core/keyboard.js');
    nav.open(framed(nav, 'House'), { page: true });
    const recipes = framed(nav, 'Recipes');
    nav.open(recipes);
    openKeyboard({ onText: () => {} });
    recipes.overlay.querySelector('.hd-win__back').click();
    expect(isKeyboardOpen()).toBe(false);
    expect(nav.path()).toBe('House/Recipes');
    recipes.overlay.querySelector('.hd-win__back').click();
    expect(nav.path()).toBe('House');
  });

  it('the page\'s Back with the device\'s own keyboard up puts it away first; the platform\'s Back does not wait (living room tablet 2026-11-28)', () => {
    nav.open(framed(nav, 'House'), { page: true });
    const music = framed(nav, 'Find music');
    const field = document.createElement('input');
    field.type = 'search';
    music.overlay.querySelector('.hd-win__sheet').append(field);
    nav.open(music);
    vi.advanceTimersByTime(PUSH_MS + 40);
    field.focus();
    expect(document.activeElement).toBe(field);
    // The page's Back: the keyboard goes (the field lets go), the page stays.
    music.overlay.querySelector('.hd-win__back').click();
    expect(nav.path()).toBe('House/Find music');
    expect(document.activeElement).not.toBe(field);
    // A second Back leaves.
    music.overlay.querySelector('.hd-win__back').click();
    expect(nav.path()).toBe('House');
    // As a finger does it: the press focuses the Back button before its click,
    // so the field has let go by then; what counts is what was typing at the touch.
    const recipes = framed(nav, 'Recipes');
    const search = document.createElement('input');
    recipes.overlay.querySelector('.hd-win__sheet').append(search);
    nav.open(recipes);
    vi.advanceTimersByTime(PUSH_MS + 40);
    search.focus();
    const backButton = recipes.overlay.querySelector('.hd-win__back');
    backButton.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    backButton.focus();
    backButton.click();
    expect(nav.path()).toBe('House/Recipes');
    backButton.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    backButton.click();
    expect(nav.path()).toBe('House');
    // A switch or a button focused is no keyboard: Back leaves at once.
    const other = framed(nav, 'Rooms');
    const button = document.createElement('button');
    other.overlay.querySelector('.hd-win__sheet').append(button);
    nav.open(other);
    button.focus();
    nav.back({ fromButton: true });
    expect(nav.path()).toBe('House');
    // The platform's Back (a phone's swipe, history already spent) never stays.
    const again = framed(nav, 'Find music 2');
    const f2 = document.createElement('input');
    again.overlay.querySelector('.hd-win__sheet').append(f2);
    nav.open(again);
    f2.focus();
    nav.back();
    expect(nav.path()).toBe('House');
  });

  it('from the board a shallow thing is a sheet; a task with depth is a page', () => {
    nav.open(framed(nav, 'Fan'));
    expect(host.querySelector('.hd-win__overlay').classList.contains('is-page')).toBe(false);
    expect(manager.front()).toBe('window-nav');
    nav.closeAll({ instant: true });
    nav.open(framed(nav, 'House'), { page: true });
    expect(host.querySelector('.hd-win__overlay').classList.contains('is-page')).toBe(true);
  });

  it('pushes a page over what is open, keeps it, and Back brings it back as it was', () => {
    const house = framed(nav, 'House');
    nav.open(house, { page: true });
    const rooms = framed(nav, 'Rooms');
    nav.open(rooms);
    expect(rooms.overlay.classList.contains('is-page')).toBe(true);
    expect(rooms.overlay.classList.contains('is-stacked')).toBe(true);
    // The bottom of the stack has no Back; a pushed page has.
    expect(house.overlay.querySelector('.hd-win__back').hidden).toBe(true);
    expect(rooms.overlay.querySelector('.hd-win__back').hidden).toBe(false);
    // Under the top at once (out of reach); not drawn once the top has landed,
    // but still laid out, so Back is a style change, not a relayout.
    expect(house.overlay.classList.contains('is-under')).toBe(true);
    expect(house.overlay.hasAttribute('inert')).toBe(true);
    vi.advanceTimersByTime(PUSH_MS + 40);
    expect(house.overlay.classList.contains('is-covered')).toBe(true);
    expect(house.overlay.isConnected).toBe(true);
    expect(nav.path()).toBe('House/Rooms');
    // Back: the house menu is the same node, at once; Rooms slides out, then goes.
    rooms.overlay.querySelector('.hd-win__back').click();
    expect(house.overlay.isConnected).toBe(true);
    expect(house.overlay.classList.contains('is-under')).toBe(false);
    expect(house.overlay.classList.contains('is-covered')).toBe(false);
    expect(house.overlay.hasAttribute('inert')).toBe(false);
    expect(onGlass(host)).toEqual(['House']);
    expect(rooms.overlay.classList.contains('is-leaving')).toBe(true);
    vi.advanceTimersByTime(POP_MS + 40);
    expect(rooms.overlay.isConnected).toBe(false);
    expect(rooms.destroy).toHaveBeenCalled();
    expect(house.destroy).not.toHaveBeenCalled();
  });

  it('keeps the scroll of a page it covered', () => {
    const house = framed(nav, 'House');
    nav.open(house, { page: true });
    const sheet = house.overlay.querySelector('.hd-win__sheet');
    sheet.scrollTop = 140;
    nav.open(framed(nav, 'Rooms'));
    vi.advanceTimersByTime(PUSH_MS + 40);
    nav.back();
    expect(sheet.scrollTop).toBe(140);
  });

  it('a Back inside the push leaves the scroll where it was left, never a stale copy (GLITCH SCROLL-JUMP)', () => {
    // Reproduced on the phone's Cameras page (crawl harness, 2026-11-28): left
    // at 40, pushed and back (the copy read: 40); scrolled to 0, pushed and
    // Back inside the slide: the page came back at 40.
    const cams = framed(nav, 'Cameras');
    nav.open(cams, { page: true });
    const sheet = cams.overlay.querySelector('.hd-win__sheet');
    sheet.scrollTop = 40;
    nav.open(framed(nav, 'Front door'));
    vi.advanceTimersByTime(PUSH_MS + 40);
    nav.back();
    vi.advanceTimersByTime(POP_MS + 40);
    expect(sheet.scrollTop).toBe(40);
    sheet.scrollTop = 0;
    nav.open(framed(nav, 'Front door'));
    vi.advanceTimersByTime(150);
    nav.back();
    expect(sheet.scrollTop).toBe(0);
    vi.advanceTimersByTime(PUSH_MS + 40);
    expect(sheet.scrollTop).toBe(0);
  });

  it('paints only the top; a covered page is painted once when it comes back', () => {
    const house = framed(nav, 'House');
    nav.open(house, { page: true });
    const rooms = framed(nav, 'Rooms');
    nav.open(rooms);
    nav.paint({ a: 1 });
    expect(rooms.paint).toHaveBeenCalledWith({ a: 1 });
    expect(house.paint).not.toHaveBeenCalled();
    nav.back();
    expect(house.paint).toHaveBeenCalledWith({ a: 1 });
  });

  it('opening a route already in the stack goes back to it, rebuilt in its place', () => {
    nav.open(framed(nav, 'House'), { page: true });
    nav.open(framed(nav, 'Calendar'));
    nav.open(framed(nav, 'Event'));
    const fresh = framed(nav, 'Calendar');
    nav.open(fresh);
    expect(nav.path()).toBe('House/Calendar');
    expect(nav.top()).toBe(fresh);
    vi.advanceTimersByTime(POP_MS + 40);
    expect(onGlass(host)).toEqual(['Calendar']);
  });

  it('a popup over the stack suspends it (inert, its field let go) and hands it back', () => {
    const rooms = framed(nav, 'Room', { route: 'room' });
    nav.open(rooms, { page: true });
    const field = document.createElement('input');
    rooms.overlay.querySelector('.body').append(field);
    field.focus();
    vi.advanceTimersByTime(PUSH_MS + 40);
    const popup = manager.request({ key: 'card', layer: 'popup' });
    expect(nav.isSuspended()).toBe(true);
    expect(rooms.overlay.hasAttribute('inert')).toBe(true);
    expect(rooms.overlay.classList.contains('is-suspended')).toBe(true);
    expect(document.activeElement).not.toBe(field);
    // Still on the glass, untouched, under the card.
    expect(rooms.overlay.isConnected).toBe(true);
    popup.end();
    expect(nav.isSuspended()).toBe(false);
    expect(rooms.overlay.hasAttribute('inert')).toBe(false);
    expect(nav.path()).toBe('room');
  });

  it('a state batch under a popup waits, and is painted when the stack comes back', () => {
    const room = framed(nav, 'Room');
    nav.open(room, { page: true });
    vi.advanceTimersByTime(PUSH_MS + 40);
    room.paint.mockClear();
    const popup = manager.request({ key: 'card', layer: 'alert' });
    nav.paint({ b: 2 });
    expect(room.paint).not.toHaveBeenCalled();
    popup.end();
    expect(room.paint).toHaveBeenCalledWith({ b: 2 });
  });

  it('the panel resting ends the whole stack through the arbiter', () => {
    nav.open(framed(nav, 'House'), { page: true });
    nav.open(framed(nav, 'Rooms'));
    manager.rest();
    expect(nav.isOpen()).toBe(false);
    expect(host.querySelectorAll('.hd-win__overlay')).toHaveLength(0);
    expect(manager.busy()).toBe(false);
  });

  it('close fades the top, and the page at the bottom with it (its backdrop dims the photo); Back at the bottom closes', () => {
    const house = framed(nav, 'House');
    nav.open(house, { page: true });
    const rooms = framed(nav, 'Rooms');
    nav.open(rooms);
    vi.advanceTimersByTime(PUSH_MS + 40);
    nav.closeAll();
    expect(rooms.overlay.classList.contains('is-closing')).toBe(true);
    expect(house.overlay.classList.contains('is-closing')).toBe(true);
    expect(house.overlay.classList.contains('is-covered')).toBe(true);
    expect(manager.busy()).toBe(false);
    vi.advanceTimersByTime(200);
    expect(host.querySelectorAll('.hd-win__overlay')).toHaveLength(0);
    const fan = framed(nav, 'Fan');
    nav.open(fan);
    nav.back();
    expect(nav.isOpen()).toBe(false);
  });

  it('once a closed page is off the page, the whole glass is drawn again (the ghost menu, 2026-11-27)', () => {
    nav.open(framed(nav, 'House'), { page: true });
    vi.advanceTimersByTime(PUSH_MS + 40);
    _resetGlass();
    nav.closeAll();
    // Not while it fades: the fade is what is on the glass.
    expect(document.querySelector('.hd-glass-refresh')).toBeNull();
    vi.advanceTimersByTime(180);
    expect(host.querySelectorAll('.hd-win__overlay')).toHaveLength(0);
    const layer = document.querySelector('.hd-glass-refresh');
    expect(layer).not.toBeNull();
    expect(Number(layer.style.opacity)).toBeLessThan(0.008);
    expect(layer.style.pointerEvents).toBe('none');
    // A moment (the whole glass, then the tail of frames after it), then gone.
    vi.advanceTimersByTime(16 * (3 * FRAMES + 2));
    expect(document.querySelector('.hd-glass-refresh')).toBeNull();
  });

  it('a kept page is shown and put away by its owner, never destroyed', () => {
    const show = vi.fn();
    const putAway = vi.fn();
    nav.open(framed(nav, 'House'), { page: true });
    const meals = framed(nav, 'Meals', { kept: { show, putAway } });
    nav.open(meals);
    expect(show).toHaveBeenCalled();
    nav.back();
    vi.advanceTimersByTime(POP_MS + 40);
    expect(putAway).toHaveBeenCalled();
    expect(meals.destroy).not.toHaveBeenCalled();
  });

  /* --- one overlay, many sheets: the kept pages (core/layer.js) --------- */

  /** A kept page as window-open.js makes one: ONE overlay, a new sheet object per open. */
  function keptPage(title) {
    const proto = framed(nav, title);
    const putAway = vi.fn();
    const show = vi.fn();
    const sheet = () => ({ overlay: proto.overlay, route: title, paint: vi.fn(), kept: { show, putAway } });
    return { overlay: proto.overlay, sheet, putAway, show };
  }
  const settled = () => vi.advanceTimersByTime(1000);
  const drawnOn = (o) => o.isConnected && !o.classList.contains('is-parked') && !o.classList.contains('is-closing')
    && !o.hasAttribute('inert');

  it('M1: open, close, open a kept page inside the fade: the first close never lands on the second open', () => {
    const recipes = keptPage('Recipes');
    nav.open(recipes.sheet(), { page: true });
    settled();
    nav.closeAll();
    vi.advanceTimersByTime(60);
    nav.open(recipes.sheet(), { page: true });
    // Past the first close's end: the open it would have unmounted is untouched.
    vi.advanceTimersByTime(CLOSE_MS + 40);
    expect(recipes.putAway).not.toHaveBeenCalled();
    expect(recipes.overlay.classList.contains('is-page')).toBe(true);
    expect(recipes.overlay.classList.contains('is-closing')).toBe(false);
    settled();
    expect(drawnOn(recipes.overlay)).toBe(true);
    expect(layerOf(recipes.overlay).state).toBe('shown');
    expect(checkLayers()).toEqual([]);
    // And closing it now does park it, once.
    nav.closeAll();
    settled();
    expect(recipes.putAway).toHaveBeenCalledTimes(1);
    expect(layerOf(recipes.overlay).state).toBe('parked');
    // Parked clean: nothing of where it sat (a stale is-stacked spoilt its primed tiles).
    for (const c of ['is-stacked', 'is-under', 'is-covered', 'is-suspended']) expect(recipes.overlay.classList.contains(c), c).toBe(false);
    expect(checkLayers()).toEqual([]);
  });

  it('M1: Back from a kept page and open it again inside 100 ms: it stays on, stacked, dimmed once', () => {
    nav.open(framed(nav, 'House'), { page: true });
    const recipes = keptPage('Recipes');
    nav.open(recipes.sheet());
    settled();
    nav.back();
    vi.advanceTimersByTime(50);
    nav.open(recipes.sheet());
    vi.advanceTimersByTime(POP_MS + 40);
    expect(recipes.putAway).not.toHaveBeenCalled();
    expect(recipes.overlay.classList.contains('is-stacked')).toBe(true);
    expect(recipes.overlay.classList.contains('is-off')).toBe(false);
    settled();
    expect(drawnOn(recipes.overlay)).toBe(true);
    expect(nav.path()).toBe('House/Recipes');
    expect(checkLayers()).toEqual([]);
    nav.closeAll();
    settled();
    expect(recipes.overlay.classList.contains('is-stacked')).toBe(false);
    expect(checkLayers()).toEqual([]);
  });

  it('M1: going back to a kept page already in the stack (popTo) keeps its overlay on', () => {
    const recipes = keptPage('Recipes');
    nav.open(framed(nav, 'House'), { page: true });
    nav.open(recipes.sheet());
    nav.open(framed(nav, 'Recipe'));
    settled();
    nav.open(recipes.sheet());
    expect(nav.path()).toBe('House/Recipes');
    settled();
    expect(recipes.putAway).not.toHaveBeenCalled();
    expect(drawnOn(recipes.overlay)).toBe(true);
    expect(recipes.overlay.classList.contains('is-under')).toBe(false);
    expect(checkLayers()).toEqual([]);
  });

  it('a double tap that opens and closes and opens the house menu at 80 ms ends with it open, once', () => {
    const house = keptPage('House');
    for (let i = 0; i < 3; i += 1) {
      if (i % 2) nav.closeAll();
      else nav.open(house.sheet(), { page: true });
      vi.advanceTimersByTime(80);
    }
    settled();
    expect(nav.path()).toBe('House');
    expect(drawnOn(house.overlay)).toBe(true);
    expect(host.querySelectorAll('.hd-win__overlay')).toHaveLength(1);
    expect(checkLayers()).toEqual([]);
  });

  it('L1: an in-place swap settles and takes is-swap off', () => {
    nav.open(framed(nav, 'Fan', { route: 'fan' }));
    nav.open(framed(nav, 'Fan again', { route: 'fan' }));
    const top = nav.top();
    expect(top.overlay.classList.contains('is-swap')).toBe(true);
    settled();
    expect(top.overlay.classList.contains('is-swap')).toBe(false);
    expect(host.querySelectorAll('.hd-win__overlay')).toHaveLength(1);
    expect(checkLayers()).toEqual([]);
  });

  it('L2: Back under a popup hands the page under back still inert; it is reachable once the popup ends', () => {
    const house = framed(nav, 'House');
    nav.open(house, { page: true });
    nav.open(framed(nav, 'Rooms'));
    settled();
    const popup = manager.request({ key: 'card', layer: 'popup' });
    expect(nav.isSuspended()).toBe(true);
    nav.back();
    expect(house.overlay.hasAttribute('inert')).toBe(true);
    settled();
    expect(house.overlay.hasAttribute('inert')).toBe(true);
    expect(checkLayers()).toEqual([]);
    popup.end();
    expect(house.overlay.hasAttribute('inert')).toBe(false);
  });

  it('L2: a parked page shown and covered by a push inside two frames stays out of reach', () => {
    const recipes = keptPage('Recipes');
    nav.open(recipes.sheet(), { page: true });
    settled();
    nav.closeAll();
    settled();
    expect(layerOf(recipes.overlay).state).toBe('parked');
    nav.open(recipes.sheet(), { page: true });
    vi.advanceTimersByTime(5);
    nav.open(framed(nav, 'Recipe'));
    settled();
    expect(recipes.overlay.hasAttribute('inert')).toBe(true);
    expect(recipes.overlay.classList.contains('is-covered')).toBe(true);
    expect(checkLayers()).toEqual([]);
  });

  it('50 rapid cycles across kept and built pages end clean: one model, one DOM', () => {
    const kept = ['Recipes', 'Meals', 'Music', 'Watch', 'House'].map((t) => keptPage(t));
    let seed = 7;
    const rnd = (n) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed % n;
    };
    for (let i = 0; i < 50; i += 1) {
      const page = kept[rnd(kept.length)];
      nav.open(page.sheet(), { page: true });
      vi.advanceTimersByTime([20, 80, 150, 400][rnd(4)]);
      if (rnd(2)) {
        nav.open(i % 3 ? framed(nav, `Built ${i}`) : kept[rnd(kept.length)].sheet());
        vi.advanceTimersByTime([20, 80, 150, 400][rnd(4)]);
        if (rnd(2)) nav.back();
        vi.advanceTimersByTime([20, 80, 150][rnd(3)]);
      }
      nav.closeAll();
      vi.advanceTimersByTime([20, 80, 170, 400][rnd(4)]);
      if (rnd(3) === 0) {
        settled();
        expect(checkLayers(), `cycle ${i}`).toEqual([]);
      }
    }
    settled();
    expect(nav.isOpen()).toBe(false);
    expect(checkLayers()).toEqual([]);
    for (const page of kept) {
      const state = layerOf(page.overlay)?.state;
      expect(['parked', 'detached', undefined]).toContain(state);
      expect(drawnOn(page.overlay)).toBe(false);
    }
    // Nothing built is left in the document.
    expect([...host.querySelectorAll('.hd-win__overlay')].filter((o) => !o.classList.contains('is-parked'))).toHaveLength(0);
  });

  it('a sheet that does not fit becomes a page where it stands (no ResizeObserver: two frames later)', () => {
    const real = globalThis.ResizeObserver;
    delete globalThis.ResizeObserver;
    if (globalThis.window) delete globalThis.window.ResizeObserver;
    onTestFinished(() => { globalThis.ResizeObserver = real; });
    const fan = framed(nav, 'Fan');
    const sheet = fan.overlay.querySelector('.hd-win__sheet');
    Object.defineProperty(sheet, 'scrollHeight', { value: 900 });
    Object.defineProperty(sheet, 'clientHeight', { value: 600 });
    nav.open(fan);
    expect(fan.overlay.classList.contains('is-page')).toBe(false);
    vi.advanceTimersByTime(40);
    expect(fan.overlay.classList.contains('is-page')).toBe(true);
    expect(fan.overlay.classList.contains('is-grown')).toBe(true);
  });

  it('a sheet that does not fit is grown before its first frame is painted (no jump: GLITCH SHEET-GREW)', () => {
    // A ResizeObserver is told after layout and before paint (the rendering
    // step): grown there, the first frame drawn is already the page. The old
    // double rAF grew it two frames after it was drawn as a sheet.
    const observers = [];
    const real = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(fn) { this.fn = fn; this.on = new Set(); observers.push(this); }
      observe(node) { this.on.add(node); }
      disconnect() { this.on.clear(); }
    };
    const frames = vi.fn();
    globalThis.requestAnimationFrame = (fn) => setTimeout(() => { frames(); fn(); }, 16);
    try {
      const fan = framed(nav, 'Fan');
      const sheet = fan.overlay.querySelector('.hd-win__sheet');
      Object.defineProperty(sheet, 'scrollHeight', { value: 900 });
      Object.defineProperty(sheet, 'clientHeight', { value: 600 });
      nav.open(fan);
      // The first layout of the sheet: every observer on it told (the frame's
      // own scroll hint watches it too), no frame in between.
      const told = (node) => observers.filter((o) => o.on.has(node)).forEach((o) => o.fn([{ target: node }]));
      expect(observers.some((o) => o.on.has(sheet))).toBe(true);
      const before = frames.mock.calls.length;
      told(sheet);
      expect(frames.mock.calls.length).toBe(before);
      expect(fan.overlay.classList.contains('is-page')).toBe(true);
      expect(fan.overlay.classList.contains('is-grown')).toBe(true);
      // One that fits stays a sheet, measured once.
      nav.closeAll({ instant: true });
      const light = framed(nav, 'Light');
      const s2 = light.overlay.querySelector('.hd-win__sheet');
      Object.defineProperty(s2, 'scrollHeight', { value: 300 });
      Object.defineProperty(s2, 'clientHeight', { value: 300 });
      nav.open(light);
      told(s2);
      expect(light.overlay.classList.contains('is-page')).toBe(false);
    } finally {
      globalThis.ResizeObserver = real;
    }
  });

  it('every push and pop is a transition with the arbiter (a popup lands after the slide)', () => {
    nav.open(framed(nav, 'House'), { page: true });
    nav.open(framed(nav, 'Rooms'));
    expect(manager.transitioning()).toBe(true);
    manager.request({ key: 'card', layer: 'popup' });
    expect(manager.front()).toBe('window-nav');
    vi.advanceTimersByTime(PUSH_MS + 40);
    expect(manager.front()).toBe('card');
  });

  it('motionless (rest, the low tier, reduced motion): no slide, no wait', () => {
    const still = createWindowNav({ host, manager, key: 'still', still: () => true });
    const a = framed(still, 'A');
    still.open(a, { page: true });
    const b = framed(still, 'B');
    still.open(b);
    expect(b.overlay.classList.contains('is-off')).toBe(false);
    expect(b.overlay.classList.contains('is-entering')).toBe(false);
    vi.advanceTimersByTime(1);
    expect(a.overlay.classList.contains('is-covered')).toBe(true);
    still.back();
    expect(b.overlay.isConnected).toBe(false);
  });
});

describe('the page frame\'s rules (runtime/css/pages/window.css)', () => {
  /* The sheet read once, and its rules found in one pass. These tests used
   * `css.matchAll(/([^{}]*\.is-page[^{}]*)\{([^}]*)\}/g)` on the whole 900 KB
   * sheet: from every character the leading `[^{}]*` runs to the next brace
   * and backs off, so the cost is the square of every run between braces (the
   * long comments). Two seconds each on an idle runner, past the 15 s timeout
   * under a loaded CI run (vitest-clock, 2026-12-03). This walk is linear and
   * gives the same rules: the text since the last brace, then the block up to
   * the next `}`. */
  let sheet;
  const read = async () => {
    if (sheet) return sheet;
    const { readRuntimeCss } = await import('../../tools/runtime-css.mjs');
    const css = readRuntimeCss();
    const rules = [];
    let from = 0;
    for (let i = 0; i < css.length; i += 1) {
      if (css[i] === '{') {
        rules.push({ selector: css.slice(from, i).trim(), body: css.slice(i + 1, css.indexOf('}', i)) });
        from = i + 1;
      } else if (css[i] === '}') {
        from = i + 1;
      }
    }
    sheet = { css, rules };
    return sheet;
  };
  const rulesWith = (rules, cls) => rules.filter((r) => r.selector.includes(cls));

  it('moves pages with transform and opacity only, on the motion curves, and stills them where motion is off', async () => {
    const { css, rules: all } = await read();
    const rules = rulesWith(all, '.is-page');
    expect(rules.length).toBeGreaterThan(3);
    for (const { selector, body } of rules) {
      for (const t of body.match(/transition:\s*([^;]+)/g) ?? []) {
        const props = t.replace(/transition:\s*/, '').split(/,(?![^(]*\))/).map((part) => part.trim().split(/\s+/)[0]);
        for (const prop of props) expect(['transform', 'opacity', 'none'], `${selector}: ${t}`).toContain(prop);
      }
      // No fixed pixel heights: a page divides the glass it has (UI-STANDARDS FIT-11).
      expect(body, selector).not.toMatch(/(?:^|[\s;])(?:min-|max-)?height:\s*\d+px/);
    }
    expect(css).toMatch(/\[data-tier='low'\] \.hd-win__overlay\.is-page > \.hd-win__sheet \{ transition: none; \}/);
    expect(css).toMatch(/prefers-reduced-motion[\s\S]*\.hd-win__overlay\.is-page > \.hd-win__sheet \{ transition: none; \}/);
    // The entering curve of UI-STANDARDS MOT-4; Back is a 100 ms fade, answering at once.
    expect(css).toContain('transform .28s cubic-bezier(.05, .7, .1, 1)');
    expect(css).toContain('is-leaving > .hd-win__sheet { transform: none; transition: opacity .1s linear; }');
  });

  it('pushes a page over another opaque from its first frame: no fade through what it covers', async () => {
    const { rules } = await read();
    // A stacked page faded in over the page or sheet it covered: two dense pages
    // drawn through each other, a double exposure on the kitchen glass.
    const stacked = rulesWith(rules, '.is-stacked')
      .filter((r) => !r.selector.includes('is-leaving') && !r.selector.includes('data-tier') && /opacity:\s*0\b/.test(r.body));
    expect(stacked.map((r) => r.selector)).toEqual([]);
  });
});
