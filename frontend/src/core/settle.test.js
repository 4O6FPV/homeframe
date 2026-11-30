import { afterEach, describe, expect, it, vi } from 'vitest';

import * as glass from './glass.js';
import { FRAMES, MAX_BOXES, settleChanges } from './settle.js';

/* jsdom lays nothing out: every box is given a size. */
function sized(el, w = 120, h = 40) {
  el.getBoundingClientRect = () => ({ left: 10, top: 10, right: 10 + w, bottom: 10 + h, width: w, height: h });
  return el;
}
const flushObservers = () => new Promise((r) => setTimeout(r, 0));

describe('what changes on the board reaches every buffer (core/settle.js)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    document.body.replaceChildren();
  });

  it('a changed text gets a faint box over it for FRAMES frames, each a different step, then nothing', async () => {
    const root = document.createElement('div');
    const timer = sized(document.createElement('span'));
    timer.textContent = '4:59';
    root.append(timer);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    const stop = settleChanges(root, { tier: () => 'high' });
    timer.textContent = '4:58';
    await flushObservers();
    frames.shift()(); // the flush
    const box = document.querySelector('.hd-settle > div');
    expect(box).not.toBeNull();
    // Never drawn at full strength, not even its first frame.
    expect(Number(box.style.opacity)).toBeLessThan(0.01);
    expect(box.style.width).toBe('124px');
    const seen = [];
    while (frames.length) { frames.shift()(); seen.push(document.querySelector('.hd-settle > div')?.style.opacity); }
    expect(seen.filter(Boolean)).toHaveLength(FRAMES);
    for (let i = 1; i < FRAMES; i += 1) expect(seen[i]).not.toBe(seen[i - 1]);
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    // And no empty layer left over the board.
    expect(document.querySelector('.hd-settle')).toBeNull();
    // Every opacity under one level of 8-bit colour: nothing a person sees.
    expect(seen.filter(Boolean).every((o) => Number(o) < 1 / 255 * 2)).toBe(true);
    stop();
    vi.unstubAllGlobals();
  });

  it('does nothing off the high tier, or inside a layer that converges itself', async () => {
    const root = document.createElement('div');
    const tile = sized(document.createElement('b'));
    const sheet = document.createElement('div');
    sheet.className = 'hd-win__overlay';
    const inSheet = sized(document.createElement('i'));
    sheet.append(inSheet);
    root.append(tile, sheet);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    let tier = 'low';
    const stop = settleChanges(root, { tier: () => tier });
    tile.textContent = 'On';
    await flushObservers();
    while (frames.length) frames.shift()();
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    tier = 'high';
    inSheet.textContent = 'changed';
    await flushObservers();
    while (frames.length) frames.shift()();
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    stop();
    vi.unstubAllGlobals();
  });

  it('many changes in one frame are one whole-glass refresh, not a box each', async () => {
    const root = document.createElement('div');
    const many = Array.from({ length: MAX_BOXES + 1 }, () => sized(document.createElement('span')));
    root.append(...many);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    const refresh = vi.spyOn(glass, 'refreshGlass').mockImplementation(() => {});
    const stop = settleChanges(root, { tier: () => 'high' });
    many.forEach((e, i) => { e.textContent = String(i); });
    await flushObservers();
    frames.shift()();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    stop();
    vi.unstubAllGlobals();
  });

  it('a big region restyled (the board at a sheet\'s open) is left to its own transition', async () => {
    const root = document.createElement('div');
    const board = sized(document.createElement('div'), 1000, 700);
    root.append(board);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    const stop = settleChanges(root, { tier: () => 'high' });
    board.className = 'is-stacked';
    await flushObservers();
    while (frames.length) frames.shift()();
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    stop();
    vi.unstubAllGlobals();
  });

  it('draws nothing under a page or sheet (its slide is the budget; its close redraws the glass)', async () => {
    const root = document.createElement('div');
    const tile = sized(document.createElement('b'));
    const sheet = document.createElement('div');
    sheet.className = 'hd-win__overlay';
    root.append(tile, sheet);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    const stop = settleChanges(root, { tier: () => 'high' });
    tile.textContent = 'On';
    await flushObservers();
    while (frames.length) frames.shift()();
    expect(document.querySelector('.hd-settle > div')).toBeNull();
    sheet.classList.add('is-parked');
    tile.textContent = 'Off';
    await flushObservers();
    frames.shift()();
    expect(document.querySelector('.hd-settle > div')).not.toBeNull();
    stop();
    vi.unstubAllGlobals();
  });

  it('a sheet coming over the board takes the boxes away at once', async () => {
    const root = document.createElement('div');
    const more = sized(document.createElement('button'));
    root.append(more);
    document.body.append(root);
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (fn) => frames.push(fn));
    const stop = settleChanges(root, { tier: () => 'high' });
    more.className = 'is-pressed';
    await flushObservers();
    frames.shift()();
    expect(document.querySelector('.hd-settle > div')).not.toBeNull();
    const sheet = document.createElement('div');
    sheet.className = 'hd-win__overlay';
    root.append(sheet);
    frames.shift()();
    expect(document.querySelector('.hd-settle')).toBeNull();
    stop();
    vi.unstubAllGlobals();
  });
});
