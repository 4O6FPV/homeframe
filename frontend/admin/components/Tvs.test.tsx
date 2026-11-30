/**
 * A TV as a row of the Screens list and the TV app updates, against stubbed
 * APIs (adding one is the setup guide, TvSetup.test.tsx).
 *
 * What it pins is that a row carries the TV's live state
 * and only offers socket commands when the TV is connected, and that its room
 * and screensaver are the house's lists, saved where they are picked.
 */

import { statusScreen, WithHouseStatus } from '../lib/houseStatus.testutil';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { RoomInfo } from '../api';
import type { TvInfo } from '../tvhub';

const mocks = vi.hoisted(() => ({
  createTv: vi.fn(),
  updateTv: vi.fn(),
  saveConfig: vi.fn(),
  rotateTvToken: vi.fn(),
  idleQueue: vi.fn(),
  deployWhenIdle: vi.fn(),
  command: vi.fn(),
  listRooms: vi.fn(),
  confirmDialog: vi.fn(),
}));
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  const { listRooms: _rooms, confirmDialog: _confirm, ...hub } = mocks;
  return { ...real, tvHub: { ...real.tvHub, ...hub } };
});
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, listRooms: mocks.listRooms } };
});
vi.mock('./ui/confirm', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./ui/confirm')>()),
  confirmDialog: mocks.confirmDialog,
}));

import { TvRow, Updates } from './Tvs';
import { choose, openMenu } from './menu.testutil';

const ROOMS: RoomInfo[] = [
  { id: 'office', name: 'Office', occupancy_sources: [] },
  { id: 'bedroom', name: 'The bedroom', occupancy_sources: [] },
];
const PROFILE = {
  name: '', enabled: true, albums: [], memories: false, start_after_minutes: 10, interval_seconds: 30,
  effect: 'crossfade_pan', style: 'window', show_clock: true, show_weather: true, show_next_event: true, used_by: [],
} as const;

const OFFICE: TvInfo = {
  id: 'office',
  room: 'office',
  name: 'Office',
  config: { layout: 'frame', theme: 'night', accent: '#e0a040' },
  last_seen: Date.now() / 1000 - 5,
  last_ip: '192.0.2.50',
  adb_port: 5555,
  app_version: '1.4.2',
  state: { home_visible: true, ha_connected: true },
  apps: [],
  created: 0,
  online: true,
  connected: true,
};
const GARAGE: TvInfo = {
  ...OFFICE,
  id: 'garage',
  room: 'garage',
  name: 'Garage',
  last_seen: 0,
  last_ip: '',
  app_version: '',
  state: {},
  online: false,
  connected: false,
};

/** The verdict comes from the house status (backend core/screen_status.py). */
function verdict(tv: TvInfo) {
  if (!tv.app_version) return statusScreen({ id: tv.id, source: 'tv', kind: 'tv', state: 'setup', detail: 'Install the Homeframe app on it from its page.' });
  if (!tv.connected) return statusScreen({ id: tv.id, source: 'tv', kind: 'tv', state: 'offline', detail: 'It may be switched off at the wall, or off the network.' });
  if (tv.state?.awake === false) return statusScreen({ id: tv.id, source: 'tv', kind: 'tv', state: 'asleep', detail: 'Its screen is off.' });
  return statusScreen({ id: tv.id, source: 'tv', kind: 'tv', state: 'working', detail: 'On its home screen.' });
}

function row(tv: TvInfo, onChanged = vi.fn(), onIssued = vi.fn()) {
  render(
    <WithHouseStatus screens={[verdict(tv)]}>
    <table><tbody>
      <TvRow
        tv={tv}
        rooms={ROOMS}
        roomName={(id) => ROOMS.find((r) => r.id === id)?.name ?? String(id)}
        columns={9}
        onChanged={onChanged}
        onIssued={onIssued}
      />
    </tbody></table>
    </WithHouseStatus>,
  );
  return { el: screen.getAllByRole('row')[0]!, onChanged, onIssued };
}

beforeEach(() => {
  mocks.idleQueue.mockResolvedValue({ queued: [] });
  mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
});
afterEach(() => {
  for (const fn of Object.values(mocks)) fn.mockReset();
  window.location.hash = '';
});

