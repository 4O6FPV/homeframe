/**
 * What a panel does when its own runtime will not start.
 *
 * There was no answer to this, and the cost was the whole house: a boot-time
 * `ReferenceError` left all three panels as empty shells — a backdrop, a hidden
 * dock, no board — and nothing retried, nothing was on screen to explain it, and
 * the server kept reporting them healthy, because the agent's heartbeat only ever
 * knew whether the *machine* was up.
 *
 * Two things have to be true. A person looking at the panel can tell it is broken
 * rather than empty. And the panel recovers by itself when the next deploy fixes
 * the bundle, because "someone notices and reloads three browsers" is not a
 * recovery plan for a screen on a wall.
 *
 * `main.js` runs its work at module scope, so each case re-imports it with the
 * module registry reset — which is also what makes the two failure paths
 * (registration and boot) separately reachable.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const boot = vi.hoisted(() => vi.fn());
const register = vi.hoisted(() => vi.fn());

vi.mock('../src/runtime/index.js', () => ({
  bootRuntime: boot,
  registerBuiltinWidgets: register,
}));

let mountPoint;
let reload;
let errors;

/** Run `main.js` fresh, as a page load does. */
async function load() {
  vi.resetModules();
  await import('./main.js');
}

beforeEach(() => {
  vi.useFakeTimers();
  boot.mockReset();
  register.mockReset();

  mountPoint = document.createElement('div');
  mountPoint.id = 'hd-root';
  document.body.appendChild(mountPoint);

  window.history.replaceState({}, '', '/dashboards/kitchen');
  window.sessionStorage.clear();

  // `location.reload` is not writable in jsdom, so it is replaced wholesale.
  reload = vi.fn();
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...window.location, pathname: '/dashboards/kitchen', search: '', reload },
  });

  errors = [];
  vi.spyOn(console, 'error').mockImplementation((...args) => errors.push(args));
});

afterEach(() => {
  mountPoint.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('a panel whose runtime throws on boot', () => {
  beforeEach(() => {
    boot.mockImplementation(() => {
      throw new Error("Cannot access 'theme' before initialization");
    });
  });

  it('says so on the screen, instead of looking like an empty board', async () => {
    await load();
    const shown = mountPoint.querySelector('.hd-bootfail');
    expect(shown).not.toBeNull();
    expect(shown.textContent).toContain('could not start');
    // An alert, so the failure is announced rather than sitting there silently
    // for anything reading the page aloud.
    expect(shown.getAttribute('role')).toBe('alert');
  });

  it('keeps the detail out of the room and in the log', async () => {
    await load();
    // What is on the wall is a sentence; what a person debugging needs is the
    // error, and those are different audiences.
    expect(errors).toHaveLength(1);
    expect(String(errors[0])).toContain('theme');
  });

  it('reloads itself, so the next good deploy fixes it unattended', async () => {
    await load();
    expect(reload).not.toHaveBeenCalled();
    vi.advanceTimersByTime(5_000);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('backs off rather than spinning on a bundle that stays broken', async () => {
    // A Pi reloading every five seconds for an hour is a panel making its own
    // failure worse. The wait grows, and the count survives the reload because it
    // is the reload being counted.
    const waits = [];
    for (let attempt = 0; attempt < 4; attempt += 1) {
      reload.mockClear();
      await load();
      let waited = 0;
      // Find the delay by advancing until the reload fires.
      while (!reload.mock.calls.length && waited < 600_000) {
        vi.advanceTimersByTime(1_000);
        waited += 1_000;
      }
      waits.push(waited);
    }
    expect(waits).toEqual([5_000, 15_000, 60_000, 300_000]);
  });

  it('stops at the longest wait rather than growing without bound', async () => {
    window.sessionStorage.setItem('hadash.boot.attempt', '40');
    await load();
    vi.advanceTimersByTime(300_000);
    expect(reload).toHaveBeenCalledTimes(1);
  });
});

describe('a widget module that throws while registering', () => {
  it('is caught too, having been even quieter than a failed boot', async () => {
    // It ran before `bootRuntime` was called at all, so a duplicate or malformed
    // widget spec took the page down before anything could report it.
    register.mockImplementation(() => {
      throw new Error('Widget type "light" is already registered');
    });
    await load();
    expect(mountPoint.querySelector('.hd-bootfail')).not.toBeNull();
    expect(boot).not.toHaveBeenCalled();
  });
});

describe('a panel that boots cleanly', () => {
  it('shows no failure screen and schedules no reload', async () => {
    boot.mockImplementation(() => {});
    await load();
    expect(mountPoint.querySelector('.hd-bootfail')).toBeNull();
    vi.advanceTimersByTime(600_000);
    expect(reload).not.toHaveBeenCalled();
  });

  it('forgets earlier failures, so one bad deploy does not slow the next boot', async () => {
    // Otherwise a panel that failed four times keeps a five-minute retry forever,
    // and the *next* failure — a different one — waits five minutes to retry.
    window.sessionStorage.setItem('hadash.boot.attempt', '3');
    boot.mockImplementation(() => {});
    await load();
    expect(window.sessionStorage.getItem('hadash.boot.attempt')).toBeNull();
  });
});

describe('the identity in the injected config reaches the runtime', () => {
  /* api/runtime.py writes `panel_id` into the config blob for a device-token
   * load and null for a session — the one marker that keeps live presence
   * switching (#75) off every wall. A blob read and then dropped here would
   * make every kiosk look like a phone, so the pass-through is asserted. */
  const inject = (config) => {
    const blob = document.createElement('script');
    blob.type = 'application/json';
    blob.id = 'hd-config';
    blob.textContent = JSON.stringify(config);
    document.body.appendChild(blob);
    return blob;
  };

  it('a kiosk’s panel_id arrives in bootRuntime as its identity', async () => {
    const blob = inject({ allowed_embed_hosts: [], panel_id: 'kitchen-wall' });
    boot.mockImplementation(() => {});
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ panelId: 'kitchen-wall' }));
    blob.remove();
  });

  it('a session load — panel_id null — boots as a viewer', async () => {
    const blob = inject({ allowed_embed_hosts: [], panel_id: null });
    boot.mockImplementation(() => {});
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ panelId: null }));
    blob.remove();
  });

  it('no blob at all stays a null identity, not an undefined one', async () => {
    boot.mockImplementation(() => {});
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ panelId: null }));
  });
});

describe('the page you were on survives a reload', () => {
  afterEach(() => window.localStorage.clear());

  it('boots on the remembered page when the URL names none', async () => {
    window.localStorage.setItem('hd.page.kitchen', JSON.stringify({ page: 'recipes', at: Date.now() }));
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ dashboardId: 'kitchen', pageId: 'recipes' }));
  });

  it('forgets it after ten minutes', async () => {
    window.localStorage.setItem('hd.page.kitchen', JSON.stringify({ page: 'recipes', at: Date.now() - 11 * 60 * 1000 }));
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ pageId: null }));
  });

  it('a page in the URL wins', async () => {
    window.localStorage.setItem('hd.page.kitchen', JSON.stringify({ page: 'recipes', at: Date.now() }));
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...window.location, pathname: '/dashboards/kitchen', search: '?page=away', reload },
    });
    await load();
    expect(boot).toHaveBeenCalledWith(expect.objectContaining({ pageId: 'away' }));
  });
});
