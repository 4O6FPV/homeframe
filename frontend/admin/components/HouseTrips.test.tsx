/**
 * The trip countdown's settings: the calendars and horizon are saved with the
 * house's appearance, the list shows what the server made of the saved
 * calendars (the computed name of each trip), and a rename is kept under the
 * trip's first day.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: {
    getAppearance: vi.fn(),
    saveAppearance: vi.fn(),
    listTrips: vi.fn(),
    refreshTrips: vi.fn(),
    searchEntities: vi.fn(),
  },
}));

import { api } from '../api';
import { _resetEntityCache } from './EntityPicker';
import { HouseAppearance } from './HouseAppearance';
import { horizonError } from './HouseTrips';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const SETTINGS = {
  hour12: true,
  show_seconds: false,
  accent_light: '#c97a10',
  accent_dark: '#eda63f',
  night_ink: '#b9ab95',
  night_hide_cameras: true,
  trip_calendars: ['calendar.travel'],
  trip_horizon_days: 200,
  trip_names: {},
};

const LIST = {
  trips: [
    { key: '2026-11-05', name: 'Vietnam', computed: 'Vietnam', first_day: '2026-11-05', last_day: '2026-11-19', days: 15, events: ['Vietnam'] },
    {
      key: '2027-04-09', name: 'Las Vegas', computed: 'Las Vegas', first_day: '2027-04-09', last_day: '2027-04-12', days: 4,
      events: ['Stay at Conrad Las Vegas at Resorts World', 'Flight to Las Vegas (AS 636)', 'Flight to Denver (AS 403)'],
    },
  ],
  countdown: 'Vietnam in 4 days',
  error: null,
};

beforeEach(() => {
  _resetEntityCache();
  mocked.searchEntities?.mockResolvedValue({ total: 0, entities: [] });
  mocked.listTrips?.mockResolvedValue(LIST);
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('HouseTrips', () => {
  it('lists the detected trips by their computed names and what is on the screens', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    render(<HouseAppearance />);
    const list = await screen.findByRole('list', { name: 'Upcoming trips' });
    expect(list.textContent).toContain('Las Vegas');
    expect(list.textContent).toContain('Flight to Las Vegas (AS 636)');
    expect(screen.getByText('Vietnam in 4 days')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Stop counting down trips from calendar.travel/ })).toBeTruthy();
  });

  it('saves a rename under the trip’s first day', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    mocked.saveAppearance?.mockImplementation(async (body: unknown) => ({ ...(body as object), panels_reloaded: 1 }));
    render(<HouseAppearance />);
    const field = (await screen.findByLabelText('Name for the trip from 2027-04-09')) as HTMLInputElement;
    expect(field.placeholder).toBe('Las Vegas');
    fireEvent.change(field, { target: { value: 'Vegas' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save appearance' }));
    await waitFor(() =>
      expect(mocked.saveAppearance).toHaveBeenCalledWith({ ...SETTINGS, trip_names: { '2027-04-09': 'Vegas' } }),
    );
  });

  it('asks for a save before listing a changed choice, and refuses a bad horizon', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    render(<HouseAppearance />);
    await screen.findByRole('list', { name: 'Upcoming trips' });
    fireEvent.click(screen.getByRole('button', { name: /Stop counting down trips from calendar.travel/ }));
    expect(screen.getByText(/Save to look for trips/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Count down from/), { target: { value: '3' } });
    expect(screen.getByText(/A whole number of days from 7 to 366/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save appearance' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('reads nothing with no trip calendars', async () => {
    mocked.getAppearance?.mockResolvedValue({ ...SETTINGS, trip_calendars: [] });
    render(<HouseAppearance />);
    await screen.findByLabelText(/Count down from/);
    expect(mocked.listTrips).not.toHaveBeenCalled();
    expect(screen.queryByRole('list', { name: 'Upcoming trips' })).toBeNull();
  });

  it('bounds the horizon', () => {
    expect(horizonError(120)).toBeUndefined();
    expect(horizonError(6)).toMatch(/7 to 366/);
    expect(horizonError(367)).toMatch(/7 to 366/);
    expect(horizonError(Number.NaN)).toMatch(/7 to 366/);
  });
});
