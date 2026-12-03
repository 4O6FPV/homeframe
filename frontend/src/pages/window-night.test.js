// @vitest-environment jsdom
// Day and night switch only when nothing on the glass moves (pages/window.js
// setNight, core/layer.js whenLayersStill): crawl GLITCH THEME-MIDMOVE.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetLayers } from '../core/layer.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

const NIGHT = { entity: 'input_select.sleep_state', states: ['asleep'], from: '00:00', until: '00:00' };
const sleep = (state) => ({ 'input_select.sleep_state': { state, attributes: {} } });

async function mount(states) {
  const { default: widget } = await import('./window.js');
  const ctx = { states, config: { tiles: [], night: NIGHT }, callService: () => {} };
  const root = widget.render(ctx);
  document.body.append(root);
  const win = root.matches('.hd-win') ? root : root.querySelector('.hd-win');
  return { root, win, set: (s) => widget.update(root, { ...ctx, states: s }) };
}

describe('the day/night switch waits for the layers to land', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    _resetSurfaceManager();
    _resetLayers();
    document.body.replaceChildren();
  });
  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
    document.documentElement.classList.remove('hd-win-night');
  });

  it('the first paint is at once; at rest a switch is at once', async () => {
    const { root, win, set } = await mount(sleep('asleep'));
    expect(win.classList.contains('is-night')).toBe(true);
    set(sleep('awake'));
    expect(win.classList.contains('is-night')).toBe(false);
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(false);
    root._destroy?.();
  });

  it('mid-slide it lands once the slide has, the latest wish winning; a flip and back is no switch at all', async () => {
    const { root, win, set } = await mount(sleep('awake'));
    const flips = [];
    new MutationObserver(() => flips.push(win.classList.contains('is-night')))
      .observe(win, { attributes: true, attributeFilter: ['class'] });
    root.querySelector('.hd-win__more').click(); // the house menu slides in
    set(sleep('asleep'));
    expect(win.classList.contains('is-night')).toBe(false);
    vi.advanceTimersByTime(100);
    expect(win.classList.contains('is-night')).toBe(false);
    vi.advanceTimersByTime(600);
    expect(win.classList.contains('is-night')).toBe(true);
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(true);

    // Closing (a fade): night off and on again inside it, never shown.
    root.querySelector('.hd-win__overlay:not(.is-parked) .hd-win__close').click();
    set(sleep('awake'));
    vi.advanceTimersByTime(50);
    set(sleep('asleep'));
    vi.advanceTimersByTime(1000);
    expect(win.classList.contains('is-night')).toBe(true);
    await Promise.resolve();
    expect(flips.filter((v, i, a) => i === 0 || v !== a[i - 1])).toEqual([true]);
    root._destroy?.();
  });
  it('waits for a detail screen (music mode) growing on the body, outside the window', async () => {
    const { root, win, set } = await mount(sleep('awake'));
    const detail = document.createElement('div');
    detail.className = 'hd-detail';
    let running = true;
    detail.getAnimations = () => [{ playState: running ? 'running' : 'finished' }];
    document.body.append(detail);
    set(sleep('asleep'));
    vi.advanceTimersByTime(200);
    expect(win.classList.contains('is-night')).toBe(false);
    running = false;
    vi.advanceTimersByTime(60);
    expect(win.classList.contains('is-night')).toBe(true);
    root._destroy?.();
  });
  it('waits for a sheet still sliding after its op has committed (a starved renderer, issue 94)', async () => {
    const { root, win, set } = await mount(sleep('awake'));
    // No layer op in flight: the sheet's slide alone is still drawn.
    const sheet = document.createElement('div');
    sheet.className = 'hd-win__sheet is-entity';
    let running = true;
    const slide = { playState: 'running', effect: { target: sheet, getComputedTiming: () => ({ endTime: 280 }) } };
    sheet.getAnimations = () => [{ ...slide, playState: running ? 'running' : 'finished' }];
    win.append(sheet);
    // A control's own color easing (an endless one too) holds nothing.
    const chip = document.createElement('div');
    chip.className = 'hd-win__chip';
    chip.getAnimations = () => [{ playState: 'running', effect: { target: chip, getComputedTiming: () => ({ endTime: 150 }) } }];
    sheet.append(chip);
    set(sleep('asleep'));
    vi.advanceTimersByTime(300);
    expect(win.classList.contains('is-night')).toBe(false);
    running = false;
    vi.advanceTimersByTime(60);
    expect(win.classList.contains('is-night')).toBe(true);
    root._destroy?.();
  });
});
