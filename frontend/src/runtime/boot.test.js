/**
 * Does the runtime boot at all?
 *
 * Nothing asked this before, and the gap shipped: `bootRuntime` read
 * `theme.phase` on its cached-first-paint path thirty lines above where
 * `const theme` is evaluated. That is a temporal dead zone reference, so the
 * whole function threw before mounting anything — and what a panel showed was an
 * empty shell with a backdrop, a dock and no board. Every unit suite passed,
 * ESLint was clean, and the failure was only visible on the wall.
 *
 * The general shape is worth guarding rather than that one line: `bootRuntime`
 * wires about twenty collaborators in one long function body, where each new one
 * is a chance to read a `const` above its own declaration. `no-use-before-define`
 * cannot tell that apart from the deferred-closure idiom this codebase uses in
 * twenty-two other places, so the check belongs here, where it can just run the
 * thing and see.
 *
 * Two paths, because they diverge: a cold panel with no cache renders nothing
 * until the socket answers, and a warm one paints immediately. It was the warm
 * one that broke, and it is the one that covers every panel that has been up
 * before — which is all of them.
 */

import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { openMediaDetail } from '../detail/media.js';
import { bootRuntime, createMountGate, registerBuiltinWidgets } from './index.js';
import { resetAlerts, setAlerts, visibleAlerts } from '../core/alerts.js';

// The dock's open action ends in the media detail screen; these tests only
// need to know whether it was asked for, not to render it. Everything else the
// module exports stays real — nowplaying and tier1 import from it too.
vi.mock('../detail/media.js', async (importOriginal) => ({
  ...(await importOriginal()),
  openMediaDetail: vi.fn(),
}));

/** A window page: the window alone, which is every page a screen shows. */
function windowPage(id, widgetId = 'window') {
  return {
    id,
    name: id,
    layout: 'grid',
    grid_columns: 1,
    grid_rows: 1,
    widgets: [
      {
        id: widgetId, type: 'window', x: 0, y: 0, w: 1, h: 1, z: 0,
        config: { tiles: [{ kind: 'light', entity: 'light.bedroom_lamp', label: 'Lamp' }] },
        actions: {}, visibility: [],
      },
    ],
  };
}

const DASHBOARD = {
  id: 'bedroom',
  name: 'Bedroom',
  theme: 'auto',
  phases: ['day', 'evening', 'night'],
  pages: [windowPage('bedroom')],
};

const PROFILE = {
  id: 'pi-15in-1080p',
  width: 1920,
  height: 1080,
  scale: 1,
  grid: { columns: 24, rows: 14, gap: 12 },
};

const STATES = {
  'light.bedroom_lamp': {
    entity_id: 'light.bedroom_lamp',
    state: 'on',
    attributes: { friendly_name: 'Bedside lamp', brightness: 120 },
  },
};

/** A cache exactly as `_saveCache` writes it — same key, same envelope. */
function seedCache(dashboardId = 'bedroom') {
  window.localStorage.setItem(
    `hadash.cache.${dashboardId}.all`,
    JSON.stringify({
      version: 1,
      dashboard: DASHBOARD,
      profile: PROFILE,
      states: STATES,
      night_window: { start: '22:00', end: '07:00' },
    }),
  );
}

let mountPoint;
let errors;
/** Every socket the runtime opened this test, newest last. */
const sockets = [];

// The registry is module state and refuses a second registration, which is the
// right behavior — a duplicate type is always a mistake. So once, not per test.
beforeAll(() => {
  registerBuiltinWidgets();
});

beforeEach(() => {
  window.localStorage.clear();
  mountPoint = document.createElement('div');
  mountPoint.id = 'hd-root';
  document.body.appendChild(mountPoint);

  // A socket that never connects, and fetches that never resolve: this is about
  // what boot does on its own, before anything answers.
  // Instances are kept so a test can play the server: open the socket, then
  // deliver frames through `onmessage` exactly as the browser would.
  sockets.length = 0;
  vi.stubGlobal('WebSocket', class {
    // The runtime compares readyState against WebSocket.OPEN before sending.
    static OPEN = 1;
    constructor() {
      this.readyState = 0;
      this.sent = [];
      sockets.push(this);
    }
    addEventListener() {}
    removeEventListener() {}
    send(data) {
      this.sent.push(JSON.parse(data));
    }
    close() {}
  });
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));

  // A throw inside boot is the failure being tested for, so it has to be
  // observed rather than allowed to fail the run from somewhere else.
  errors = [];
  vi.spyOn(console, 'error').mockImplementation((...args) => errors.push(args.join(' ')));
});

