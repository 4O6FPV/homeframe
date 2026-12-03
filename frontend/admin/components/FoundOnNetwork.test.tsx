/**
 * "Found on your network": each device one click from its guide, what the
 * server already has marked, and an empty list explained when the server
 * cannot hear the network.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { FoundScreen, ScreenWaiting } from '../api';

const mocks = vi.hoisted(() => ({ foundScreens: vi.fn(), hideFound: vi.fn(), unhideFound: vi.fn() }));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { FoundOnNetwork, prefillFor, waitingTitle, waitingWithCode } from './FoundOnNetwork';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const device = (over: Partial<FoundScreen>): FoundScreen => ({
  address: '192.0.2.50', name: 'Living Room TV', kind: 'tv', flow: 'tv', model: 'Chromecast',
  services: [], adb: '', pairing_open: false, known: null, found_by: ['mdns'], key: 'tv@192.0.2.50', ...over,
});

describe('screens found on the network', () => {
  beforeEach(() => vi.clearAllMocks());

  it('hands each new device to its guide, with where it is', async () => {
    mocks.foundScreens.mockResolvedValue({ network_mode: 'host', note: '', subnets: [], devices: [
      device({ adb: '192.0.2.50:37123' }),
      device({ address: '192.0.2.70', name: 'SM-T220', kind: 'tablet', flow: 'tablet', model: '', adb: '192.0.2.70:41000' }),
      device({ address: '192.0.2.83', name: 'kitchen-screen', kind: 'computer', flow: 'pi', model: '' }),
      device({ address: '192.0.2.81', name: 'Hall e-ink', kind: 'eink', flow: null, model: '' }),
      device({ address: '192.0.2.90', name: 'Den TV', known: { type: 'tv', id: 'den', name: 'Den TV' } }),
    ] });
    const onSetUp = vi.fn();
    render(<FoundOnNetwork onSetUp={onSetUp} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Set up as a TV' }));
    expect(onSetUp).toHaveBeenLastCalledWith({ flow: 'tv', address: '192.0.2.50:37123', name: 'Living Room TV' });
    fireEvent.click(screen.getByRole('button', { name: 'Set up as a tablet' }));
    expect(onSetUp).toHaveBeenLastCalledWith({ flow: 'tablet', address: '192.0.2.70:41000', name: 'SM-T220' });
    fireEvent.click(screen.getByRole('button', { name: 'Set up as a wall screen' }));
    expect(onSetUp).toHaveBeenLastCalledWith({ flow: 'pi', address: '192.0.2.83', name: 'kitchen-screen' });

    expect(screen.getByText('No guide for this yet')).toBeTruthy();
    // The name sits in a <bdi> inside the chip's sentence.
    expect(screen.getAllByText('Den TV').some((name) => name.closest('.hda-chip')?.textContent === 'Set up: Den TV')).toBe(true);
    expect(screen.getAllByRole('button', { name: /^Set up as/ })).toHaveLength(3);
  });

  it('says why the list is empty when the server cannot hear the network', async () => {
    mocks.foundScreens.mockResolvedValue({
      network_mode: 'bridge', devices: [], subnets: [],
      note: 'This server runs in a container on Docker’s own network, so it cannot hear devices announce themselves.',
    });
    render(<FoundOnNetwork onSetUp={() => undefined} />);
    expect(await screen.findByText(/cannot hear devices announce themselves/)).toBeTruthy();
    expect(screen.getByText(/Nothing found right now/)).toBeTruthy();
  });

  it('scans again on request, asking the server to look now', async () => {
    mocks.foundScreens.mockResolvedValue({ network_mode: 'host', note: '', subnets: [], devices: [] });
    render(<FoundOnNetwork onSetUp={() => undefined} />);
    await screen.findByText(/Nothing found right now/);
    expect(mocks.foundScreens).toHaveBeenLastCalledWith(false);
    fireEvent.click(screen.getByRole('button', { name: 'Scan again' }));
    expect(mocks.foundScreens).toHaveBeenCalledTimes(2);
    expect(mocks.foundScreens).toHaveBeenLastCalledWith(true);
  });

  it('says how each was found and where the server looked directly', async () => {
    mocks.foundScreens.mockResolvedValue({
      network_mode: 'host', subnets: ['192.0.2.0/24', '198.51.100.0/24'],
      note: "Announcements don't cross networks, so this server also looked directly on 192.0.2.0/24 and 198.51.100.0/24.",
      devices: [
        device({ found_by: ['probe'] }),
        device({ address: '192.0.2.60', name: 'Den TV', found_by: ['mdns', 'probe'] }),
      ],
    });
    render(<FoundOnNetwork onSetUp={() => undefined} />);
    expect(await screen.findByText(/also looked directly on 192.0.2.0\/24 and 198.51.100.0\/24/)).toBeTruthy();
    expect(screen.getByText('answered a knock')).toBeTruthy();
    expect(screen.getByText('announced · answered a knock')).toBeTruthy();
  });

  it('hides a device that will never be a screen, and shows and unhides it again', async () => {
    mocks.foundScreens.mockResolvedValue({ network_mode: 'host', note: '', subnets: [], hidden: [], devices: [
      device({ name: 'Built-in Google TV', key: 'cast:0a1b2c3d' }),
      device({ address: '192.0.2.90', name: 'Den TV', key: 'tv@192.0.2.90', known: { type: 'tv', id: 'den', name: 'Den TV' } }),
    ] });
    mocks.hideFound.mockResolvedValue({ hidden: ['cast:0a1b2c3d'] });
    mocks.unhideFound.mockResolvedValue({ hidden: [] });
    render(<FoundOnNetwork onSetUp={() => undefined} />);

    // What is set up already has nothing to hide.
    expect(screen.queryByRole('button', { name: 'Hide Den TV' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Hide Built-in Google TV' }));
    expect(mocks.hideFound).toHaveBeenCalledWith('cast:0a1b2c3d');
    expect(screen.queryByText('Built-in Google TV')).toBeNull();
    expect(screen.getByText(/1 hidden/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Show' }));
    expect(screen.getByText('Built-in Google TV')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Unhide Built-in Google TV' }));
    expect(mocks.unhideFound).toHaveBeenCalledWith('cast:0a1b2c3d');
    expect(screen.queryByText(/1 hidden/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Hide Built-in Google TV' })).toBeTruthy();
  });

  it('lists what was hidden before, and puts a row back when the server refuses', async () => {
    mocks.foundScreens.mockResolvedValue({ network_mode: 'host', note: '', subnets: [], devices: [
      device({ address: '192.0.2.70', name: 'Nest display', key: 'tv@192.0.2.70' }),
    ], hidden: [device({})] });
    mocks.hideFound.mockRejectedValue(new Error('offline'));
    render(<FoundOnNetwork onSetUp={() => undefined} />);

    expect(await screen.findByText(/1 hidden/)).toBeTruthy();
    expect(screen.queryByText(/Nothing found right now/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Hide Nest display' }));
    expect(screen.getByText(/2 hidden/)).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/1 hidden/)).toBeTruthy());
    expect(screen.getByText('Nest display')).toBeTruthy();
    expect(screen.getByText('Could not ask the server.')).toBeTruthy();
  });

  it('a TV without Wireless debugging is set up from its address alone', () => {
    expect(prefillFor(device({}))).toEqual({ flow: 'tv', address: '192.0.2.50', name: 'Living Room TV' });
    expect(prefillFor(device({ flow: null }))).toBeNull();
  });
});

describe('devices showing a pairing code (#108)', () => {
  beforeEach(() => vi.clearAllMocks());

  const phone: ScreenWaiting = {
    kind: 'tablet', kind_label: 'The Homeframe app (Android phone or tablet)', label: 'moto g play - 2024',
    address: '192.0.2.111', expires_in: 540, waiting_s: 5, shown: null, code: 'XKN-KF6', use: 'personal', form: 'phone',
  };
  const pi: ScreenWaiting = {
    kind: 'agent', kind_label: 'A wall screen', label: 'Raspberry Pi 5', address: '192.0.2.7', expires_in: 540, waiting_s: 5, shown: true,
  };

  it('lists them at once, before the look across the network answers', async () => {
    // The look takes up to half a minute; it has not answered here.
    mocks.foundScreens.mockReturnValue(new Promise(() => undefined));
    const onSetUp = vi.fn();
    render(<FoundOnNetwork onSetUp={onSetUp} waiting={[phone, pi]} />);
    expect(screen.getByText('Looking… (up to half a minute)')).toBeTruthy();
    const card = screen.getByText('Homeframe app on moto g play - 2024').closest('li') as HTMLElement;
    expect(card.textContent).toContain('XKN-KF6');
    expect(card.textContent).toContain('192.0.2.111');
    fireEvent.click(screen.getByRole('button', { name: 'Set up Homeframe app on moto g play - 2024' }));
    expect(onSetUp).toHaveBeenCalledWith({ flow: 'code', address: '192.0.2.111', name: 'moto g play - 2024', code: 'XKN-KF6' });
    // A Pi has its own list above, and is never offered by a code.
    expect(screen.queryByText(/Raspberry Pi 5/)).toBeNull();
  });

  it('says nothing is found only when nothing waits either', async () => {
    mocks.foundScreens.mockResolvedValue({ network_mode: 'host', note: '', subnets: [], devices: [] });
    render(<FoundOnNetwork onSetUp={() => undefined} waiting={[{ ...phone, kind: 'tv', label: 'Chromecast', code: 'ACD-3FG' }]} />);
    await waitFor(() => expect(mocks.foundScreens).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText('Looking… (up to half a minute)')).toBeNull());
    expect(screen.getByText('Homeframe TV app on Chromecast')).toBeTruthy();
    expect(screen.queryByText(/Nothing found right now/)).toBeNull();
  });

  it('names each kind', () => {
    expect(waitingTitle(phone)).toBe('Homeframe app on moto g play - 2024');
    expect(waitingTitle({ ...phone, kind: 'browser', label: 'Chrome on Linux' })).toBe('Browser: Chrome on Linux');
    expect(waitingTitle({ ...phone, kind: 'tv', label: '' })).toBe('Homeframe TV app');
    expect(waitingWithCode([phone, pi, { ...phone, code: undefined }])).toEqual([phone]);
  });
});
