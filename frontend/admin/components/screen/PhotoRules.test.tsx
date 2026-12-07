/**
 * Photo rules per room (#122) in the admin: a Frame's rules save with its
 * form, a screen says whose photos it shows, a room carries photos of its
 * own or another room's, and a library photo is shown on a screen now.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { FrameSettings, PanelInfo, RoomInfo } from '../../api';

const mocks = vi.hoisted(() => ({
  getFrame: vi.fn(),
  putFrame: vi.fn(),
  listPanels: vi.fn(),
  listRooms: vi.fn(),
  saveRoom: vi.fn(),
  pickAlbums: vi.fn(),
  pickPhotos: vi.fn(),
  showPhotoNow: vi.fn(),
  listAlbums: vi.fn(),
  immichPeople: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  const { getFrame, putFrame, listPanels, listRooms, saveRoom, pickAlbums, pickPhotos, showPhotoNow } = mocks;
  return { ...real, api: { ...real.api, getFrame, putFrame, listPanels, listRooms, saveRoom, pickAlbums, pickPhotos, showPhotoNow } };
});
vi.mock('../../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, listAlbums: mocks.listAlbums, immichPeople: mocks.immichPeople } };
});
vi.mock('./BestForScreen', () => ({ BestForScreen: () => null }));
vi.mock('../EntityPicker', () => ({
  EntityPicker: ({ label }: { label: string }) => <p>{label} picker</p>,
  EntityListPicker: ({ label }: { label: string }) => <p>{label} picker</p>,
}));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import { NO_RULES } from '../../api';
import { RoomPhotosEditor } from '../RoomPhotos';
import { FrameSection } from './FrameSettings';
import { PhotosFromRow } from './PhotosFrom';
import { ShowPhotoNow } from './ShowPhotoNow';

registerCatalog('en', adminWords);

const FRAME: FrameSettings = {
  albums: ['trips'], interval_seconds: null, transition: 'crossfade', order: 'shuffle', pair_portraits: true, fit: 'auto',
  fit_to_screen: 'prefer', videos: false, leave_out: [],
  extras: { time: true, date: false, weather: false, next_event: false, caption: false, caption_place: false },
  corner: 'bottom_left', weather: null, calendars: [], brightness: 100,
  dim_start: null, dim_end: null, dim_level: 40,
  night: 'off', night_start: '23:00', night_end: '07:00', follow_house_night: true, night_level: 15,
  presence_minutes: 0, wake_on: [],
};
const HALL = {
  id: 'hall', name: 'Hall', kind: 'agent', dashboard_id: null, room_id: 'hall', has_token: true, frame: FRAME,
} as unknown as PanelInfo;
const KITCHEN: RoomInfo = {
  id: 'kitchen', name: 'Kitchen', occupancy_sources: [], revision: 3,
  photos: { same_as: null, albums: ['family'], order: 'shuffle', videos: false, leave_out: [], rules: NO_RULES },
};
const BEDROOM: RoomInfo = { id: 'bedroom', name: 'Bedroom', occupancy_sources: [], revision: 1, photos: null };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getFrame.mockResolvedValue({ frame: FRAME, defaults: FRAME, paused: false, page_dims: false, house_night: true });
  mocks.listAlbums.mockResolvedValue([
    { id: 'trips', name: 'Trips', kind: 'upload', count: 3, images: [] },
    { id: 'family', name: 'Family', kind: 'immich', count: 40, images: [] },
  ]);
  mocks.immichPeople.mockResolvedValue([]);
  mocks.listRooms.mockResolvedValue({ rooms: [KITCHEN, BEDROOM] });
  mocks.listPanels.mockResolvedValue({ panels: [HALL, { ...HALL, id: 'desk', name: 'Desk', frame: null }] });
});

describe('a Frame’s photo rules', () => {
  it('save with the form, and only once something is chosen', async () => {
    mocks.putFrame.mockImplementation(async (_id: string, settings: FrameSettings) => ({ ...HALL, frame: settings }));
    render(<FrameSection panel={HALL} onChanged={vi.fn()} />);
    // Archived photos are left out unless somebody says otherwise.
    expect((screen.getByRole('checkbox', { name: 'Leave out archived photos' }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Favorites only' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'No repeats' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'On this day' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Rating' }), { target: { value: '4' } });
    expect(screen.getByRole('option', { name: '4 stars or more' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.putFrame).toHaveBeenCalledWith('hall', {
      ...FRAME,
      rules: { ...NO_RULES, favorites_only: true, no_repeats: true, memories: true, min_rating: 4 },
    }));
  });
});

describe('whose photos a screen shows', () => {
  it('offers its own, the rooms that have photos, and the other screens', async () => {
    const onSave = vi.fn(async () => undefined);
    render(<PhotosFromRow panel={HALL} rooms={[KITCHEN, BEDROOM]} onSave={onSave} />);
    const select = screen.getByRole('combobox', { name: 'Photos' }) as HTMLSelectElement;
    expect(select.value).toBe('');
    await screen.findByRole('option', { name: 'Same as Desk' });
    const offered = [...select.querySelectorAll('option')].map((option) => option.value);
    // The bedroom has no photos to give; the screen itself is not a choice.
    expect(offered).toEqual(['', 'own', 'room:kitchen', 'screen:desk']);
    fireEvent.change(select, { target: { value: 'room:kitchen' } });
    expect(onSave).toHaveBeenCalledTimes(1);
    const [patch, said, before] = onSave.mock.calls[0] as unknown as [Partial<PanelInfo>, (next: PanelInfo) => string, Partial<PanelInfo>];
    expect(patch).toEqual({ photos_from: 'room:kitchen' });
    expect(before).toEqual({ photos_from: null });
    expect(said({ ...HALL, photos_from: 'room:kitchen' } as PanelInfo)).toBe('Hall now shows: Same as Kitchen.');
  });

  it('keeps a choice whose room has since lost its photos, and clears with the first option', async () => {
    const onSave = vi.fn(async () => undefined);
    render(<PhotosFromRow panel={{ ...HALL, photos_from: 'room:bedroom' } as PanelInfo} rooms={[KITCHEN, BEDROOM]} onSave={onSave} />);
    const select = screen.getByRole('combobox', { name: 'Photos' }) as HTMLSelectElement;
    expect(select.value).toBe('room:bedroom');
    fireEvent.change(select, { target: { value: '' } });
    expect((onSave.mock.calls[0] as unknown as [Partial<PanelInfo>])[0]).toEqual({ photos_from: null });
  });
});

describe('a room’s photos', () => {
  it('says what the room shows, and saves albums and rules as a whole', async () => {
    mocks.saveRoom.mockImplementation(async (_id: string, body: { photos?: unknown }) => ({ ...BEDROOM, photos: body.photos }));
    const onSaved = vi.fn();
    render(<RoomPhotosEditor room={BEDROOM} onSaved={onSaved} />);
    expect(screen.getByText('each screen’s own')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    const save = screen.getByRole('button', { name: 'Save the room’s photos' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByRole('combobox', { name: /^This room shows/ }), { target: { value: 'own' } });
    // Its own, with no album yet: nothing to save.
    expect(save.disabled).toBe(true);
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Family (40)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Favor recent photos' }));
    fireEvent.click(save);
    await waitFor(() => expect(mocks.saveRoom).toHaveBeenCalledWith('bedroom', {
      name: 'Bedroom', occupancy_sources: [],
      photos: { same_as: null, albums: ['family'], order: 'shuffle', videos: false, leave_out: [], rules: { ...NO_RULES, favor_recent: true } },
    }, 1));
    expect(await screen.findByText(/^Saved\. Bedroom’s screens pick the photos up/)).toBeTruthy();
    expect(onSaved).toHaveBeenCalled();
  });

  it('can be the same as another room, or nothing of its own again', async () => {
    mocks.saveRoom.mockImplementation(async (_id: string, body: { photos?: unknown }) => ({ ...KITCHEN, photos: body.photos }));
    render(<RoomPhotosEditor room={KITCHEN} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    const mode = screen.getByRole('combobox', { name: /^This room shows/ }) as HTMLSelectElement;
    expect(mode.value).toBe('own');
    await screen.findByRole('option', { name: 'The same as another room' });
    fireEvent.change(mode, { target: { value: 'same' } });
    fireEvent.change(screen.getByRole('combobox', { name: /^Same as/ }), { target: { value: 'bedroom' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the room’s photos' }));
    await waitFor(() => expect(mocks.saveRoom).toHaveBeenCalledTimes(1));
    expect(mocks.saveRoom.mock.calls[0]![1].photos).toMatchObject({ same_as: 'bedroom', albums: [] });

    fireEvent.change(mode, { target: { value: 'none' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the room’s photos' }));
    await waitFor(() => expect(mocks.saveRoom).toHaveBeenCalledTimes(2));
    expect(mocks.saveRoom.mock.calls[1]![1].photos).toBeNull();
  });
});

describe('show a photo now', () => {
  beforeEach(() => {
    mocks.pickAlbums.mockResolvedValue({ albums: [
      { id: 'family', name: 'Family', kind: 'immich' },
      { id: 'immich', name: 'All of Immich', kind: 'immich_all' },
    ] });
    mocks.pickPhotos.mockImplementation(async (album: string, offset: number) => ({
      album, total: 3, offset,
      photos: offset
        ? [{ ref: 'i/c', url: '/api/wallpapers/img/i/c?size=sd', taken: null }]
        : [{ ref: 'i/a', url: '/api/wallpapers/img/i/a?size=sd', taken: '2025-05-01' },
          { ref: 'i/b', url: '/api/wallpapers/img/i/b?size=sd', taken: null }],
    }));
  });

  it('loads nothing until asked, then shows the picked photo on this screen', async () => {
    mocks.showPhotoNow.mockResolvedValue({ ok: true, walls: ['hall'], tvs: [], held: [], shown: 1 });
    render(<ShowPhotoNow panel={HALL} />);
    expect(mocks.pickAlbums).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Choose a photo' }));
    expect(await screen.findByRole('img', { name: 'Photo 1, taken 2025-05-01' })).toBeTruthy();
    expect(screen.getByRole('option', { name: 'All of Immich, newest first' })).toBeTruthy();
    // The rest of the album, a page at a time.
    fireEvent.click(screen.getByRole('button', { name: '1 more' }));
    expect(await screen.findByRole('img', { name: 'Photo 3' })).toBeTruthy();
    expect(mocks.pickPhotos).toHaveBeenLastCalledWith('family', 2, 36);

    fireEvent.change(screen.getByLabelText('Caption (optional)'), { target: { value: ' Remember? ' } });
    fireEvent.change(screen.getByRole('combobox', { name: /^Show it for/ }), { target: { value: '300' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Show' })[1]!);
    await waitFor(() => expect(mocks.showPhotoNow).toHaveBeenCalledWith({
      ref: 'i/b', album: 'family', target: 'screen:hall', caption: 'Remember?', seconds: 300,
    }));
    expect(await screen.findByText('It is on Hall now.')).toBeTruthy();
  });

  it('says when night kept it dark, and when the screen is not connected', async () => {
    mocks.showPhotoNow.mockResolvedValueOnce({ ok: true, walls: [], tvs: [], held: ['Hall'], shown: 0 });
    render(<ShowPhotoNow panel={HALL} />);
    fireEvent.click(screen.getByRole('button', { name: 'Choose a photo' }));
    fireEvent.click((await screen.findAllByRole('button', { name: 'Show' }))[0]!);
    expect(await screen.findByText('It is night on Hall, so it stayed dark.')).toBeTruthy();
    mocks.showPhotoNow.mockResolvedValueOnce({ ok: true, walls: ['hall'], tvs: [], held: [], shown: 0 });
    fireEvent.click(screen.getAllByRole('button', { name: 'Show' })[0]!);
    expect(await screen.findByText('Hall is not connected right now, so nothing showed.')).toBeTruthy();
  });
});