afterEach(() => {
  mountPoint.remove();
  document.documentElement.removeAttribute('data-phase');
  document.documentElement.removeAttribute('data-theme');
  document.documentElement.removeAttribute('data-night');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('bootRuntime', () => {
  it('boots a panel that has never been up before', () => {
    expect(() => bootRuntime({ mountPoint, dashboardId: 'bedroom' })).not.toThrow();
    // The shell exists even with nothing to show yet, which is what the status
    // line is for.
    expect(mountPoint.querySelector('.hd-canvas')).not.toBeNull();
    expect(mountPoint.querySelector('.hd-status')).not.toBeNull();
  });

  it('boots a panel holding a cache, and paints the board from it', () => {
    // The path that broke. It threw before `mount`, so the assertion that
    // matters is that cards are on the screen — not merely that nothing threw.
    //
    // Pinned to the afternoon: the seeded cache carries a 22:00-07:00 night
    // window, so an unpinned clock makes the phase depend on when the suite
    // runs.
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    expect(() => bootRuntime({ mountPoint, dashboardId: 'bedroom' })).not.toThrow();

    const cards = [...mountPoint.querySelectorAll('[data-widget-id]')];
    expect(cards.map((card) => card.dataset.widgetId)).toEqual(['window']);
    expect(mountPoint.querySelector('.hd-win')).not.toBeNull();
    vi.useRealTimers();
  });

  it('has resolved a phase by the time it paints, not after', () => {
    // The cached paint is the first thing a warm panel shows, and it is filtered
    // by phase. Painting first and resolving the phase afterwards would show the
    // day board for a moment at 2am — on a screen beside somebody asleep.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(['day', 'evening', 'night']).toContain(document.documentElement.dataset.phase);
  });

  it('reports nothing to the console while booting', () => {
    // `console.error` is how a fault on a wall is found after the fact, so a
    // clean boot has to be quiet — otherwise the log is noise and the real
    // failure hides in it.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(errors).toEqual([]);
  });
});

describe('a warm panel at 2am', () => {
  /**
   * The cached paint is the whole screen for as long as the server is unreachable,
   * and a bedroom panel that reboots during an outage at 3am used to come up as
   * the full daytime board — bright, complete, beside somebody asleep — because
   * the phase resolves from the panel's asleep hours and those arrive over the
   * socket. So they are cached with the board.
   */
  it('paints the night screen from cache, without waiting for the socket', () => {
    // Pinned rather than "whatever time the suite runs at": a test that only
    // proves this between 22:00 and 07:00 proves nothing on a CI box at noon.
    vi.setSystemTime(new Date(2026, 6, 29, 2, 30));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });

    expect(document.documentElement.dataset.phase).toBe('night');
    // The window draws its own night (pages/window.js): the page is shown whole.
    const ids = [...mountPoint.querySelectorAll('[data-widget-id]')].map((c) => c.dataset.widgetId);
    expect(ids).toEqual(['window']);
    vi.useRealTimers();
  });

  it('paints the day screen at a reasonable hour', () => {
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });

    expect(document.documentElement.dataset.phase).toBe('day');
    const ids = [...mountPoint.querySelectorAll('[data-widget-id]')].map((c) => c.dataset.widgetId);
    expect(ids).toEqual(['window']);
    vi.useRealTimers();
  });
});

describe('a reassignment reaches the screen without a touch', () => {
  /**
   * FR-P-6, the half the server tests cannot see. `PATCH /api/panels` validating,
   * saving and pushing `directives.reassign` is integration-tested; that the
   * *browser* then actually goes somewhere was asserted nowhere. This drives the
   * directive through the real socket handler in `bootRuntime` — the same code
   * path the admin's dashboard dropdown ends in.
   */
  // A directive frame *is* the directive — `_handle`'s default case emits the
  // whole message. There is no envelope, and a test that invents one tests a
  // protocol that does not exist.
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  let assigned;
  beforeEach(() => {
    assigned = [];
    // jsdom's location.assign is not writable; replace the object wholesale, as
    // the main.test.js harness already does for reload.
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: {
        ...window.location,
        pathname: '/dashboards/bedroom',
        search: '',
        assign: (url) => assigned.push(url),
        reload: () => {},
      },
    });
  });

  it('navigates to the newly assigned dashboard', async () => {
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'reassign', dashboard_id: 'guest' });
    // Through the user-active gate: nobody has touched this panel, so it goes
    // on the next tick rather than synchronously.
    await vi.waitFor(() => expect(assigned).toEqual(['/dashboards/guest']));
  });

  it('waits while somebody is using the panel', async () => {
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    document.dispatchEvent(new Event('pointerdown'));
    deliver({ type: 'reassign', dashboard_id: 'guest' });
    await new Promise((resolve) => { setTimeout(resolve, 30); });
    expect(assigned, 'not under a finger').toEqual([]);
    document.dispatchEvent(new Event('pointerup'));
  });

  it('an urgent switch does not wait', () => {
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    document.dispatchEvent(new Event('pointerdown'));
    deliver({ type: 'switch_dashboard', dashboard_id: 'porch', urgent: true });
    expect(assigned).toEqual(['/dashboards/porch']);
    document.dispatchEvent(new Event('pointerup'));
  });

  it('does nothing when reassigned to the board it already shows', () => {
    // The directive is also re-sent on reconnect; navigating to yourself is a
    // reload loop wearing a different hat.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'reassign', dashboard_id: 'bedroom' });
    expect(assigned).toEqual([]);
  });

  it('ignores an unassignment rather than navigating to /dashboards/null', () => {
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'reassign', dashboard_id: null });
    expect(assigned).toEqual([]);
  });

  it('escapes a dashboard id it did not choose', async () => {
    // The id comes from the server, but the server takes it from an admin form;
    // a path-traversal shaped id must arrive encoded, not interpreted.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'reassign', dashboard_id: '../admin' });
    await vi.waitFor(() => expect(assigned).toEqual([`/dashboards/${encodeURIComponent('../admin')}`]));
  });
});

