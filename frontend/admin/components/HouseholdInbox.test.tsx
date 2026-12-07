/** The household inbox on Home (#127, #52): who shared what, what waits, and only while something does. */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../api/inbox', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/inbox')>();
  return {
    ...real,
    inboxApi: {
      ...real.inboxApi,
      inbox: vi.fn(async () => ({
        pending: 1,
        items: [
          { id: 'a1', kind: 'pdf', content_type: 'application/pdf', bytes: 9, name: 'trip.pdf', note: 'School trip form', by_name: 'Sam', at: 1_780_000_000, status: 'pending' },
          { id: 'b2', kind: 'photo', content_type: 'image/jpeg', bytes: 9, name: '', note: '', by_name: 'Alex', at: 1_780_000_000, status: 'done' },
          {
            id: 'c3', kind: 'photo', content_type: 'image/jpeg', bytes: 9, name: '', note: '', by_name: 'Mia', at: 1_780_000_000,
            status: 'pending', title: 'the school flyer', file: true,
            proposals: [
              { id: 'p1', kind: 'event', status: 'proposed', title: 'Concert', confidence: 0.9, source: '', who: [], warnings: [] },
              { id: 'p2', kind: 'todo', status: 'proposed', title: 'Slip', confidence: 0.9, source: '', who: [], warnings: [] },
              { id: 'p3', kind: 'todo', status: 'rejected', title: 'Old', confidence: 0.9, source: '', who: [], warnings: [] },
            ],
          },
        ],
      })),
    },
  };
});

const byo = vi.hoisted(() => ({
  documentDestinations: vi.fn(async () => ({ destinations: [] as { service: string; account: string; name: string; where: string }[] })),
  storeDocument: vi.fn(async () => ({ id: 'a1', status: 'done' })),
}));
vi.mock('../api/byo', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/byo')>();
  return { ...real, byoApi: { ...real.byoApi, ...byo } };
});

import { HouseholdInbox, inboxLine } from './HouseholdInbox';

describe('the household inbox', () => {
  it('says who shared what', () => {
    expect(inboxLine({ by_name: 'Sam', kind: 'pdf', at: 0 }, 0)).toMatch(/^Sam · a PDF · /);
    expect(inboxLine({ by_name: '', kind: 'photo', at: 0 }, 0)).toMatch(/^Someone · a photo · /);
  });

  it('lists only what is still waiting, each with a way to open it', async () => {
    render(<HouseholdInbox />);
    expect(await screen.findByText('School trip form')).toBeTruthy();
    expect(screen.queryByText(/Alex/)).toBeNull();
    const [open] = screen.getAllByRole('link', { name: 'Open' });
    expect(open?.getAttribute('href')).toContain('/api/inbox/a1/file');
  });

  it('says how many proposals wait and where to review them', async () => {
    render(<HouseholdInbox />);
    expect(await screen.findByText('2 things from the school flyer')).toBeTruthy();
    const reviews = screen.getAllByRole('link', { name: 'Review' });
    expect(reviews.map((link) => link.getAttribute('href'))).toEqual(['#/household/inbox', '#/household/inbox']);
    expect(screen.getAllByRole('button', { name: 'Done' })).toHaveLength(1);
  });

  it('offers to store a document where the household keeps its papers, when one is connected', async () => {
    byo.documentDestinations.mockResolvedValueOnce({ destinations: [
      { service: 'paperless', account: '', name: 'Paperless-ngx', where: 'http://paperless.local/…' },
    ] });
    render(<HouseholdInbox />);
    const [first] = await screen.findAllByRole('button', { name: 'Store in Paperless-ngx' });
    fireEvent.click(first!);
    await waitFor(() => expect(byo.storeDocument).toHaveBeenCalledWith('a1', { service: 'paperless', account: '' }));
  });

  it('offers no storing with nothing connected', async () => {
    render(<HouseholdInbox />);
    await screen.findByText('School trip form');
    expect(screen.queryByRole('button', { name: /Store in/ })).toBeNull();
  });
});
