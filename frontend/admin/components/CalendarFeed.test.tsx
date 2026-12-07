/**
 * The calendar feed's control: off until turned on, a link made for the
 * household or one person and shown once with a way to copy it, a reset that
 * asks first, and nothing at all on a server that has no feed.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: {
    calendarFeed: vi.fn(),
    setCalendarFeed: vi.fn(),
    newCalendarFeedLink: vi.fn(),
    removeCalendarFeedLink: vi.fn(),
    listPeople: vi.fn(),
  },
}));

vi.mock('../lib/utils', async (original) => ({
  ...(await original<typeof import('../lib/utils')>()),
  copyText: vi.fn(async () => true),
}));

import { api } from '../api';
import { copyText } from '../lib/utils';
import { CalendarFeed } from './CalendarFeed';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const OFF = { enabled: false, house: false, people: [] };
const ON = { enabled: true, house: false, people: [] };
const PEOPLE = { people: [{ id: 'person_alex', name: 'Alex' }, { id: 'person_mia', name: 'Mia' }] };
const PATH = '/api/calendar-feed/a-long-secret.ics';

beforeEach(() => {
  vi.mocked(copyText).mockResolvedValue(true);
  mocked.listPeople?.mockResolvedValue(PEOPLE);
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('CalendarFeed', () => {
  it('is off until someone turns it on, with no links offered', async () => {
    mocked.calendarFeed?.mockResolvedValue(OFF);
    mocked.setCalendarFeed?.mockResolvedValue(ON);
    render(<CalendarFeed />);
    const toggle = await screen.findByRole('switch', { name: 'Calendar links' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(screen.queryByRole('list', { name: 'Calendar links' })).toBeNull();

    fireEvent.click(toggle);
    await waitFor(() => expect(mocked.setCalendarFeed).toHaveBeenCalledWith(true));
    const list = await screen.findByRole('list', { name: 'Calendar links' });
    expect(within(list).getAllByRole('listitem').map((row) => row.getAttribute('aria-label')))
      .toEqual(['Whole household', expect.stringContaining('Alex'), expect.stringContaining('Mia')]);
  });

  it('makes the household link, shows it once and copies it', async () => {
    mocked.calendarFeed?.mockResolvedValue(ON);
    mocked.newCalendarFeedLink?.mockResolvedValue({ ...ON, house: true, path: PATH });
    render(<CalendarFeed />);
    const house = await screen.findByRole('listitem', { name: 'Whole household' });
    fireEvent.click(within(house).getByRole('button', { name: 'Make a link' }));

    const link = await screen.findByTestId('calendar-feed-link');
    expect(mocked.newCalendarFeedLink).toHaveBeenCalledWith(null);
    expect(link.textContent).toBe(`${window.location.origin}${PATH}`);
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() => expect(copyText).toHaveBeenCalledWith(`${window.location.origin}${PATH}`));
    expect(await screen.findByText('Link copied.')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByTestId('calendar-feed-link')).toBeNull();
    expect(within(house).getByRole('button', { name: 'Reset link' })).toBeTruthy();
  });

  it('resets one person’s link only after asking', async () => {
    mocked.calendarFeed?.mockResolvedValue({ ...ON, people: ['person_mia'] });
    mocked.newCalendarFeedLink?.mockResolvedValue({ ...ON, people: ['person_mia'], path: PATH });
    const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<CalendarFeed />);
    const mia = await screen.findByRole('listitem', { name: /Mia/ });

    fireEvent.click(within(mia).getByRole('button', { name: 'Reset link' }));
    await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
    expect(mocked.newCalendarFeedLink).not.toHaveBeenCalled();

    fireEvent.click(within(mia).getByRole('button', { name: 'Reset link' }));
    await waitFor(() => expect(mocked.newCalendarFeedLink).toHaveBeenCalledWith('person_mia'));
    expect((await screen.findByTestId('calendar-feed-link')).textContent).toContain(PATH);
  });

  it('removes a link after asking', async () => {
    mocked.calendarFeed?.mockResolvedValue({ ...ON, house: true });
    mocked.removeCalendarFeedLink?.mockResolvedValue(ON);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<CalendarFeed />);
    const house = await screen.findByRole('listitem', { name: 'Whole household' });
    fireEvent.click(within(house).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(mocked.removeCalendarFeedLink).toHaveBeenCalledWith(null));
    expect(await within(house).findByRole('button', { name: 'Make a link' })).toBeTruthy();
  });

  it('shows nothing on a server without the feed', async () => {
    mocked.calendarFeed?.mockRejectedValue(new Error('Not Found'));
    const { container } = render(<CalendarFeed />);
    await waitFor(() => expect(mocked.calendarFeed).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });
});
