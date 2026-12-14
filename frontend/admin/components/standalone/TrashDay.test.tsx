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

function state(extra: Record<string, unknown> = {}, weather: unknown = null): StandaloneState {
  return { trash: { ...trash, ...extra }, weather } as unknown as StandaloneState;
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

  it('looks holidays up for the place\'s country, off until ticked, each one with its own tick', async () => {
    mocks.standalone.mockResolvedValue(state({}, { country_code: 'gb' }));
    mocks.setTrashDay.mockImplementation(async (body: Record<string, unknown>) => state({
      ...body,
      looked_up: [
        { key: 'christmas', date: '2026-12-25', skipped: false },
        { key: 'boxing_day', date: '2026-12-28', skipped: false },
      ],
    }));
    render(<TrashDay />);
    const tick = await screen.findByLabelText('Look up holidays for me') as HTMLInputElement;
    expect(tick.checked).toBe(false);
    fireEvent.click(tick);
    expect((screen.getByLabelText('Country') as HTMLSelectElement).value).toBe('GB');
    expect(screen.getByText('Save to see the holidays for the next year.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.setTrashDay).toHaveBeenCalledWith(expect.objectContaining({ holiday_country: 'GB', holidays: ['2026-12-25'] })));
    const boxing = await screen.findByLabelText(/^Boxing Day, / ) as HTMLInputElement;
    expect(boxing.checked).toBe(true);
    fireEvent.click(boxing);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.setTrashDay).toHaveBeenLastCalledWith(expect.objectContaining({ skip_holidays: ['boxing_day'] })));
  });
});
