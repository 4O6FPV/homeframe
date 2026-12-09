/**
 * A screen's readings in its Diagnostics: every rung, named, with unknown as
 * its own state. The verdicts these used to feed are the server's now
 * (backend core/screen_status.py, tests/unit/test_screen_status.py).
 */

import { describe, expect, it } from 'vitest';

import type { FullyHealth, PanelInfo } from '../api';
import { glassRungs, restartRung, rungsFor, since, tabletRungs, touchRung } from './PanelHealth';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';

registerCatalog('en', adminWords);


const NOW = Date.parse('2026-07-29T20:00:00Z');
const ago = (ms: number) => new Date(NOW - ms).toISOString();

/** A panel with nothing wrong with it. */
const healthy = (over: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'kitchen',
  name: 'Kitchen',
  dashboard_id: 'kitchen',
  has_token: true,
  last_seen: ago(4_000),
  screen_connected: true,
  health: { fps: 61, memory_mb: 240, cdp_ok: true, agent_version: '0.1.0' },
  ...over,
});

const tablet = (device: FullyHealth | null, over: Partial<PanelInfo> = {}): PanelInfo => ({
  ...healthy({ kind: 'fully', id: 'livingroomtab', name: 'Living room tablet' }),
  // A tablet fills none of the agent's fields, and never will. The server sends
  // `screen_connected` as null for one — "cannot be answered for this device
  // class" — which the overrides below are free to contradict.
  health: {},
  screen_connected: undefined,
  fully_health: device,
  ...over,
} as PanelInfo & { fully_health: FullyHealth | null });

/** What a tablet that is completely fine reports. */
const wellDevice = (over: Partial<FullyHealth> = {}): FullyHealth => ({
  reported_at: ago(4_000),
  device_name: 'Lenovo Tab M10',
  app_version: '1.57.2',
  battery_level: 68,
  plugged_in: true,
  screen_on: true,
  foreground: true,
  page_ok: true,
  unreachable: null,
  ...over,
});

describe('how long ago', () => {
  it('uses the largest unit that stays honest', () => {
    expect(since(ago(9_000), NOW)).toBe('9s');
    expect(since(ago(4 * 60_000), NOW)).toBe('4m');
    expect(since(ago(3 * 3600_000), NOW)).toBe('3h');
    expect(since(ago(2 * 86_400_000), NOW)).toBe('2d');
  });

  it('is null rather than NaN for a missing or malformed timestamp', () => {
    // The table prints "never" for null. `Date.parse` of nonsense is NaN, and
    // "NaNs ago" is how a status column starts looking like a bug.
    expect(since(null, NOW)).toBeNull();
    expect(since(undefined, NOW)).toBeNull();
    expect(since('the other day', NOW)).toBeNull();
  });
});


describe('a tablet\'s rungs', () => {
  it('reports a rung it was never told about as unknown rather than omitting it', () => {
    // An omitted rung reads as a rung that passed, which is how a display that is
    // never wrong becomes a display nobody checks.
    const rungs = tabletRungs({} as FullyHealth);
    expect(rungs.map((rung) => rung.name)).toEqual(['Device', 'App', 'Battery', 'Screen', 'Page']);
    expect(rungs.every((rung) => rung.level === 'unknown')).toBe(true);
  });

  it('holds no opinion about a page the device did not report', () => {
    const page = tabletRungs(wellDevice({ page_ok: null })).find((rung) => rung.name === 'Page');
    expect(page).toEqual({ name: 'Page', text: 'Page unknown', level: 'unknown' });
  });
});