describe('a presence move reaches a signed-in phone (#75, the live half)', () => {
  /* The backend's PresenceSwitchWatcher re-resolves a viewer when the
   * household moves and sends `presence_reroute` down the viewer key. These
   * drive it through the real socket handler in `bootRuntime` — the module
   * guards are reroute.test.js's; what belongs here is the wiring: the frame
   * arrives, the page leaves for `/panel`, and a kiosk's injected `panel_id`
   * keeps a wall provably deaf to the same frame.
   *
   * This describe must stay ABOVE every test that enters a screensaver. The
   * saver tests leave their savers active, and a leftover saver's document-
   * capture wake handler stopImmediatePropagation()s pointer events — so a
   * later-registered mount gate in this file never hears the pointerdown the
   * finger test dispatches. Only a test-order artifact: on a panel there is
   * one runtime per document, and its gate registers before any saver. */
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  const PHONE_PROFILE = { ...PROFILE, device_class: 'phone' };

  let assigned;
  let replaced;
  beforeEach(() => {
    assigned = [];
    replaced = [];
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: {
        ...window.location,
        pathname: '/dashboards/bedroom',
        search: '',
        assign: (url) => assigned.push(url),
        replace: (url) => replaced.push(url),
        reload: () => {},
      },
    });
  });

  afterEach(() => {
    // Restore the prototype getter the resume tests shadowed.
    delete document.visibilityState;
    vi.useRealTimers();
  });

  const setVisibility = (state) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: state });
    document.dispatchEvent(new Event('visibilitychange'));
  };

  it('a viewer session goes back to /panel, not to the directive’s own id', () => {
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    // The 303 at /panel is the single source of truth; navigating to
    // `/dashboards/phone-home` here would make the runtime a second resolver.
    expect(assigned).toEqual(['/panel']);
  });

  it('a kiosk with a panel token is provably unaffected', () => {
    // The config blob identifies it: api/runtime.py writes `panel_id` for a
    // device-token load and null for everyone else. Same board, same frames,
    // even a held (tablet-on-a-wall) profile and a long hide — a wall is
    // steered by the rules engine, never by who is signed in.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom', panelId: 'kitchen-wall' });
    deliver({ type: 'hello', dashboard: DASHBOARD,
              profile: { ...PROFILE, device_class: 'tablet' }, ha_connected: true });
    deliver({ type: 'presence_reroute', dashboard_id: 'phone-home' });

    vi.setSystemTime(new Date(2026, 7, 3, 8, 0));
    setVisibility('hidden');
    vi.setSystemTime(new Date(2026, 7, 3, 8, 10));
    setVisibility('visible');

    expect(assigned).toEqual([]);
    expect(replaced).toEqual([]);
  });

  it('boot tells the alert cache which panel this is', () => {
    /* D12: the self-exclusion has to be in force before the COLD load
     * `api.alerts().then(setAlerts)` lands, not beside `setAlertScope` in the
     * connection handler — the window between them is exactly long enough to
     * paint a panel's own death on itself. */
    resetAlerts();
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom', panelId: 'kitchen-wall' });

    setAlerts([
      { rule_id: 'panel_offline', entity_id: 'panel.kitchen-wall', name: 'Kitchen',
        text: 'Kitchen has stopped reporting', severity: 'warning', seconds: 7500 },
      { rule_id: 'panel_offline', entity_id: 'panel.desk', name: 'Desk',
        text: 'Desk has stopped reporting', severity: 'warning', seconds: 900 },
    ]);
    expect(visibleAlerts().map((a) => a.entity_id)).toEqual(['panel.desk']);
    resetAlerts();
  });

  it('a directive already showing its answer does not navigate', () => {
    // The reconnect window: the watcher compared against the socket this
    // page replaced. `/panel` would 303 straight back here — a visible
    // reload for nothing.
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'presence_reroute', dashboard_id: 'bedroom' });
    expect(assigned).toEqual([]);
  });

  it('a finger on the glass defers the navigation until it lifts', () => {
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (fn) => setTimeout(fn, 16));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });

    document.dispatchEvent(new Event('pointerdown'));
    deliver({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    // Mid-gesture a navigation detaches the whole document under the finger
    // — the mount-gate bug in its final form.
    expect(assigned).toEqual([]);

    document.dispatchEvent(new Event('pointerup'));
    vi.advanceTimersByTime(16);
    expect(assigned).toEqual(['/panel']);
  });

  it('a phone surfacing after a commute re-resolves even without the frame', () => {
    // A suspended browser holds no socket, so the directive was sent to
    // nobody: the WS path cannot cover the pocket. The profile arrives over
    // hello — `scrolls(profile)` is what scopes this to a held device.
    vi.setSystemTime(new Date(2026, 7, 3, 8, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'hello', dashboard: DASHBOARD, profile: PHONE_PROFILE, ha_connected: true });

    setVisibility('hidden');
    vi.setSystemTime(new Date(2026, 7, 3, 8, 6));
    setVisibility('visible');

    // `replace`, not `assign`: the stale board must not stay in history
    // behind the fresh one.
    expect(replaced).toEqual(['/panel']);
    expect(assigned).toEqual([]);
  });
});

