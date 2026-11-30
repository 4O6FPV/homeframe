/**
 * Travel limits — a draft until "Save limits".
 *
 * The old screen saved on every keystroke, so a half-typed "8" reached the
 * panels as an 8% ceiling. These pin the new contract: edits stay local, the
 * save is disabled until something changed and refuses an inverted range, and
 * one PUT carries the whole record.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly detail?: unknown,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      coverLimits: vi.fn(),
      saveCoverLimits: vi.fn(),
      searchEntities: vi.fn(async () => ({ total: 0, entities: [] })),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: [] })),
    },
  };
});

import { api } from '../api';
import { CoverLimits } from './CoverLimits';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const LIMITS = {
  default: { min: 0, max: 100 },
  per_entity: { 'cover.big_main_window': { min: 0, max: 83 } },
};

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('CoverLimits', () => {
  it('shows the default and each override, with nothing to save yet', async () => {
    mocked.coverLimits?.mockResolvedValue(LIMITS);
    render(<CoverLimits />);
    expect(await screen.findByText('cover.big_main_window')).toBeTruthy();
    expect((screen.getByLabelText('Every blind — closed at') as HTMLInputElement).value).toBe('0');
    expect((screen.getByLabelText('cover.big_main_window — open at') as HTMLInputElement).value).toBe('83');
    expect((screen.getByRole('button', { name: 'Save limits' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps edits local until Save limits, then sends the whole record once', async () => {
    mocked.coverLimits?.mockResolvedValue(LIMITS);
    mocked.saveCoverLimits?.mockImplementation(async (body: unknown) => body);
    render(<CoverLimits />);
    const openAt = await screen.findByLabelText('Every blind — open at');

    fireEvent.change(openAt, { target: { value: '90' } });
    expect(mocked.saveCoverLimits).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Save limits' }));
    await waitFor(() =>
      expect(mocked.saveCoverLimits).toHaveBeenCalledWith({
        default: { min: 0, max: 90 },
        per_entity: { 'cover.big_main_window': { min: 0, max: 83 } },
      }),
    );
    expect(await screen.findByText('Saved')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save limits' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('refuses to save a closed position at or above the open one', async () => {
    mocked.coverLimits?.mockResolvedValue(LIMITS);
    render(<CoverLimits />);
    const closedAt = await screen.findByLabelText('cover.big_main_window — closed at');
    fireEvent.change(closedAt, { target: { value: '83' } });
    expect(screen.getByRole('alert').textContent).toMatch(/below its open position/);
    expect((screen.getByRole('button', { name: 'Save limits' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('"Use the default" drops the override from the draft', async () => {
    mocked.coverLimits?.mockResolvedValue(LIMITS);
    mocked.saveCoverLimits?.mockImplementation(async (body: unknown) => body);
    render(<CoverLimits />);
    await screen.findByText('cover.big_main_window');
    fireEvent.click(screen.getByRole('button', { name: 'Use the default' }));
    expect(screen.queryByText('cover.big_main_window')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save limits' }));
    await waitFor(() =>
      expect(mocked.saveCoverLimits).toHaveBeenCalledWith({ default: { min: 0, max: 100 }, per_entity: {} }),
    );
  });
});