describe('the glass rungs', () => {
  it('always has all seven, and says unknown for the ones the agent did not answer', () => {
    const rungs = glassRungs(healthy({ health: {} }), NOW);
    expect(rungs.map((rung) => rung.name)).toEqual([
      'Agent', 'Browser', 'CDP', 'Power', 'Painting', 'Face', 'Touch',
    ]);
    expect(rungs.find((rung) => rung.name === 'Touch')).toMatchObject({ text: 'touch unknown', level: 'unknown' });
    // `healthy()` has a fresh stamp and a browser; the rest was never said.
    expect(rungs.find((rung) => rung.name === 'CDP')?.level).toBe('unknown');
    expect(rungs.find((rung) => rung.name === 'Power')?.level).toBe('unknown');
    expect(rungs.find((rung) => rung.name === 'Painting')?.level).toBe('unknown');
    expect(rungs.find((rung) => rung.name === 'Face')?.text).toBe('face unknown');
  });

  it('keeps the agent and the browser apart, which is the kitchen failure in six words', () => {
    // Three days of a heartbeating browser over a dead agent. The merged stamp
    // called that "online"; the split strip says "agent 3d · browser 5s".
    const rungs = glassRungs(
      healthy({ agent_last_seen: ago(3 * 86_400_000), browser_last_seen: ago(5_000) }),
      NOW,
    );
    expect(rungs[0]).toMatchObject({ name: 'Agent', text: 'agent 3d', level: 'danger' });
    expect(rungs[1]).toMatchObject({ name: 'Browser', text: 'browser 5s', level: 'ok' });
  });

  it('calls the browser gone when the server says it is, however fresh its last stamp', () => {
    const rungs = glassRungs(healthy({ screen_connected: false, browser_last_seen: ago(40_000) }), NOW);
    expect(rungs[1]).toMatchObject({ text: 'browser gone 40s', level: 'danger' });
  });

  it('names the failed rung in the strip', () => {
    const rungs = glassRungs(
      healthy({ health: { cdp_ok: false, power_ok: false, page_painting: false, screensaver_shown: 'awake' } }),
      NOW,
    );
    expect(rungs.map((rung) => rung.text).slice(2)).toEqual([
      'CDP down', 'power unverified', 'not painting', 'awake', 'touch unknown',
    ]);
    expect(rungs.find((rung) => rung.name === 'Painting')?.level).toBe('danger');
    expect(rungs.find((rung) => rung.name === 'CDP')?.level).toBe('warn');
  });

  it('says what the touchscreen is doing, in a word or two (#222)', () => {
    const touch = (faults: Array<'stream' | 'off_screen'> | null, over: Partial<PanelInfo> = {}) =>
      touchRung(healthy({ health: { touch_faults: faults }, ...over }));
    expect(touch([])).toEqual({ name: 'Touch', text: 'touch', level: 'ok' });
    expect(touch(null)).toMatchObject({ text: 'touch unknown', level: 'unknown' });
    expect(touch(['stream'])).toMatchObject({ text: 'phantom touches', level: 'warn' });
    expect(touch(['off_screen'])).toMatchObject({ text: 'touches off screen', level: 'warn' });
    expect(touch(['off_screen', 'stream'])).toMatchObject({ text: 'phantom touches, off screen', level: 'warn' });
    // Set to ignore touch: said, and no longer a warning.
    expect(touch(['stream'], { ignore_touch: true })).toMatchObject({ text: 'touch ignored', level: 'ok' });
    // A tablet's app does not judge its touchscreen: no rung.
    expect(glassRungs(healthy({ platform: 'android' }), NOW).map((rung) => rung.name)).not.toContain('Touch');
  });

  it('says touch is off when the Pi keeps a faulty touchscreen from the kiosk (#189)', () => {
    const touch = (health: PanelInfo['health'], over: Partial<PanelInfo> = {}) => touchRung(healthy({ health, ...over }));
    expect(touch({ touch_faults: ['stream'], touch_blocked: ['stream'] }))
      .toMatchObject({ text: 'touch off, faulty touchscreen', level: 'warn' });
    expect(touch({ touch_blocked: ['off_screen'] })).toMatchObject({ text: 'touch off, faulty touchscreen', level: 'warn' });
    expect(touch({ touch_blocked: ['crash_loop'] })).toMatchObject({ text: 'touch off, screen kept stopping', level: 'warn' });
    // Let through, or off because the person said so: the reading is as before.
    expect(touch({ touch_faults: [], touch_blocked: [] })).toMatchObject({ text: 'touch', level: 'ok' });
    expect(touch({ touch_faults: [], touch_blocked: ['asked'] }, { ignore_touch: true }))
      .toMatchObject({ text: 'touch ignored', level: 'ok' });
  });

  it('is the tablet\'s own rungs for a tablet, and nothing for one that has not reported', () => {
    expect(rungsFor(tablet(wellDevice()), NOW).map((rung) => rung.name)).toEqual([
      'Device', 'App', 'Battery', 'Screen', 'Page',
    ]);
    expect(rungsFor(tablet(null), NOW)).toEqual([]);
  });
});

describe('the restarts rung', () => {
  it('is absent for a screen that never restarted itself, or cannot say', () => {
    expect(restartRung(null, null, NOW)).toBeNull();
    expect(restartRung({ kiosk: 0 }, null, NOW)).toBeNull();
    expect(glassRungs(healthy(), NOW).map((rung) => rung.name)).not.toContain('Restarts');
  });

  it('names each kind it counted and the last one, warning when it was recent', () => {
    const rung = restartRung(
      { kiosk: 3, app: 1 },
      { kind: 'frozen', reason: 'the page stopped', at: (NOW - 3600_000) / 1000 },
      NOW,
    );
    expect(rung?.text).toMatch(/^restarts: browser 3 · app 1 · last: frozen page, /);
    expect(rung?.level).toBe('warn');
    const old = restartRung({ reboot: 2 }, { kind: 'reboot', reason: '', at: (NOW - 3 * 86_400_000) / 1000 }, NOW);
    expect(old?.text).toMatch(/^restarts: reboot 2 · last: reboot, /);
    expect(old?.level).toBe('ok');
  });

  it('leaves out the restarts somebody asked for (#213)', () => {
    const recent = { kind: 'app', reason: 'after updated', at: (NOW - 3600_000) / 1000 };
    // Every one of them an update or a Restart: nothing to show.
    expect(restartRung({ app: 4 }, recent, NOW, { app: 4 }, true)).toBeNull();
    // Some its own: only those are counted, and an asked-for last one is no warning.
    const rung = restartRung({ app: 4, kiosk: 1 }, recent, NOW, { app: 3 }, true);
    expect(rung).toEqual({ name: 'Restarts', text: 'restarts: browser 1 · app 1', level: 'ok' });
  });

  it('joins the glass strip when the agent reports totals', () => {
    const rungs = glassRungs(healthy({ health: { restarts: { wifi: 2 } } }), NOW);
    expect(rungs.at(-1)).toEqual({ name: 'Restarts', text: 'restarts: Wi-Fi 2', level: 'ok' });
  });
});
