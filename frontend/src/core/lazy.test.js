import { describe, expect, it, vi } from 'vitest';

import { busyUntil, lazyPart } from './lazy.js';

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
