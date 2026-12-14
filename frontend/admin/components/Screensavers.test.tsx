import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  listScreensavers: vi.fn(),
  updateScreensaver: vi.fn(),
  createScreensaver: vi.fn(),
  deleteScreensaver: vi.fn(),
  listAlbums: vi.fn(),
  immichPeople: vi.fn(),
  confirmDialog: vi.fn(),
}));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: {
      ...real.api,
      listScreensavers: mocks.listScreensavers,
      updateScreensaver: mocks.updateScreensaver,
      createScreensaver: mocks.createScreensaver,
      deleteScreensaver: mocks.deleteScreensaver,
    },
  };
});
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, listAlbums: mocks.listAlbums, immichPeople: mocks.immichPeople } };
});
vi.mock('./ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));

import { Screensavers } from './Screensavers';

const WALLS = {
  id: 'default', name: 'Walls', enabled: true, albums: ['family'], memories: false, start_after_minutes: 10,
  interval_seconds: 900, effect: 'crossfade', style: 'window', show_clock: true, show_weather: true, show_next_event: true,
  used_by: [{ kind: 'wall', id: 'kitchen', name: 'Kitchen' }, { kind: 'tv', id: 'office', name: 'Office TV' }],
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.listScreensavers.mockResolvedValue([WALLS]);
  mocks.immichPeople.mockResolvedValue([{ id: 'person-alex', name: 'Alex' }]);
  mocks.listAlbums.mockResolvedValue([
    { id: 'family', name: 'Family photos', kind: 'upload', count: 57, images: [] },
    { id: 'trips', name: 'Trips', kind: 'upload', count: 12, images: [] },
  ]);
});

describe('Screensavers', () => {
  it('saves its order, videos and the people it leaves out (#83)', async () => {
    mocks.updateScreensaver.mockResolvedValue(WALLS);
    render(<Screensavers />);
    await screen.findByText(/Used by Kitchen, Office TV/);
    fireEvent.change(screen.getByLabelText('Order'), { target: { value: 'oldest' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include videos (walls and tablets)' }));
    fireEvent.change(await screen.findByRole('combobox', { name: 'Add a person…' }), { target: { value: 'person-alex' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updateScreensaver).toHaveBeenCalledTimes(1));
    const [, body] = mocks.updateScreensaver.mock.calls[0] as [string, Record<string, unknown>];
    expect(body).toMatchObject({ order: 'oldest', videos: true, leave_out: ['person-alex'] });
  });

  it('says which screens use a profile, and saves a change to its photos and timing', async () => {
    mocks.updateScreensaver.mockResolvedValue(WALLS);
    render(<Screensavers />);
    expect(await screen.findByText(/Used by Kitchen, Office TV/)).toBeTruthy();
    fireEvent.click(await screen.findByLabelText('Trips (12)'));
    fireEvent.change(screen.getByLabelText('Start after'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updateScreensaver).toHaveBeenCalledTimes(1));
    const [id, body] = mocks.updateScreensaver.mock.calls[0] as [string, Record<string, unknown>];
    expect(id).toBe('default');
    expect(body).toMatchObject({ albums: ['family', 'trips'], start_after_minutes: 5 });
  });

  it('the default cannot be deleted; a new one is made from the form', async () => {
    mocks.createScreensaver.mockResolvedValue({ ...WALLS, id: 'bedroom', name: 'Bedroom', used_by: [] });
    render(<Screensavers />);
    const walls = (await screen.findByText('Walls')).closest('section') as HTMLElement;
    expect(within(walls).queryByRole('button', { name: 'Delete' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'New screensaver' }));
    const names = screen.getAllByLabelText('Name');
    fireEvent.change(names.at(-1) as HTMLElement, { target: { value: 'Bedroom' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(mocks.createScreensaver).toHaveBeenCalledWith(expect.objectContaining({ name: 'Bedroom' })));
  });

  it("a TV's transition is a fade or a slide; the old slow pan shows as the fade it is (#240)", async () => {
    mocks.listScreensavers.mockResolvedValue([{ ...WALLS, effect: 'crossfade_pan' }]);
    mocks.updateScreensaver.mockResolvedValue(WALLS);
    render(<Screensavers />);
    await screen.findByText(/Used by Kitchen, Office TV/);
    const transition = screen.getByLabelText('Transition (TVs)') as HTMLSelectElement;
    expect(transition.value).toBe('crossfade');
    expect([...transition.options].map((o) => o.text)).toEqual(['Fade', 'Slide']);
    fireEvent.change(transition, { target: { value: 'slide' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updateScreensaver).toHaveBeenCalledTimes(1));
    const [, body] = mocks.updateScreensaver.mock.calls[0] as [string, Record<string, unknown>];
    expect(body).toMatchObject({ effect: 'slide' });
  });
});
