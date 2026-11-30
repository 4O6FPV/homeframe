/**
 * Hidden entities — the list is edited on screen and saved on purpose.
 *
 * Picking adds, × removes, and nothing reaches the server until Save; Save
 * goes quiet again once the server's list and the screen's agree.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: { ignored: vi.fn(), saveIgnored: vi.fn() },
  };
});

// The picker is another screen's concern; here it is a button that picks one id.
vi.mock('./EntityPicker', () => ({
  EntityPicker: ({ onChange, label }: { onChange: (id: string | null) => void; label: string }) => (
    <button type="button" onClick={() => onChange('media_player.tesla')}>{label}</button>
  ),
}));

import { api } from '../api';
import { Ignored } from './Ignored';

const mocked = api as unknown as { ignored: ReturnType<typeof vi.fn>; saveIgnored: ReturnType<typeof vi.fn> };

beforeEach(() => {
  mocked.ignored.mockResolvedValue({ entity_ids: ['media_player.driveway'] });
});
afterEach(() => {
  mocked.ignored.mockReset();
  mocked.saveIgnored.mockReset();
});

describe('Hidden entities', () => {
  it('lists what is hidden as identifier chips and counts them in the head', async () => {
    render(<Ignored />);
    expect((await screen.findByText('media_player.driveway')).closest('.hda-chip')).toBeTruthy();
    expect(screen.getByText('1 hidden')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('adds on pick, removes on ×, and saves the whole list once', async () => {
    mocked.saveIgnored.mockImplementation(async (ids: string[]) => ({ entity_ids: ids }));
    render(<Ignored />);
    await screen.findByText('media_player.driveway');
    fireEvent.click(screen.getByRole('button', { name: 'Hide an entity' }));
    expect(screen.getByText('media_player.tesla')).toBeTruthy();
    expect(mocked.saveIgnored).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Notice media_player.driveway again' }));
    expect(screen.queryByText('media_player.driveway')).toBeNull();
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocked.saveIgnored).toHaveBeenCalledWith(['media_player.tesla']));
    await waitFor(() => expect(screen.getByRole('status').textContent).toMatch(/1 entity is hidden/));
    expect(save.disabled).toBe(true);
  });

  it('discards unsaved edits back to what the server holds', async () => {
    render(<Ignored />);
    await screen.findByText('media_player.driveway');
    fireEvent.click(screen.getByRole('button', { name: 'Hide an entity' }));
    fireEvent.click(screen.getByRole('button', { name: 'Discard changes' }));
    expect(screen.queryByText('media_player.tesla')).toBeNull();
    expect(mocked.saveIgnored).not.toHaveBeenCalled();
  });

  it('is one sentence when nothing is hidden', async () => {
    mocked.ignored.mockResolvedValue({ entity_ids: [] });
    render(<Ignored />);
    expect(await screen.findByText(/every entity is being watched/)).toBeTruthy();
  });
});
