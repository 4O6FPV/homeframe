import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApi, postJson, sendJson, SEND_TIMEOUT_MS } from './api.js';
import { createFrigateApi } from './frigate.js';

let calls;

function stubFetch(handler) {
  calls = [];
  globalThis.fetch = vi.fn(async (url, init) => {
    calls.push({ url: String(url), init });
    return handler(String(url), init);
  });
}

const ok = (body) => ({
  ok: true,
  status: 200,
  statusText: 'OK',
  json: async () => body,
});

const fail = (status = 500) => ({
  ok: false,
  status,
  statusText: 'Server Error',
  json: async () => ({}),
});

beforeEach(() => {
  document.cookie = 'hadash_csrf=tok-123';
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

// --- the panel API ----------------------------------------------------------

describe('createApi', () => {
  it('requests history for the entity and window', async () => {
    stubFetch(() => ok({ history: [] }));
    await createApi().getHistory('light.kitchen', 12);
    expect(calls[0].url).toContain('entity_id=light.kitchen');
    expect(calls[0].url).toContain('hours=12');
  });

  it('asks for a point budget when one is given, and stays silent when not', async () => {
    stubFetch(() => ok({ history: [] }));
    await createApi().getHistory('sensor.a', 24, { points: 48 });
    expect(calls[0].url).toContain('points=48');
    stubFetch(() => ok({ history: [] }));
    await createApi().getHistory('sensor.a', 24);
    expect(calls[0].url).not.toContain('points=');
  });

  it('fetches the energy summary from its own endpoint', async () => {
    stubFetch(() => ok({ configured: false }));
    await expect(createApi().getEnergySummary()).resolves.toEqual({ configured: false });
    expect(calls[0].url).toContain('/api/ha/energy/summary');
  });

  it('sends cookies so the panel token authenticates the request', async () => {
    stubFetch(() => ok({ history: [] }));
    await createApi().getHistory('light.a');
    expect(calls[0].init.credentials).toBe('same-origin');
  });

  it('joins calendar entity ids into one request', async () => {
    // Six calendars must be one round trip, not six.
    stubFetch(() => ok({ events: [] }));
    await createApi().getCalendarEvents(['calendar.a', 'calendar.b'], 's', 'e');
    expect(calls).toHaveLength(1);
    expect(decodeURIComponent(calls[0].url)).toContain('calendar.a,calendar.b');
  });

  it('serialises Date bounds as ISO 8601, which is the only form the backend parses', async () => {
    // The ambient poll passes raw Date objects, and URLSearchParams stringifies
    // a Date as 'Sun Aug 02 2026 …' — which datetime.fromisoformat rejects
    // with a 422. Once per ~90s poll on the kitchen wall, forever, and the
    // card simply never filled.
    stubFetch(() => ok({ events: [] }));
    await createApi().getCalendarEvents(
      ['calendar.a'],
      new Date('2026-08-02T10:00:00Z'),
      new Date('2026-08-09T10:00:00Z'),
    );
    const url = decodeURIComponent(calls[0].url);
    expect(url).toContain('start=2026-08-02T10:00:00.000Z');
    expect(url).toContain('end=2026-08-09T10:00:00.000Z');
  });

  it('returns an empty list rather than undefined when a body has no events', async () => {
    // A widget mapping over undefined throws and takes the whole page down.
    stubFetch(() => ok({}));
    await expect(createApi().getCalendarEvents([], 's', 'e')).resolves.toEqual([]);
    stubFetch(() => ok({}));
    await expect(createApi().getTodoItems('todo.a')).resolves.toEqual([]);
  });

  it('propagates a server error rather than resolving with nothing', async () => {
    // The widget needs to know the difference between "no data" and "the
    // request failed", or it shows an empty calendar and looks correct.
    stubFetch(() => fail(503));
    const failure = await createApi().getHistory('light.a').catch((error) => error);
    expect(failure.status).toBe(503);
  });

  it('carries the server\'s reason and code, not the status line', async () => {
    // The music routes answer `{detail: {error, code}}` in words for the
    // person at the panel; "502 Bad Gateway" under the search box was the
    // status line winning over the reason.
    stubFetch(() => ({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      json: async () => ({ detail: { error: 'Could not reach Music Assistant', code: 'not_connected' } }),
    }));
    const failure = await createApi().musicPlayers().catch((error) => error);
    expect(failure.message).toBe('Could not reach Music Assistant');
    expect(failure.code).toBe('not_connected');
    expect(failure.status).toBe(502);
  });

  it('a body with no reason reads as words for a person, never a status line', async () => {
    stubFetch(() => ({
      ok: false, status: 504, statusText: 'Gateway Timeout',
      json: async () => { throw new SyntaxError('not json'); },
    }));
    const failure = await createApi().musicPlayers().catch((error) => error);
    expect(failure.message).toBe('Not answering right now');
    expect(failure.status).toBe(504);
    expect(failure.code).toBeUndefined();
  });

  it('takes FastAPI\'s plain-string detail as the reason', async () => {
    stubFetch(() => ({ ok: false, status: 503, statusText: 'Service Unavailable', json: async () => ({ detail: 'Mealie is not set up' }) }));
    const failure = await createApi().musicPlayers().catch((error) => error);
    expect(failure.message).toBe('Mealie is not set up');
  });

  it('posts to-do changes with the CSRF header', async () => {
    stubFetch(() => ok({ ok: true }));
    await createApi().addTodoItem('todo.list', 'Milk');
    expect(calls[0].init.method).toBe('POST');
    expect(calls[0].init.headers['X-CSRF-Token']).toBe('tok-123');
  });

  it('omits null and undefined params rather than sending the string', async () => {
    stubFetch(() => ok({}));
    await createApi().getState(undefined);
    expect(calls[0].url).not.toContain('undefined');
  });
});

// --- the Frigate API --------------------------------------------------------

describe('createFrigateApi', () => {
  it('collapses concurrent camera lookups into one request', async () => {
    // A dashboard of six camera tiles mounting at once must produce one
    // request, not six.
    stubFetch(() => ok({ cameras: [{ name: 'frontdoor' }] }));
    const api = createFrigateApi();
    await Promise.all([api.getCameras(), api.getCameras(), api.getCameras()]);
    expect(calls).toHaveLength(1);
  });

  it('caches between calls', async () => {
    stubFetch(() => ok({ cameras: [{ name: 'frontdoor' }] }));
    const api = createFrigateApi();
    await api.getCameras();
    await api.getCameras();
    expect(calls).toHaveLength(1);
  });

  it('refetches once the cache has expired', async () => {
    vi.useFakeTimers();
    stubFetch(() => ok({ cameras: [] }));
    const api = createFrigateApi();
    await api.getCameras();
    vi.advanceTimersByTime(10 * 60 * 1000);
    await api.getCameras();
    expect(calls.length).toBeGreaterThan(1);
  });

  it('answers a list past its minute at once and refreshes it behind (issue 135)', async () => {
    // The first camera opened after a quiet minute must not wait on the server
    // to name its stream: the old list answers, the new one is fetched for next time.
    vi.useFakeTimers();
    let body = [{ name: 'old' }];
    stubFetch(() => ok({ cameras: body }));
    const api = createFrigateApi();
    await api.getCameras();
    vi.advanceTimersByTime(2 * 60 * 1000);
    body = [{ name: 'new' }];
    expect(await api.getCameras()).toEqual([{ name: 'old' }]);
    expect(calls).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(0);
    expect(await api.getCameras()).toEqual([{ name: 'new' }]);
    expect(calls).toHaveLength(2);
  });

  it('does not cache a failure, so a transient outage is retried', async () => {
    let attempt = 0;
    stubFetch(() => {
      attempt += 1;
      return attempt === 1 ? fail(503) : ok({ cameras: [{ name: 'driveway' }] });
    });
    const api = createFrigateApi();
    await api.getCameras().catch(() => {});
    const second = await api.getCameras();
    expect(second).toHaveLength(1);
  });

  it('returns an empty list when Frigate reports no cameras', async () => {
    stubFetch(() => ok({}));
    await expect(createFrigateApi().getCameras()).resolves.toEqual([]);
  });

  it('surfaces a body-level error as the failure it is, and does not cache it', async () => {
    // The backend never 5xxes this endpoint: Frigate being down comes back as
    // 200 {configured: true, cameras: [], error: ...}. Reading that as a
    // healthy empty house cached "no cameras" for the full minute — during a
    // deploy every tile said "Camera not found" long after Frigate answered.
    let attempt = 0;
    stubFetch(() => {
      attempt += 1;
      return attempt === 1
        ? ok({ configured: true, cameras: [], error: 'connection refused' })
        : ok({ configured: true, cameras: [{ name: 'driveway' }] });
    });
    const api = createFrigateApi();
    await expect(api.getCameras()).rejects.toThrow(/connection refused/);
    // The very next ask goes back to the wire and gets the recovered answer.
    await expect(api.getCameras()).resolves.toHaveLength(1);
  });

  it('does not cache the unconfigured answer a restarting backend serves', async () => {
    let attempt = 0;
    stubFetch(() => {
      attempt += 1;
      return attempt === 1
        ? ok({ configured: false, cameras: [] })
        : ok({ configured: true, cameras: [{ name: 'driveway' }] });
    });
    const api = createFrigateApi();
    await expect(api.getCameras()).resolves.toEqual([]);
    await expect(api.getCameras()).resolves.toHaveLength(1);
    expect(calls).toHaveLength(2);
  });

  it('getCamera on a server with no Frigate says so, not "no such camera"', async () => {
    stubFetch(() => ok({ configured: false, cameras: [] }));
    await expect(createFrigateApi().getCamera('frontdoor')).rejects.toMatchObject({
      code: 'not_configured',
    });
  });

  it('getCamera tells an outage apart from a name Frigate does not have', async () => {
    // Null must mean "a healthy Frigate does not know this name" — a config to
    // fix — never "could not ask", which is an outage that passes on its own.
    stubFetch(() => ok({ configured: true, cameras: [], error: 'frigate timed out' }));
    await expect(createFrigateApi().getCamera('frontdoor')).rejects.toThrow();

    stubFetch(() => ok({ configured: true, cameras: [{ name: 'driveway' }] }));
    await expect(createFrigateApi().getCamera('frontdoor')).resolves.toBeNull();
  });
});

// --- a mutating request never hangs -----------------------------------------

describe('sendJson / postJson timeout', () => {
  /** A fetch that never answers until its signal aborts (a half-open connection). */
  function hangingFetch() {
    globalThis.fetch = vi.fn((url, init) => new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    }));
  }

  it('gives up after SEND_TIMEOUT_MS with an honest, coded error', async () => {
    vi.useFakeTimers();
    hangingFetch();
    const pending = postJson('/api/alerts/house/x/action', {});
    const settled = pending.then(() => 'resolved', (error) => error);
    await vi.advanceTimersByTimeAsync(SEND_TIMEOUT_MS - 1);
    expect(globalThis.fetch.mock.calls[0][1].signal.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(2);
    const error = await settled;
    expect(error).toBeInstanceOf(Error);
    expect(error.code).toBe('timeout');
    expect(error.message).toMatch(/no answer/i);
  });

  it('passes a server failure through unchanged and clears its timer', async () => {
    vi.useFakeTimers();
    stubFetch(() => fail(503));
    await expect(sendJson('PATCH', '/api/alarms/a', {})).rejects.toMatchObject({ status: 503 });
    expect(vi.getTimerCount()).toBe(0);
  });
});

// --- the engine's own words never reach the glass ------------------------------

describe('a request that gets no answer says so in words', () => {
  it('a network failure is "Can\'t reach Homeframe", coded, for reads and writes', async () => {
    const { getJson } = await import('./api.js');
    globalThis.fetch = vi.fn(() => Promise.reject(new TypeError('Failed to fetch')));
    await expect(getJson('/api/x')).rejects.toMatchObject({ code: 'network', message: "Can't reach Homeframe. Check the connection" });
    await expect(postJson('/api/x', {})).rejects.toMatchObject({ code: 'network' });
  });

  it('a read that runs out of time is the timeout, not "signal is aborted without reason"', async () => {
    vi.useFakeTimers();
    const { getJson } = await import('./api.js');
    hangingReads();
    const pending = getJson('/api/x', {}, 1000).then(() => 'resolved', (error) => error);
    await vi.advanceTimersByTimeAsync(1001);
    const error = await pending;
    expect(error.code).toBe('timeout');
    expect(error.message).toMatch(/no answer/i);
  });

  it('a page where JSON was asked for (a proxy\'s sign-in) is not a SyntaxError on the glass', async () => {
    const { getJson } = await import('./api.js');
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError('Unexpected token <'); } }));
    await expect(getJson('/api/x')).rejects.toMatchObject({ code: 'bad_reply', message: 'That did not work' });
  });
});

function hangingReads() {
  globalThis.fetch = vi.fn((url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  }));
}

