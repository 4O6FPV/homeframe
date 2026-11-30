/**
 * Seasons: the Plex library's state, the row the TVs show today, and editing a
 * season — turning it off, pinning and keeping out titles, suggesting classics
 * to request, saving the list — and Overseerr/Seerr connected beside Plex.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Season, SeasonsView } from '../tvhub';

const mocks = vi.hoisted(() => ({
  getSeasons: vi.fn(), saveSeasons: vi.fn(), savePlex: vi.fn(), rescanPlex: vi.fn(), searchPlex: vi.fn(),
  recheckRequests: vi.fn(),
}));
const apiMocks = vi.hoisted(() => ({ getOverseerr: vi.fn(), saveOverseerr: vi.fn(), forgetOverseerr: vi.fn() }));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...apiMocks } };
});
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, ...mocks } };
});

import { describeWindow, parseSuggestion, Seasons, shortDay } from './Seasons';

const HALLOWEEN: Season = {
  id: 'halloween', name: 'Halloween', title: 'For Halloween', enabled: true, builtin: true,
  window: { kind: 'fixed', start: '10-01', end: '10-31' },
  collections: ['Halloween'], labels: ['Spooky'], genres: ['Horror'], keywords: ['Haunted'],
  summary_keywords: ['trick-or-treat'], avoid_genres: [], include: [], exclude: [], min_count: 3, shows: false,
  suggest: [{ title: 'Hocus Pocus', year: 1993 }, { title: 'Casper', year: 1995 }],
};
const EASTER: Season = {
  ...HALLOWEEN, id: 'easter', name: 'Easter', title: 'For Easter', genres: [],
  window: { kind: 'easter', before: 14, after: 1 },
};

function view(over: Partial<SeasonsView> = {}): SeasonsView {
  return {
    seasons: [HALLOWEEN, EASTER],
    plex: { base_url: 'http://plex.example.lan:32400', has_token: true, configured: true },
    library: { scanned_at: Date.now() / 1000 - 3600, items: 812, movies: 640, error: '' },
    requests: { configured: true, error: '', checked_at: Date.now() / 1000 - 60 },
    date: '2026-10-20',
    preview: [
      {
        id: 'halloween', name: 'Halloween', title: 'For Halloween', enabled: true, active: true,
        starts: '2026-10-01', ends: '2026-10-31', matched: 3, curated_only: false, min_count: 3, shown: true,
        items: [
          { rating_key: '11', title: 'The Haunted Mill', year: 1990, type: 'movie', watched: false, why: 'title: Haunted', match: 'title' },
          { rating_key: '12', title: 'Midnight Creature', year: 1985, type: 'movie', watched: false, why: 'genre: Horror', match: 'genre' },
          { rating_key: '13', title: 'Ghost Ship Party', year: 2001, type: 'movie', watched: true, why: 'collection: Halloween', match: 'curated' },
        ],
        suggested: [
          { title: 'Hocus Pocus', year: 1993, state: 'requestable' },
          { title: 'Casper', year: 1995, state: 'in_plex' },
        ],
      },
      {
        id: 'easter', name: 'Easter', title: 'For Easter', enabled: true, active: false,
        starts: '2027-03-14', ends: '2027-03-29', matched: 0, curated_only: false, min_count: 3, shown: false, items: [],
        suggested: [],
      },
    ],
    ...over,
  };
}

beforeEach(() => {
  apiMocks.getOverseerr.mockResolvedValue({ configured: true, base_url: 'http://requests.example.lan:5055', has_api_key: true, verified: true });
  mocks.getSeasons.mockResolvedValue(view());
  mocks.saveSeasons.mockImplementation(async (seasons: Season[]) => view({ seasons }));
});
afterEach(() => {
  for (const fn of [...Object.values(mocks), ...Object.values(apiMocks)]) fn.mockReset();
});

describe('Seasons', () => {
  it('reads windows and days plainly', () => {
    expect(shortDay('2026-10-01')).toBe('Oct 1');
    expect(describeWindow({ kind: 'fixed', start: '12-26', end: '01-02' })).toBe('Dec 26 – Jan 2');
    expect(describeWindow({ kind: 'easter', before: 14, after: 1 })).toBe('Easter, 14 days before to 1 after');
    expect(describeWindow({ kind: 'nth_weekday', month: 11, weekday: 3, nth: 4, before: 7, after: 1 }))
      .toBe('4th Thursday of Nov, 7 days before to 1 after');
  });

  it('reads a suggested title and its year', () => {
    expect(parseSuggestion('Hocus Pocus (1993)')).toEqual({ title: 'Hocus Pocus', year: 1993 });
    expect(parseSuggestion('The Addams Family, 1991')).toEqual({ title: 'The Addams Family', year: 1991 });
    expect(parseSuggestion('  Elf ')).toEqual({ title: 'Elf', year: null });
    expect(parseSuggestion('1917')).toEqual({ title: '1917', year: null });
    expect(parseSuggestion('   ')).toBeNull();
  });

  it("shows the library, today's row and each season's state", async () => {
    render(<Seasons />);
    expect(await screen.findByText(/812 titles, read/)).toBeTruthy();

    const today = screen.getByRole('group', { name: 'For Halloween' });
    expect(within(today).getByText('The Haunted Mill (1990)')).toBeTruthy();
    expect(within(today).getByText('Ghost Ship Party (2001) · watched')).toBeTruthy();

    const halloween = screen.getByRole('group', { name: 'Halloween' });
    expect(within(halloween).getByText('On the TVs')).toBeTruthy();
    expect(within(halloween).getByText(/Oct 1 – Oct 31 · 3 titles/)).toBeTruthy();
    expect(within(screen.getByRole('group', { name: 'Easter' })).getByText('Next: Mar 14')).toBeTruthy();
    // A classic to request is on the TVs too; one in Plex is just a Plex title.
    expect(within(today).getByText('Hocus Pocus (1993) · on the TVs to request')).toBeTruthy();
    expect(within(today).queryByText(/Casper/)).toBeNull();
  });

  it('suggests classics to request and shows where each stands', async () => {
    render(<Seasons />);
    const halloween = await screen.findByRole('group', { name: 'Halloween' });
    fireEvent.click(within(halloween).getByRole('button', { name: 'Edit' }));
    const suggested = screen.getByRole('group', { name: 'Suggested classics' });
    expect(within(suggested).getByText('Casper (1995) · in Plex ×')).toBeTruthy();

    fireEvent.click(within(suggested).getByRole('button', { name: 'Remove Casper' }));
    fireEvent.change(within(suggested).getByLabelText(/Suggest a title/), { target: { value: 'Beetlejuice (1988)' } });
    fireEvent.click(within(suggested).getByRole('button', { name: 'Add' }));
    expect(within(suggested).getByText('Beetlejuice (1988) ×')).toBeTruthy();

    fireEvent.click(screen.getAllByRole('button', { name: 'Save' }).at(-1)!);
    await waitFor(() => expect(mocks.saveSeasons).toHaveBeenCalledTimes(1));
    const saved = (mocks.saveSeasons.mock.calls[0]![0] as Season[]).find((s) => s.id === 'halloween');
    expect(saved?.suggest).toEqual([{ title: 'Hocus Pocus', year: 1993 }, { title: 'Beetlejuice', year: 1988 }]);
  });

  it('says how Plex and Overseerr are, and sends their set-up to Connections', async () => {
    render(<Seasons />);
    const sources = (await screen.findByText('Where the titles come from')).closest('section') as HTMLElement;
    expect(within(sources).getByText('Plex connected')).toBeTruthy();
    // One form per service, in Connections (P0-7): none of them here.
    expect(within(sources).queryByLabelText(/API key|Token/)).toBeNull();
    for (const link of within(sources).getAllByRole('link')) expect(link.getAttribute('href')).toBe('#/settings');
  });

  it('says when no row shows on a day', async () => {
    mocks.getSeasons.mockResolvedValue(view({ preview: view().preview.map((p) => ({ ...p, shown: false })) }));
    render(<Seasons />);
    expect(await screen.findByText('No seasonal row today.')).toBeTruthy();
  });

  it('turns a season off, keeps a title out, pins one, and saves the list', async () => {
    mocks.searchPlex.mockResolvedValue([{ rating_key: '40', title: 'Pumpkin Patch', year: 2012, type: 'movie' }]);
    render(<Seasons />);
    const easter = await screen.findByRole('group', { name: 'Easter' });
    fireEvent.click(within(easter).getByLabelText('On'));

    const halloween = screen.getByRole('group', { name: 'Halloween' });
    fireEvent.click(within(halloween).getByRole('button', { name: 'Edit' }));
    const matches = screen.getByRole('group', { name: 'Halloween matches' });
    const creature = within(matches).getByText('Midnight Creature (1985)').closest('.hda-rowitem') as HTMLElement;
    fireEvent.click(within(creature).getByRole('button', { name: 'Keep out' }));

    fireEvent.change(screen.getByLabelText('Find a title in Plex'), { target: { value: 'pump' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    await screen.findByText('Pumpkin Patch (2012)');
    fireEvent.click(screen.getByRole('button', { name: 'Pin' }));
    expect(within(screen.getByRole('group', { name: 'Pinned' })).getByText(/Pumpkin Patch/)).toBeTruthy();

    fireEvent.click(screen.getAllByRole('button', { name: 'Save' }).at(-1)!);
    await waitFor(() => expect(mocks.saveSeasons).toHaveBeenCalledTimes(1));
    const saved = mocks.saveSeasons.mock.calls[0]![0] as Season[];
    expect(saved.find((s) => s.id === 'easter')?.enabled).toBe(false);
    const h = saved.find((s) => s.id === 'halloween');
    expect(h?.exclude).toEqual([{ rating_key: '12', title: 'Midnight Creature', year: 1985 }]);
    expect(h?.include).toEqual([{ rating_key: '40', title: 'Pumpkin Patch', year: 2012 }]);
    expect(await screen.findByText('Saved. The TVs have the new row.')).toBeTruthy();
  });

  it('adds a season of its own, and only those can be removed', async () => {
    render(<Seasons />);
    await screen.findByRole('group', { name: 'Halloween' });
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Add a season' }));
    expect(screen.getByRole('group', { name: 'New season' })).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: 'Save' }).at(-1)!);
    await waitFor(() => expect(mocks.saveSeasons).toHaveBeenCalled());
    expect((mocks.saveSeasons.mock.calls[0]![0] as Season[]).map((s) => s.id)).toEqual(['halloween', 'easter', 'custom-1']);
  });


});
