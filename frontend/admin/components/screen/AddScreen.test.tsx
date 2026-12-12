import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  listPanels: vi.fn(async () => ({ panels: [] })),
  createPanel: vi.fn(),
  getFrame: vi.fn(),
  putFrame: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

// The guides have their own tests; here the flow only routes to them.
vi.mock('../FoundOnNetwork', () => ({ FoundOnNetwork: () => <p>found on the network</p> }));
vi.mock('./Waiting', () => ({ WaitingToBeSetUp: () => <p>waiting to be set up</p>, useWaiting: () => [] }));
vi.mock('./PairQr', () => ({ PairQr: () => <p>the QR code</p> }));
vi.mock('./GetTheApp', () => ({ GetTheApp: () => <p>download the app</p> }));
vi.mock('../PairByCode', () => ({ PairByCode: () => <p>type the code</p> }));
vi.mock('../pi/PiPaths', () => ({ AddPi: () => <p>the Pi guide</p> }));
vi.mock('../pc/PcPaths', () => ({ AddPc: () => <p>the mini PC guide</p> }));
vi.mock('../TabletSetup', () => ({ AddTablet: () => <p>the tablet guide</p> }));
vi.mock('../FullyDevice', () => ({ AddFully: () => <p>Fully Kiosk</p> }));
vi.mock('../TvSetup', () => ({ AddTv: () => <p>the TV guide</p> }));
vi.mock('./AdoptKiosk', () => ({ AdoptKiosk: () => <p>the kiosk app guide</p> }));
vi.mock('./OwnedDevices', () => ({ OwnedDevices: () => <p>devices people already own</p> }));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import { AddScreen } from './AddScreen';

registerCatalog('en', adminWords);

describe('one Add a screen flow', () => {
  it('starts with what is waiting, the kinds, and the code', () => {
    render(<AddScreen />);
    expect(screen.getByText('found on the network')).toBeTruthy();
    const kinds = screen.getByRole('region', { name: 'Or choose the device' });
    const links = within(kinds).getAllByRole('link');
    // Raspberry Pi, mini PC, tablet, TV first; then the rest.
    expect(links.slice(0, 4).map((link) => link.textContent)).toEqual([
      expect.stringMatching(/^Raspberry Pi/), expect.stringMatching(/^Mini PC/), expect.stringMatching(/^Tablet/), expect.stringMatching(/^TV/),
    ]);
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '#/screens/add/pi', '#/screens/add/pc', '#/screens/add/tablet', '#/screens/add/tv', '#/screens/add/kiosk', '#/screens/add/owned', '#/people/accounts', '#/screens/eink', '#/screens/esp', '#/screens/add/browser',
    ]);
    expect(screen.getByText('type the code')).toBeTruthy();
    expect(screen.getByText('the QR code')).toBeTruthy();
    expect(screen.getByText('download the app')).toBeTruthy();
    // Only the chooser: no guide is open yet.
    expect(screen.queryByText('the Pi guide')).toBeNull();
  });

  it('opens only the kind chosen, with the way back', () => {
    render(<AddScreen arg="tablet" />);
    expect(screen.getByText('the tablet guide')).toBeTruthy();
    expect(screen.getByText('Fully Kiosk')).toBeTruthy();
    expect(screen.queryByText('the TV guide')).toBeNull();
    expect(screen.getByRole('link', { name: 'All kinds of screen' }).getAttribute('href')).toBe('#/screens/add');
  });

  it('opens the kiosk app guide', () => {
    render(<AddScreen arg="kiosk" />);
    expect(screen.getByText('the kiosk app guide')).toBeTruthy();
    expect(screen.queryByText('the tablet guide')).toBeNull();
  });

  it('opens the guide for a device somebody already owns', () => {
    render(<AddScreen arg="owned" />);
    expect(screen.getByText('devices people already own')).toBeTruthy();
    expect(screen.queryByText('the kiosk app guide')).toBeNull();
  });

  it('opens the mini PC guide', () => {
    render(<AddScreen arg="pc" />);
    expect(screen.getByText('the mini PC guide')).toBeTruthy();
    expect(screen.queryByText('the Pi guide')).toBeNull();
  });

  it('keeps the old addresses working', () => {
    render(<AddScreen arg="code" />);
    expect(screen.getByText('type the code')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Set one up by hand' })).toBeTruthy();
  });
});

describe('adopting a Pi that waits', () => {
  it('asks for the code on its screen', () => {
    render(<AddScreen arg="adopt" />);
    expect(screen.getByText('type the code')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'All kinds of screen' })).toBeTruthy();
  });
});

describe('a browser set up by hand', () => {
  it('can be made a Frame as it is made', async () => {
    const defaults = { albums: [], transition: 'crossfade' };
    mocks.createPanel.mockResolvedValue({ panel: { id: 'hall-frame', name: 'Hall frame' }, token: 'never-shown', kiosk_url: 'http://192.0.2.10/k', note: '' });
    mocks.getFrame.mockResolvedValue({ frame: null, defaults, paused: false, page_dims: false, house_night: false });
    mocks.putFrame.mockResolvedValue({ id: 'hall-frame', name: 'Hall frame', frame: defaults });
    render(<AddScreen arg="browser" />);
    const byHand = screen.getByRole('region', { name: 'Set one up by hand' });
    fireEvent.change(within(byHand).getByPlaceholderText('Hall screen'), { target: { value: 'Hall frame' } });
    fireEvent.click(within(byHand).getByRole('checkbox', { name: 'Make it a Frame (photos, nothing to touch)' }));
    fireEvent.click(within(byHand).getByRole('button', { name: 'Add screen' }));
    await waitFor(() => expect(mocks.putFrame).toHaveBeenCalledWith('hall-frame', defaults));
    expect(mocks.createPanel).toHaveBeenCalledWith({ id: 'hall_frame', name: 'Hall frame' });
    expect(await within(byHand).findByText(/Hall frame is made, as a Frame\./)).toBeTruthy();
  });
});
