import { afterEach, describe, expect, it, vi } from 'vitest';

/* The window's clock across a minute boundary (the kitchen, 2026-11-28 23:00:
 * "11:00 11:01 11:00 11:01"). One writer, on the boundary, never back. */
describe('the window clock turns once, on the minute', () => {
  afterEach(() => vi.useRealTimers());

  it('the shown minute never goes back across a boundary, and the new one is pushed into every buffer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'requestAnimationFrame'] });
    vi.setSystemTime(new Date(2026, 10, 27, 22, 59, 40));
    document.documentElement.dataset.tier = 'high';
    const { default: widget } = await import('./window.js');
    const root = widget.render({ states: {}, config: { tiles: [] }, api: {} });
    document.body.append(root);
    const time = root.querySelector('.hd-win__time');
    const seen = [];
    const nudged = new Set();
    for (let t = 0; t < 40_000; t += 50) {
      vi.advanceTimersByTime(50);
      const shown = time.firstChild.textContent;
      if (seen.at(-1) !== shown) seen.push(shown);
      if (time.style.opacity) nudged.add(time.style.opacity);
    }
    expect(seen).toEqual(['10:59', '11:00']);
    // settleRepaint nudged it (core/motion.js).
    expect(nudged.size).toBeGreaterThanOrEqual(1);
    root._destroy();
    delete document.documentElement.dataset.tier;
  });
});