describe('navigation survives a served dashboard push', () => {
  /* Root-caused by the v2 design assessment on all three panels: two remount
   * paths (the hello handler and the phase tick) passed bootRuntime's
   * boot-time `pageId` parameter to renderer.mount, so any server push or
   * phase change reverted the panel to its boot page. "Tab taps that don't
   * stick" was exactly this. */
  const TWO_PAGES = {
    ...DASHBOARD,
    pages: [{ ...DASHBOARD.pages[0] }, windowPage('second', 'window2')],
  };

  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  it('a hello re-mount redraws the page the panel is on, not the boot page', () => {
    window.localStorage.setItem(
      'hadash.cache.bedroom.all',
      JSON.stringify({ version: 1, dashboard: TWO_PAGES, profile: PROFILE, states: STATES }),
    );
    const runtime = bootRuntime({ mountPoint, dashboardId: 'bedroom' });

    // Navigate the way a window's page tile does: the runtime's own page
    // selection.
    runtime.renderer.mount(TWO_PAGES, PROFILE, STATES, 'second');
    expect(runtime.renderer.pageId).toBe('second');

    // The server pushes an updated dashboard — a publish, a reassign check-in.
    deliver({ type: 'hello', dashboard: TWO_PAGES, profile: PROFILE, ha_connected: true });

    expect(runtime.renderer.pageId).toBe('second');
  });
});

describe('the cached paint wears the profile and appearance', () => {
  /* The cache path used to call renderer.mount alone; applyScale and
   * setClockFormat ran only in the hello handler. The desk profile's scale is
   * 1.4667, so every desk cold boot rendered chrome, fonts and touch targets
   * 47% small — and possibly the wrong clock face — then visibly reflowed the
   * whole board seconds later when the socket answered. */
  afterEach(async () => {
    document.documentElement.style.removeProperty('--hd-scale');
    document.documentElement.style.removeProperty('--hd-touch-min');
    const { _resetClockFormat } = await import('../core/format.js');
    _resetClockFormat();
    vi.useRealTimers();
  });

  function seedWith(extras) {
    window.localStorage.setItem(
      'hadash.cache.bedroom.all',
      JSON.stringify({
        version: 1, dashboard: DASHBOARD, profile: PROFILE, states: STATES, ...extras,
      }),
    );
  }

  it('applies the cached scale before the socket answers', () => {
    seedWith({ profile: { ...PROFILE, scale: 1.4667 } });
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(document.documentElement.style.getPropertyValue('--hd-scale')).toBe('1.4667');
  });

  it('applies the cached clock format before the socket answers', async () => {
    const { formatTime } = await import('../core/format.js');
    seedWith({ appearance: { hour12: false } });
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(formatTime(new Date(2026, 6, 29, 14, 5))).toBe('14:05');
  });

  it('leaves the defaults standing when nothing was cached — an old cache is not a wrong one', () => {
    seedWith({});
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(document.documentElement.style.getPropertyValue('--hd-scale')).toBe('1');
  });
});

describe('a hello landing mid-tap', () => {
  /* renderer.mount ends in replaceChildren, which detaches the element
   * between pointerdown and click — the tap dies with nothing in any log.
   * The phase and dock remounts already route through the mount gate; the
   * hello remount is network-timed and can land mid-gesture on any
   * reconnect. Only the remount tail defers: scale, clock and the
   * bundle-reload check must keep running immediately. */
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  const queryIds = () =>
    [...mountPoint.querySelectorAll('[data-widget-id]')].map((c) => c.dataset.widgetId);

  afterEach(() => {
    document.documentElement.style.removeProperty('--hd-scale');
    document.documentElement.style.removeProperty('--hd-touch-min');
    vi.useRealTimers();
  });

  it('defers the board remount until the finger lifts, but applies the scale at once', () => {
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (fn) => setTimeout(fn, 16));
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    expect(queryIds()).toEqual(['window']);

    // A republish: the same room, its window rebuilt under a new id.
    const REPUBLISHED = { ...DASHBOARD, pages: [windowPage('bedroom', 'window-v2')] };
    document.dispatchEvent(new Event('pointerdown'));
    deliver({ type: 'hello', dashboard: REPUBLISHED,
              profile: { ...PROFILE, scale: 2 }, ha_connected: true });

    // The non-DOM applications run immediately — deferring the reload check
    // or the scale behind a finger would be wrong…
    expect(document.documentElement.style.getPropertyValue('--hd-scale')).toBe('2');
    // …but the board the finger is on is untouched.
    expect(queryIds()).toEqual(['window']);

    document.dispatchEvent(new Event('pointerup'));
    vi.advanceTimersByTime(16);
    expect(queryIds()).toEqual(['window-v2']);
  });
});

