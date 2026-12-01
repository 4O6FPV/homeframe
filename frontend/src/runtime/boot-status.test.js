import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ConnectionState } from '../core/connection.js';
import { wireStatus } from './boot-status.js';

function fakeConnection() {
  const handlers = [];
  const auth = [];
  return {
    lastMessageAt: null,
    on: (name, fn) => { if (name === 'status') handlers.push(fn); if (name === 'auth') auth.push(fn); },
    emit: (state) => handlers.forEach((fn) => fn({ state, haConnected: true })),
    refuse: () => auth.forEach((fn) => fn({ status: 401 })),
  };
}

describe('the connection pill', () => {
  let status;
  let connection;
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-02T14:04:00'));
    status = document.createElement('div');
    status.hidden = true;
    connection = fakeConnection();
    wireStatus({ connection, status });
  });
  afterEach(() => {
    vi.useRealTimers();
    delete document.documentElement.dataset.stale;
  });

  it('stays hidden through a blip the socket recovers from', () => {
    connection.emit(ConnectionState.CONNECTING);
    vi.advanceTimersByTime(4000);
    expect(status.hidden).toBe(true);
    connection.emit(ConnectionState.CONNECTED);
    vi.advanceTimersByTime(30_000);
    expect(status.hidden).toBe(true);
    expect(status.textContent).toBe('');
  });

  it('says a quiet "Reconnecting…" after five seconds (ERR-4), and nothing before', () => {
    connection.emit(ConnectionState.CONNECTING);
    vi.advanceTimersByTime(4_900);
    expect(status.hidden).toBe(true);
    vi.advanceTimersByTime(200);
    expect(status.hidden).toBe(false);
    expect(status.dataset.level).toBe('quiet');
    expect(status.textContent).toBe('Reconnecting…');
    connection.emit(ConnectionState.CONNECTED);
    expect(status.hidden).toBe(true);
    expect(status.dataset.level).toBeUndefined();
  });

  it('shows the full notice after fifteen seconds of silence, saying since when', () => {
    connection.emit(ConnectionState.CONNECTING);
    vi.advanceTimersByTime(14_000);
    expect(status.dataset.level).toBe('quiet');
    vi.advanceTimersByTime(1_500);
    expect(status.hidden).toBe(false);
    expect(status.dataset.level).toBe('full');
    expect(status.textContent).toMatch(/^Reconnecting… · as of /);
  });

  it('a clock that goes back mid-outage still says "Reconnecting…" within five seconds', () => {
    connection.emit(ConnectionState.CONNECTING);
    vi.advanceTimersByTime(1_000);
    // NTP corrects the device clock back an hour while the socket is down.
    vi.setSystemTime(new Date('2026-11-02T13:04:01'));
    connection.emit(ConnectionState.DISCONNECTED);
    vi.advanceTimersByTime(5_100);
    expect(status.hidden).toBe(false);
    expect(status.textContent).toBe('Reconnecting…');
  });

  it('says one thing while it retries, whatever the socket is doing between tries', () => {
    connection.emit(ConnectionState.DISCONNECTED);
    vi.advanceTimersByTime(16_000);
    const seen = new Set();
    for (let i = 0; i < 10; i += 1) {
      connection.emit(i % 2 ? ConnectionState.DISCONNECTED : ConnectionState.CONNECTING);
      seen.add(status.textContent);
      vi.advanceTimersByTime(3_500);
    }
    expect([...seen]).toHaveLength(1);
    expect([...seen][0]).toMatch(/^Reconnecting… · as of /);
    // Past two minutes, dimmed as stale, it says how long it has been.
    vi.advanceTimersByTime(90_000);
    expect(status.textContent).toMatch(/^Offline since .* — showing last known state$/);
  });

  it('back on screen after ten minutes in the pocket: nothing painted while away is left up (WK-2)', () => {
    let visibility = 'visible';
    const spy = vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
    try {
      connection.lastMessageAt = Date.now();
      visibility = 'hidden';
      document.dispatchEvent(new Event('visibilitychange'));
      connection.emit(ConnectionState.DISCONNECTED);
      // The pocket: the timers run as the phone wakes, before it is shown.
      vi.advanceTimersByTime(10 * 60_000);
      expect(status.textContent).toMatch(/^Offline since/);
      expect(document.documentElement.dataset.stale).toBe('true');
      // Shown: the connection's own listener says since when it is visible.
      visibility = 'visible';
      connection.visibleSince = Date.now();
      document.dispatchEvent(new Event('visibilitychange'));
      expect(status.hidden).toBe(true);
      expect(status.textContent).toBe('');
      expect(document.documentElement.dataset.stale).toBeUndefined();
      // Still silent five seconds on: the quiet notice, as for any outage.
      vi.advanceTimersByTime(5_100);
      expect(status.hidden).toBe(false);
      expect(status.textContent).toBe('Reconnecting…');
      vi.advanceTimersByTime(120_000);
      expect(document.documentElement.dataset.stale).toBe('true');
    } finally {
      spy.mockRestore();
    }
  });

  it('a cold boot\'s "Showing last known state…" stays until the socket answers', () => {
    status.hidden = false;
    status.textContent = 'Showing last known state…';
    connection.emit(ConnectionState.CONNECTING);
    vi.advanceTimersByTime(1000);
    expect(status.textContent).toBe('Showing last known state…');
    expect(status.hidden).toBe(false);
  });

  it('still dims the board after two minutes, and clears it all on reconnect', () => {
    connection.emit(ConnectionState.DISCONNECTED);
    vi.advanceTimersByTime(121_000);
    expect(document.documentElement.dataset.stale).toBe('true');
    connection.emit(ConnectionState.CONNECTED);
    expect(document.documentElement.dataset.stale).toBeUndefined();
    expect(status.hidden).toBe(true);
  });
});

