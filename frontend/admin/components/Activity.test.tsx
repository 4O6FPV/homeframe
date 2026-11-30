/**
 * Settings → Activity and the undo toast: deletions can be put back, and a
 * field that saves itself can be undone, from one toast (§9.3).
 */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: { activity: vi.fn(), restoreDeleted: vi.fn() },
  };
});

import { api } from '../api';
import { Activity } from './Activity';
import { RESTORED_EVENT, UndoHost, showUndo } from './ui/UndoToast';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const IN_A_WEEK = new Date(Date.now() + 7 * 86_400_000).toISOString();

beforeEach(() => vi.clearAllMocks());

describe('Activity', () => {
  it('says what changed and puts a deleted screen back', async () => {
    mocked.activity!.mockResolvedValue({ items: [
      { id: 'screen-1', at: '2026-11-29T10:00:00Z', sentence: 'Alex deleted the screen “Hall screen”.', undo: { restore: 'screen-1', until: IN_A_WEEK } },
      { id: 'audit-1', at: '2026-11-29T09:00:00Z', sentence: 'Alex added the screen “Hall screen”.', undo: null },
    ] });
    mocked.restoreDeleted!.mockResolvedValue({ sentence: 'Put back the screen “Hall screen”.' });
    const restored = vi.fn();
    window.addEventListener(RESTORED_EVENT, restored);
    render(<><UndoHost /><Activity /></>);
    expect(await screen.findByText('Alex deleted the screen “Hall screen”.')).toBeTruthy();
    expect(screen.getByText('Alex added the screen “Hall screen”.')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Put it back' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Put it back' }));
    expect(await screen.findByText('Put back the screen “Hall screen”.')).toBeTruthy();
    expect(mocked.restoreDeleted).toHaveBeenCalledWith('screen-1');
    expect(restored).toHaveBeenCalled();
    window.removeEventListener(RESTORED_EVENT, restored);
  });

  it('has a quiet empty state', async () => {
    mocked.activity!.mockResolvedValue({ items: [] });
    render(<Activity />);
    expect(await screen.findByText('Nothing has changed yet.')).toBeTruthy();
  });
});

describe('the undo toast', () => {
  it('undoes a field that saved itself', async () => {
    const undo = vi.fn(async () => undefined);
    render(<UndoHost />);
    act(() => showUndo('Alex shows as Al.', undo));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(await screen.findByText('Undone.')).toBeTruthy();
    expect(undo).toHaveBeenCalledTimes(1);
  });

  it('says why a put-back failed', async () => {
    mocked.restoreDeleted!.mockRejectedValue(new Error('That is no longer kept, so it cannot be put back.'));
    render(<UndoHost />);
    act(() => showUndo('Deleted the rule “Door”.', 'rule-1'));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(await screen.findByText('That is no longer kept, so it cannot be put back.')).toBeTruthy();
  });
});
