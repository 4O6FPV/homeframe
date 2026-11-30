/**
 * TV health: the morning check-in's problems, each TV's day, and "Check now"
 * running the check and showing the fresh report.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TvHealthInfo } from '../tvhub';

const mocks = vi.hoisted(() => ({ health: vi.fn(), runCheckin: vi.fn() }));
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, ...mocks } };
});

import { TvHealth } from './TvHealth';

const BEDROOM: TvHealthInfo = {
  id: 'bedroom',
  name: 'Bedroom',
  room: 'bedroom',
  reconnects: 2,
  crashes: 1,
  offline_minutes: 34,
  long_offline: [{ from: 1_792_000_000, to: 1_792_001_800 }],
  morning_shown: null,
  morning_check: { expected: 'binary_sensor.workday', off_after: true },
  screen_off: [],
  screen_on: [],
  last_events: [{ ts: 1_792_000_000, kind: 'crash', detail: 'NullPointerException\n  at …' }],
  online: true,
  last_seen: 0,
  version: '1.4.2',
  state: { ha_connected: true },
};
const PROBLEMS = [
  'Bedroom: Homeframe crashed 1x overnight',
  "Bedroom: the morning screen didn't show",
];

beforeEach(() => {
  mocks.health.mockResolvedValue({
    tvs: [BEDROOM, { ...BEDROOM, id: 'garage', name: 'Garage', version: '' }],
    checkin: { day: '2026-10-27', at: 0, problems: PROBLEMS },
  });
});
afterEach(() => {
  for (const fn of Object.values(mocks)) fn.mockReset();
});

describe('TV health', () => {
  it("renders the check-in's problems and each TV's day", async () => {
    render(<TvHealth />);
    const problems = await screen.findByRole('list', { name: 'Problems' });
    expect(within(problems).getAllByRole('listitem').map((item) => item.textContent)).toEqual(PROBLEMS);

    const bedroom = screen.getByRole('article', { name: 'Bedroom' });
    expect(within(bedroom).getByText('Needs a look')).toBeTruthy();
    expect(within(bedroom).getByText(/2 reconnects · 1 crash · 34 min without the server/)).toBeTruthy();
    expect(within(bedroom).getByText('not today')).toBeTruthy();
    // A TV that has never run the app has no day to show.
    expect(screen.queryByRole('article', { name: 'Garage' })).toBeNull();

    fireEvent.click(within(bedroom).getByRole('button', { name: 'Show recent events' }));
    expect(within(bedroom).getByText(/Homeframe crashed \(restarted itself\): NullPointerException/)).toBeTruthy();
  });

  it('runs the check-in now and shows the fresh report', async () => {
    mocks.runCheckin.mockResolvedValue({ day: '2026-10-28', at: 0, problems: [] });
    render(<TvHealth />);
    await screen.findByRole('list', { name: 'Problems' });
    mocks.health.mockResolvedValue({
      tvs: [],
      checkin: { day: '2026-10-28', at: 0, problems: [] },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Check now' }));
    await waitFor(() => expect(mocks.runCheckin).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('All TVs fine overnight')).toBeTruthy();
    expect(screen.getByText('All TVs fine.')).toBeTruthy();
    expect(screen.queryByRole('list', { name: 'Problems' })).toBeNull();
  });

  it('says so when no check-in has run yet', async () => {
    mocks.health.mockResolvedValue({ tvs: [], checkin: null });
    render(<TvHealth />);
    expect(await screen.findByText(/No check-in yet/)).toBeTruthy();
  });
});
