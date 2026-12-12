/**
 * Device health in words (deviceHealth.ts, #123): trouble first, the summary
 * line, each fact in plain words, nothing for a fact the device did not
 * report, and Diagnose's checks with their fixes.
 */

import { describe, expect, it } from 'vitest';

import type { HealthCheck, HealthVitals, ScreenHealth } from '../api';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import {
  batteryWords, checkFix, checkSentence, duration, errorWords, filterScreens, seenWords, sortScreens, storageAmount,
  summaryLine, tempWords, versionWords, wifiQuality, wifiWords,
} from './deviceHealth';

registerCatalog('en', adminWords);

const VITALS: HealthVitals = {
  wifi_rssi_dbm: null, network: null, battery: null, charging: null, plugged: null, battery_health: null,
  temp_c: null, temp_source: null, storage_free_mb: null, uptime_s: null, memory_mb: null,
};

function screenOf(over: Partial<ScreenHealth> & { state?: ScreenHealth['status']['state'] }): ScreenHealth {
  const { state = 'working', ...rest } = over;
  return {
    id: 'hall', source: 'panel', kind: 'tablet', name: 'Hallway tablet', room_id: null, href: '#/screens/panel/hall',
    status: { state, word: state, tone: state === 'offline' ? 'alert' : 'ok', detail: '', seen: null },
    trouble: state === 'offline' ? 14 : state === 'attention' ? 11 : 0,
    last_seen: null, seen_ago_s: 10, board: null, showing: null, render_errors: null, drawing: true,
    software: { label: 'app', version: '0.19.0', latest: '0.19.0', behind: false, via_play: false, update: null, updated_at: null },
    vitals: VITALS, safe_mode: false, last_error: null, restarts: null,
    actions: { refresh: true, restart: true, update: false },
    ...rest,
  };
}

describe('the fleet', () => {
  const list = [
    screenOf({ id: 'a', name: 'Attic' }),
    screenOf({ id: 'b', name: 'Bedroom', state: 'attention' }),
    screenOf({ id: 'c', name: 'Cellar', state: 'offline', seen_ago_s: 3600 }),
    screenOf({ id: 'd', name: 'Den', state: 'setup', trouble: 1 }),
  ];

  it('puts trouble first, then names', () => {
    expect(sortScreens(list, 'trouble').map((s) => s.name)).toEqual(['Cellar', 'Bedroom', 'Den', 'Attic']);
    expect(sortScreens(list, 'name').map((s) => s.name)).toEqual(['Attic', 'Bedroom', 'Cellar', 'Den']);
    expect(sortScreens(list, 'seen')[0]?.name).toBe('Cellar');
  });

  it('filters to what needs attention, or what works', () => {
    expect(filterScreens(list, 'trouble').map((s) => s.name)).toEqual(['Bedroom', 'Cellar']);
    expect(filterScreens(list, 'fine').map((s) => s.name)).toEqual(['Attic']);
    expect(filterScreens(list, 'all')).toHaveLength(4);
  });

  it('says the summary in one line, with setup apart', () => {
    expect(summaryLine(list)).toEqual({ line: '3 screens, 2 need attention.', setup: '1 more is still being set up.' });
    expect(summaryLine([screenOf({})]).line).toBe('1 screen, all working.');
    const eight = Array.from({ length: 8 }, (_, i) => screenOf({ id: `s${i}`, state: i === 0 ? 'offline' : 'working' }));
    expect(summaryLine(eight)).toEqual({ line: '8 screens, 1 needs attention.', setup: null });
  });
});

