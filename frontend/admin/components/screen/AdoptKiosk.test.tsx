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
  lookForFreeKiosk: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../FullyDevice', () => ({ AddFully: () => <p>the Fully form</p> }));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import { AdoptKiosk } from './AdoptKiosk';

registerCatalog('en', adminWords);

const yes = { available: true, note: null };
const APPS = [
  {
    id: 'fully', name: 'Fully Kiosk Browser', transport: 'rest', help: 'fully-kiosk', topic_prefix: null, android: true, durable_url: true,
    capabilities: { set_url: yes, screen_on: yes, screen_off: yes, brightness: yes, reload: yes, battery: yes },
  },
  {
    id: 'freekiosk', name: 'FreeKiosk', transport: 'mqtt', rest: true, help: 'freekiosk', topic_prefix: 'freekiosk', android: true, durable_url: true,
    capabilities: { set_url: yes, screen_on: yes, screen_off: yes, brightness: yes, reload: yes, battery: yes },
  },
  {
    id: 'kiosk_satellite', name: 'Kiosk Satellite', transport: 'home_assistant', help: 'kiosk-satellite', topic_prefix: null, android: true, durable_url: false,
    handles: ['voice', 'speaker'],
    capabilities: {
      set_url: { available: true, note: 'Through Kiosk Satellite’s remote admin, with its admin password.' },
      screen_on: yes, screen_off: yes, brightness: yes, reload: yes, battery: yes,
    },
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

  it('adopts FreeKiosk through its REST API with an address and a key, no topic', async () => {
    mocks.testKiosk.mockResolvedValue({ ok: true, ref: 'rest:192.0.2.40:8080', status: { online: true } });
    mocks.adoptKiosk.mockResolvedValue({
      panel: { id: 'hall-tablet', name: 'Hall tablet' }, token: 'tok', kiosk_url: 'http://hf.example.com/panel?token=tok',
      device_configured: true, device_error: null, note: 'sent',
    });
    render(<AdoptKiosk />);
    await screen.findByRole('list', { name: 'Screen apps found' });
    await waitFor(() => expect(screen.getByRole('option', { name: 'REST API (address + API key)' })).toBeTruthy());
    fireEvent.change(screen.getByLabelText(/^How Homeframe reaches it/), { target: { value: 'rest' } });
    expect(screen.queryByLabelText(/^MQTT topic/)).toBeNull();

    const test = screen.getByRole('button', { name: 'Test' });
    expect((test as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^Tablet address/), { target: { value: '192.0.2.40' } });
    fireEvent.change(screen.getByLabelText(/^API key/), { target: { value: 'secret-key' } });
    fireEvent.click(test);
    await screen.findByText('FreeKiosk answered.');
    expect(mocks.testKiosk).toHaveBeenCalledWith({
      app: 'freekiosk', ref: '', transport: 'rest', address: '192.0.2.40', api_key: 'secret-key',
    });

    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Hall tablet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add screen' }));
    await waitFor(() => expect(mocks.adoptKiosk).toHaveBeenCalledWith({
      id: 'hall_tablet', name: 'Hall tablet', app: 'freekiosk', ref: '',
      transport: 'rest', address: '192.0.2.40', api_key: 'secret-key',
    }));
  });

  it('looks for FreeKiosk only when asked, and fills in the address it found; the key stays typed', async () => {
    mocks.lookForFreeKiosk.mockResolvedValue({
      found: [
        { address: '192.0.2.40', port: 8080, name: 'hallway-tab', version: '2.1.1', needs_key: false },
        { address: '192.0.2.41', port: 8181, name: '', version: '', needs_key: true },
      ],
      subnets: ['192.0.2.0/24'], port: 8080, bridge: false,
    });
    render(<AdoptKiosk />);
    await screen.findByRole('list', { name: 'Screen apps found' });
    await waitFor(() => expect(screen.getByRole('option', { name: 'REST API (address + API key)' })).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Look for FreeKiosk on this network' })).toBeNull();
    fireEvent.change(screen.getByLabelText(/^How Homeframe reaches it/), { target: { value: 'rest' } });
    expect(mocks.lookForFreeKiosk).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Look for FreeKiosk on this network' }));
    const list = await screen.findByRole('list', { name: 'FreeKiosk tablets that answered' });
    expect(mocks.lookForFreeKiosk).toHaveBeenCalledTimes(1);
    expect(within(list).getByText('FreeKiosk with an API key')).toBeTruthy();
    await screen.findByText('2 FreeKiosk tablets answered.');

    fireEvent.click(within(list).getByRole('button', { name: 'Use hallway-tab' }));
    expect((screen.getByLabelText(/^Tablet address/) as HTMLInputElement).value).toBe('192.0.2.40');
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('hallway-tab');
    expect((screen.getByLabelText(/^API key/) as HTMLInputElement).value).toBe('');
    fireEvent.click(within(list).getByRole('button', { name: 'Use FreeKiosk with an API key' }));
    expect((screen.getByLabelText(/^Tablet address/) as HTMLInputElement).value).toBe('192.0.2.41:8181');
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('hallway-tab');
  });

  it('says where it looked when no FreeKiosk answered, and when it cannot look', async () => {
    mocks.lookForFreeKiosk.mockResolvedValueOnce({ found: [], subnets: ['192.0.2.0/24'], port: 8080, bridge: false });
    mocks.lookForFreeKiosk.mockResolvedValueOnce({ found: [], subnets: [], port: 8080, bridge: true });
    render(<AdoptKiosk />);
    await screen.findByRole('list', { name: 'Screen apps found' });
    await waitFor(() => expect(screen.getByRole('option', { name: 'REST API (address + API key)' })).toBeTruthy());
    fireEvent.change(screen.getByLabelText(/^How Homeframe reaches it/), { target: { value: 'rest' } });
    const look = screen.getByRole('button', { name: 'Look for FreeKiosk on this network' });
    fireEvent.click(look);
    await screen.findByText(/^No FreeKiosk answered on 192\.0\.2\.0\/24\./);
    await waitFor(() => expect((look as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(look);
    await screen.findByText(/runs on Docker’s own network/);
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

  it('adopts a Kiosk Satellite from Home Assistant with its remote admin password', async () => {
    mocks.kioskFound.mockResolvedValue({
      found: [{
        app: 'kiosk_satellite', ref: 'dev1', name: 'Kitchen kiosk', detail: 'light.ks_kitchen_screen',
        address: 'http://192.0.2.40:2324',
      }],
      mqtt_connected: true,
      ha_connected: true,
    });
    mocks.testKiosk.mockResolvedValue({ ok: true, ref: 'dev1', status: { online: true, battery_level: null }, sets_page: true });
    mocks.adoptKiosk.mockResolvedValue({
      panel: { id: 'kitchen_kiosk', name: 'Kitchen kiosk' }, token: 'tok', kiosk_url: 'http://hf.example.com/panel?token=tok',
      device_configured: true, device_error: null, note: 'Kiosk Satellite has been sent this screen’s page, which pairs it.',
    });
    render(<AdoptKiosk />);

    const found = await screen.findByRole('list', { name: 'Screen apps found' });
    fireEvent.click(within(found).getByRole('button', { name: 'Adopt Kitchen kiosk' }));
    expect((screen.getByLabelText('Screen') as HTMLSelectElement).value).toBe('dev1');
    expect((screen.getByLabelText(/^Remote admin address/) as HTMLInputElement).placeholder).toBe('http://192.0.2.40:2324');
    fireEvent.change(screen.getByLabelText(/^Remote admin password/), { target: { value: 'secret' } });

    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    await screen.findByText('Kiosk Satellite answered.');
    expect(mocks.testKiosk).toHaveBeenCalledWith({ app: 'kiosk_satellite', ref: 'dev1', password: 'secret' });

    fireEvent.click(screen.getByRole('button', { name: 'Add screen' }));
    await waitFor(() => expect(mocks.adoptKiosk).toHaveBeenCalledWith({
      id: 'kitchen_kiosk', name: 'Kitchen kiosk', app: 'kiosk_satellite', ref: 'dev1', password: 'secret',
    }));
  });

  it('says a Kiosk Satellite without its password has its page set by hand', async () => {
    mocks.kioskFound.mockResolvedValue({
      found: [{ app: 'kiosk_satellite', ref: 'dev1', name: 'Kitchen kiosk', detail: 'light.ks_kitchen_screen', address: null }],
      mqtt_connected: true,
      ha_connected: true,
    });
    mocks.testKiosk.mockResolvedValue({ ok: true, ref: 'dev1', status: { online: true }, sets_page: false });
    render(<AdoptKiosk />);
    const found = await screen.findByRole('list', { name: 'Screen apps found' });
    fireEvent.click(within(found).getByRole('button', { name: 'Adopt Kitchen kiosk' }));
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    await screen.findByText(/set its page by hand/);
    expect(mocks.testKiosk).toHaveBeenCalledWith({ app: 'kiosk_satellite', ref: 'dev1' });
    expect(screen.getByRole('link', { name: 'Setting up Kiosk Satellite' }).getAttribute('href')).toBe('#help/kiosk-satellite');
  });

  it('picks the Home Assistant device of a Kiosk Satellite found on the network', async () => {
    mocks.kioskFound.mockResolvedValue({
      found: [{
        app: 'kiosk_satellite', ref: 'dev1', name: 'Kitchen kiosk', detail: 'light.ks_kitchen_screen',
        address: 'http://192.0.2.40:2324',
      }],
      mqtt_connected: true,
      ha_connected: true,
    });
    render(<AdoptKiosk prefill={{ address: '192.0.2.40', name: 'Kitchen', round: 1 }} />);
    await waitFor(() => expect((screen.getByLabelText('Screen') as HTMLSelectElement).value).toBe('dev1'));
    expect((screen.getByLabelText('App') as HTMLSelectElement).value).toBe('kiosk_satellite');
  });

  it('says when there is no broker', async () => {
    mocks.kioskFound.mockResolvedValue({ found: [], mqtt_connected: false, ha_connected: false });
    render(<AdoptKiosk />);
    expect(await screen.findByText(/not connected to an MQTT broker/)).toBeTruthy();
  });
});