describe('the heartbeat says what the glass is showing', () => {
  /* The desk sat on its near-black night face all day while every transport-
   * level signal stayed green. The heartbeat's `shown` reports the saver's
   * live state — never the last commanded value — so the server can spot a
   * page that failed to apply its directive. */
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  const lastPing = () => sockets.at(-1).sent.filter((m) => m.type === 'ping').at(-1);

  afterEach(() => {
    // A saver left active would swallow the next describe's pointer events.
    deliver({ type: 'screensaver', state: 'off' });
    vi.useRealTimers();
  });

  it('echoes the saver mode the page is actually in', () => {
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    deliver({ type: 'hello', dashboard: DASHBOARD, profile: PROFILE, ha_connected: true });
    // A window board rests as itself (screensaver.js `_resolveMode`): asked
    // for the clock, the face actually drawn is the window's.
    expect(lastPing().shown).toMatchObject({ screensaver: 'clock', face: 'window', dashboard_id: 'bedroom' });
    // And the rest of what the server now hears: in use or not, the real size.
    expect(lastPing().shown).toHaveProperty('active', false);
    expect(lastPing().shown.viewport).toEqual(expect.objectContaining({ w: expect.any(Number) }));
  });

  it('says off once awake — the dashboard face, as the scheduler reads it', () => {
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    deliver({ type: 'screensaver', state: 'off' });
    deliver({ type: 'hello', dashboard: DASHBOARD, profile: PROFILE, ha_connected: true });
    expect(lastPing().shown).toMatchObject({ screensaver: 'off', face: 'off', dashboard_id: 'bedroom' });
  });
});

/**
 * The night tier, end to end — the thing that was complete and unreachable.
 *
 * Every part of this shipped separately and none of them were connected. The
 * schema carried `phases` and `night_buttons`; `resolvePhase` consulted the
 * first; the stylesheet carried the whole `data-night` board treatment and the
 * `.hd-night` face; `screensaver.js` rendered night buttons through `runAction`.
 * But `Dashboard.phases` defaulted to [day, evening] and no admin UI wrote it,
 * so `night` was unreachable on every board in the house — and the rules engine
 * did not list `night` among its screensaver modes, so nothing could ask for the
 * face directly either. Two complete systems, both dead.
 *
 * This walks the whole chain on one board: an authored night phase, an authored
 * night face, 2am on the panel's own clock — and asserts what the wall shows.
 */
