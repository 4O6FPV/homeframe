import { afterEach, describe, expect, it, vi } from 'vitest';

import { lockPageScroll, pageScrollLocked, trackPageScroll } from './scroll-lock.js';

afterEach(() => {
  document.documentElement.classList.remove('hd-phone', 'hd-scroll-locked');
  document.body.removeAttribute('style');
  vi.restoreAllMocks();
});

describe('the page under a phone sheet', () => {
  it('pins the body where the page was and puts it back to the pixel', () => {
    document.documentElement.classList.add('hd-phone');
    Object.defineProperty(window, 'scrollY', { value: 340, configurable: true });
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
    document.body.style.color = 'red';
    const release = lockPageScroll();
    expect(pageScrollLocked()).toBe(true);
    expect(document.body.style.position).toBe('fixed');
    expect(document.body.style.top).toBe('-340px');
    expect(document.documentElement.classList.contains('hd-scroll-locked')).toBe(true);
    release();
    expect(document.body.style.position).toBe('');
    expect(document.body.style.top).toBe('');
    // What was not the pin's stays.
    expect(document.body.style.color).toBe('red');
    expect(document.documentElement.classList.contains('hd-scroll-locked')).toBe(false);
    expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 340 }));
    Object.defineProperty(window, 'scrollY', { value: 0, configurable: true });
  });

  it('is counted: the page moves again only when the last holder lets go', () => {
    document.documentElement.classList.add('hd-phone');
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
    const sheet = lockPageScroll();
    const screen = lockPageScroll();
    sheet();
    sheet();
    expect(document.body.style.position).toBe('fixed');
    screen();
    expect(document.body.style.position).toBe('');
    expect(pageScrollLocked()).toBe(false);
  });

  it('leaves a wall alone: its page never scrolls', () => {
    const release = lockPageScroll();
    expect(document.body.style.position).toBe('');
    expect(pageScrollLocked()).toBe(false);
    release();
  });

  // Last: once tracked, this file's document stays tracked.
  it('tracked, a lock reads where the page is from its scroll events, never from layout (issue 114)', () => {
    document.documentElement.classList.add('hd-phone');
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
    let y = 120;
    const read = vi.fn(() => y);
    Object.defineProperty(window, 'scrollY', { get: read, configurable: true });
    trackPageScroll(document);
    trackPageScroll(document); // once per document
    y = 500;
    window.dispatchEvent(new Event('scroll'));
    read.mockClear();
    const release = lockPageScroll();
    expect(read).not.toHaveBeenCalled();
    expect(document.body.style.top).toBe('-500px');
    // Pinned, the page says 0: not where it is.
    y = 0;
    window.dispatchEvent(new Event('scroll'));
    release();
    expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 500 }));
    // Locked again before the scroll event of the release: still where it was.
    const again = lockPageScroll();
    expect(document.body.style.top).toBe('-500px');
    again();
    Object.defineProperty(window, 'scrollY', { value: 0, configurable: true });
  });
});
