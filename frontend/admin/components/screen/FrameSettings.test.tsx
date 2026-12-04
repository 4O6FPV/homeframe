/**
 * A screen's Frame section: an ordinary screen is made a Frame with the
 * defaults; a Frame's form saves what was edited, with half a window held;
 * the photos move on when asked; and it stops being a Frame only after a
 * confirmation.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { FrameSettings, PanelInfo } from '../../api';

const mocks = vi.hoisted(() => ({
  getFrame: vi.fn(),
  putFrame: vi.fn(),
  deleteFrame: vi.fn(),
  frameCommand: vi.fn(),
  listAlbums: vi.fn(),
  immichPeople: vi.fn(),
  confirmDialog: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  const { getFrame, putFrame, deleteFrame, frameCommand } = mocks;
  return { ...real, api: { ...real.api, getFrame, putFrame, deleteFrame, frameCommand } };
});
vi.mock('../../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, listAlbums: mocks.listAlbums, immichPeople: mocks.immichPeople } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));
// "Best for this screen" has its own test (BestForScreen.test.tsx).
vi.mock('./BestForScreen', () => ({ BestForScreen: () => null }));
// The pickers have their own tests; here they only need to be there.
vi.mock('../EntityPicker', () => ({
  EntityPicker: ({ label }: { label: string }) => <p>{label} picker</p>,
  EntityListPicker: ({ label }: { label: string }) => <p>{label} picker</p>,
}));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import { FrameSection } from './FrameSettings';

registerCatalog('en', adminWords);

const DEFAULTS: FrameSettings = {
  albums: [], interval_seconds: null, transition: 'crossfade', order: 'shuffle', pair_portraits: true, fit: 'auto',
  fit_to_screen: 'prefer', videos: false, leave_out: [],
  extras: { time: true, date: false, weather: false, next_event: false, caption: false, caption_place: false },
  corner: 'bottom_left', weather: null, calendars: [], brightness: 100,
  dim_start: null, dim_end: null, dim_level: 40,
  night: 'off', night_start: '23:00', night_end: '07:00', follow_house_night: true, night_level: 15,
  presence_minutes: 0, wake_on: [],
};

const HALL = {
  id: 'hall', name: 'Hall', kind: 'agent', dashboard_id: null, room_id: 'hall', has_token: true, frame: null,
} as unknown as PanelInfo;
const HALL_FRAME = { ...HALL, frame: DEFAULTS } as PanelInfo;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getFrame.mockResolvedValue({ frame: null, defaults: DEFAULTS, paused: false, page_dims: false, house_night: true });
  mocks.listAlbums.mockResolvedValue([
    { id: 'trips', name: 'Trips', kind: 'upload', count: 3, images: [] },
    { id: 'favorites', name: 'Favorites', kind: 'immich_favorites', count: 12, images: [] },
  ]);
  mocks.immichPeople.mockResolvedValue([{ id: 'person-alex', name: 'Alex' }, { id: 'person-sam', name: 'Sam' }]);
  mocks.confirmDialog.mockResolvedValue(true);
});

describe('a screen’s Frame section', () => {
  it('makes an ordinary screen a Frame with the defaults', async () => {
    mocks.putFrame.mockResolvedValue(HALL_FRAME);
    const onChanged = vi.fn();
    render(<FrameSection panel={HALL} onChanged={onChanged} />);
    expect(screen.getByRole('heading', { level: 2, name: 'Frame' })).toBeTruthy();
    // Nothing is asked of the server until somebody wants a Frame.
    expect(mocks.getFrame).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Make this screen a Frame' }));
    await waitFor(() => expect(mocks.putFrame).toHaveBeenCalledWith('hall', DEFAULTS));
    expect(onChanged).toHaveBeenCalledWith(HALL_FRAME, 'Hall is a Frame now. Choose its photos below.');
  });

  it('offers a Fully Kiosk tablet no Frame', () => {
    render(<FrameSection panel={{ ...HALL, kind: 'fully' }} onChanged={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'Make this screen a Frame' })).toBeNull();
    expect(screen.getByText(/A Fully Kiosk tablet cannot be a Frame/)).toBeTruthy();
  });

  it('saves a Frame’s edited settings together', async () => {
    mocks.putFrame.mockImplementation(async (_id: string, settings: FrameSettings) => ({ ...HALL, frame: settings }));
    const onChanged = vi.fn();
    render(<FrameSection panel={HALL_FRAME} onChanged={onChanged} />);
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.getByText(/None checked: its screensaver photos/)).toBeTruthy();

    fireEvent.click(await screen.findByRole('checkbox', { name: 'Trips (3)' }));
    fireEvent.change(screen.getByRole('combobox', { name: /^Change the photo every/ }), { target: { value: '300' } });
    fireEvent.change(screen.getByRole('combobox', { name: /^Transition/ }), { target: { value: 'kenburns' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Caption: when and where (Immich photos)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include the place' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Next event' }));
    expect(screen.getByText('Calendars picker')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Dim' }));
    fireEvent.change(screen.getByRole('combobox', { name: /^Turn off when the room is empty/ }), { target: { value: '10' } });

    // Half a dim window holds the save and says why.
    fireEvent.change(screen.getByLabelText(/^Dimmer from/), { target: { value: '19:00' } });
    expect(screen.getByText('Give both times, or neither.')).toBeTruthy();
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Dimmer until'), { target: { value: '22:00' } });

    fireEvent.click(save);
    const sent: FrameSettings = {
      ...DEFAULTS,
      albums: ['trips'],
      interval_seconds: 300,
      transition: 'kenburns',
      extras: { ...DEFAULTS.extras, caption: true, caption_place: true, next_event: true },
      dim_start: '19:00',
      dim_end: '22:00',
      night: 'dim',
      presence_minutes: 10,
    };
    await waitFor(() => expect(mocks.putFrame).toHaveBeenCalledWith('hall', sent));
    expect(await screen.findByText('Hall saved. The Frame reloads with it in a moment.')).toBeTruthy();
    expect(onChanged).toHaveBeenCalledWith({ ...HALL, frame: sent });
  });

  it('saves date order, videos and the people left out (#83)', async () => {
    mocks.putFrame.mockImplementation(async (_id: string, settings: FrameSettings) => ({ ...HALL, frame: settings }));
    render(<FrameSection panel={{ ...HALL, frame: { ...DEFAULTS, leave_out: ['person-gone'] } } as PanelInfo} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByRole('combobox', { name: /^Order/ }), { target: { value: 'newest' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include videos' }));
    // Somebody Immich no longer has is still listed, so they can be let back in.
    expect(await screen.findByRole('checkbox', { name: 'Someone no longer in Immich' })).toBeTruthy();
    const add = await screen.findByRole('combobox', { name: 'Add a person…' });
    expect([...(add as HTMLSelectElement).options].map((option) => option.text)).toEqual(['Add a person…', 'Alex', 'Sam']);
    fireEvent.change(add, { target: { value: 'person-sam' } });
    expect(screen.getByRole('checkbox', { name: 'Sam' })).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Someone no longer in Immich' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.putFrame).toHaveBeenCalledWith('hall', {
      ...DEFAULTS, order: 'newest', videos: true, leave_out: ['person-sam'],
    }));
  });

  it('says when Immich has nobody to leave out', async () => {
    mocks.immichPeople.mockResolvedValue([]);
    render(<FrameSection panel={HALL_FRAME} onChanged={vi.fn()} />);
    expect(await screen.findByText(/Immich has no named people to choose from/)).toBeTruthy();
    expect(screen.queryByRole('combobox', { name: 'Add a person…' })).toBeNull();
  });

  it('says when the page draws the dimming and when the house has no night to follow', async () => {
    mocks.getFrame.mockResolvedValue({ frame: DEFAULTS, defaults: DEFAULTS, paused: false, page_dims: true, house_night: false });
    render(<FrameSection panel={HALL_FRAME} onChanged={vi.fn()} />);
    expect(await screen.findByText('This screen has no backlight Homeframe can set, so dimming is drawn over the photos.')).toBeTruthy();
    expect(screen.getByText(/set it under Design → Look/)).toBeTruthy();
  });

  it('moves the photos on, pauses and resumes', async () => {
    mocks.frameCommand.mockImplementation(async (_id: string, action: string) => ({ ok: true, delivered: 1, paused: action === 'pause' }));
    render(<FrameSection panel={HALL_FRAME} onChanged={vi.fn()} />);
    await waitFor(() => expect(mocks.getFrame).toHaveBeenCalledWith('hall'));
    fireEvent.click(screen.getByRole('button', { name: 'Next photo' }));
    await waitFor(() => expect(mocks.frameCommand).toHaveBeenCalledWith('hall', 'next'));
    expect(await screen.findByText('Next photo.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(mocks.frameCommand).toHaveBeenCalledWith('hall', 'pause'));
    fireEvent.click(await screen.findByRole('button', { name: 'Resume' }));
    await waitFor(() => expect(mocks.frameCommand).toHaveBeenCalledWith('hall', 'resume'));
  });

  it('says a command went nowhere when the Frame is not connected', async () => {
    mocks.frameCommand.mockResolvedValue({ ok: true, delivered: 0, paused: false });
    render(<FrameSection panel={HALL_FRAME} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Next photo' }));
    expect(await screen.findByText('Hall is not connected right now, so it did not hear that.')).toBeTruthy();
  });

  it('stops being a Frame only after a confirmation', async () => {
    mocks.deleteFrame.mockResolvedValue(HALL);
    const onChanged = vi.fn();
    mocks.confirmDialog.mockResolvedValueOnce(false);
    render(<FrameSection panel={HALL_FRAME} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('button', { name: 'Stop being a Frame' }));
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalledTimes(1));
    expect(mocks.deleteFrame).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Stop being a Frame' }));
    await waitFor(() => expect(mocks.deleteFrame).toHaveBeenCalledWith('hall'));
    expect(onChanged).toHaveBeenCalledWith(HALL, 'Hall is an ordinary screen again.');
  });
});
