/**
 * Settings → System → Raspberry Pi screens (ScreenSoftware.tsx), against a
 * stubbed API: each row says where it stands in a sentence, Update shows only
 * where it can work (never on a Pi that needs a reinstall), Update all asks
 * first and says who goes first, and the system-update schedule saves.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ScreenSoftware as Software, ScreenSoftwareRow } from '../api';

const mocks = vi.hoisted(() => ({
  screenSoftware: vi.fn(),
  updateScreen: vi.fn(),
  updateAllScreens: vi.fn(),
  setOsUpdates: vi.fn(),
  setTestBuilds: vi.fn(),
  setScreenRelay: vi.fn(),
  sendTestBuild: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('./ui/confirm', () => ({ confirmDialog: mocks.confirm }));

import { ScreenSoftware, ScreenSoftwareLine, softwareState } from './ScreenSoftware';

const row = (over: Partial<ScreenSoftwareRow>): ScreenSoftwareRow => ({
  id: 'hall', name: 'Hall screen', version: '0.3.2', current: false, ota: true, state: null, message: null,
  os_updates: 14, seen_at: null,
  support: { tier: 'high', supported: true, sentence: 'Raspberry Pi 5: works in the full tier (everything, with every effect).' },
  ...over,
});

const DATA: Software = {
  shipped: '0.4.0',
  screens: [
    row({}),
    row({ id: 'desk', name: 'Desk screen', ota: false, message: 'Reinstall from the admin to turn on updates.', os_updates: null }),
    row({ id: 'den', name: 'Den screen', version: '0.4.0', current: true, os_updates: 0 }),
    row({ id: 'attic', name: 'Attic screen', state: 'failed', message: 'Kept 0.3.2: the new version did not start.' }),
  ],
  os: { enabled: false, at: '03:30' },
};

beforeEach(() => {
  mocks.screenSoftware.mockResolvedValue(DATA);
  mocks.updateScreen.mockResolvedValue({ state: 'updating', version: '0.4.0' });
  mocks.updateAllScreens.mockResolvedValue({ asked: ['hall', 'attic'], version: '0.4.0' });
  mocks.setOsUpdates.mockImplementation(async (policy) => policy);
  mocks.setTestBuilds.mockImplementation(async (enabled: boolean) => ({
    test_builds_until: enabled ? '2026-11-30T11:00:00+00:00' : null,
  }));
  mocks.setScreenRelay.mockImplementation(async (enabled: boolean) => ({ enabled }));
  mocks.sendTestBuild.mockResolvedValue({ state: 'updating', version: '0.4.0+test.1796030663', kind: 'normal' });
  mocks.confirm.mockResolvedValue(true);
});
afterEach(() => vi.clearAllMocks());

const rowOf = (id: string) => document.querySelector(`[data-software="${id}"]`) as HTMLElement;

describe('the screens table', () => {
  it('says where each screen stands and offers Update only where it can work', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    expect(within(rowOf('hall')).getByText('0.4.0 is available')).toBeTruthy();
    expect(within(rowOf('hall')).getByText('14 waiting')).toBeTruthy();
    expect(within(rowOf('hall')).getByText(/Raspberry Pi 5: works in the full tier/)).toBeTruthy();
    expect(within(rowOf('hall')).getByRole('button', { name: 'Update' })).toBeTruthy();
    expect(within(rowOf('desk')).getByText('Reinstall from the admin to turn on updates.')).toBeTruthy();
    expect(within(rowOf('desk')).queryByRole('button', { name: 'Update' })).toBeNull();
    expect(within(rowOf('den')).getByText('Up to date')).toBeTruthy();
    expect(within(rowOf('den')).queryByRole('button', { name: 'Update' })).toBeNull();
    expect(within(rowOf('attic')).getByText('Kept 0.3.2: the new version did not start.')).toBeTruthy();
  });

  it('updates one screen', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    fireEvent.click(within(rowOf('hall')).getByRole('button', { name: 'Update' }));
    await waitFor(() => expect(mocks.updateScreen).toHaveBeenCalledWith('hall'));
    expect(await screen.findByText(/Hall screen is updating to 0.4.0/)).toBeTruthy();
  });

  it('asks before updating them all, and says who goes first', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    fireEvent.click(screen.getByRole('button', { name: 'Update all screens' }));
    await waitFor(() => expect(mocks.updateAllScreens).toHaveBeenCalled());
    expect(mocks.confirm.mock.calls[0]![0].body).toContain('Hall screen updates first.');
    expect(await screen.findByText('Hall screen is updating to 0.4.0. 1 more after it.')).toBeTruthy();
  });

  it('turns system updates on at the hour chosen', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    fireEvent.click(screen.getByRole('switch', { name: 'Install system updates on the screens' }));
    await waitFor(() => expect(mocks.setOsUpdates).toHaveBeenCalledWith({ enabled: true, at: '03:30' }));
    expect(await screen.findByText('Saved. The screens install system updates at 03:30.')).toBeTruthy();
  });
});

describe('one screen', () => {
  it('shows its version, what its Pi can do, and Update', async () => {
    render(<ScreenSoftwareLine panelId="hall" />);
    expect(await screen.findByRole('button', { name: 'Update to 0.4.0' })).toBeTruthy();
    expect(screen.getByText(/works in the full tier/)).toBeTruthy();
  });

  it('a Pi from before updates is asked to reinstall', () => {
    expect(softwareState(DATA.screens[1]!, '0.4.0')).toEqual({ tone: 'warn', text: 'Reinstall from the admin to turn on updates.' });
  });
});

describe('helping new screens find Homeframe', () => {
  const name = 'Screens tell new screens on their network where Homeframe is';

  it('is on unless switched off, and saves', async () => {
    mocks.screenSoftware.mockResolvedValue({ ...DATA, relay: { enabled: true } });
    render(<ScreenSoftware />);
    const toggle = await screen.findByRole('switch', { name });
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    expect(screen.getByText(/still set up only with its code and setup key/)).toBeTruthy();
    fireEvent.click(toggle);
    await waitFor(() => expect(mocks.setScreenRelay).toHaveBeenCalledWith(false));
    expect(await screen.findByText('Saved. The screens stop announcing Homeframe within a minute.')).toBeTruthy();
  });

  it('is not offered by a server that does not know it', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    expect(screen.queryByRole('switch', { name })).toBeNull();
  });
});

describe('test builds', () => {
  const ALLOWED: Software = { ...DATA, test_builds_until: '2026-11-30T11:00:00+00:00' };

  it('are off until allowed, and Send a test build shows only then', async () => {
    render(<ScreenSoftwareLine panelId="hall" />);
    await screen.findByRole('button', { name: 'Update to 0.4.0' });
    expect(screen.queryByRole('button', { name: 'Send a test build' })).toBeNull();
  });

  it('allow for an hour from Screen updates', async () => {
    render(<ScreenSoftware />);
    await screen.findByText('Hall screen');
    fireEvent.click(screen.getByRole('switch', { name: 'Allow test builds' }));
    await waitFor(() => expect(mocks.setTestBuilds).toHaveBeenCalledWith(true));
    expect(await screen.findByText(/Test builds are allowed until/)).toBeTruthy();
  });

  it('are sent to one screen after asking, and say what was sent', async () => {
    mocks.screenSoftware.mockResolvedValue(ALLOWED);
    render(<ScreenSoftwareLine panelId="hall" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Send a test build' }));
    await waitFor(() => expect(mocks.sendTestBuild).toHaveBeenCalledWith('hall'));
    expect(mocks.confirm.mock.calls[0]![0].title).toBe('Send a test build to Hall screen?');
    expect(await screen.findByText('Sent test build 0.4.0+test.1796030663. Activity says how it went.')).toBeTruthy();
  });

  it('are never offered to a screen that cannot update or is updating', async () => {
    mocks.screenSoftware.mockResolvedValue({
      ...ALLOWED,
      screens: [row({ ota: false }), row({ id: 'den', name: 'Den screen', state: 'updating' })],
    });
    const { unmount } = render(<ScreenSoftwareLine panelId="hall" />);
    await screen.findByText(/Reinstall from the admin/);
    expect(screen.queryByRole('button', { name: 'Send a test build' })).toBeNull();
    unmount();
    render(<ScreenSoftwareLine panelId="den" />);
    await screen.findByText(/Updating to/);
    expect(screen.queryByRole('button', { name: 'Send a test build' })).toBeNull();
  });

  it('a screen on a test build says so, and Update puts the release back', () => {
    const test = row({ version: '0.4.0+test.1796030663', channel: 'test', state: 'done' });
    expect(softwareState(test, '0.4.0')).toEqual({ tone: 'warn', text: 'Runs a test build. Update puts the release back.' });
    expect(softwareState({ ...test, state: 'updating' }, '0.4.0').text).toBe('Installing a test build…');
  });
});
