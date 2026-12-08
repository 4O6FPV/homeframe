import { afterEach, describe, expect, it, vi } from 'vitest';

import { busyUntil, lazyPart, lazySheet, SHEET_WAIT_MS } from './lazy.js';

describe('lazyPart', () => {
  it('loads once, and has the module once it is in', async () => {
    const module = { answer: 42 };
    const load = vi.fn(() => Promise.resolve(module));
    const part = lazyPart('test', load);
    expect(part.loaded).toBeNull();
    const [a, b] = await Promise.all([part.load(), part.load()]);
    expect(a).toBe(module);
    expect(b).toBe(module);
    expect(part.loaded).toBe(module);
    await part.load();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it('forgets a failed fetch: the next ask fetches again', async () => {
    const load = vi.fn()
      .mockImplementationOnce(() => Promise.reject(new Error('offline')))
      .mockImplementationOnce(() => Promise.resolve({ ok: true }));
    const part = lazyPart('flaky', load);
    await expect(part.load()).rejects.toThrow('offline');
    expect(part.loaded).toBeNull();
    await expect(part.load()).resolves.toEqual({ ok: true });
    expect(load).toHaveBeenCalledTimes(2);
  });
});

describe('busyUntil', () => {
  it('marks the pressed control busy until the part is in, then clears it', async () => {
    const button = document.createElement('button');
    let finish;
    const loading = new Promise((resolve) => {
      finish = resolve;
    });
    busyUntil(button, loading);
    expect(button.getAttribute('aria-busy')).toBe('true');
    finish();
    await loading;
    await Promise.resolve();
    expect(button.hasAttribute('aria-busy')).toBe(false);
  });

  it('clears it when the fetch fails too, and ignores no origin', async () => {
    const button = document.createElement('button');
    const failing = Promise.reject(new Error('offline'));
    busyUntil(button, failing);
    await failing.catch(() => {});
    await Promise.resolve();
    expect(button.hasAttribute('aria-busy')).toBe(false);
    expect(() => busyUntil(null, Promise.resolve())).not.toThrow();
  });
});

describe('lazySheet: a part\'s own stylesheet (issue 201)', () => {
  const links = () => [...document.head.querySelectorAll('link[data-hd-lazy-sheet]')];
  const settled = async (promise) => {
    let done = false;
    promise.then(() => { done = true; });
    await Promise.resolve();
    await Promise.resolve();
    return done;
  };

  afterEach(() => {
    for (const link of links()) link.remove();
    document.documentElement.removeAttribute('data-legacy-css');
    vi.useRealTimers();
  });

  it('links the sheet once, after what the page already has, and waits for it to apply', async () => {
    const first = document.createElement('link');
    first.rel = 'stylesheet';
    document.head.append(first);
    try {
      const ready = lazySheet('/assets/runtime-once.css', { wait: true });
      const [link] = links();
      expect(link.rel).toBe('stylesheet');
      expect(link.getAttribute('href')).toBe('/assets/runtime-once.css');
      expect(document.head.lastElementChild).toBe(link);
      expect(await settled(ready)).toBe(false);
      // Asked again: the same link, the same wait.
      expect(lazySheet('/assets/runtime-once.css', { wait: true })).toBe(ready);
      expect(links()).toHaveLength(1);
      link.dispatchEvent(new Event('load'));
      expect(await settled(ready)).toBe(true);
    } finally {
      first.remove();
    }
  });

  it('never keeps a part off the glass: a sheet that fails, or takes too long, lets it go ahead', async () => {
    const failed = lazySheet('/assets/runtime-fails.css', { wait: true });
    links()[0].dispatchEvent(new Event('error'));
    expect(await settled(failed)).toBe(true);

    vi.useFakeTimers();
    const slow = lazySheet('/assets/runtime-slow.css', { wait: true });
    expect(await settled(slow)).toBe(false);
    vi.advanceTimersByTime(SHEET_WAIT_MS);
    expect(await settled(slow)).toBe(true);
  });

  it('links it again once its link is gone (a page that rebuilt its head)', () => {
    lazySheet('/assets/runtime-gone.css', { wait: true });
    links()[0].remove();
    lazySheet('/assets/runtime-gone.css', { wait: true });
    expect(links()).toHaveLength(1);
  });

  it('gives a browser without color-mix() the legacy copy (wall-boot.js marks the root)', () => {
    document.documentElement.setAttribute('data-legacy-css', '');
    lazySheet('/assets/runtime-old.css', { wait: true });
    expect(links()[0].getAttribute('href')).toBe('/assets/runtime-old.legacy.css');
  });

  it('has nothing to wait for where no stylesheet is ever fetched (these tests) or there is no page', async () => {
    expect(await settled(lazySheet('/assets/runtime-test.css'))).toBe(true);
    expect(links()).toHaveLength(1);
    expect(await settled(lazySheet('/assets/runtime-none.css', { doc: null }))).toBe(true);
    expect(await settled(lazySheet('', { wait: true }))).toBe(true);
    expect(links()).toHaveLength(1);
  });
});
