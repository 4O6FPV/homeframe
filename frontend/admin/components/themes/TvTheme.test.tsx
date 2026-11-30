/**
 * A TV's theme in its editor (TvTheme): it wears its own pick, its room's or
 * the house's, keyed "tv:<id>"; the theme's accent wins unless the TV has its
 * own, and the editor says which; Frame follows the theme's arrangement.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { assignments, summary } from './fixtures.testutil';

const mocks = vi.hoisted(() => ({
  listThemes: vi.fn(),
  assignTheme: vi.fn(),
  revertThemeAssignment: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { TvTheme } from './TvTheme';

const AMBER = { paper: '#101010', card: '#181818', ink: '#f0f0f0', accent: '#e0a040' };
const CINEMA = summary({
  id: 'cinema', name: 'Cinema', tv: { layout: 'shelf', window: 'photos' },
  swatch: { day: AMBER, evening: AMBER, night: AMBER, resting: AMBER },
});
const LINEN = summary({ id: 'linen', name: 'Linen' });

const TV = { id: 'garage', name: 'Garage', room: 'garage' };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.listThemes.mockResolvedValue({ themes: [CINEMA, LINEN], assignments: assignments({ house: 'cinema' }) });
});

describe('a TV’s theme', () => {
  it('follows the house and wears the theme’s accent by default, and says so', async () => {
    const onAccent = vi.fn();
    render(<TvTheme tv={TV} accent="#FFFFFF" layout="frame" onAccent={onAccent} />);
    expect(await screen.findByRole('option', { name: 'The house’s theme (Cinema)' })).toBeTruthy();
    expect((screen.getByRole('radio', { name: 'The theme’s' }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText('Cinema’s accent. Choose a colour of its own to use that instead.')).toBeTruthy();
    expect(screen.getByText('Frame follows Cinema: the app row as a shelf of larger tiles.')).toBeTruthy();
    // its own: starts from the theme's accent, and the colour picker appears
    fireEvent.click(screen.getByRole('radio', { name: 'Its own' }));
    expect(onAccent).toHaveBeenCalledWith('#e0a040');
  });

  it('an accent of its own wins over the theme’s, and one press goes back', async () => {
    const onAccent = vi.fn();
    render(<TvTheme tv={TV} accent="#3366ff" layout="panel" onAccent={onAccent} />);
    expect(await screen.findByText('This TV’s own colour, used instead of Cinema’s accent. (Pure white means “the theme’s”.)')).toBeTruthy();
    expect((screen.getByRole('radio', { name: 'Its own' }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByLabelText('This TV’s accent')).toBeTruthy();
    expect(screen.getByText('Panel is this TV’s own layout and keeps its arrangement. Choose Frame to follow Cinema’s.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'The theme’s' }));
    expect(onAccent).toHaveBeenCalledWith('#FFFFFF');
  });

  it('picks a theme of its own under its "tv:" key', async () => {
    mocks.assignTheme.mockResolvedValue({ ...assignments({ house: 'cinema', screens: { 'tv:garage': 'linen' } }), panels_reloaded: 0 });
    render(<TvTheme tv={TV} accent="#FFFFFF" layout="frame" onAccent={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText('Theme'), { target: { value: 'linen' } });
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('screen', 'tv:garage', 'linen'));
  });
});
