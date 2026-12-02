/**
 * "Already runs a kiosk app": what was found comes first, the app is tested
 * before it is added, and what it cannot do is said before anyone relies on it.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  kioskApps: vi.fn(),
  kioskFound: vi.fn(),
  testKiosk: vi.fn(),
  adoptKiosk: vi.fn(),
  listRooms: vi.fn(),
  listDashboards: vi.fn(),
  listPanels: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../FullyDevice', () => ({ AddFully: () => <p>the Fully form</p> }));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import { AdoptKiosk } from './AdoptKiosk';

registerCatalog('en', adminWords);

const yes = { available: true, note: null };
const APPS = [
  {
    id: 'fully', name: 'Fully Kiosk Browser', transport: 'rest', help: 'fully-kiosk', topic_prefix: null, android: true, durable_url: true,
    capabilities: { set_url: yes, screen_on: yes, screen_off: yes, brightness: yes, reload: yes, battery: yes },
  },
  {
    id: 'freekiosk', name: 'FreeKiosk', transport: 'mqtt', help: 'freekiosk', topic_prefix: 'freekiosk', android: true, durable_url: true,
    capabilities: { set_url: yes, screen_on: yes, screen_off: yes, brightness: yes, reload: yes, battery: yes },
  },
  {
    id: 'wallpanel', name: 'WallPanel', transport: 'mqtt', help: 'wallpanel', topic_prefix: 'wallpanel', android: true, durable_url: false,
    capabilities: {
      set_url: yes, screen_on: yes, brightness: yes, reload: yes, battery: yes,
      screen_off: { available: false, note: 'WallPanel cannot turn the screen off.' },
    },
  },
];

describe('adopting a screen that runs a kiosk app', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.kioskApps.mockResolvedValue({ apps: APPS });
    mocks.kioskFound.mockResolvedValue({
      found: [{ app: 'freekiosk', ref: 'freekiosk/lobby', name: 'lobby', detail: 'freekiosk/lobby' }],
      mqtt_connected: true,
      ha_connected: true,
    });
    mocks.listRooms.mockResolvedValue({ rooms: [{ id: 'hall', name: 'Hall', occupancy_sources: [], board_id: null }] });
    mocks.listDashboards.mockResolvedValue({ dashboards: [] });
    mocks.listPanels.mockResolvedValue({ panels: [] });
  });

  it('adopts what was found, after a test', async () => {
    mocks.testKiosk.mockResolvedValue({ ok: true, ref: 'freekiosk/lobby', status: { online: true, battery_level: 85 } });
    mocks.adoptKiosk.mockResolvedValue({
      panel: { id: 'lobby', name: 'lobby' }, token: 'tok', kiosk_url: 'http://hf.example.com/panel?token=tok',
      device_configured: true, device_error: null, note: 'FreeKiosk has been sent this screen’s page, which pairs it.',
    });
    render(<AdoptKiosk />);

    const found = await screen.findByRole('list', { name: 'Screen apps found' });
    fireEvent.click(within(found).getByRole('button', { name: 'Adopt lobby' }));
    expect((screen.getByLabelText(/^MQTT topic/) as HTMLInputElement).value).toBe('freekiosk/lobby');

    const add = screen.getByRole('button', { name: 'Add screen' });
    expect((add as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    await screen.findByText('FreeKiosk answered, battery 85%.');
    expect(mocks.testKiosk).toHaveBeenCalledWith({ app: 'freekiosk', ref: 'freekiosk/lobby' });

    fireEvent.change(screen.getByLabelText('Room'), { target: { value: 'hall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add screen' }));
    await waitFor(() => expect(mocks.adoptKiosk).toHaveBeenCalledWith({
      id: 'lobby', name: 'lobby', app: 'freekiosk', ref: 'freekiosk/lobby', room_id: 'hall',
    }));
    expect(await screen.findByTestId('kiosk-url')).toBeTruthy();
  });

  it('says what an app cannot do, and the way to the full set', async () => {
    render(<AdoptKiosk />);
    await screen.findByRole('list', { name: 'Screen apps found' });
    await waitFor(() => expect(screen.getByRole('option', { name: 'WallPanel' })).toBeTruthy());
    fireEvent.change(screen.getByLabelText('App'), { target: { value: 'wallpanel' } });
    const can = screen.getByRole('list', { name: 'What Homeframe can do through WallPanel' });
    expect(within(can).getByText(/WallPanel cannot turn the screen off/)).toBeTruthy();
    expect(screen.getByText(/switch to the Homeframe app later/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Setting up WallPanel' }).getAttribute('href')).toBe('#help/wallpanel');
  });

  it('shows a failed test in words and keeps Add off', async () => {
    mocks.testKiosk.mockResolvedValue({ ok: false, error: 'No word from FreeKiosk on MQTT yet.' });
    render(<AdoptKiosk />);
    fireEvent.change(await screen.findByLabelText(/^MQTT topic/), { target: { value: 'den' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    await screen.findByText('No word from FreeKiosk on MQTT yet.');
    expect((screen.getByRole('button', { name: 'Add screen' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps Fully Kiosk on its own form', async () => {
    render(<AdoptKiosk />);
    await waitFor(() => expect(screen.getByRole('option', { name: 'Fully Kiosk Browser' })).toBeTruthy());
    fireEvent.change(screen.getByLabelText('App'), { target: { value: 'fully' } });
    expect(screen.getByText('the Fully form')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Add screen' })).toBeNull();
  });

  it('says when there is no broker', async () => {
    mocks.kioskFound.mockResolvedValue({ found: [], mqtt_connected: false, ha_connected: false });
    render(<AdoptKiosk />);
    expect(await screen.findByText(/not connected to an MQTT broker/)).toBeTruthy();
  });
});
