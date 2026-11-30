/** Plex, set up once in Connections (P0-7). */

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getSeasons: vi.fn(), savePlex: vi.fn(), rescanPlex: vi.fn(), savePlexRows: vi.fn() }));
vi.mock('../../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, ...mocks } };
});

import { Plex } from './Plex';

const VIEW = {
  plex: { configured: true, has_token: true, base_url: 'http://media.example.lan:32400' },
  library: { items: 812, movies: 640, scanned_at: Date.now() / 1000 - 60, error: null },
};

beforeEach(() => {
  for (const fn of Object.values(mocks)) fn.mockReset();
  mocks.getSeasons.mockResolvedValue(VIEW);
});

describe('Plex', () => {
  it('connects Plex and says when it fails', async () => {
    mocks.savePlex.mockResolvedValue({ ...VIEW, ok: false, error: 'Plex refused the token' });
    render(<Plex />);
    fireEvent.change(await screen.findByLabelText(/Token/), { target: { value: 'not-a-real-token' } });
    fireEvent.click(screen.getByRole('button', { name: 'Connect Plex' }));
    expect(await screen.findByText('Plex refused the token')).toBeTruthy();
    expect(mocks.savePlex).toHaveBeenCalledWith({ base_url: 'http://media.example.lan:32400', token: 'not-a-real-token' });
  });

  it('says who fills the Plex rows and changes it', async () => {
    const rows = { source: 'auto', active: 'homeframe', publisher_at: null, built_at: Date.now() / 1000 - 120,
      error: '', entity: 'sensor.homeframe_plex_new' };
    mocks.getSeasons.mockResolvedValue({ ...VIEW, plex_rows: rows });
    mocks.savePlexRows.mockResolvedValue({ ...VIEW, plex_rows: { ...rows, source: 'publisher', active: 'publisher' } });
    render(<Plex />);
    const select = await screen.findByLabelText(/Plex rows from/);
    expect(screen.getByText(/Now: Homeframe builds them from this Plex/)).toBeTruthy();
    fireEvent.change(select, { target: { value: 'publisher' } });
    expect(await screen.findByText(/Now: your publisher sends them/)).toBeTruthy();
    expect(mocks.savePlexRows).toHaveBeenCalledWith('publisher');
  });
});