describe('a TV in the Screens list', () => {
  it("shows its live state, and only offers commands while it is connected", () => {
    const { el } = row(OFFICE);
    expect(within(el).getByText('Working')).toBeTruthy();
    expect(within(el).getByText('On its home screen.')).toBeTruthy();
    expect(within(el).getByText('1.4.2')).toBeTruthy();
    openMenu(el);
    expect(screen.getByRole('menuitem', { name: 'Start the slideshow' }).getAttribute('aria-disabled')).toBeNull();
  });

  it('says a sleeping TV is asleep, not watching whatever was last in front', () => {
    const { el } = row({ ...OFFICE, state: { awake: false, home_visible: false, foreground: 'Homeframe' } });
    expect(within(el).getByText('Asleep')).toBeTruthy();
    expect(within(el).queryByText(/Watching/)).toBeNull();
  });

  it('greys out the socket commands for an offline TV, and the remote until it has an address', () => {
    const { el } = row(GARAGE);
    expect(within(el).getByText('Setting up')).toBeTruthy();
    expect(within(el).getByText(/Homeframe not installed yet/)).toBeTruthy();
    // Its page resumes the setup guide.
    expect(within(el).getByRole('link', { name: 'Finish setting up' }).getAttribute('href')).toBe('#/screens/tv/garage');
    expect((within(el).getByRole('button', { name: 'Remote' }) as HTMLButtonElement).disabled).toBe(true);
    // A room the house no longer has still shows, rather than silently becoming the first one.
    expect((within(el).getByRole('combobox', { name: 'Room of Garage' }) as HTMLSelectElement).value).toBe('garage');
    openMenu(el);
    expect(screen.getByRole('menuitem', { name: 'Start the slideshow' }).getAttribute('aria-disabled')).toBe('true');
    expect(screen.getByRole('menuitem', { name: 'Show a message' }).getAttribute('aria-disabled')).toBe('true');
  });

  it('sends a command and says whether the TV heard it', async () => {
    mocks.command.mockResolvedValue({ sent: ['office'] });
    const { el } = row(OFFICE);
    choose(el, 'Start the slideshow');
    await waitFor(() => expect(mocks.command).toHaveBeenCalledWith('office', 'start_screensaver', {}));
    expect(await within(el).findByText('Sent.')).toBeTruthy();
  });

  it('moves to another of the house rooms', async () => {
    mocks.updateTv.mockResolvedValue({ ...OFFICE, room: 'bedroom' });
    const { el, onChanged } = row(OFFICE);
    fireEvent.change(within(el).getByRole('combobox', { name: 'Room of Office' }), { target: { value: 'bedroom' } });
    await waitFor(() => expect(mocks.updateTv).toHaveBeenCalledWith('office', { room: 'bedroom' }));
    expect(await within(el).findByText('Office is in The bedroom.')).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
  });

  it('hands a rotated token to the list to show once, only after confirming', async () => {
    mocks.confirmDialog.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    mocks.rotateTvToken.mockResolvedValue({ id: 'office', token: 'tok-new' });
    const { el, onIssued } = row(OFFICE);
    choose(el, 'New token');
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalledTimes(1));
    expect(mocks.rotateTvToken).not.toHaveBeenCalled();
    choose(el, 'New token');
    await waitFor(() => expect(onIssued).toHaveBeenCalledWith({ id: 'office', token: 'tok-new' }));
  });

  it("links to its own page, in the URL", () => {
    const { el } = row(OFFICE);
    expect(within(el).getByRole('link', { name: 'Office' }).getAttribute('href')).toBe('#/screens/tv/office');
    expect(within(el).getByRole('link', { name: 'Open Office' }).getAttribute('href')).toBe('#/screens/tv/office');
  });
});

describe('TV app updates', () => {
  it('says which build the TVs run', () => {
    render(<Updates tvs={[OFFICE, GARAGE]} onChanged={vi.fn()} />);
    expect(screen.getByText(/Homeframe 1\.4\.2 on the TVs/)).toBeTruthy();
  });

  it('keeps a fresh queue when the first read of it lands late', async () => {
    let answer: (value: { queued: string[] }) => void = () => {};
    mocks.idleQueue.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    mocks.deployWhenIdle.mockResolvedValue({ queued: ['office'] });
    render(<Updates tvs={[OFFICE]} onChanged={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Update when idle' }));
    expect(await screen.findByText(/Waiting to update when idle: Office/)).toBeTruthy();
    answer({ queued: [] });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByText(/Waiting to update when idle: Office/)).toBeTruthy();
  });

  it('queues an update for when each TV is idle', async () => {
    mocks.deployWhenIdle.mockResolvedValue({ queued: ['living_room', 'office'] });
    render(<Updates tvs={[OFFICE]} onChanged={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Update when idle' }));
    expect(await screen.findByText(/Queued: Living room, Office\./)).toBeTruthy();
    expect(await screen.findByText(/Waiting to update when idle: Living room, Office/)).toBeTruthy();
  });
});
