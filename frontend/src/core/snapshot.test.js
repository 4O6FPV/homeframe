import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, vi } from 'vitest';
import {
  adoptStill, cachedStill, heldStill, heldStillStale, heldStillTaken, holdStill, loadSnapshot, paintStill, releaseStill, STILL_FADE_MS, markNoPicture, markStale, MAX_STALE_MS, NO_PICTURE, staleLabel, staleSince, STALE_AFTER_MS, STALE_HEADER,
} from './snapshot.js';
import { _resetClockFormat, setClockFormat } from './format.js';

const NOW = new Date(2026, 10, 26, 16, 30).getTime();
const resp = (stale) => ({ headers: new Headers(stale ? { [STALE_HEADER]: stale } : {}) });

describe('a camera still says how old it is (ERR-4, ERR-9)', () => {
  it('a fresh answer is not stale; an old copy from the worker is, with when it was taken', () => {
    expect(staleSince(resp(null), NOW)).toBeNull();
    const nov23 = new Date(2026, 10, 23, 16, 2).toUTCString();
    expect(staleSince(resp(nov23), NOW)).toBe(Date.parse(nov23));
    // A copy a few seconds old is as good as live.
    expect(staleSince(resp(new Date(NOW - 30_000).toUTCString()), NOW)).toBeNull();
    expect(staleSince(resp(new Date(NOW - STALE_AFTER_MS - 1000).toUTCString()), NOW)).not.toBeNull();
  });

  it('says a time today and a date before', () => {
    expect(staleLabel(new Date(2026, 10, 23, 16, 2).getTime(), NOW)).toMatch(/^Stale · Nov 23$/);
    expect(staleLabel(new Date(2026, 10, 26, 16, 2).getTime(), NOW)).toMatch(/^Stale · 4:02\s?PM$/);
  });

  it('writes the time as the house clocks do, not as the browser locale would', () => {
    setClockFormat({ hour12: false });
    expect(staleLabel(new Date(2026, 10, 26, 16, 2).getTime(), NOW)).toBe('Stale · 16:02');
    setClockFormat({ hour12: true });
    expect(staleLabel(new Date(2026, 10, 26, 16, 2).getTime(), NOW)).toMatch(/^Stale · 4:02\s?PM$/i);
    _resetClockFormat();
  });

  it('loads through fetch and reports the header', async () => {
    const nov3 = new Date(2026, 10, 3, 7, 25).toUTCString();
    const fetchFn = async () => new Response(new Blob(['x']), { headers: { [STALE_HEADER]: nov3 } });
    globalThis.URL.createObjectURL ??= () => 'blob:x';
    const got = await loadSnapshot('/api/frigate/snapshot/patio?t=1', { fetchFn, now: () => NOW });
    expect(got.src).toBeTruthy();
    expect(got.stale).toBe(Date.parse(nov3));
    await expect(loadSnapshot('/x', { fetchFn: async () => new Response('', { status: 502 }) })).rejects.toThrow();
  });

  it('puts the line on and takes it off', () => {
    const cell = document.createElement('button');
    markStale(cell, new Date(2026, 10, 23).getTime(), NOW);
    expect(cell.querySelector('.hd-win__stale').textContent).toBe('Stale · Nov 23');
    expect(cell.classList.contains('is-stale')).toBe(true);
    markStale(cell, null, NOW);
    expect(cell.querySelector('.hd-win__stale')).toBeNull();
    expect(cell.classList.contains('is-stale')).toBe(false);
  });

  it('says the camera is not responding, and takes that off when a picture comes', () => {
    const cell = document.createElement('button');
    markStale(cell, 'unavailable', NOW);
    expect(cell.querySelector('.hd-win__stale').textContent).toBe(NO_PICTURE);
    expect(cell.classList.contains('is-unavailable')).toBe(true);
    markStale(cell, null, NOW);
    expect(cell.querySelector('.hd-win__stale')).toBeNull();
    expect(cell.classList.contains('is-unavailable')).toBe(false);
  });

  it('a failed refresh keeps a recent picture (labelled) and drops an old one', () => {
    const tile = document.createElement('div');
    tile.style.backgroundImage = 'url("blob:x")';
    expect(markNoPicture(tile, NOW - 60_000, NOW)).toBe(false);
    expect(tile.querySelector('.hd-win__stale')).toBeNull(); // a minute old is as good as live
    expect(markNoPicture(tile, NOW - 5 * 60_000, NOW)).toBe(false);
    expect(tile.querySelector('.hd-win__stale').textContent).toMatch(/^Stale · /);
    expect(markNoPicture(tile, NOW - MAX_STALE_MS - 1000, NOW)).toBe(true);
    expect(tile.style.backgroundImage).toBe('');
    expect(tile.querySelector('.hd-win__stale').textContent).toBe(NO_PICTURE);
    expect(markNoPicture(document.createElement('div'), NaN, NOW)).toBe(true);
  });
});

