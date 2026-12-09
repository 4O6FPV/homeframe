/**
 * Home's list: what counts as needing attention, and in what order.
 */

import { afterEach, describe, expect, it } from 'vitest';

import type { Integration, StatusScreen } from '../api';
import { concerns, type HouseState } from './Home';

const NOW = Date.UTC(2026, 9, 29, 15, 0, 0);
const BASE: HouseState = { haConnected: true, screens: [], alerts: [], checkin: null };

/** A screen as /api/status serves it (backend core/screen_status.py decides the verdict). */
function screen(over: Partial<StatusScreen> & { state: StatusScreen['status']['state'] }): StatusScreen {
  const { state, ...rest } = over;
  const words = { working: 'Working', asleep: 'Asleep', offline: 'Offline', attention: 'Needs attention', setup: 'Setting up' };
  const tones = { working: 'ok', asleep: 'idle', offline: 'alert', attention: 'alert', setup: 'idle' } as const;
  return {
    id: 'office', source: 'tv', kind: 'tv', name: 'Office TV', room_id: 'office', href: '#/screens/tv/office',
    status: { state, word: words[state], tone: tones[state], detail: 'It may be switched off at the wall, or off the network.', seen: null },
    ...rest,
  };
}
const TV = screen({ state: 'offline' });

