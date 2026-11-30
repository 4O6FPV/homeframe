const BUILD = '__BUILD__';
const SHELL = 'hd-shell-' + BUILD;
const ASSETS = 'hd-assets';
const PICTURES = 'hd-pictures';
const NETWORK_WAIT_MS = 6000;

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    await (await caches.open(SHELL)).addAll(OFFLINE);
    await self.skipWaiting();
  })());
});
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith('hd-shell-') && key !== SHELL) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

const within = (promise, ms) => Promise.race([
  promise,
  new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), ms)),
]);

// What a cold boot shows while the server is away (pages/offline.*), kept
// with the shell so it is there when nothing else is.
const OFFLINE = ['/pages/offline.html', '/pages/offline.css', '/pages/offline.js', '/pages/wall-boot.js'];

async function shell(request, url) {
  const cache = await caches.open(SHELL);
  // The path only: a token in the query must never become part of a key.
  const key = url.origin + url.pathname;
  try {
    const response = await within(fetch(request), NETWORK_WAIT_MS);
    // A proxy in front of a server that is restarting answers for it (502,
    // 503, 504): that is the server being away, not an answer, and passed
    // through it put the proxy's raw "Bad Gateway" on the wall until somebody
    // reloaded (resilience drill 2026-11-30).
    if (AWAY.has(response.status)) throw new Error('away');
    const html = (response.headers.get('content-type') || '').includes('text/html');
    if (response.ok && !response.redirected && html) await cache.put(key, response.clone());
    return response;
  } catch {
    return (await cache.match(key)) || (await cache.match('/pages/offline.html'));
  }
}

// What a proxy says for a server that is not there.
const AWAY = new Set([502, 503, 504]);

async function page(request, url) {
  try {
    return await within(fetch(request), NETWORK_WAIT_MS);
  } catch {
    const cached = await (await caches.open(SHELL)).match(url.origin + url.pathname);
    if (cached) return cached;
    throw new Error('offline');
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(ASSETS);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (response.ok) await cache.put(request, response.clone());
  return response;
}

// How long a camera's still may wait before a cached copy stands in for it,
// and the oldest copy that may: older than that it is not "a moment ago", it is
// history (the walls' caches held stills from weeks before, 2026-11-26).
const PICTURE_WAIT_MS = 3000;
const PICTURE_MAX_AGE_MS = 10 * 60 * 1000;

async function picture(request, url, event) {
  const cache = await caches.open(PICTURES);
  // One picture per camera, whatever size was asked for.
  const key = url.origin + url.pathname;
  // The fetch keeps going past the wait: a slow camera's answer still lands in
  // the cache, so the next look has a recent copy rather than an old one.
  const fresh = fetch(request).then(async (response) => {
    if (response.ok) await cache.put(key, response.clone());
    return response;
  });
  event?.waitUntil?.(fresh.catch(() => {}));
  try {
    return await within(fresh, PICTURE_WAIT_MS);
  } catch {
    const cached = await cache.match(key);
    const taken = cached ? Date.parse(cached.headers.get('date') || '') : NaN;
    if (cached && Number.isFinite(taken) && Date.now() - taken <= PICTURE_MAX_AGE_MS) {
      // A recent copy is said to be one, with when it was taken; the page
      // labels it "Stale · 4:02 PM" (frontend core/snapshot.js).
      const headers = new Headers(cached.headers);
      headers.set('X-Homeframe-Stale', cached.headers.get('date'));
      return new Response(cached.body, { status: cached.status, statusText: cached.statusText, headers });
    }
    // Nothing recent enough: no picture, said so, and the page shows its
    // "Camera not responding" placeholder instead of a still from last month
    // passed off as live ("Patio" from 11-23 on the bedroom wall).
    return new Response(null, {
      status: 504,
      statusText: 'Camera not responding',
      headers: { 'X-Homeframe-Unavailable': cached ? 'too-old' : 'none' },
    });
  }
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === 'navigate' && url.pathname.startsWith('/dashboards/')) {
    event.respondWith(shell(request, url));
  } else if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/fonts/')) {
    event.respondWith(cacheFirst(request));
  } else if (OFFLINE.includes(url.pathname)) {
    event.respondWith(page(request, url));
  } else if (url.pathname.startsWith('/api/frigate/snapshot/')) {
    event.respondWith(picture(request, url, event));
  }
});