describe('a screen whose sign-in was refused', () => {
  afterEach(() => vi.useRealTimers());

  it('says so instead of "Reconnecting…" for ever, and clears when it is let back in', () => {
    vi.useFakeTimers();
    const status = document.createElement('div');
    status.hidden = true;
    const connection = fakeConnection();
    wireStatus({ connection, status, panelId: 'desk' });
    connection.emit(ConnectionState.DISCONNECTED);
    connection.refuse();
    expect(status.hidden).toBe(false);
    expect(status.textContent).toMatch(/signed out/);
    connection.emit(ConnectionState.CONNECTING);
    expect(status.textContent).toMatch(/signed out/);
    connection.emit(ConnectionState.CONNECTED);
    expect(status.hidden).toBe(true);
  });

  it('a person\'s browser is not told that: it reloads into the sign-in', () => {
    vi.useFakeTimers();
    const status = document.createElement('div');
    status.hidden = true;
    const connection = fakeConnection();
    wireStatus({ connection, status });
    connection.emit(ConnectionState.DISCONNECTED);
    connection.refuse();
    expect(status.textContent).not.toMatch(/signed out/);
  });
});

describe('Home Assistant, as the server says it', () => {
  it('a boot or a lost socket never says the house is unreachable; a connected socket says what it heard', async () => {
    const { _resetHealth, haConnected, onHaConnected } = await import('../core/health.js');
    _resetHealth();
    const seen = [];
    const off = onHaConnected((v) => seen.push(v));
    const handlers = [];
    const connection = { lastMessageAt: null, on: (n, fn) => { if (n === 'status') handlers.push(fn); } };
    const status = document.createElement('div');
    wireStatus({ connection, status });
    const emit = (state, ha) => handlers.forEach((fn) => fn({ state, haConnected: ha }));
    emit(ConnectionState.CONNECTING, null); // cold boot: nothing known
    emit(ConnectionState.DISCONNECTED, false); // our own outage, a stale value
    expect(haConnected()).toBe(true);
    expect(seen).toEqual([]);
    emit(ConnectionState.CONNECTED, false); // the hello says the house is down
    expect(haConnected()).toBe(false);
    emit(ConnectionState.CONNECTING, true); // a Wi-Fi blip with an old value
    expect(haConnected()).toBe(false);
    off();
    _resetHealth();
  });
});

describe('the pill after a phone comes back', () => {
  it('counts the silence from when the board could be seen, and says since when it was last heard', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-02T14:04:00'));
    const handlers = [];
    const connection = { lastMessageAt: Date.now() - 10 * 60_000, visibleSince: Date.now(),
      on: (n, fn) => { if (n === 'status') handlers.push(fn); } };
    const status = document.createElement('div');
    status.hidden = true;
    wireStatus({ connection, status });
    handlers.forEach((fn) => fn({ state: ConnectionState.CONNECTING, haConnected: null }));
    expect(status.hidden).toBe(true);
    expect(document.documentElement.dataset.stale).toBeUndefined();
    vi.advanceTimersByTime(15_500);
    expect(status.textContent).toMatch(/1:54/);
    vi.useRealTimers();
    delete document.documentElement.dataset.stale;
  });
});

describe('the house not answering, said on every board', () => {
  it('after 20 s of Home Assistant down the pill says so, quietly, and goes when it is back', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-02T14:04:00'));
    const { _resetHealth, setHaConnected } = await import('../core/health.js');
    _resetHealth();
    const handlers = [];
    const connection = { lastMessageAt: Date.now(), on: (n, fn) => { if (n === 'status') handlers.push(fn); } };
    const status = document.createElement('div');
    status.hidden = true;
    wireStatus({ connection, status });
    handlers.forEach((fn) => fn({ state: ConnectionState.CONNECTED, haConnected: true }));
    expect(status.hidden).toBe(true);
    setHaConnected(false);
    vi.advanceTimersByTime(19_000);
    expect(status.hidden).toBe(true); // a restart of Home Assistant passes unsaid
    vi.advanceTimersByTime(2_000);
    expect(status.hidden).toBe(false);
    expect(status.textContent).toMatch(/Home Assistant isn't answering · as of 2:04/);
    setHaConnected(true);
    expect(status.hidden).toBe(true);
    _resetHealth();
    vi.useRealTimers();
  });
});