describe('what needs attention', () => {
  it('is nothing when everything is fine', () => {
    expect(concerns(BASE, NOW)).toEqual([]);
  });

  it('puts Home Assistant being down first, linked to where it is fixed', () => {
    const list = concerns({
      ...BASE,
      haConnected: false,
      screens: [TV],
      alerts: [{ rule_id: 'r', entity_id: 'lock.front', text: 'Front door unlocked', severity: 'warning', seconds: 60 }],
    }, NOW);
    expect(list.map((c) => c.title)).toEqual([
      // An offline screen is broken now (alert); the warning-level alert ranks after it.
      'Home Assistant is not connected', 'Office TV isn’t responding', 'Front door unlocked',
    ]);
    expect(list[0]!.href).toBe('#/settings');
    expect(list[1]!.detail).toBe('It may be switched off at the wall, or off the network.');
    expect(list[1]!.href).toBe('#/screens/tv/office');
  });

  it('says who raised an alert: one of its rules, or Home Assistant', () => {
    const list = concerns({
      ...BASE,
      alerts: [
        { rule_id: 'r', entity_id: 'lock.front', text: 'Front door unlocked', severity: 'warning', seconds: 60 },
        { rule_id: 'house:washer_done', entity_id: '', text: 'The washer is done', severity: 'warning', seconds: 5 },
      ],
    }, NOW);
    expect(list.map((c) => c.detail)).toEqual(['Raised by an alert rule.', 'Raised by Home Assistant.']);
  });

  it('asks a fresh install to connect Home Assistant rather than calling it down', () => {
    const list = concerns({ ...BASE, haConnected: false, haConfigured: false }, NOW);
    expect(list.map((c) => [c.title, c.href])).toEqual([['Connect Home Assistant', '#/settings']]);
  });

  it('calls a screen still being set up a to-do, not a fault, and ranks it last', () => {
    const garage = screen({ id: 'garage', name: 'Garage TV', state: 'setup' });
    const list = concerns({ ...BASE, screens: [garage, TV] }, NOW);
    expect(list.map((c) => [c.title, c.tone])).toEqual([
      ['Office TV isn’t responding', 'alert'], ['Finish setting up Garage TV', 'idle'],
    ]);
  });

  it('never lists a working or sleeping screen, whatever kind it is', () => {
    const browser = screen({ id: 'hall', source: 'panel', kind: 'browser', name: 'Hall screen', state: 'working' });
    const asleep = screen({ id: 'bed', source: 'panel', kind: 'tablet', name: 'Bedside tablet', state: 'asleep' });
    expect(concerns({ ...BASE, screens: [browser, asleep] }, NOW)).toEqual([]);
  });

  it("sums up today's check-in in one row, and ignores yesterday's", () => {
    // No `today` from the server (an older one): the browser's local day of NOW,
    // which is 2026-10-30 east of UTC+9.
    const day = (ms: number) => new Date(ms).toLocaleDateString('en-CA');
    const today = { day: day(NOW), at: 0, problems: ['Bedroom: the morning screen didn\'t show', 'Office: offline', 'Desk: offline'] };
    const [row, ...rest] = concerns({ ...BASE, checkin: today }, NOW);
    expect(rest).toEqual([]);
    expect(row!.title).toBe("This morning's TV check-in found 3 problems");
    expect(row!.detail).toBe("Bedroom: the morning screen didn't show; Office: offline; and 1 more.");
    expect(row!.href).toBe('#/screens/health');
    expect(concerns({ ...BASE, checkin: { ...today, day: day(NOW - 86_400_000) } }, NOW)).toEqual([]);
  });

  describe('opened from a browser a day ahead of the house', () => {
    const zone = process.env.TZ;
    afterEach(() => {
      if (zone === undefined) delete process.env.TZ;
      else process.env.TZ = zone;
    });

    it("goes by the house's today, not the browser's date", () => {
      // NOW is 15:00 UTC on the 29th: 05:00 on the 30th in Kiritimati (UTC+14),
      // still the 29th at a house in the Americas, whose check-in says the 29th.
      process.env.TZ = 'Pacific/Kiritimati';
      expect(new Date(NOW).toLocaleDateString('en-CA'), 'the zone took').toBe('2026-10-30');
      const checkin = { day: '2026-10-29', at: 0, problems: ['Office: offline'] };
      const house = { ...BASE, today: '2026-10-29' };
      expect(concerns({ ...house, checkin }, NOW).map((c) => c.title)).toEqual(["This morning's TV check-in found a problem"]);
      // The browser's date is the house's tomorrow: a check-in named that is not this morning's.
      expect(concerns({ ...house, checkin: { ...checkin, day: '2026-10-30' } }, NOW)).toEqual([]);
    });
  });

  it('names a screen that needs attention after itself', () => {
    const kitchen = screen({ id: 'k', source: 'panel', kind: 'wall', name: 'Kitchen screen', href: '#/screens/k', state: 'attention' });
    const [row] = concerns({ ...BASE, screens: [kitchen] }, NOW);
    expect([row!.title, row!.href, row!.tone]).toEqual(['Kitchen screen needs attention', '#/screens/k', 'alert']);
  });

  it('mentions the guided setup lightly: one to-do row, never a problem', () => {
    const empty = { steps: {}, started_at: null, updated_at: null, finished_at: null } as const;
    // Never started: an install from before the guide, which says nothing.
    expect(concerns({ ...BASE, setup: { ...empty, current_step: 'welcome' } }, NOW)).toEqual([]);

    const stopped = concerns({ ...BASE, setup: { ...empty, current_step: 'immich', started_at: 'x' } }, NOW);
    expect(stopped.map((c) => [c.tone, c.title, c.href])).toEqual([['idle', 'Finish setting up', '#/settings/guide']]);
    expect(stopped[0]!.detail).toMatch(/stopped at Immich/);

    const skipped = concerns({
      ...BASE,
      setup: {
        ...empty, current_step: 'done', started_at: 'x', finished_at: 'y',
        steps: { mealie: { state: 'skipped', at: 'x' }, frigate: { state: 'skipped', at: 'x' }, ha: { state: 'done', at: 'x' } },
      },
    }, NOW);
    expect(skipped.map((c) => c.title)).toEqual(['2 optional steps skipped during setup']);
    expect(skipped[0]!.detail).toBe('Frigate, Mealie. Set them up whenever you like.');

    const finished = { ...empty, current_step: 'done' as const, started_at: 'x', finished_at: 'y' };
    expect(concerns({ ...BASE, setup: finished }, NOW)).toEqual([]);
  });

  it('says which port the server used when another app held its own (#79)', () => {
    expect(concerns({ ...BASE, ports: [] }, NOW)).toEqual([]);
    const list = concerns({
      ...BASE,
      ports: [{
        listener: 'web', wanted: 8095, port: 8541,
        title: 'Port 8095 was in use, so screens use 8541', detail: 'Another app has port 8095.',
      }],
    }, NOW);
    expect(list.map((c) => [c.tone, c.title, c.href])).toEqual([
      ['warn', 'Port 8095 was in use, so screens use 8541', undefined],
    ]);
  });

  describe('a service that is not working (#156)', () => {
    /** One entry of /api/integrations (backend api/integrations.py `entry`). */
    const service = (over: Partial<Integration>): Integration => ({
      id: 'x', name: 'X', credential: 'api_key', fix: '#/settings', help: '', live: true,
      set_up: true, state: 'ok', since: null, checked_at: null, problem: null, host: '',
      version: '', compat: { status: 'unknown', oldest: null, newest: null },
      failing: 0, total: 0, powers: [], screens: 0, ...over,
    });
    const immich = service({ id: 'immich', name: 'Immich', state: 'problem', problem: { code: 'refused' }, screens: 3 });
    const mealie = service({ id: 'mealie', name: 'Mealie', state: 'problem', problem: { code: 'no_answer' } });
    const ha = service({
      id: 'home_assistant', name: 'Home Assistant', credential: 'token', state: 'problem',
      problem: { code: 'no_answer' }, screens: 2,
    });

    it('is a problem when screens rely on it, a check when none does, linked to Integrations', () => {
      const list = concerns({ ...BASE, integrations: [mealie, immich] }, NOW);
      expect(list.map((c) => [c.tone, c.title, c.detail, c.href])).toEqual([
        ['alert', 'Immich rejected the API key', '3 screens rely on it.', '#/settings/services'],
        ['warn', "Mealie didn't answer", 'No screen relies on it right now.', '#/settings/services'],
      ]);
      // What the heading counts: neither is a to-do.
      expect(list.filter((c) => c.tone !== 'idle')).toHaveLength(2);
    });

    it('leaves out what works, what was not checked yet and what is not set up', () => {
      const quiet = [
        service({ id: 'plex', state: 'ok', screens: 2 }),
        service({ id: 'frigate', state: 'unknown', screens: 1 }),
        service({ id: 'seerr', state: 'off', set_up: false }),
      ];
      expect(concerns({ ...BASE, integrations: quiet }, NOW)).toEqual([]);
    });

    it('does not say Home Assistant is down twice', () => {
      const down = concerns({ ...BASE, haConnected: false, integrations: [ha] }, NOW);
      expect(down.map((c) => c.key)).toEqual(['ha']);
      // Connected as far as the screens know, yet its check failed: that is said once too.
      const failing = concerns({ ...BASE, integrations: [ha] }, NOW);
      expect(failing.map((c) => [c.key, c.title])).toEqual([
        ['integration-home_assistant', "Home Assistant didn't answer"],
      ]);
    });
  });
});
