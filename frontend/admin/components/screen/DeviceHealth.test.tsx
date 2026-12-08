/**
 * A screen's disk and clock on its Device tab (DeviceHealth): nothing for a
 * screen that has not reported them, the facts in plain words when fine, and
 * a warning with what to do only once one is off.
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { PanelInfo } from '../../api';
import { DeviceHealth } from './DeviceHealth';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const pi = (disk: number | null, skew: number | null, extra: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'p', name: 'P', kind: 'agent', dashboard_id: null, has_token: true, last_seen: null,
  health: { disk_free_mb: disk }, browser_clock_skew_s: skew, ...extra,
} as PanelInfo);

const show = (panel: PanelInfo) => render(<DeviceHealth panel={panel} />).container;

describe('DeviceHealth', () => {
  it('shows nothing when the screen has not said', () => {
    expect(show(pi(null, null)).innerHTML).toBe('');
    expect(show({ id: 'old', name: 'Old', dashboard_id: null, has_token: true, last_seen: null } as PanelInfo).innerHTML).toBe('');
  });

  it('states fine facts calmly, with no tip', () => {
    const view = show(pi(1228.8, 12));
    expect(view.querySelector('[data-health="disk"]')!.textContent).toBe('1.2 GB free');
    expect(view.querySelector('[data-health="clock"]')!.textContent).toBe('In step with the server');
    expect(view.querySelector('.hda-status-word')).toBeNull();
    expect(view.querySelector('[data-health-tip]')).toBeNull();
  });

  it('warns when the disk is almost full, with an honest fix', () => {
    const view = show(pi(150, null));
    const disk = view.querySelector('[data-health="disk"] .hda-status-word--warn')!;
    expect(disk.textContent).toBe('Almost full: 150 MB free');
    expect(view.querySelector('[data-health-tip="disk"]')!.textContent).toMatch(/re-flash it with the Homeframe image, or use a larger card/);
    expect(view.querySelector('[data-health="clock"]')).toBeNull();
  });

  it('does not warn at the threshold itself', () => {
    const view = show(pi(200, null));
    expect(view.querySelector('[data-health="disk"]')!.textContent).toBe('200 MB free');
    expect(view.querySelector('[data-health-tip]')).toBeNull();
  });

  it('says a clock ahead of the server', () => {
    const view = show(pi(null, 600));
    expect(view.querySelector('[data-health="clock"] .hda-status-word--warn')!.textContent).toBe('10 min ahead of the server');
    expect(view.querySelector('[data-health-tip="clock"]')!.textContent).toMatch(/reach the internet/);
  });

  it('says a clock behind the server', () => {
    const view = show(pi(null, -600));
    expect(view.querySelector('[data-health="clock"]')!.textContent).toBe('10 min behind the server');
  });

  it('says a clock a little off without alarm, with its tip', () => {
    const view = show(pi(null, -120));
    expect(view.querySelector('[data-health="clock"]')!.textContent).toBe('2 min behind the server');
    expect(view.querySelector('.hda-status-word')).toBeNull();
    expect(view.querySelector('[data-health-tip="clock"]')).not.toBeNull();
  });

  it('keeps quiet under a minute either way', () => {
    expect(show(pi(null, 59)).querySelector('[data-health-tip]')).toBeNull();
    expect(show(pi(null, -59)).querySelector('[data-health-tip]')).toBeNull();
  });

  it('tells a tablet to check its own settings, not a Pi’s card', () => {
    render(<DeviceHealth panel={pi(100, 900, { platform: 'android' })} />);
    expect(screen.getByText(/date and time are set automatically/)).toBeTruthy();
    expect(screen.getByText(/Free up some space on it/)).toBeTruthy();
    expect(screen.queryByText(/re-flash/)).toBeNull();
  });
});
