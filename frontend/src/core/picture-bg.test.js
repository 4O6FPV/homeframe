import { afterEach, describe, expect, it, vi } from 'vitest';

import { isDecoded, preloadPicture, revealWhenDecoded, setBackground } from './picture-bg.js';

describe('a picture as a background, only once decoded (MOT-9)', () => {
  const had = globalThis.Image;
  afterEach(() => { globalThis.Image = had; });

  function fakeImage() {
    const made = [];
    globalThis.Image = class {
      constructor() { made.push(this); this.gate = new Promise((r) => { this.done = r; }); }
      decode() { return this.gate; }
    };
    return made;
  }

  it('waits for the decode; a newer wish wins; a decoded one goes on at once', async () => {
    const made = fakeImage();
    const node = document.createElement('i');
    const a = setBackground(node, '/art/a.jpg');
    expect(node.style.backgroundImage).toBe('');
    const b = setBackground(node, '/art/b.jpg');
    made[0].done();
    await a;
    expect(node.style.backgroundImage).toBe('');
    made[1].done();
    await b;
    expect(node.style.backgroundImage).toBe('url("/art/b.jpg")');
    expect(isDecoded('/art/a.jpg')).toBe(true);
    setBackground(node, '/art/a.jpg');
    expect(node.style.backgroundImage).toBe('url("/art/a.jpg")');
    setBackground(node, '');
    expect(node.style.backgroundImage).toBe('');
  });

  it('preloads ahead', async () => {
    const made = fakeImage();
    const p = preloadPicture('/art/next.jpg');
    made[0].done();
    await p;
    expect(isDecoded('/art/next.jpg')).toBe(true);
    vi.restoreAllMocks();
  });
});

describe('a decode that never settles is given up (audit M6)', () => {
  it('rejects after the timeout, and resolves a decode that answers', async () => {
    const { decodeWithin, DECODE_TIMEOUT_MS } = await import('./picture-bg.js');
    vi.useFakeTimers();
    try {
      const hung = decodeWithin({ decode: () => new Promise(() => {}) });
      const outcome = hung.then(() => 'resolved', (error) => error.code);
      await vi.advanceTimersByTimeAsync(DECODE_TIMEOUT_MS - 1);
      await vi.advanceTimersByTimeAsync(2);
      expect(await outcome).toBe('timeout');
      await expect(decodeWithin({ decode: () => Promise.resolve() })).resolves.toBeUndefined();
      await expect(decodeWithin({})).resolves.toBeUndefined();
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('a placed picture shows whole or not at all (audit: covers and recipe art popping)', () => {
  const proto = HTMLImageElement.prototype;
  const had = Object.prototype.hasOwnProperty.call(proto, 'decode');
  const before = proto.decode;
  afterEach(() => {
    if (had) proto.decode = before;
    else delete proto.decode;
  });

  it('stays clear until decoded; a picture decoded before shows at once', async () => {
    let done;
    proto.decode = () => new Promise((resolve) => { done = resolve; });
    const img = document.createElement('img');
    img.src = '/art/cover-1.jpg';
    revealWhenDecoded(img);
    expect(img.classList.contains('hd-decoding')).toBe(true);
    done();
    await Promise.resolve();
    await Promise.resolve();
    expect(img.classList.contains('hd-decoding')).toBe(false);
    // The same picture again (a repaint): never hidden, never blinks.
    const again = document.createElement('img');
    again.src = '/art/cover-1.jpg';
    revealWhenDecoded(again);
    expect(again.classList.contains('hd-decoding')).toBe(false);
  });

  it('a lazy picture waits for its load; a failed one is shown to its error handler', async () => {
    proto.decode = () => Promise.reject(new Error('broken'));
    const img = document.createElement('img');
    img.loading = 'lazy';
    img.src = '/art/cover-2.jpg';
    revealWhenDecoded(img);
    expect(img.classList.contains('hd-decoding')).toBe(true);
    img.dispatchEvent(new Event('error'));
    expect(img.classList.contains('hd-decoding')).toBe(false);
  });
});