/* The service worker (backend pages/sw.js) run against fakes: its snapshot
 * path is where a still from weeks before was served as live. */
describe('the service worker\'s camera stills', () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const source = readFileSync(join(here, '../../../backend/homeframe/pages/sw.js'), 'utf8');

  function worker({ fetchImpl, cached }) {
    const store = new Map(cached ? [['https://h/api/frigate/snapshot/patio', cached]] : []);
    const cache = {
      match: async (key) => store.get(key)?.clone() ?? undefined,
      put: async (key, response) => { store.set(key, response); },
      addAll: async () => {},
    };
    const listeners = {};
    const self = {
      location: { origin: 'https://h' },
      addEventListener: (type, fn) => { listeners[type] = fn; },
      skipWaiting: async () => {}, clients: { claim: async () => {} },
    };
    const caches = { open: async () => cache, keys: async () => [], delete: async () => {} };
    // eslint-disable-next-line no-new-func
    new Function('self', 'caches', 'fetch', source)(self, caches, fetchImpl);
    const ask = async () => {
      let answer;
      const waits = [];
      listeners.fetch({
        request: { method: 'GET', url: 'https://h/api/frigate/snapshot/patio?h=300&t=9', mode: 'no-cors' },
        respondWith: (p) => { answer = p; },
        waitUntil: (p) => waits.push(p),
      });
      return { answer: await answer, waits };
    };
    return { ask, store };
  }
  const still = (date) => new Response('jpeg', { status: 200, headers: { date } });

  it('serves the camera when it answers in time, and keeps it', async () => {
    const w = worker({ fetchImpl: async () => still(new Date().toUTCString()) });
    const { answer } = await w.ask();
    expect(answer.status).toBe(200);
    expect(answer.headers.get(STALE_HEADER)).toBeNull();
    expect(w.store.size).toBe(1);
  });

  it('stands in a recent copy, said to be one, when the camera is slow', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    try {
      const taken = new Date(Date.now() - 4 * 60_000).toUTCString();
      const w = worker({ fetchImpl: () => new Promise(() => {}), cached: still(taken) });
      const pending = w.ask();
      await vi.advanceTimersByTimeAsync(3100);
      const { answer } = await pending;
      expect(answer.status).toBe(200);
      expect(answer.headers.get(STALE_HEADER)).toBe(taken);
    } finally {
      vi.useRealTimers();
    }
  });

  it('never passes off a copy older than ten minutes: a 504 the page shows as "Camera not responding"', async () => {
    const taken = new Date(Date.now() - 3 * 24 * 3600_000).toUTCString();
    const w = worker({ fetchImpl: async () => { throw new TypeError('offline'); }, cached: still(taken) });
    const { answer } = await w.ask();
    expect(answer.status).toBe(504);
    expect(answer.headers.get('X-Homeframe-Unavailable')).toBe('too-old');
    await expect(loadSnapshot('/x', { fetchFn: async () => answer })).rejects.toThrow();
  });

  it('lets a slow answer refresh the cache after the wait gave up on it', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    try {
      let arrive;
      const w = worker({ fetchImpl: () => new Promise((resolve) => { arrive = resolve; }) });
      const pending = w.ask();
      await vi.advanceTimersByTimeAsync(3100);
      const { answer, waits } = await pending;
      expect(answer.status).toBe(504);
      arrive(still(new Date().toUTCString()));
      await Promise.all(waits);
      expect(w.store.size).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('held stills (a camera sheet paints the picture already shown)', () => {
  it('offers the decoded object URL for a snapshot URL until it is released', () => {
    holdStill('/snap/patio?t=4', 'blob:patio-4');
    expect(heldStill('/snap/patio?t=4')).toBe('blob:patio-4');
    // The camera's latest still, whatever tick it was fetched at.
    expect(heldStill('/snap/patio?t=5')).toBe('blob:patio-4');
    expect(heldStill('/snap/porch?t=4')).toBe(null);
    releaseStill('blob:patio-4');
    expect(heldStill('/snap/patio?t=4')).toBe(null);
  });

  it('ignores empty input', () => {
    holdStill(null, 'blob:x');
    holdStill('/snap/x', '');
    expect(heldStill('/snap/x')).toBe(null);
    expect(heldStill(null)).toBe(null);
  });
});

describe('stills arrive as pictures, not empty boxes (uiqa crawl 2026-11-27)', () => {
  it('an adopted still is freed once a newer one of the same camera supersedes it', () => {
    vi.useFakeTimers();
    const had = URL.revokeObjectURL;
    const revoke = vi.fn();
    URL.revokeObjectURL = revoke;
    holdStill('/snap/kennel?t=1', 'blob:k1', { adopt: true });
    holdStill('/snap/kennel?t=2', 'blob:k2');
    vi.advanceTimersByTime(6000);
    expect(revoke).toHaveBeenCalledWith('blob:k1');
    expect(adoptStill('blob:k2')).toBe(true);
    expect(adoptStill('blob:other')).toBe(false);
    URL.revokeObjectURL = had;
    vi.useRealTimers();
  });

  it('reads the service worker copy of a camera, recent ones only', async () => {
    const now = Date.parse('2026-11-27T10:00:00Z');
    const fresh = new Response(new Blob(['x']), { headers: { date: new Date(now - 60_000).toUTCString() } });
    const match = vi.fn(async (key) => (key.endsWith('/snap/porch') ? fresh : undefined));
    vi.stubGlobal('caches', { open: async () => ({ match }) });
    const hadCreate = URL.createObjectURL;
    URL.createObjectURL = () => 'blob:porch';
    const copy = await cachedStill('http://h/snap/porch?t=9', { now: () => now });
    expect(copy).toEqual({ src: 'blob:porch', stale: null });
    expect(heldStill('/snap/porch?t=10')).toBe(null); // keyed by the full URL's path
    expect(await cachedStill('http://h/snap/none?t=9', { now: () => now })).toBe(null);
    URL.createObjectURL = hadCreate;
    vi.unstubAllGlobals();
  });

  it('cross-fades a newer still over the shown one, then makes it the background', () => {
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (fn) => setTimeout(fn, 16));
    const node = document.createElement('div');
    paintStill(node, 'blob:a', { instant: true });
    expect(node.style.backgroundImage).toBe('url("blob:a")');
    paintStill(node, 'blob:b');
    const layer = node.querySelector('.hd-still-fade');
    expect(layer).not.toBeNull();
    expect(node.style.backgroundImage).toBe('url("blob:a")');
    vi.advanceTimersByTime(16);
    expect(layer.classList.contains('is-in')).toBe(true);
    vi.advanceTimersByTime(STILL_FADE_MS + 60);
    expect(node.style.backgroundImage).toBe('url("blob:b")');
    expect(node.querySelector('.hd-still-fade')).toBeNull();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });
});

describe('a held still carries its age (audit: the Stale line landed after the paint)', () => {
  it('says when an old held still was taken, so its node is marked in the same frame', () => {
    const now = Date.now();
    holdStill('/snap/porch?t=1', 'blob:porch-old', { taken: now - STALE_AFTER_MS - 1000 });
    expect(heldStillStale('/snap/porch?t=2', now)).toBe(now - STALE_AFTER_MS - 1000);
    expect(heldStillTaken('/snap/porch?t=3')).toBe(now - STALE_AFTER_MS - 1000);
    holdStill('/snap/porch?t=4', 'blob:porch-new', { taken: now });
    expect(heldStillStale('/snap/porch?t=4', now)).toBeNull();
    releaseStill('blob:porch-new');
    expect(heldStillStale('/snap/porch?t=4', now)).toBeNull();
    expect(Number.isNaN(heldStillTaken('/snap/porch?t=4'))).toBe(true);
  });
});

describe('a still that never comes', () => {
  it('gives up after its timeout instead of holding a request for ever', async () => {
    vi.useFakeTimers();
    const { loadSnapshot } = await import('./snapshot.js');
    const fetchFn = vi.fn((url, init) => new Promise((_r, reject) => {
      init.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    }));
    const pending = loadSnapshot('/api/frigate/snapshot/front', { fetchFn, timeoutMs: 1000 }).then(() => 'ok', (e) => e.name);
    await vi.advanceTimersByTimeAsync(1001);
    expect(await pending).toBe('AbortError');
    vi.useRealTimers();
  });
});

/* The board's own page through the worker while the server restarts behind a
 * proxy (resilience drill 2026-11-30): the proxy answers 502 for it, and that
 * answer used to be passed through to the wall as a raw "Bad Gateway". */
describe('the service worker\'s board page while the server is away', () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const source = readFileSync(join(here, '../../../backend/homeframe/pages/sw.js'), 'utf8');

  function worker(fetchImpl, cached = {}) {
    const store = new Map(Object.entries(cached));
    const cache = {
      match: async (key) => store.get(key)?.clone() ?? undefined,
      put: async (key, response) => { store.set(key, response); },
      addAll: async () => {},
    };
    const listeners = {};
    const self = {
      location: { origin: 'https://h' },
      addEventListener: (type, fn) => { listeners[type] = fn; },
      skipWaiting: async () => {}, clients: { claim: async () => {} },
    };
    const caches = { open: async () => cache, keys: async () => [], delete: async () => {} };
    // eslint-disable-next-line no-new-func
    new Function('self', 'caches', 'fetch', source)(self, caches, fetchImpl);
    return async () => {
      let answer;
      listeners.fetch({
        request: { method: 'GET', url: 'https://h/dashboards/desk?page=home', mode: 'navigate' },
        respondWith: (p) => { answer = p; },
        waitUntil: () => {},
      });
      return answer;
    };
  }
  const html = (text, status = 200) => new Response(text, { status, headers: { 'content-type': 'text/html' } });

  for (const status of [502, 503, 504]) {
    it(`a proxy's ${status} is the server away: the last board shell, not the proxy's page`, async () => {
      const ask = worker(async () => html('<h1>Bad Gateway</h1>', status), { 'https://h/dashboards/desk': html('shell') });
      const answer = await ask();
      expect(answer.status).toBe(200);
      expect(await answer.text()).toBe('shell');
    });
  }

  it('with no shell kept yet, the calm waiting page that retries', async () => {
    const ask = worker(async () => html('<h1>Bad Gateway</h1>', 502), { '/pages/offline.html': html('waiting') });
    expect(await (await ask()).text()).toBe('waiting');
  });

  it('an ordinary answer (a 401, a 404) still goes through as it is', async () => {
    const ask = worker(async () => html('sign in', 401), { 'https://h/dashboards/desk': html('shell') });
    expect((await ask()).status).toBe(401);
  });
});
