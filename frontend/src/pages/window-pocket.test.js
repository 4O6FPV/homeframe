import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { runtimeCssFiles } from '../../tools/runtime-css.mjs';

import { setResting } from '../core/rest.js';
import { installPocket, POCKET_QUERY } from './window-pocket.js';

/** A window's matchMedia for one query, whose answer the test turns. */
function glass(initial) {
  let matches = initial;
  const listeners = new Set();
  const query = {
    get matches() { return matches; },
    addEventListener: (_type, fn) => listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
  };
  return {
    asked: [],
    listeners,
    matchMedia(q) { this.asked.push(q); return query; },
    turn(next) { matches = next; for (const fn of [...listeners]) fn(); },
  };
}

function face({ phone = false } = {}) {
  const root = document.createElement('div');
  root.className = 'hd-win';
  root.append(Object.assign(document.createElement('div'), { className: 'hd-win__top' }));
  root.append(Object.assign(document.createElement('div'), { className: 'hd-win__tiles' }));
  return { root, phone };
}

describe('the wall face on a phone-sized glass (#89)', () => {
  it('goes back to the clock when it rests scrolled down (#90)', () => {
    const win = glass(true);
    const w = face();
    installPocket(w, win);
    // jsdom lays nothing out: the scroll offset is the test's own.
    Object.defineProperty(w.root, 'scrollTop', { value: 300, writable: true });
    setResting(true);
    expect(w.root.scrollTop).toBe(0);
    setResting(false);
    w.releasePocket();
    w.root.scrollTop = 120;
    setResting(true);
    expect(w.root.scrollTop).toBe(120);
    setResting(false);
  });

  it('is a pocket face, with its cue, while the glass is phone-sized', () => {
    const win = glass(true);
    const w = face();
    installPocket(w, win);
    expect(win.asked).toEqual([POCKET_QUERY]);
    expect(w.root.classList.contains('is-pocket')).toBe(true);
    const cue = w.root.querySelector(':scope > .hd-win__cue');
    expect(cue?.getAttribute('aria-hidden')).toBe('true');
    expect(cue.querySelector('svg')).not.toBeNull();
  });

  it('leaves a wall alone: no class, no cue, nothing watched but the query', () => {
    const win = glass(false);
    const w = face();
    installPocket(w, win);
    expect(w.root.className).toBe('hd-win');
    expect(w.root.querySelector('.hd-win__cue')).toBeNull();
    expect(win.listeners.size).toBe(1);
  });

  it('follows the glass as it turns, and lets go with the face', () => {
    const win = glass(false);
    const w = face();
    installPocket(w, win);
    win.turn(true);
    expect(w.root.classList.contains('is-pocket')).toBe(true);
    win.turn(false);
    expect(w.root.classList.contains('is-pocket')).toBe(false);
    expect(w.root.querySelector('.hd-win__cue')).toBeNull();
    win.turn(true);
    w.releasePocket();
    expect(w.root.classList.contains('is-pocket')).toBe(false);
    expect(win.listeners.size).toBe(0);
  });

  it('says when there is more below, and not at the end', () => {
    const win = glass(true);
    const w = face();
    let top = 0;
    Object.defineProperties(w.root, {
      scrollHeight: { get: () => 1400 },
      clientHeight: { get: () => 915 },
      scrollTop: { get: () => top, set: (v) => { top = v; } },
    });
    installPocket(w, win);
    expect(w.root.classList.contains('has-more')).toBe(true);
    expect(w.root.classList.contains('at-end')).toBe(false);
    top = 485;
    w.root.dispatchEvent(new Event('scroll'));
    expect(w.root.classList.contains('at-end')).toBe(true);
  });

  it('is never the phone face, which is a page of its own', () => {
    const win = glass(true);
    const w = face({ phone: true });
    installPocket(w, win);
    expect(win.asked).toEqual([]);
    expect(w.root.classList.contains('is-pocket')).toBe(false);
    expect(() => w.releasePocket()).not.toThrow();
  });

  it('matches no glass a wall, the desk, the bedside or a tablet draws', () => {
    // The CSS viewports in tools/uiqa/crawl/gate.py PROFILES and docs/UI-QUALITY.md.
    const walls = [[1920, 1080], [1280, 720], [1006, 601], [1280, 800], [1080, 1920], [800, 480]];
    const [, width, height] = POCKET_QUERY.match(/max-width: (\d+)px\), \(max-height: (\d+)px/).map(Number);
    for (const [w, h] of walls) expect(w <= width || h <= height).toBe(false);
    for (const [w, h] of [[412, 915], [915, 412], [390, 844], [844, 390], [360, 640]]) expect(w <= width || h <= height).toBe(true);
  });

  it('keeps the theme window\'s layouts off a pocket face', () => {
    const css = readFileSync(runtimeCssFiles().find((file) => file.endsWith('/themes/window.css')), 'utf8');
    const presets = css.slice(css.indexOf('layout presets'), css.indexOf('4. Night and the resting face'));
    expect(presets).not.toMatch(/\.hd-win:not\(\.hd-win--phone\)/);
    expect(presets).toMatch(/\.hd-win:not\(\.hd-win--phone, \.is-pocket\)/);
  });

  it('gives the whole row to the tile the tiles marked alone, not to the last in the markup (#149)', () => {
    // A tile a rule hides is still the row's child: `:last-child:nth-child(odd)` counted it.
    const css = readFileSync(runtimeCssFiles().find((file) => file.endsWith('/pages/pocket.css')), 'utf8');
    expect(css).toMatch(/\.hd-win\.is-pocket \.hd-win__tile\.is-odd-out \{ grid-column: 1 \/ -1; \}/);
    expect(css).not.toMatch(/hd-win__tile:last-child:nth-child\(odd\)/);
  });
});