describe('an authored night, from the record to the glass', () => {
  const NIGHT_BOARD = {
    ...DASHBOARD,
    // Authored, which is the part that had no UI and therefore never happened.
    phases: ['day', 'evening', 'night'],
    ambient: {
      people: [],
      alerts: true,
      alert_rules: [],
      night_buttons: [
        { label: 'Lamp', entity_id: 'light.bedroom_lamp', action: {} },
        { label: 'All off', entity_id: 'light.bedroom_lamp', action: {} },
      ],
    },
  };

  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  function bootAt(hour) {
    vi.setSystemTime(new Date(2026, 6, 29, hour, 30));
    window.localStorage.setItem(
      'hadash.cache.bedroom.all',
      JSON.stringify({
        version: 1,
        dashboard: NIGHT_BOARD,
        profile: PROFILE,
        states: STATES,
        night_window: { start: '22:00', end: '07:00' },
      }),
    );
    return bootRuntime({ mountPoint, dashboardId: 'bedroom' });
  }

  afterEach(() => {
    vi.useRealTimers();
  });

  it('resolves the board to night, and the window is what shows it', () => {
    const runtime = bootAt(2);
    expect(runtime.theme.phase).toBe('night');
    // The board treatment the stylesheet has carried all along, finally
    // reachable: `data-night` on the document element.
    expect(document.documentElement.dataset.night).toBe('true');

    const ids = [...mountPoint.querySelectorAll('[data-widget-id]')]
      .map((card) => card.dataset.widgetId);
    expect(ids).toEqual(['window']);
  });

  it('a cold boot mounts the hello board already in its phase', () => {
    /* The cache path set `renderer.phase` before painting; the hello path did
     * not. So a panel with no cache — first boot, cleared storage, the
     * admin's view-as-panel iframe — mounted with `phase: null` until the
     * next phase *transition* happened to remount. A stable phase never
     * delivered one. */
    vi.setSystemTime(new Date(2026, 6, 29, 2, 30));
    window.localStorage.clear();
    const runtime = bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({
      type: 'hello', dashboard: NIGHT_BOARD, profile: PROFILE,
      night_window: { start: '22:00', end: '07:00' }, ha_connected: true,
    });
    expect(runtime.theme.phase).toBe('night');
    expect(runtime.renderer.phase).toBe('night');
    const ids = [...mountPoint.querySelectorAll('[data-widget-id]')]
      .map((card) => card.dataset.widgetId);
    expect(ids).toEqual(['window']);
  });

  it('rests as the window at 2am: the window draws its own night', () => {
    // A window board rests as itself whatever face the schedule asks for,
    // short of the screen being off (screensaver.js `_resolveMode`) — its own
    // night style is the night face, so the authored buttons stand down.
    bootAt(2);
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });

    expect(mountPoint.querySelector('.hd-night__btn')).toBeNull();
    expect(document.documentElement.classList.contains('hd-rest-window')).toBe(true);
    deliver({ type: 'screensaver', state: 'off' });
  });

  it('a wall left pinched bigger loads again at its own size when it rests', () => {
    const runtime = bootAt(14);
    const view = { scale: 1.6, addEventListener() {}, removeEventListener() {} };
    vi.stubGlobal('visualViewport', view);
    const schedule = vi.spyOn(runtime.reloader, 'schedule');
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    expect(schedule).toHaveBeenCalledWith('zoomed', expect.anything());
    deliver({ type: 'screensaver', state: 'off' });
    schedule.mockClear();
    view.scale = 1;
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    expect(schedule).not.toHaveBeenCalled();
    deliver({ type: 'screensaver', state: 'off' });
    vi.unstubAllGlobals();
  });

  it('rests as the window at a reasonable hour too', () => {
    bootAt(14);
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });

    expect(mountPoint.querySelector('.hd-night__btn')).toBeNull();
    expect(mountPoint.querySelector('.hd-screensaver__time')).toBeNull();
    expect(document.documentElement.classList.contains('hd-rest-window')).toBe(true);
    deliver({ type: 'screensaver', state: 'off' });
  });

  it('a board that has turned night off never reaches any of it', () => {
    // The negative property the phase set exists for: a room that has said it
    // never wants the 2am screen cannot be given it by a clock, a sensor, or a
    // future scheduling change.
    vi.setSystemTime(new Date(2026, 6, 29, 2, 30));
    window.localStorage.setItem(
      'hadash.cache.bedroom.all',
      JSON.stringify({
        version: 1,
        dashboard: { ...NIGHT_BOARD, phases: ['day', 'evening'] },
        profile: PROFILE,
        states: STATES,
        night_window: { start: '22:00', end: '07:00' },
      }),
    );
    const runtime = bootRuntime({ mountPoint, dashboardId: 'bedroom' });

    expect(runtime.theme.phase).toBe('evening');
    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    expect(mountPoint.querySelector('.hd-night__btn')).toBeNull();
  });
});

describe('the dock under an active saver', () => {
  /* The saver's dock carve-out keeps the bar tappable over the clock and photo
   * faces — pause must work without lighting the board up. But the bar's open
   * line used to mount the detail screen UNDER the saver (1000 against its
   * 9000) while `hd-has-detail` hid the dockwrap: the bar vanished, nothing
   * else visibly happened, and the next wake revealed a full-screen player
   * nobody asked for. */
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  const PLAYING_STATES = {
    ...STATES,
    'media_player.kitchen': {
      entity_id: 'media_player.kitchen',
      state: 'playing',
      attributes: { friendly_name: 'Kitchen speaker', media_title: 'Song' },
    },
  };

  afterEach(() => {
    vi.useRealTimers();
  });

  it('open waits for the wake; the carve-out stays a transport', () => {
    openMediaDetail.mockClear();
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    deliver({ type: 'states', states: PLAYING_STATES });

    const open = mountPoint.querySelector('.hd-dock__open');
    expect(open).not.toBeNull();

    deliver({ type: 'screensaver', state: 'on', mode: 'clock' });
    open.click();
    expect(openMediaDetail).not.toHaveBeenCalled();

    // Awake, the same tap opens the player as it always did.
    deliver({ type: 'screensaver', state: 'off' });
    open.click();
    expect(openMediaDetail).toHaveBeenCalledTimes(1);
  });
});

