/**
 * People → Permissions (docs/PERMISSIONS.md): a profile per screen and per
 * person, saved only when changed; Kid and Guest never offered scenes or the
 * locks; a guest's last day; Simple's lock switch behind a warning; Preview as
 * opens the board with `?as=`; the last refusals in words.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  }
  return { ApiError: MockApiError, api: { getPermissions: vi.fn(), savePermissions: vi.fn() } };
});

import { api, type PermissionsView } from '../api';
import { Permissions } from './Permissions';

const mocked = api as unknown as Record<'getPermissions' | 'savePermissions', ReturnType<typeof vi.fn>>;

const KINDS = ['lights', 'switches', 'fans', 'covers', 'climate', 'media', 'lists', 'calendars', 'vacuums', 'scenes'];

function view(config: Partial<PermissionsView['config']> = {}, refusals: PermissionsView['refusals'] = []): PermissionsView {
  return {
    config: {
      screens: {}, people: {}, options: {}, simple_locks: false, guest_queue_limit: 3, guest_badges: false, revision: 1,
      ...config,
    },
    profiles: [
      { id: 'admin', restricted: false, never_locks: false, kinds: null, music: 'full' },
      { id: 'adult', restricted: false, never_locks: false, kinds: null, music: 'full' },
      { id: 'kid', restricted: true, never_locks: true, kinds: ['lights', 'switches', 'fans', 'covers', 'media', 'lists'], music: 'full' },
      { id: 'guest', restricted: true, never_locks: true, kinds: ['lights', 'climate', 'fans'], music: 'queue' },
      { id: 'simple', restricted: true, never_locks: false, kinds: null, music: 'full' },
    ],
    kinds: KINDS.map((id) => ({ id, domains: [], forbidden_for: id === 'scenes' ? ['guest', 'kid'] : [] })),
    screens: [
      { key: 'panel:kitchen', name: 'Kitchen', kind: 'panel', room: 'kitchen', board_id: 'kitchen' },
      { key: 'tv:den', name: 'Den TV', kind: 'tv', room: 'den', board_id: null },
      { key: 'visitors', name: 'Visitors on your Wi-Fi', kind: 'visitors', room: null, board_id: null },
    ],
    people: [
      { id: 'person_alex', name: 'Alex', kid: false, accounts: ['Alex'] },
      { id: 'kid_sam', name: 'Sam', kid: true, accounts: [] },
    ],
    rooms: [{ id: 'kitchen', name: 'Kitchen' }, { id: 'den', name: 'Den' }],
    refusals,
    today: '2026-12-02',
  };
}

beforeEach(() => {
  mocked.getPermissions.mockResolvedValue(view());
  mocked.savePermissions.mockImplementation(async (config) => view(config));
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('Permissions', () => {
  it('says nothing has changed until a profile is chosen, and has nothing to save', async () => {
    render(<Permissions />);
    expect(await screen.findByText(/Every screen and person is Adult/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('saves a screen\'s new profile, and only what is not Adult', async () => {
    render(<Permissions />);
    const select = await screen.findByRole('combobox', { name: 'Profile for Kitchen' });
    fireEvent.change(select, { target: { value: 'kid' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Profile for Alex' }), { target: { value: 'simple' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0]).toMatchObject({
      screens: { 'panel:kitchen': { profile: 'kid' } },
      people: { person_alex: { profile: 'simple' } },
      revision: 1,
    });
    expect(await screen.findByText(/Saved/)).toBeTruthy();
  });

  it('asks for a guest\'s last day, and says when it has passed', async () => {
    mocked.getPermissions.mockResolvedValue(view({ screens: { 'tv:den': { profile: 'guest', expires: '2026-11-30' } } }));
    render(<Permissions />);
    const day = await screen.findByLabelText('Last day for Den TV');
    expect((day as HTMLInputElement).value).toBe('2026-11-30');
    expect(screen.getByText(/Ended: it can do nothing/)).toBeTruthy();
  });

  it('never offers Kid or Guest scenes or the locks, and says so', async () => {
    render(<Permissions />);
    for (const profile of ['Kid', 'Guest']) {
      const group = await screen.findByRole('group', { name: profile });
      expect(within(group).queryByRole('checkbox', { name: 'Scenes, scripts and buttons' })).toBe(null);
      expect(within(group).getByText(/never available to this profile/)).toBeTruthy();
    }
    const simple = screen.getByRole('group', { name: 'Simple' });
    expect(within(simple).getByRole('checkbox', { name: 'Scenes, scripts and buttons' })).toBeTruthy();
  });

  it('puts Simple\'s locks behind a warning', async () => {
    render(<Permissions />);
    const locks = await screen.findByRole('checkbox', { name: 'Allow locks, the alarm and the garage' });
    expect(screen.queryByText(/can then unlock the doors/)).toBe(null);
    fireEvent.click(locks);
    expect(screen.getByText(/can then unlock the doors/)).toBeTruthy();
  });

  it('gives a kid TV hours', async () => {
    render(<Permissions />);
    const kid = await screen.findByRole('group', { name: 'Kid' });
    fireEvent.click(within(kid).getByRole('button', { name: 'Add hours' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0].options.kid.media_hours).toEqual([{ start: '16:00', end: '19:30' }]);
  });

  it('previews a screen as its profile', async () => {
    mocked.getPermissions.mockResolvedValue(view({ screens: { 'panel:kitchen': { profile: 'kid' } } }));
    render(<Permissions />);
    fireEvent.click(await screen.findByRole('button', { name: 'Preview Kitchen as it is now' }));
    const frame = screen.getByTitle(/Kitchen at day/) as HTMLIFrameElement;
    expect(frame.getAttribute('src')).toContain('as=panel%3Akitchen');
    expect(screen.getByText('Preview as Kid')).toBeTruthy();
  });

  it('points to People when there is nobody to give a profile', async () => {
    mocked.getPermissions.mockResolvedValue({ ...view(), people: [] });
    render(<Permissions />);
    const link = await screen.findByRole('link', { name: 'Go to People' });
    expect(link.getAttribute('href')).toBe('#/people');
  });

  it('lists the last refusals in words', async () => {
    mocked.getPermissions.mockResolvedValue(view({}, [
      { at: '2026-12-02T10:00:00+00:00', sentence: 'The screen “Kitchen” (Kid) was not allowed to use “Front door”.', profile: 'kid' },
    ]));
    render(<Permissions />);
    expect(await screen.findByText(/was not allowed to use “Front door”/)).toBeTruthy();
  });

  it('says why when it cannot load, and tries again', async () => {
    const { ApiError } = await import('../api');
    mocked.getPermissions.mockRejectedValueOnce(new (ApiError as unknown as new (m: string, s: number) => Error)('down', 503));
    render(<Permissions />);
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('combobox', { name: 'Profile for Kitchen' })).toBeTruthy();
  });
  it('gives a screen queue-only music, play next, and the guest rules (#67)', async () => {
    render(<Permissions />);
    const music = await screen.findByRole('combobox', { name: 'Music for Kitchen' });
    expect(within(music).getByRole('option', { name: 'As the profile (Full control)' })).toBeTruthy();
    fireEvent.change(music, { target: { value: 'queue' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Guests on Kitchen may put a song next' }));
    fireEvent.change(screen.getByRole('spinbutton', { name: /Guest songs waiting/ }), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /Show who added each guest song/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0]).toMatchObject({
      screens: { 'panel:kitchen': { profile: 'adult', music: 'queue', play_next: true } },
      guest_queue_limit: 5,
      guest_badges: true,
    });
  });

  it('offers play next only where the music is queue only, a guest\'s by default', async () => {
    render(<Permissions />);
    await screen.findByRole('combobox', { name: 'Music for Kitchen' });
    expect(screen.queryByRole('checkbox', { name: 'Guests on Kitchen may put a song next' })).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Profile for Kitchen' }), { target: { value: 'guest' } });
    expect(screen.getByRole('checkbox', { name: 'Guests on Kitchen may put a song next' })).toBeTruthy();
    expect(within(screen.getByRole('combobox', { name: 'Music for Kitchen' }))
      .getByRole('option', { name: 'As the profile (Queue only)' })).toBeTruthy();
    fireEvent.change(screen.getByRole('combobox', { name: 'Music for Alex' }), { target: { value: 'none' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    const saved = mocked.savePermissions.mock.lastCall?.[0];
    expect(saved.screens['panel:kitchen']).toEqual({ profile: 'guest' });
    expect(saved.people.person_alex).toEqual({ profile: 'adult', music: 'none' });
  });
});
