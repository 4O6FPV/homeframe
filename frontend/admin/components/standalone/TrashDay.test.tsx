/**
 * Trash day's holidays (#136): days with no pickup are added from a date
 * picker, listed by their words, removed one by one, and saved with the rest.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import type { StandaloneState } from '../../api/standalone';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  standalone: vi.fn(),
  setTrashDay: vi.fn(),
  features: vi.fn(async () => ({ features: [], groups: [] })),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { TrashDay } from './TrashDay';

const trash = {
  weekday: 4, recycling: 'never' as const, recycling_starts: null, evening_from: '17:00',
  holidays: ['2026-12-25'], next: '2026-12-26', next_recycling: false, next_moved: true,
};

function state(extra: Partial<typeof trash> = {}): StandaloneState {
  return { trash: { ...trash, ...extra } } as unknown as StandaloneState;
}

afterEach(() => {
  for (const fn of Object.values(mocks)) fn.mockClear();
});

describe('Trash day holidays', () => {
  it('lists, adds and removes days with no pickup, and says a pickup moved', async () => {
    mocks.standalone.mockResolvedValue(state());
    mocks.setTrashDay.mockImplementation(async (body: { holidays: string[] }) => state({ holidays: body.holidays }));
    render(<TrashDay />);
    expect(await screen.findByText(/Moved a day for a holiday\./)).toBeTruthy();
    const list = (await screen.findByText('Holidays with no pickup')).closest('.hda-field')! as HTMLElement;
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    const add = within(list).getByRole('button', { name: 'Add holiday' }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    fireEvent.change(within(list).getByLabelText('Holiday'), { target: { value: '2026-11-26' } });
    fireEvent.click(add);
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    fireEvent.click(within(list).getAllByRole('button', { name: /^Remove / })[1]!);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.setTrashDay).toHaveBeenCalledWith(expect.objectContaining({ holidays: ['2026-11-26'] })));
  });
});
