/** A starter board is shown before it is made, and never offered over a board somebody made. */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ starterPreview: vi.fn(), makeStarter: vi.fn() }));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';
import { StarterBoard } from './StarterBoard';

registerCatalog('en', adminWords);

const PREVIEW = {
  scope: 'room', room: { id: 'kitchen', name: 'Kitchen' }, board_id: 'kitchen-window', kind: 'kitchen', template: 'kitchen',
  tiles: [{ kind: 'timer', label: 'Timer' }, { kind: 'light', label: 'Kitchen lights' }], scenes: ['Bright', 'Relax'],
  notes: ['timers', 'recipes_off', 'doors_status'],
  house: { weather: true, calendars: 1, people: 2, doors: 2, cameras: 1 },
  state: 'none', current_board: null, choice: null, accepted: false, can_make: true,
};

describe('a starter board', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.starterPreview.mockResolvedValue(PREVIEW);
    mocks.makeStarter.mockResolvedValue({ ...PREVIEW, ok: true, state: 'starter', choice: 'starter', version: 1, assigned: [] });
  });

  it('shows what it would be, in plain words, then makes it on Use this board', async () => {
    render(<StarterBoard scope="kitchen" />);
    expect(await screen.findByText('Kitchen lights')).toBeTruthy();
    expect(screen.getByText('Scenes: Bright, Relax')).toBeTruthy();
    expect(screen.getByText(/Timers come first/)).toBeTruthy();
    expect(screen.getByText(/2 doors and locks, shown but never unlocked from here/)).toBeTruthy();
    expect(screen.getByText(/Who of 2 people is home/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Use this board' }));
    await waitFor(() => expect(mocks.makeStarter).toHaveBeenCalledWith('kitchen', 'starter'));
    expect(await screen.findByText('Kitchen’s screens now show this board.')).toBeTruthy();
  });

  it('Start blank makes the blank board', async () => {
    render(<StarterBoard scope="kitchen" />);
    await screen.findByText('Kitchen lights');
    fireEvent.click(screen.getByRole('button', { name: 'Start blank' }));
    await waitFor(() => expect(mocks.makeStarter).toHaveBeenCalledWith('kitchen', 'blank'));
  });

  it('a board somebody made or changed is kept, with no way to replace it', async () => {
    mocks.starterPreview.mockResolvedValue({ ...PREVIEW, state: 'edited', can_make: false });
    render(<StarterBoard scope="kitchen" />);
    expect(await screen.findByText(/stays as it is/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Use this board' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Change its buttons' })).toBeTruthy();
  });

  it('says what to do when Home Assistant is not answering', async () => {
    mocks.starterPreview.mockRejectedValue(new Error('503'));
    render(<StarterBoard scope="kitchen" />);
    expect(await screen.findByText(/Home Assistant isn’t answering/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});
