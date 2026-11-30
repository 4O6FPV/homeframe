import { afterEach, describe, expect, it, vi } from 'vitest';

import { lockPageScroll, pageScrollLocked } from './scroll-lock.js';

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
});
