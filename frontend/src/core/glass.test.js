// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetGlass, FRAMES, flushGlass, isRefreshing, LEAVE_FRAMES, refreshGlass, TAIL_FRAMES, watchGlass } from './glass.js';

const dots = () => document.querySelectorAll('.hd-glass-refresh');

describe('a tail of frames after every change (core/glass.js)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    _resetGlass();
  });
  afterEach(() => {
    _resetGlass();
    vi.advanceTimersByTime(1000);
    vi.useRealTimers();
    delete document.documentElement.dataset.tier;
  });

  it('after a leave: the whole glass for LEAVE_FRAMES frames, a different opacity each, then the tail', () => {
    refreshGlass();
    refreshGlass();
    const layers = dots();
    expect(layers).toHaveLength(1);
    const layer = layers[0];
    expect(layer.style.position).toBe('fixed');
    expect(['0', '0px']).toContain(layer.style.inset);
    expect(layer.style.pointerEvents).toBe('none');
    const seen = [layer.style.opacity];
    for (let i = 0; i < LEAVE_FRAMES; i += 1) {
      vi.advanceTimersByTime(16);
      seen.push(layer.style.opacity);
    }
    for (let i = 1; i < seen.length; i += 1) expect(seen[i]).not.toBe(seen[i - 1]);
    for (const o of seen) expect(Number(o)).toBeLessThan(0.008);
    vi.advanceTimersByTime(16);
    // The full-screen layer is gone; its own leaving gets the 2 px tail.
    expect(layer.isConnected).toBe(false);
    expect(dots()).toHaveLength(1);
    expect(dots()[0].style.width).toBe('2px');
    expect(isRefreshing()).toBe(true);
    vi.advanceTimersByTime(16 * (TAIL_FRAMES + 2));
    expect(dots()).toHaveLength(0);
    expect(isRefreshing()).toBe(false);
  });

  it('a change draws a 2 px dot, a different opacity each frame, for TAIL_FRAMES frames, then lets it go', () => {
    flushGlass();
    flushGlass();
    expect(dots()).toHaveLength(1);
    const dot = dots()[0];
    expect(dot.style.position).toBe('fixed');
    expect(dot.style.width).toBe('2px');
    expect(dot.style.height).toBe('2px');
    expect(dot.style.pointerEvents).toBe('none');
    expect(dot.getAttribute('aria-hidden')).toBe('true');
    const seen = [dot.style.opacity];
    for (let i = 0; i < TAIL_FRAMES; i += 1) {
      vi.advanceTimersByTime(16);
      seen.push(dot.style.opacity);
    }
    // Every frame differs from the one before (a repeat damages nothing), none is seen.
    for (let i = 1; i < seen.length; i += 1) expect(seen[i]).not.toBe(seen[i - 1]);
    for (const o of seen) expect(Number(o)).toBeLessThan(0.008);
    expect(isRefreshing()).toBe(true);
    vi.advanceTimersByTime(32);
    expect(dots()).toHaveLength(0);
    expect(isRefreshing()).toBe(false);
    expect(FRAMES).toBe(TAIL_FRAMES);
  });

  it('asked again while it runs, the tail gets longer, never a second dot', () => {
    flushGlass();
    vi.advanceTimersByTime(16 * (TAIL_FRAMES - 1));
    flushGlass();
    expect(dots()).toHaveLength(1);
    vi.advanceTimersByTime(16 * (TAIL_FRAMES - 1));
    expect(dots()).toHaveLength(1);
    vi.advanceTimersByTime(16 * 3);
    expect(dots()).toHaveLength(0);
  });

  it('spends nothing on the low tier (software compositing has no such queue)', () => {
    document.documentElement.dataset.tier = 'low';
    refreshGlass();
    expect(dots()).toHaveLength(0);
  });

  it('watchGlass tails a change anywhere in the document, a touch, an ended transition', async () => {
    vi.useRealTimers();
    const stop = watchGlass(document);
    const host = document.createElement('button');
    document.body.appendChild(host);
    await Promise.resolve();
    await new Promise((r) => setTimeout(r, 0));
    expect(isRefreshing()).toBe(true);
    _resetGlass();
    watchGlass(document);
    host.classList.add('is-pressed');
    await new Promise((r) => setTimeout(r, 0));
    expect(isRefreshing()).toBe(true);
    _resetGlass();
    watchGlass(document);
    host.dispatchEvent(new Event('transitionend', { bubbles: true }));
    expect(isRefreshing()).toBe(true);
    _resetGlass();
    const again = watchGlass(document);
    host.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    expect(isRefreshing()).toBe(true);
    again();
    stop();
    host.remove();
    vi.useFakeTimers();
  });

  it('its own dot coming and going is not a change (no tail feeding itself)', async () => {
    vi.useRealTimers();
    const stop = watchGlass(document);
    flushGlass();
    await new Promise((r) => setTimeout(r, 120));
    // jsdom's frames are 16 ms timers: the tail is done and nothing restarted it.
    expect(isRefreshing()).toBe(false);
    expect(dots()).toHaveLength(0);
    stop();
    vi.useFakeTimers();
  });
});