describe('the facts in words', () => {
  it('says how long, and how long ago', () => {
    expect(duration(18 * 60)).toBe('18 minutes');
    expect(duration(3 * 3600)).toBe('3 hours');
    expect(duration(5 * 86400)).toBe('5 days');
    expect(seenWords({ seen_ago_s: 20 })).toBe('Seconds ago');
    expect(seenWords({ seen_ago_s: 18 * 60 })).toBe('18 minutes ago');
    expect(seenWords({ seen_ago_s: null })).toBe('Never');
  });

  it('says Wi-Fi as a quality with its signal, and a cable as wired', () => {
    expect(wifiQuality(-50)).toBe('excellent');
    expect(wifiQuality(-80)).toBe('weak');
    expect(wifiWords({ ...VITALS, wifi_rssi_dbm: -62, network: 'wifi' })).toBe('Good (-62 dBm)');
    expect(wifiWords({ ...VITALS, network: 'ethernet' })).toBe('Wired');
    expect(wifiWords(VITALS)).toBeNull();
  });

  it('says the battery with whether it is charging', () => {
    expect(batteryWords({ ...VITALS, battery: 80, plugged: true, charging: false })).toBe('80%, on its charger');
    expect(batteryWords({ ...VITALS, battery: 12, plugged: false })).toBe('12%, not plugged in');
    expect(batteryWords(VITALS)).toBeNull();
  });

  it('says whose temperature it is', () => {
    expect(tempWords({ ...VITALS, temp_c: 52.4, temp_source: 'cpu' })).toMatch(/\(processor\)$/);
    expect(tempWords({ ...VITALS, temp_c: 30, temp_source: 'battery' })).toMatch(/\(battery\)$/);
    expect(tempWords(VITALS)).toBeNull();
  });

  it('says storage in MB, then GB', () => {
    expect(storageAmount(812.4)).toBe('812 MB');
    expect(storageAmount(1536)).toBe('1.5 GB');
    expect(storageAmount(21_250)).toBe('21 GB');
  });

  it('says the version and whether an update waits', () => {
    const software = screenOf({}).software;
    expect(versionWords(software)).toBe('0.19.0, up to date');
    expect(versionWords({ ...software, behind: true, latest: '0.20.0' })).toBe('0.19.0, 0.20.0 available');
    expect(versionWords({ ...software, behind: true, via_play: true })).toBe('0.19.0, kept up to date by Google Play');
    expect(versionWords({ ...software, version: null })).toBeNull();
  });

  it('names the last problem, and an unknown kind as itself', () => {
    expect(errorWords({ at: '', kind: 'disk_full', text: '' })).toBe('Storage full');
    expect(errorWords({ at: '', kind: 'something_new', text: '' })).toBe('something_new');
    expect(errorWords(null)).toBeNull();
  });
});

describe("Diagnose's checks", () => {
  const silent: HealthCheck = { id: 'reachable', result: 'fail', reason: 'silent_tablet', params: { minutes: 18 } };

  it('says what it found, with the name and how long', () => {
    expect(checkSentence(silent, 'The hallway tablet')).toBe(
      'The hallway tablet hasn’t checked in for 18 minutes. It may have lost Wi-Fi or power.',
    );
    expect(checkFix(silent, 'The hallway tablet')).toMatch(/^Check that it’s plugged in and on Wi-Fi/);
  });

  it('puts storage and temperature in words', () => {
    expect(checkSentence({ id: 'storage', result: 'fail', reason: 'full', params: { mb: 150 } }, 'x'))
      .toBe('Its storage is almost full: 150 MB left.');
    expect(checkSentence({ id: 'temperature', result: 'warn', reason: 'warm_cpu', params: { celsius: 76 } }, 'x'))
      .toMatch(/^Its processor is warm: /);
  });

  it('has no fix for a check that passed', () => {
    expect(checkFix({ id: 'ha', result: 'ok', reason: 'connected', params: {} }, 'x')).toBeNull();
  });

  it('has a sentence for every reason the server can send', () => {
    const reasons: Record<string, string[]> = {
      reachable: ['setup', 'checking_in', 'eink', 'eink_missed', 'connected', 'tv_off', 'service_stopped', 'never',
        'page_closed', 'app_stopped', 'silent_tablet', 'silent'],
      drawing: ['asleep', 'painting', 'safe_mode', 'frozen', 'no_page', 'offline', 'not_measured'],
      board: ['tv', 'none', 'missing', 'unpublished', 'broken', 'render_errors', 'other_board', 'loads'],
      ha: ['not_set_up', 'server', 'tv', 'connected'],
      storage: ['not_reported', 'full', 'tight', 'room'],
      update: ['no_version', 'failed', 'updating', 'play', 'amazon', 'waiting', 'no_latest', 'current'],
      battery: ['worn', 'low', 'unplugged', 'charging', 'fine'],
      wifi: ['wired', 'very_weak', 'weak', 'good'],
      temperature: ['hot_cpu', 'warm_cpu', 'hot_battery', 'warm_battery', 'fine'],
      restarts: ['week'],
      alerts: ['in_app', 'in_app_fire_tv'],
      remote_access: ['on', 'on_timed'],
    };
    for (const [id, list] of Object.entries(reasons)) {
      for (const reason of list) {
        const check = { id, result: 'fail', reason, params: { minutes: 5, mb: 1, celsius: 50, board: 'B', count: 2,
          version: '1', latest: '2', percent: 9, dbm: -80, health: 'dead' } } as HealthCheck;
        expect(checkSentence(check, 'X'), `${id}.${reason}`).not.toMatch(/^\w+: \w+$/);
      }
    }
  });
});
