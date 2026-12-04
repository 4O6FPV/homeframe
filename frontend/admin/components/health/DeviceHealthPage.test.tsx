/**
 * Screens → Device health (#123), against a stubbed API: the summary line,
 * trouble first, the filter, each screen's facts (and nothing for one it did
 * not report), Diagnose's verdict with its fix, and Restart behind a confirm.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { DeviceHealthFleet, Diagnosis, HealthVitals, ScreenHealth } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  deviceHealth: vi.fn(),
  diagnose: vi.fn(),
  restartDevice: vi.fn(),
  reloadPanel: vi.fn(),
  listRooms: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return {
    ...real,
    api: {
      ...real.api,
      deviceHealth: mocks.deviceHealth,
      diagnose: mocks.diagnose,
      restartDevice: mocks.restartDevice,
      reloadPanel: mocks.reloadPanel,
      listRooms: mocks.listRooms,
    },
  };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirm }));

import { DeviceHealthPage } from './DeviceHealthPage';

const NONE: HealthVitals = {
  wifi_rssi_dbm: null, network: null, battery: null, charging: null, plugged: null, battery_health: null,
  temp_c: null, temp_source: null, storage_free_mb: null, uptime_s: null, memory_mb: null,
};

function item(over: Partial<ScreenHealth>): ScreenHealth {
  return {
    id: 'kitchen', source: 'panel', kind: 'wall', name: 'Kitchen wall', room_id: 'kitchen', href: '#/screens/panel/kitchen',
    status: { state: 'working', word: 'Working', tone: 'ok', detail: 'Showing its board.', seen: null },
    trouble: 0, last_seen: null, seen_ago_s: 12, board: { id: 'kitchen', name: 'Kitchen' }, showing: 'kitchen',
    render_errors: 0, drawing: true,
    software: { label: 'agent', version: '0.5.0', latest: '0.5.0', behind: false, via_play: false, update: null, updated_at: null },
    vitals: { ...NONE, wifi_rssi_dbm: -54, network: 'wifi', temp_c: 52.4, temp_source: 'cpu', storage_free_mb: 21_250, uptime_s: 360_000 },
    safe_mode: false, last_error: null, restarts: null,
    actions: { refresh: true, restart: true, update: false },
    ...over,
  };
}

const TABLET = item({
  id: 'hall', kind: 'tablet', name: 'Hallway tablet', room_id: 'hall', href: '#/screens/panel/hall',
  status: { state: 'offline', word: 'Offline', tone: 'alert', detail: 'Homeframe can’t reach this tablet.', seen: null },
  trouble: 14, seen_ago_s: 18 * 60, drawing: null,
  software: { label: 'app', version: '0.19.0', latest: '0.19.0', behind: false, via_play: false, update: null, updated_at: null },
  vitals: { ...NONE, battery: 64, plugged: true, charging: false, temp_c: 29, temp_source: 'battery' },
});

const FLEET: DeviceHealthFleet = {
  screens: [item({}), TABLET],
  counts: { total: 2, working: 1, attention: 1, setup: 0 },
  ha: { configured: true, connected: true },
};

const FOUND: Diagnosis = {
  screen: TABLET,
  at: '2026-12-04T09:00:00+00:00',
  verdict: { id: 'reachable', result: 'fail', reason: 'silent_tablet', params: { minutes: 18 } },
  checks: [
    { id: 'reachable', result: 'fail', reason: 'silent_tablet', params: { minutes: 18 } },
    { id: 'drawing', result: 'unknown', reason: 'offline', params: {} },
    { id: 'board', result: 'ok', reason: 'loads', params: { board: 'Hall' } },
    { id: 'ha', result: 'ok', reason: 'connected', params: {} },
  ],
};

beforeEach(() => {
  mocks.deviceHealth.mockResolvedValue(FLEET);
  mocks.listRooms.mockResolvedValue({ rooms: [{ id: 'kitchen', name: 'Kitchen' }, { id: 'hall', name: 'Hall' }] });
  mocks.diagnose.mockResolvedValue(FOUND);
  mocks.restartDevice.mockResolvedValue({ ok: true, how: 'browser' });
  mocks.confirm.mockResolvedValue(true);
});
afterEach(() => vi.clearAllMocks());

const cards = () => screen.getAllByRole('article');

describe('Device health', () => {
  it('says the fleet in one line and puts trouble first', async () => {
    render(<DeviceHealthPage />);
    expect(await screen.findByText('2 screens, 1 needs attention.')).toBeTruthy();
    expect(cards().map((card) => card.getAttribute('aria-label'))).toEqual(['Hallway tablet', 'Kitchen wall']);
  });

  it('shows what each screen reports, and nothing for what it does not', async () => {
    render(<DeviceHealthPage />);
    const kitchen = await screen.findByRole('article', { name: 'Kitchen wall' });
    const fact = (key: string) => kitchen.querySelector(`[data-fact="${key}"] dd`)?.textContent;
    expect(fact('wifi')).toBe('Excellent (-54 dBm)');
    expect(fact('storage')).toBe('21 GB free');
    expect(fact('uptime')).toBe('4 days');
    expect(fact('version')).toBe('0.5.0, up to date');
    expect(fact('drawing')).toBe('Yes');
    expect(kitchen.querySelector('[data-fact="battery"]')).toBeNull();
    const hall = screen.getByRole('article', { name: 'Hallway tablet' });
    expect(hall.querySelector('[data-fact="battery"] dd')?.textContent).toBe('64%, on its charger');
    expect(hall.querySelector('[data-fact="wifi"]')).toBeNull();
    expect(within(hall).getByText('18 minutes ago')).toBeTruthy();
  });

  it('filters to the screens that need attention', async () => {
    render(<DeviceHealthPage />);
    await screen.findByText('2 screens, 1 needs attention.');
    fireEvent.click(screen.getByRole('button', { name: 'Needs attention' }));
    expect(cards().map((card) => card.getAttribute('aria-label'))).toEqual(['Hallway tablet']);
  });

  it('diagnoses a screen and says what to do', async () => {
    render(<DeviceHealthPage />);
    const hall = await screen.findByRole('article', { name: 'Hallway tablet' });
    fireEvent.click(within(hall).getByRole('button', { name: 'Diagnose Hallway tablet' }));
    await waitFor(() => expect(mocks.diagnose).toHaveBeenCalledWith('panel', 'hall'));
    const verdict = await within(hall).findByRole('alert');
    expect(verdict.textContent).toContain('Hallway tablet hasn’t checked in for 18 minutes. It may have lost Wi-Fi or power.');
    expect(verdict.textContent).toContain('Check that it’s plugged in and on Wi-Fi');
    expect(hall.querySelectorAll('[data-check]')).toHaveLength(4);
  });

  it('says when Diagnose found nothing wrong', async () => {
    mocks.diagnose.mockResolvedValue({ ...FOUND, screen: item({}), verdict: null, checks: FOUND.checks.slice(2) });
    render(<DeviceHealthPage />);
    const kitchen = await screen.findByRole('article', { name: 'Kitchen wall' });
    fireEvent.click(within(kitchen).getByRole('button', { name: 'Diagnose Kitchen wall' }));
    expect(await within(kitchen).findByText('Kitchen wall checks out. Nothing needs doing.')).toBeTruthy();
  });

  it('restarts only after a confirm', async () => {
    render(<DeviceHealthPage />);
    const kitchen = await screen.findByRole('article', { name: 'Kitchen wall' });
    mocks.confirm.mockResolvedValueOnce(false);
    fireEvent.click(within(kitchen).getByRole('button', { name: 'Restart Kitchen wall' }));
    await waitFor(() => expect(mocks.confirm).toHaveBeenCalledTimes(1));
    expect(mocks.restartDevice).not.toHaveBeenCalled();
    fireEvent.click(within(kitchen).getByRole('button', { name: 'Restart Kitchen wall' }));
    await waitFor(() => expect(mocks.restartDevice).toHaveBeenCalledWith('panel', 'kitchen'));
    expect(await within(kitchen).findByText('Kitchen wall is restarting its browser.')).toBeTruthy();
  });

  it('asks an old Pi to update before it can restart', async () => {
    mocks.deviceHealth.mockResolvedValue({
      ...FLEET,
      screens: [item({ actions: { refresh: true, restart: true, update: true, restart_needs_update: true } })],
    });
    render(<DeviceHealthPage />);
    const kitchen = await screen.findByRole('article', { name: 'Kitchen wall' });
    const restart = within(kitchen).getByRole('button', { name: 'Restart Kitchen wall' });
    expect(restart.getAttribute('aria-disabled')).toBe('true');
    expect(within(kitchen).getByText(/^Update this screen first/)).toBeTruthy();
    fireEvent.click(restart);
    expect(mocks.confirm).not.toHaveBeenCalled();
    expect(within(kitchen).getByRole('button', { name: 'Update Kitchen wall' })).toBeTruthy();
  });

  it('offers no action a screen cannot do', async () => {
    mocks.deviceHealth.mockResolvedValue({ ...FLEET, screens: [item({ actions: { refresh: false, restart: false, update: false } })] });
    render(<DeviceHealthPage />);
    const kitchen = await screen.findByRole('article', { name: 'Kitchen wall' });
    expect(within(kitchen).queryByRole('button', { name: /^Restart/ })).toBeNull();
    expect(within(kitchen).queryByRole('button', { name: /^Update/ })).toBeNull();
    expect(within(kitchen).getByRole('button', { name: 'Diagnose Kitchen wall' })).toBeTruthy();
  });

  it('says when there are no screens, with the way to add one', async () => {
    mocks.deviceHealth.mockResolvedValue({ ...FLEET, screens: [] });
    render(<DeviceHealthPage />);
    expect(await screen.findByText('No screens yet')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Add a screen' }).getAttribute('href')).toBe('#/screens/add');
  });
});
