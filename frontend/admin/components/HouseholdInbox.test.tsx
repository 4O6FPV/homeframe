/** The household inbox on Home (#127): who shared what, and only while something waits. */

import { render, screen } from '@testing-library/react';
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
        ],
      })),
    },
  };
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
    const open = screen.getByRole('link', { name: 'Open' });
    expect(open.getAttribute('href')).toContain('/api/inbox/a1/file');
  });
});