describe('createMountGate', () => {
  // Gates listen on whatever they are given; a private node per test keeps one
  // test's pointers out of another test's gate.
  const press = (host, type) => host.dispatchEvent(new Event(type, { bubbles: true }));

  afterEach(() => {
    vi.useRealTimers();
  });

  it('runs immediately when no finger is on the glass', () => {
    const gate = createMountGate(document.createElement('div'));
    const fn = vi.fn();
    gate.run('phase', fn);
    expect(fn).toHaveBeenCalledOnce();
  });

  it('holds a mount while the pointer is down and releases a frame after up', () => {
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (fn) => setTimeout(fn, 16));
    const host = document.createElement('div');
    const gate = createMountGate(host);
    const fn = vi.fn();

    press(host, 'pointerdown');
    gate.run('dock', fn);
    expect(fn).not.toHaveBeenCalled();

    press(host, 'pointerup');
    // Not synchronously with the pointerup: the gesture's click has not been
    // delivered yet, and a mount here would detach the element it is for.
    expect(fn).not.toHaveBeenCalled();

    vi.advanceTimersByTime(16);
    expect(fn).toHaveBeenCalledOnce();
  });

  it('keeps only the newest mount per reason, and distinct reasons both run', () => {
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (fn) => setTimeout(fn, 16));
    const host = document.createElement('div');
    const gate = createMountGate(host);
    const stale = vi.fn();
    const fresh = vi.fn();
    const other = vi.fn();

    press(host, 'pointerdown');
    gate.run('dock', stale);
    gate.run('dock', fresh);
    gate.run('phase', other);
    press(host, 'pointerup');
    vi.advanceTimersByTime(16);

    // Each deferred mount reads live state when it runs, so an older queued
    // copy of the same remount has nothing left to say.
    expect(stale).not.toHaveBeenCalled();
    expect(fresh).toHaveBeenCalledOnce();
    expect(other).toHaveBeenCalledOnce();
  });

  it('a pointerup that never arrives releases the mount by force', () => {
    // A palm sliding off the glass edge produces a pointerdown and nothing
    // else; a board deferred forever is a board that stopped following state.
    vi.useFakeTimers();
    const host = document.createElement('div');
    const gate = createMountGate(host);
    const fn = vi.fn();

    press(host, 'pointerdown');
    gate.run('dock', fn);
    vi.advanceTimersByTime(2000);
    expect(fn).toHaveBeenCalledOnce();

    // And the gate is usable again afterwards.
    gate.run('dock', fn);
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it('holds a remount while somebody is mid-task, and runs it when they close it', () => {
    // A reconnect's hello used to rebuild the window face under an open page
    // and close it (UI-QUALITY §6): the surface arbiter's busy() holds it.
    vi.useFakeTimers();
    const host = document.createElement('div');
    let busy = true;
    let tell = null;
    const gate = createMountGate(host, { busy: () => busy, onFree: (fn) => { tell = fn; } });
    const fn = vi.fn();
    gate.run('hello', fn);
    expect(fn).not.toHaveBeenCalled();
    busy = false;
    tell();
    expect(fn).toHaveBeenCalledOnce();
  });

  it('notices by itself when the task stops counting (left open, untouched)', () => {
    // busy() can end without anything closing (core/activity.js: open but
    // untouched for minutes); the gate looks again rather than waiting out
    // its ten-minute bound.
    vi.useFakeTimers();
    const host = document.createElement('div');
    let busy = true;
    const gate = createMountGate(host, { busy: () => busy, recheckMs: 15_000 });
    const fn = vi.fn();
    gate.run('hello', fn);
    vi.advanceTimersByTime(16_000);
    expect(fn).not.toHaveBeenCalled();
    busy = false;
    vi.advanceTimersByTime(15_000);
    expect(fn).toHaveBeenCalledOnce();
  });

  it('a task held open for ever does not stop the board following its publishes', () => {
    vi.useFakeTimers();
    const host = document.createElement('div');
    const gate = createMountGate(host, { busy: () => true, maxBusyMs: 60_000 });
    const fn = vi.fn();
    gate.run('hello', fn);
    vi.advanceTimersByTime(59_000);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2_000);
    expect(fn).toHaveBeenCalledOnce();
  });
});

