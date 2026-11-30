/**
 * A screen's disk and clock in words (screenHealth.ts): silent when fine or
 * unknown, a quiet phrase for a clock a little off, a warning only where it
 * matters, and "ahead"/"behind" the right way round.
 */

import { describe, expect, it } from 'vitest';

import type { PanelInfo } from '../api';
import {
  CLOCK_QUIET_S, CLOCK_WARN_S, DISK_LOW_MB, clockTone, clockWords, freeSpaceWords, offsetWords, rowHints,
} from './screenHealth';

const panel = (extra: Partial<PanelInfo> & { disk?: number | null }): PanelInfo => ({
  id: 'p', name: 'P', dashboard_id: null, has_token: true, last_seen: null,
  health: { disk_free_mb: extra.disk ?? null },
  browser_clock_skew_s: extra.browser_clock_skew_s ?? null,
} as PanelInfo);

describe('rowHints', () => {
  it('says nothing when both are unknown or fine', () => {
    expect(rowHints(panel({}))).toEqual([]);
    expect(rowHints({ id: 'old', name: 'Old', dashboard_id: null, has_token: true, last_seen: null } as PanelInfo)).toEqual([]);
    expect(rowHints(panel({ disk: 5000, browser_clock_skew_s: 3 }))).toEqual([]);
  });

  it('warns about a disk below the threshold, not at it', () => {
    expect(rowHints(panel({ disk: DISK_LOW_MB }))).toEqual([]);
    expect(rowHints(panel({ disk: DISK_LOW_MB - 1 }))).toEqual([{ tone: 'warn', text: 'Disk almost full' }]);
  });

  it('is quiet under a minute of skew, calm under five, a warning past it', () => {
    expect(rowHints(panel({ browser_clock_skew_s: CLOCK_QUIET_S - 1 }))).toEqual([]);
    expect(rowHints(panel({ browser_clock_skew_s: -(CLOCK_QUIET_S - 1) }))).toEqual([]);
    expect(rowHints(panel({ browser_clock_skew_s: CLOCK_QUIET_S }))).toEqual([{ tone: 'idle', text: 'Clock is 1 min off' }]);
    expect(rowHints(panel({ browser_clock_skew_s: -(CLOCK_WARN_S - 1) }))).toEqual([{ tone: 'idle', text: 'Clock is 5 min off' }]);
    expect(rowHints(panel({ browser_clock_skew_s: CLOCK_WARN_S }))).toEqual([{ tone: 'warn', text: 'Clock is 5 min off' }]);
    expect(rowHints(panel({ browser_clock_skew_s: -CLOCK_WARN_S }))).toEqual([{ tone: 'warn', text: 'Clock is 5 min off' }]);
  });

  it('says both, disk first', () => {
    expect(rowHints(panel({ disk: 50, browser_clock_skew_s: 7200 })).map((hint) => hint.text))
      .toEqual(['Disk almost full', 'Clock is 2 hours off']);
  });
});

describe('words', () => {
  it('says the clock ahead for a positive skew and behind for a negative one', () => {
    expect(clockWords(180)).toBe('3 min ahead of the server');
    expect(clockWords(-180)).toBe('3 min behind the server');
    expect(clockWords(20)).toBe('in step with the server');
    expect(clockWords(-20)).toBe('in step with the server');
  });

  it('scales the offset', () => {
    expect(offsetWords(60)).toBe('1 min');
    expect(offsetWords(3600)).toBe('1 hour');
    expect(offsetWords(-5 * 3600)).toBe('5 hours');
    expect(offsetWords(3 * 86400)).toBe('3 days');
  });

  it('gives a tone only past the quiet threshold', () => {
    expect(clockTone(null)).toBeNull();
    expect(clockTone(59)).toBeNull();
    expect(clockTone(60)).toBe('idle');
    expect(clockTone(-300)).toBe('warn');
  });

  it('says free space in MB, then GB', () => {
    expect(freeSpaceWords(150.4)).toBe('150 MB free');
    expect(freeSpaceWords(1228.8)).toBe('1.2 GB free');
    expect(freeSpaceWords(30 * 1024)).toBe('30 GB free');
  });
});
