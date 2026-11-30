/**
 * The Pi guide's rules that are not drawing: a hostname from a room, what is
 * remembered (never a password), the server's errors as what to do, and a
 * probe said in plain words.
 */

import { beforeEach, describe, expect, it } from 'vitest';

import { ApiError } from '../api';
import type { ProbeResult } from '../types';
import { describeProbe, failure, plainError, readSaved, savedKey, suggestHostname, validHostname, writeSaved } from './piSetup';

const PROBE: ProbeResult = {
  host: '192.0.2.40', user: 'alex', model: 'Raspberry Pi 4 Model B Rev 1.5', os: 'Debian 12', arch: 'aarch64',
  memory_mb: 3796, resolution: '1920x1080', desktop_user: '', display_server: 'none', kiosk_devtools: false,
  has_agent: false, agent_version: '', can_sudo: true, touch: '', kms: true, timezone: 'Europe/London',
  tier: 'standard', kiosk_mode: 'own', notes: [],
};

beforeEach(() => window.localStorage.clear());

describe('naming the Pi', () => {
  it('turns a room into a hostname Imager accepts', () => {
    expect(suggestHostname('Kitchen')).toBe('kitchen-screen');
    expect(suggestHostname("Kids' Room 2")).toBe('kids-room-2-screen');
    expect(suggestHostname('Café')).toBe('cafe-screen');
    expect(suggestHostname('')).toBe('wall-screen');
  });

  it('knows a hostname from something that is not one', () => {
    expect(validHostname('kitchen-screen')).toBe(true);
    expect(validHostname('Kitchen')).toBe(false);
    expect(validHostname('-kitchen')).toBe(false);
    expect(validHostname('kitchen screen')).toBe(false);
  });
});

describe('what is remembered', () => {
  it('keeps the answers and never a password', () => {
    window.localStorage.setItem(savedKey(), JSON.stringify({ step: 'signin', user: 'alex', password: 'hunter2' }));
    expect(readSaved(savedKey())).toEqual({ step: 'signin', user: 'alex' });
    writeSaved(savedKey('kitchen'), { step: 'install' });
    expect(readSaved('hda-pi-setup:kitchen')).toEqual({ step: 'install' });
    writeSaved(savedKey('kitchen'), null);
    expect(readSaved('hda-pi-setup:kitchen')).toEqual({});
  });
});

describe('errors as what to do', () => {
  it('reads the provisioning API’s { error, code }', () => {
    const cause = new ApiError('x', 409, { detail: { error: 'key changed', code: 'host_key_changed' } });
    expect(failure(cause)).toEqual({ code: 'host_key_changed', message: 'key changed' });
    expect(failure(new ApiError('Give a password', 422, { detail: 'Give a password' }))).toEqual({ code: '', message: 'Give a password' });
  });

  it('names the setting to check', () => {
    expect(plainError('host_key_changed', '')).toContain('Trust the new key');
    expect(plainError('unreachable', 'pi refused those credentials.')).toContain('exactly the ones you typed in Imager');
    expect(plainError('unreachable', 'pi is reachable but not accepting SSH.')).toContain('Enable SSH');
    expect(plainError('timeout', '')).toContain('switched on');
    expect(plainError('install_failed', 'apt')).toContain('Try again');
    expect(plainError('', 'odd')).toContain('(odd)');
  });
});

describe('the check in plain words', () => {
  it('says what the Pi is and what it found', () => {
    const { ok, problems } = describeProbe(PROBE);
    expect(ok[0]).toBe('Raspberry Pi 4 Model B Rev 1.5, with 4 GB of memory.');
    expect(ok).toContain('A screen is connected (1920 × 1080).');
    expect(ok.some((line) => line.startsWith('No touchscreen found'))).toBe(true);
    expect(ok.some((line) => line.includes('starting by itself'))).toBe(true);
    expect(problems).toEqual([]);
  });

  it('says what stops it, and that a re-run is safe', () => {
    const { ok, problems } = describeProbe({
      ...PROBE, resolution: '', touch: 'ILITEK-TP', can_sudo: false, kms: false, has_agent: true, tier: 'low',
    });
    expect(ok).toContain('Touch works: ILITEK-TP.');
    expect(ok.some((line) => line.includes('Installing again is safe'))).toBe(true);
    expect(ok.some((line) => line.startsWith('Lighter visuals'))).toBe(true);
    expect(problems).toHaveLength(3);
  });
});
