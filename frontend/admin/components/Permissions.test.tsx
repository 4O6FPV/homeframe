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

  it('sets whom a profile may call on the intercom, as it comes unless chosen (#197)', async () => {
    render(<Permissions />);
    const guest = await screen.findByRole('combobox', { name: 'Intercom for Guest' });
    // As it comes: a Guest answers only, a Kid calls rooms and people.
    expect(within(guest).getByRole('option', { name: 'As the profile comes (Nobody: answers only)' })).toBeTruthy();
    const kid = screen.getByRole('combobox', { name: 'Intercom for Kid' });
    expect(within(kid).getByRole('option', { name: 'As the profile comes (Rooms and people)' })).toBeTruthy();
    expect(within(screen.getByRole('combobox', { name: 'Intercom for Simple' }))
      .getByRole('option', { name: 'As the profile comes (Rooms, people and everyone at once)' })).toBeTruthy();
    fireEvent.change(guest, { target: { value: 'rooms' } });
    fireEvent.change(kid, { target: { value: 'everyone' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    const saved = mocked.savePermissions.mock.lastCall?.[0];
    expect(saved.options.guest.intercom).toBe('rooms');
    expect(saved.options.kid.intercom).toBe('everyone');
    expect(saved.options.simple?.intercom).toBeUndefined();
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

  it('gives Kid and Guest a Voice section with the defaults ticked, and saves a change (#68)', async () => {
    render(<Permissions />);
    const kid = await screen.findByRole('group', { name: 'Kid' });
    const ticked = (group: HTMLElement, name: string) =>
      (within(group).getByRole('checkbox', { name }) as HTMLInputElement).checked;
    for (const name of ['Lights in the room', 'Timers', 'Weather', 'Time and date']) expect(ticked(kid, name)).toBe(true);
    for (const name of ['Fans in the room', 'Heating and cooling in the room', 'Shopping lists and notes']) {
      expect(ticked(kid, name)).toBe(false);
    }
    expect(within(kid).getByText(/Never by voice/)).toBeTruthy();
    expect(within(kid).getByRole('checkbox', { name: 'A grown-up’s voice gets full access' })).toBeTruthy();
    const guest = screen.getByRole('group', { name: 'Guest' });
    expect(ticked(guest, 'Lights in the room')).toBe(true);
    // Messages by voice (#70): a Kid is family, a Guest is not until ticked.
    const messages = 'Messages to the household (“tell Sam dinner’s ready”)';
    expect(ticked(kid, messages)).toBe(true);
    expect(ticked(guest, messages)).toBe(false);
    expect(within(guest).queryByRole('checkbox', { name: 'A grown-up’s voice gets full access' })).toBeNull();
    // Simple's voice is the house's own: no Voice section.
    expect(within(screen.getByRole('group', { name: 'Simple' })).queryByText(/Never by voice/)).toBeNull();

    fireEvent.click(within(kid).getByRole('checkbox', { name: 'Weather' }));
    fireEvent.click(within(kid).getByRole('checkbox', { name: 'Shopping lists and notes' }));
    fireEvent.click(within(guest).getByRole('checkbox', { name: 'Voice assistant on for Guest' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    const saved = mocked.savePermissions.mock.lastCall?.[0];
    expect(saved.options.kid.voice).toEqual({ allow: ['lights', 'timers', 'time', 'music', 'messages', 'lists'] });
    expect(saved.options.guest.voice).toEqual({ enabled: false });
  });

  it('shows how each Kid or Guest tablet\'s voice works, and takes the house\'s voice ID (#68)', async () => {
    mocked.getPermissions.mockResolvedValue({
      ...view(),
      voice: {
        categories: ['lights', 'fans', 'covers', 'climate', 'timers', 'weather', 'time', 'music', 'lists'],
        defaults: { kid: ['lights'], guest: ['lights'] }, rooms: ['lights'],
        integration: { reported: true, at: null, agent: null, pipeline: null, problem: 'No speech-to-text' },
        tablets: [
          { key: 'panel:playroom', name: 'Playroom', esphome: 'homeframe-playroom', mode: 'scoped', profile: 'kid', why: null },
          { key: 'panel:guest', name: 'Guest room', esphome: 'homeframe-guest', mode: 'off', profile: 'guest', why: 'routing' },
        ],
      },
    });
    render(<Permissions />);
    const list = await screen.findByRole('list', { name: 'Kid and Guest tablets' });
    expect(within(list).getByText('Voice on, limited to this profile')).toBeTruthy();
    expect(within(list).getByText(/Voice off until Home Assistant routes it/)).toBeTruthy();
    expect(screen.getByText(/No speech-to-text/)).toBeTruthy();
    // The server's defaults, not the page's own.
    const kid = screen.getByRole('group', { name: 'Kid' });
    expect((within(kid).getByRole('checkbox', { name: 'Timers' }) as HTMLInputElement).checked).toBe(false);
    fireEvent.change(screen.getByRole('textbox', { name: /The house’s voice ID/ }),
      { target: { value: 'input_text.voice_last_speaker' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0].voice_speaker_entity).toBe('input_text.voice_last_speaker');
  });

  it('warns of sentence automations a Kid or Guest tablet would still run, with the fix (#109)', async () => {
    const voice = {
      categories: ['lights'], defaults: { kid: ['lights'], guest: ['lights'] }, rooms: ['lights'],
      integration: { reported: true, at: null, agent: null, pipeline: null, problem: null },
      tablets: [{ key: 'panel:playroom', name: 'Playroom', esphome: 'homeframe-playroom', mode: 'scoped', profile: 'kid', why: null }],
    };
    mocked.getPermissions.mockResolvedValue({
      ...view(),
      voice: {
        ...voice,
        sentence_automations: {
          checked_at: 1_800_000_000,
          automations: [
            { entity_id: 'automation.unlock_by_voice', name: 'Unlock by voice', sentences: ['unlock the front door', 'open up'],
              why: 'sensitive', touches: 'lock.front_door', touches_name: 'Front door' },
            { entity_id: 'automation.anything', name: 'Do what I say', sentences: [], why: 'unreadable', touches: null, touches_name: null },
          ],
        },
      },
    });
    const { unmount } = render(<Permissions />);
    const list = await screen.findByRole('list', { name: 'Sentence automations a Kid or Guest tablet would still run' });
    const [unlock, anything] = within(list).getAllByRole('listitem') as [HTMLElement, HTMLElement];
    expect(within(unlock).getByText('Unlock by voice')).toBeTruthy();
    expect(within(unlock).getByText('Hears: unlock the front door · open up')).toBeTruthy();
    expect(within(unlock).getByText('Reaches Front door (lock.front_door)')).toBeTruthy();
    expect(within(anything).getByText('Homeframe could not read everything it does')).toBeTruthy();
    expect(within(anything).queryByText(/Hears/)).toBeNull();
    // What it is, and the fix: the condition to add, as Home Assistant takes it.
    const box = screen.getByTestId('permissions-voice-sentences');
    expect(within(box).getByRole('alert').textContent).toMatch(/before any assistant/);
    expect(within(box).getByText("{{ trigger.device_id in ['DEVICE_ID'] }}")).toBeTruthy();
    expect(within(box).getByText(/add a Template condition/)).toBeTruthy();
    unmount();

    // Nothing found, or a server from before this check: no warning.
    mocked.getPermissions.mockResolvedValue({ ...view(), voice: { ...voice, sentence_automations: { checked_at: 1, automations: [] } } });
    const second = render(<Permissions />);
    await screen.findByRole('list', { name: 'Kid and Guest tablets' });
    expect(screen.queryByTestId('permissions-voice-sentences')).toBeNull();
    second.unmount();
    mocked.getPermissions.mockResolvedValue({ ...view(), voice });
    render(<Permissions />);
    await screen.findByRole('list', { name: 'Kid and Guest tablets' });
    expect(screen.queryByTestId('permissions-voice-sentences')).toBeNull();
  });

  it('takes one list of approved scenes and scripts per profile, for taps and voice, and says each check (#65)', async () => {
    mocked.getPermissions.mockResolvedValue({
      ...view({ options: { kid: { scenes: ['scene.cozy', 'script.movie_night'] }, guest: { voice: { scenes: ['scene.old'] } } } }),
      scenes: {
        'scene.cozy': { ok: true, why: null, touches: null, via: [], checked_at: 1, name: 'Cozy' },
        'script.movie_night': {
          ok: false, why: 'sensitive', touches: 'lock.front_door', touches_name: 'Front door',
          via: ['script.lock_up'], checked_at: 1, name: 'Movie night',
        },
      },
    });
    render(<Permissions />);
    const checks = await screen.findByRole('list', { name: 'How Kid’s scenes and scripts were checked' });
    expect(within(checks).getByText('Allowed: it touches no lock, alarm, garage door or door')).toBeTruthy();
    expect(within(checks).getByText(/Refused: it reaches Front door \(lock\.front_door\).*through script\.lock_up/)).toBeTruthy();
    // A list saved under voice before #65 shows as the profile's own.
    const guest = screen.getByRole('group', { name: 'Guest' });
    expect((within(guest).getByRole('textbox', { name: /^Scenes and scripts/ }) as HTMLInputElement).value).toBe('scene.old');
    // Simple has no approved list: its kinds say scenes.
    expect(within(screen.getByRole('group', { name: 'Simple' })).queryByRole('textbox', { name: /^Scenes and scripts/ })).toBeNull();

    const kid = screen.getByRole('group', { name: 'Kid' });
    fireEvent.change(within(kid).getByRole('textbox', { name: /^Scenes and scripts/ }),
      { target: { value: 'scene.Cozy, script.story' } });
    expect(within(kid).getByText('Checked when you save')).toBeTruthy();
    fireEvent.change(within(guest).getByRole('textbox', { name: /^Scenes and scripts/ }),
      { target: { value: 'scene.old, scene.new' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    const saved = mocked.savePermissions.mock.lastCall?.[0];
    expect(saved.options.kid.scenes).toEqual(['scene.cozy', 'script.story']);
    expect(saved.options.guest.scenes).toEqual(['scene.old', 'scene.new']);
    expect(saved.options.guest.voice.scenes).toEqual([]);
  });
});