describe('the PIN path through the runtime (FR-SEC-5)', () => {
  /** The window's live context — the one its controls call services through. */
  const cardContext = () => {
    const card = mountPoint.querySelector('[data-widget-id="window"]');
    return [card, ...card.querySelectorAll('*')].map((node) => node._ctx).find(Boolean);
  };
  const open = () => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    return socket;
  };
  const calls = (socket) => socket.sent.filter((frame) => frame.type === 'call_service');
  const answer = (socket, id, payload) =>
    socket.onmessage?.({ data: JSON.stringify({ type: 'result', id, ...payload }) });

  afterEach(() => {
    document.querySelectorAll('.hd-overlay').forEach((node) => node.remove());
    vi.useRealTimers();
  });

  it('the widget context forwards the dialog options, so a PIN field can appear', async () => {
    // `confirm: (message) => confirmDialog(message)` dropped the options,
    // so `{ requirePin: true }` never reached the dialog and no board could
    // show a PIN field, whatever its actions said (security-2).
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    const ctx = cardContext();
    const promise = ctx.confirm('Unlock?', { requirePin: true });
    const input = document.querySelector('.hd-confirm__pin');
    expect(input).not.toBeNull();
    input.value = '2468';
    document.querySelector('.hd-confirm .hd-btn--primary').click();
    await expect(promise).resolves.toBe('2468');
  });

  it("a server-side pin_required becomes one prompt and one retry carrying the PIN", async () => {
    vi.setSystemTime(new Date(2026, 6, 29, 14, 0));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    const socket = open();
    const ctx = cardContext();

    const promise = ctx.callService('lock', 'unlock', { target: { entity_id: 'lock.front_door' } });
    const first = calls(socket).at(-1);
    expect(first).not.toHaveProperty('pin');
    answer(socket, first.id, {
      success: false, error: 'This action requires a PIN', code: 'pin_required',
    });

    // Five seconds, not vitest's one: the prompt is a few promise hops away,
    // and a jsdom worker starved by a parallel run missed one second (2026-10-29).
    await vi.waitFor(() => expect(document.querySelector('.hd-confirm__pin')).not.toBeNull(), { timeout: 5000 });
    document.querySelector('.hd-confirm__pin').value = '2468';
    document.querySelector('.hd-confirm .hd-btn--primary').click();

    await vi.waitFor(() => expect(calls(socket)).toHaveLength(2), { timeout: 5000 });
    const second = calls(socket).at(-1);
    expect(second).toMatchObject({
      domain: 'lock', service: 'unlock', target: { entity_id: 'lock.front_door' },
      pin: '2468', require_pin: true,
    });
    answer(socket, second.id, { success: true });
    await expect(promise).resolves.toMatchObject({ success: true });
  });
});

describe('an offline panel says since when, and stops looking live', () => {
  afterEach(() => {
    vi.useRealTimers();
    delete document.documentElement.dataset.stale;
  });

  it('names the time it lost the server, and dims the board after two minutes', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 9, 27, 14, 4));
    seedCache();
    bootRuntime({ mountPoint, dashboardId: 'bedroom' });
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify({ type: 'hello', dashboard: DASHBOARD, profile: PROFILE, ha_connected: true }) });
    const status = mountPoint.querySelector('.hd-status') ?? document.querySelector('.hd-status');
    expect(status.hidden).toBe(true);

    socket.readyState = 3;
    socket.onclose?.();
    expect(status.hidden, 'not for a blip').toBe(true);
    vi.advanceTimersByTime(5 * 1000 + 10);
    expect(status.hidden, 'a quiet word at five seconds').toBe(false);
    expect(status.dataset.level).toBe('quiet');
    vi.advanceTimersByTime(10 * 1000);
    expect(status.hidden).toBe(false);
    expect(status.textContent).toMatch(/2:04/);
    expect(document.documentElement.dataset.stale, 'not straight away').toBeUndefined();

    vi.advanceTimersByTime(2 * 60 * 1000 + 10);
    expect(document.documentElement.dataset.stale).toBe('true');

    const next = sockets.at(-1);
    next.readyState = 1;
    next.onopen?.();
    expect(document.documentElement.dataset.stale, 'live again the moment the socket is').toBeUndefined();
    expect(status.hidden).toBe(true);
  });
});

describe('a shell older than the server', () => {
  const deliver = (payload) => {
    const socket = sockets.at(-1);
    socket.readyState = 1;
    socket.onopen?.();
    socket.onmessage?.({ data: JSON.stringify(payload) });
  };

  it('a page on a kept shell reloads at its first hello; a current one does not', () => {
    const old = bootRuntime({ mountPoint, dashboardId: 'bedroom', build: 'old-build' });
    const schedule = vi.spyOn(old.reloader, 'schedule');
    deliver({ type: 'hello', dashboard: DASHBOARD, profile: PROFILE, ha_connected: true, build: 'new-build' });
    expect(schedule).toHaveBeenCalledWith('bundle', expect.anything());
    schedule.mockRestore();

    const current = bootRuntime({ mountPoint, dashboardId: 'bedroom', build: 'new-build' });
    const again = vi.spyOn(current.reloader, 'schedule');
    deliver({ type: 'hello', dashboard: DASHBOARD, profile: PROFILE, ha_connected: true, build: 'new-build' });
    expect(again).not.toHaveBeenCalledWith('bundle', expect.anything());
  });

  it('a reload a person asked for says so to the reloader; an unmarked one does not', () => {
    const rt = bootRuntime({ mountPoint, dashboardId: 'bedroom', build: 'b' });
    const schedule = vi.spyOn(rt.reloader, 'schedule').mockReturnValue(true);
    deliver({ type: 'reload', by: 'person' });
    expect(schedule).toHaveBeenLastCalledWith('directive', { by: 'person' });
    deliver({ type: 'reload' });
    expect(schedule).toHaveBeenLastCalledWith('directive', undefined);
  });
});
