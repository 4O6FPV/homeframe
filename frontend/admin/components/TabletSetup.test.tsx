/**
 * The "Android tablet (Homeframe app)" guide, against stubbed APIs (no adb, no tablet).
 *
 * What it pins: the steps run in the design's order — name it, what you need,
 * Wireless debugging, pair, install, hand over, home app, the optional device
 * owner, a look at the screen; pairing sends both addresses and the code and
 * moves on only once the tablet is reachable; the hand-over waits for the
 * app's first report; the device-owner step says why a tablet cannot take it
 * and offers it only when it can; a half-set-up tablet resumes where this
 * browser left it; and a Fully tablet keeps its screen while it switches.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../api';

const mocks = vi.hoisted(() => ({
  listRooms: vi.fn(),
  createPanel: vi.fn(),
  getPanel: vi.fn(),
  tabletApks: vi.fn(),
  uploadTabletApk: vi.fn(),
  tabletPair: vi.fn(),
  tabletCheck: vi.fn(),
  tabletInstall: vi.fn(),
  provisionTablet: vi.fn(),
  tabletHome: vi.fn(),
  ownedDevices: vi.fn(),
  updatePanel: vi.fn(),
  tabletPermissions: vi.fn(),
  tabletOwnerCheck: vi.fn(),
  tabletDeviceOwner: vi.fn(),
  requestScreenshot: vi.fn(),
  fetchScreenshot: vi.fn(),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));

import { AddTablet, TabletSetup, tabletError } from './TabletSetup';

const READY = { state: 'ready', target: '192.0.2.40:37123', model: 'Wall tablet' };
const next = () => fireEvent.click(screen.getByRole('button', { name: 'Next' }));
const heading = (text: string | RegExp) => screen.findByRole('heading', { name: text });

describe('the tablet app guide', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    URL.revokeObjectURL = vi.fn();
    mocks.listRooms.mockResolvedValue({ rooms: [{ id: 'hall', name: 'Hall', occupancy_sources: [] }] });
    mocks.createPanel.mockResolvedValue({ panel: { id: 'hall-tablet' }, token: 'never-shown', kiosk_url: '', note: '' });
    mocks.tabletApks.mockResolvedValue({ apks: ['homeframe-tablet-1.apk'], newest: 'homeframe-tablet-1.apk' });
    mocks.tabletPair.mockResolvedValue({ paired: true, check: READY });
    mocks.tabletInstall.mockResolvedValue({ ok: true, apk: 'homeframe-tablet-1.apk' });
    mocks.provisionTablet.mockResolvedValue({ ok: true, server_url: 'http://192.0.2.10:8080' });
    mocks.getPanel.mockResolvedValue({ id: 'hall-tablet', platform: 'android', online: true, android: { reported_at: 'now' } });
    mocks.tabletHome.mockResolvedValue({ ok: true });
    mocks.tabletPermissions.mockResolvedValue({
      granted: { write_settings: true, draw_over_apps: true, battery_optimisation: true, adb_keeper: true, camera: true },
      keeps_authorization: true,
    });
    mocks.requestScreenshot.mockResolvedValue({ ready: false });
    mocks.fetchScreenshot.mockResolvedValue({ url: 'blob:shot', takenAt: 'now' });
  });

  it('walks a new tablet from its name to a look at its screen', async () => {
    mocks.tabletOwnerCheck.mockResolvedValue({
      accounts: 1, account_types: ['com.google'], users: 1, already: false, eligible: false,
      reason: 'The tablet has 1 account on it (com.google). Remove it first.',
    });
    render(<AddTablet />);
    await heading('Name the tablet');
    fireEvent.change(screen.getByPlaceholderText('hall-tablet'), { target: { value: 'hall-tablet' } });
    fireEvent.change(screen.getByPlaceholderText('Hall tablet'), { target: { value: 'Hall tablet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await heading('What you need');
    expect(mocks.createPanel).toHaveBeenCalledWith({ id: 'hall-tablet', name: 'Hall tablet' });
    // The token creation returned is never put on the page.
    expect(screen.queryByText(/never-shown/)).toBeNull();

    next();
    await heading('Turn on Wireless debugging');
    next();
    await heading('Pair with the tablet');
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText('192.0.2.40:37123'), { target: { value: '192.0.2.40:37123' } });
    fireEvent.change(screen.getByPlaceholderText('192.0.2.40:41234'), { target: { value: '192.0.2.40:41234' } });
    fireEvent.change(screen.getByPlaceholderText('123456'), { target: { value: '654321' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await screen.findByText(/Connected/);
    expect(mocks.tabletPair).toHaveBeenCalledWith('hall-tablet', { ip: '192.0.2.40', pair_port: 41234, code: '654321', port: 37123 });

    next();
    await heading('Install the Homeframe app');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await screen.findByText('Installed homeframe-tablet-1.apk.');
    expect(mocks.tabletInstall).toHaveBeenCalledWith('hall-tablet', { ip: '192.0.2.40', port: 37123 });

    next();
    await heading('Connect the app to this server');
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    await screen.findByText('The app has reported in.');
    expect(mocks.provisionTablet).toHaveBeenCalledWith('hall-tablet', { ip: '192.0.2.40', port: 37123 });

    next();
    await heading('Make it the home screen');
    fireEvent.click(screen.getByRole('button', { name: 'Make it the home screen' }));
    await screen.findByText('Home screen set, and everything granted.');
    expect(mocks.tabletHome).toHaveBeenCalled();

    next();
    await heading('Lock it down (optional)');
    fireEvent.click(screen.getByRole('button', { name: 'Check the tablet' }));
    await screen.findByText(/1 account on it/);
    expect(screen.queryByRole('button', { name: 'Make it device owner' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));

    await heading('Check the screen');
    fireEvent.click(screen.getByRole('button', { name: 'Show the screen' }));
    expect(await screen.findByAltText('What Hall tablet is showing')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await heading('Name the tablet');
    expect(window.localStorage.getItem('hda-tablet-setup:hall-tablet')).toBeNull();
  });

  it('leaves the home screen alone on a device that must keep its maker\'s (#148)', async () => {
    mocks.ownedDevices.mockResolvedValue({
      devices: [
        { id: 'shelly_wall_display_xl', name: 'Shelly Wall Display XL', way: 'app', keep_home: true },
        { id: 'nspanel_pro', name: 'Sonoff NSPanel Pro', way: 'browser', keep_home: false },
      ],
      readers: [], min_android: 11, min_webview: 93, read_on: '2026-12-12',
    });
    mocks.updatePanel.mockResolvedValue({});
    render(<AddTablet />);
    await heading('Name the tablet');
    const device = await screen.findByLabelText(/^Device/) as HTMLSelectElement;
    // Only devices that take the app are offered here.
    expect(Array.from(device.options).map((option) => option.textContent)).toEqual(['An ordinary tablet', 'Shelly Wall Display XL']);
    fireEvent.change(device, { target: { value: 'shelly_wall_display_xl' } });
    fireEvent.change(screen.getByPlaceholderText('hall-tablet'), { target: { value: 'hall-tablet' } });
    fireEvent.change(screen.getByPlaceholderText('Hall tablet'), { target: { value: 'Hall tablet' } });
    next();
    await heading('What you need');
    // The server knows which device it is before any step could change its home app.
    expect(mocks.updatePanel).toHaveBeenCalledWith('hall-tablet', { device_model: 'shelly_wall_display_xl' });
    next();
    await heading('Turn on Wireless debugging');
    next();
    await heading('Pair with the tablet');
    fireEvent.change(screen.getByPlaceholderText('192.0.2.40:37123'), { target: { value: '192.0.2.40:5555' } });
    fireEvent.change(screen.getByPlaceholderText('192.0.2.40:41234'), { target: { value: '192.0.2.40:41234' } });
    fireEvent.change(screen.getByPlaceholderText('123456'), { target: { value: '654321' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await screen.findByText(/Connected/);
    next();
    await heading('Install the Homeframe app');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await screen.findByText('Installed homeframe-tablet-1.apk.');
    next();
    await heading('Connect the app to this server');
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    await screen.findByText('The app has reported in.');
    next();
    await heading('Give the app what it needs');
    expect(screen.getByText(/keeps its maker's own home screen/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Grant them' }));
    await screen.findByText('Everything granted. The home screen was left as it is.');
    expect(mocks.tabletHome).not.toHaveBeenCalled();
    next();
    // No device-owner step either.
    await heading('Check the screen');
    expect(mocks.tabletOwnerCheck).not.toHaveBeenCalled();
  });

  it('makes the app device owner only when the tablet can take it', async () => {
    mocks.tabletOwnerCheck.mockResolvedValue({
      accounts: 0, account_types: [], users: 1, already: false, eligible: true, reason: null,
    });
    mocks.tabletDeviceOwner.mockResolvedValue({ ok: true, already: false });
    window.localStorage.setItem('hda-tablet-setup:hall', JSON.stringify({ step: 'owner', address: '192.0.2.40:37123' }));
    render(<TabletSetup panel={{ id: 'hall', name: 'Hall', kind: 'agent', platform: 'android' } as PanelInfo} />);
    await heading('Lock it down (optional)');
    fireEvent.click(screen.getByRole('button', { name: 'Check the tablet' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Make it device owner' }));
    await screen.findByText('The app is the device owner.');
    expect(mocks.tabletDeviceOwner).toHaveBeenCalledWith('hall', { ip: '192.0.2.40', port: 37123 });
  });

  it('resumes a half-set-up tablet where this browser left it', async () => {
    window.localStorage.setItem('hda-tablet-setup:hall', JSON.stringify({ step: 'install', address: '192.0.2.40:37123' }));
    render(<TabletSetup panel={{ id: 'hall', name: 'Hall', kind: 'agent' } as PanelInfo} />);
    await heading('Install the Homeframe app');
    expect(await screen.findByText(/The app on this server: homeframe-tablet-1.apk/)).toBeTruthy();
  });

  it('switches a Fully tablet on its own screen record', async () => {
    render(<TabletSetup panel={{ id: 'living', name: 'Living tablet', kind: 'fully', fully_host: 'tablet.local' } as PanelInfo} />);
    await heading('Switch Living tablet to the Homeframe app');
    expect(screen.getByText(/Fully Kiosk stays installed/)).toBeTruthy();
    expect(mocks.createPanel).not.toHaveBeenCalled();
  });

  it('says a failure as what to do about it', async () => {
    expect(tabletError('no tablet APK uploaded')).toMatch(/Upload it here/);
    expect(tabletError('pairing failed: Wrong password')).toMatch(/did not accept that code/);
    expect(tabletError('adb -s x timed out')).toMatch(/stopped answering/);
    mocks.tabletInstall.mockRejectedValue(new Error('no tablet APK uploaded'));
    window.localStorage.setItem('hda-tablet-setup:hall', JSON.stringify({ step: 'install', address: '192.0.2.40:37123' }));
    render(<TabletSetup panel={{ id: 'hall', name: 'Hall', kind: 'agent' } as PanelInfo} />);
    await heading('Install the Homeframe app');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await waitFor(() => expect(screen.getByText(/not on this server yet/)).toBeTruthy());
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
