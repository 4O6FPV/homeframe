/**
 * Music mode's settings page — what it loads, what an edit sends, and where a
 * refusal lands. The PUT body is the contract (docs/MUSIC-MODE.md, "Settings
 * shape"), so it is pinned whole.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  musicModeSettings: vi.fn(),
  saveMusicModeSettings: vi.fn(),
  musicModeDiscovered: vi.fn(),
  musicModeState: vi.fn(),
  endMusicMode: vi.fn(),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));

import { ApiError, type MusicModeDiscovered, type MusicModeSettings, type MusicRoomSetting } from '../api';
import { errorsFrom, MusicMode } from './MusicMode';

const STUDY: MusicRoomSetting = {
  id: 'study', name: 'Study', player_id: 'ma_study', audio: 'speaker', tv: null,
  normal_volume: 35, start_volume: 'keep', wake_tv: true, everywhere: true,
};
const DEN: MusicRoomSetting = {
  id: 'den', name: 'Den', player_id: 'ma_den_cast', audio: 'tv', tv: 'tv_den',
  normal_volume: null, start_volume: 20, wake_tv: true, everywhere: false,
};

const SETTINGS: MusicModeSettings = {
  rooms: [STUDY, DEN],
  leader_order: ['study'],
  idle_minutes: 30,
  tv_in_speaker_rooms: true,
  pushes_per_second: 4,
  tv_drift_seconds: 3,
  default_normal_volume: 40,
};

const FOUND: MusicModeDiscovered = {
  players: [
    { id: 'ma_study', name: 'Study speaker', provider: 'sonos', type: 'player', available: true, can_group_with: ['ma_patio'], volume: 20 },
    { id: 'ma_den_cast', name: 'Den TV', provider: 'chromecast', type: 'player', available: true, can_group_with: [], volume: 10 },
    { id: 'ma_patio', name: 'Patio speaker', provider: 'sonos', type: 'player', available: false, can_group_with: ['ma_study'], volume: 0 },
  ],
  tvs: [
    { id: 'tv_den', name: 'Den TV', room: 'den', online: true },
    { id: 'tv_loft', name: 'Loft TV', room: 'loft', online: false },
  ],
  house_rooms: [{ id: 'study', name: 'Study' }],
  rooms: [STUDY, DEN],
};

const body = (settings: MusicModeSettings) => ({
  settings, rooms: settings.rooms ?? [STUDY, DEN], discovered: settings.rooms === null,
});

describe('music mode settings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.musicModeSettings.mockResolvedValue(body(SETTINGS));
    mocks.musicModeDiscovered.mockResolvedValue(FOUND);
    mocks.musicModeState.mockResolvedValue({ active: false, rooms: [] });
    mocks.saveMusicModeSettings.mockImplementation(async (settings: MusicModeSettings) => body(settings));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
  });

  it('loads the rooms with their players, sound and TV', async () => {
    render(<MusicMode />);
    const den = await screen.findByRole('listitem', { name: 'Music room Den' });
    expect(within(den).getByDisplayValue('Den')).toBeTruthy();
    expect(within(den).getByRole('button', { name: 'TV', pressed: true })).toBeTruthy();
    expect((within(den).getByLabelText("Den's normal volume") as HTMLInputElement).disabled).toBe(true);
    expect((within(den).getByLabelText("Den's start volume") as HTMLInputElement).value).toBe('20');
    const study = screen.getByRole('listitem', { name: 'Music room Study' });
    await waitFor(() => expect(within(study).getByRole('option', { name: /Study speaker \(sonos, can join a speaker group\)/ })).toBeTruthy());
    expect(within(study).getByRole('option', { name: /Patio speaker .*unavailable/ })).toBeTruthy();
    expect(screen.getByRole('list', { name: 'Leader preference' }).textContent).toContain('Study');
  });

  it('offers what was found but is in no room, and adds it', async () => {
    render(<MusicMode />);
    const add = await screen.findByRole('button', { name: 'Add Loft TV as a room' });
    expect(screen.getByRole('button', { name: 'Add Patio speaker as a room' })).toBeTruthy();
    fireEvent.click(add);
    const loft = screen.getByRole('listitem', { name: 'Music room Loft TV' });
    expect(within(loft).getByRole('button', { name: 'TV', pressed: true })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Add Loft TV as a room' })).toBeNull();
  });

  it('saves the whole settings shape after an edit', async () => {
    render(<MusicMode />);
    const study = await screen.findByRole('listitem', { name: 'Music room Study' });
    const save = screen.getByRole('button', { name: 'Save music mode' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.change(within(study).getByLabelText("Study's normal volume"), { target: { value: '50' } });
    fireEvent.click(within(study).getByLabelText('Keep its volume'));
    fireEvent.change(within(study).getByLabelText("Study's start volume"), { target: { value: '25' } });
    fireEvent.click(screen.getByRole('button', { name: 'Move Den up' }));
    fireEvent.click(screen.getByLabelText('TVs in speaker rooms show music mode'));
    fireEvent.change(screen.getByDisplayValue('30'), { target: { value: '0' } });
    fireEvent.click(save);

    await waitFor(() => expect(mocks.saveMusicModeSettings).toHaveBeenCalledWith({
      ...SETTINGS,
      rooms: [DEN, { ...STUDY, normal_volume: 50, start_volume: 25 }],
      idle_minutes: 0,
      tv_in_speaker_rooms: false,
    }));
    expect(await screen.findByText('Saved. Music mode uses these now.')).toBeTruthy();
  });

  it('infers TV sound for a player that cannot group', async () => {
    render(<MusicMode />);
    const study = await screen.findByRole('listitem', { name: 'Music room Study' });
    await within(study).findAllByRole('option', { name: /Den TV/ });
    fireEvent.change(within(study).getByRole('combobox', { name: /Music Assistant player/ }), { target: { value: 'ma_den_cast' } });
    expect(within(study).getByRole('button', { name: 'TV', pressed: true })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save music mode' }));
    expect(await within(study).findByText('A player can be one room’s only')).toBeTruthy();
    expect(within(screen.getByRole('listitem', { name: 'Music room Den' })).getByText('A player can be one room’s only')).toBeTruthy();
    expect(mocks.saveMusicModeSettings).not.toHaveBeenCalled();
  });

  it("shows the server's refusal on the field it names", async () => {
    mocks.saveMusicModeSettings.mockRejectedValue(new ApiError('422', 422, { detail: [
      { loc: ['body', 'rooms', 1, 'tv'], msg: 'String should have at most 64 characters' },
      { loc: ['body'], msg: 'Value error, room ids must be unique' },
    ] }));
    render(<MusicMode />);
    const den = await screen.findByRole('listitem', { name: 'Music room Den' });
    fireEvent.click(within(den).getByLabelText('Part of Everywhere'));
    fireEvent.click(screen.getByRole('button', { name: 'Save music mode' }));
    expect(await within(den).findByText('String should have at most 64 characters')).toBeTruthy();
    expect(screen.getByText('room ids must be unique')).toBeTruthy();
  });

  it('resets the rooms to the discovered ones after a confirm', async () => {
    render(<MusicMode />);
    fireEvent.click(await screen.findByRole('button', { name: 'Reset to discovered rooms' }));
    await waitFor(() => expect(mocks.saveMusicModeSettings).toHaveBeenCalledWith({ ...SETTINGS, rooms: null }));
    expect(await screen.findByText('Discovered rooms')).toBeTruthy();
  });

  it('shows the session that is on and ends it after a confirm', async () => {
    mocks.musicModeState.mockResolvedValue({
      active: true,
      rooms: [
        { id: 'study', name: 'Study', in: true, available: true, audio: 'speaker', tv: null, volume: 30, muted: false, playing: true },
        { id: 'den', name: 'Den', in: false, available: true, audio: 'tv', tv: 'tv_den', volume: 10, muted: false, playing: false },
      ],
      now_playing: { state: 'playing', title: 'A song', artist: 'A band' },
    });
    mocks.endMusicMode.mockResolvedValue({ active: false, rooms: [] });
    render(<MusicMode />);
    const rooms = await screen.findByLabelText('Rooms in music mode');
    expect(rooms.textContent).toContain('Study');
    expect(rooms.textContent).not.toContain('Den');
    fireEvent.click(screen.getByRole('button', { name: 'End music mode' }));
    await waitFor(() => expect(mocks.endMusicMode).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByLabelText('Rooms in music mode')).toBeNull());
  });
});

describe('a refusal', () => {
  it('becomes one line when it is not a field list', () => {
    expect(errorsFrom(new ApiError('x', 503, { detail: { error: 'Music Assistant is not set up', code: 'not_configured' } })))
      .toEqual({ general: 'Music Assistant is not set up' });
  });

  it('names a union field once', () => {
    expect(errorsFrom(new ApiError('x', 422, { detail: [
      { loc: ['body', 'rooms', 0, 'start_volume', 'int'], msg: 'too big' },
      { loc: ['body', 'rooms', 0, 'start_volume', "literal['keep']"], msg: "Input should be 'keep'" },
    ] }))).toEqual({ 'rooms.0.start_volume': 'too big' });
  });
});
