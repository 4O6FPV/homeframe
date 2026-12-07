/**
 * People → the person → Shift rotation (#129, PersonShifts.tsx; backend
 * models/shift_rotation.py): a pattern of days the family calendar shows as a band.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return { ApiError: MockApiError, api: { updatePerson: vi.fn() } };
});

import { api } from '../api';
import type { PersonInfo } from '../api';
import { PersonShifts, rotationWords } from './PersonShifts';
// The admin's words (registered by the shell, as in the app).
import './Shell';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const robin = (over: Partial<PersonInfo> = {}): PersonInfo => ({
  id: 'local_robin', revision: 4, entity_id: '', name: 'Robin', ha_name: 'Robin', display_name: '',
  has_photo: false, photo_url: null, crop: { focal_x: 0.5, focal_y: 0.5, zoom: 1 }, uploaded_at: null, in_ha: false,
  local: true, ...over,
});

beforeEach(() => vi.clearAllMocks());

describe('a shift rotation', () => {
  it('says there is none, and sets one up from a preset', async () => {
    const onSaved = vi.fn();
    mocked.updatePerson!.mockResolvedValue(robin({ revision: 5 }));
    render(<PersonShifts person={robin()} onSaved={onSaved} onStatus={vi.fn()} />);
    expect(screen.getByText(/Shift rotation: none/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Set up' }));
    fireEvent.click(screen.getByRole('button', { name: '2 days, 2 nights, 4 off' }));
    fireEvent.change(screen.getByLabelText('First day of the first part'), { target: { value: '2026-12-07' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    // A person with no Home Assistant entity sends none.
    expect(mocked.updatePerson).toHaveBeenCalledWith('local_robin', {
      rotation: { start: '2026-12-07', steps: [{ label: 'Days', days: 2 }, { label: 'Nights', days: 2 }, { label: 'Off', days: 4 }] },
      entity_id: undefined,
    }, 4);
  });

  it('a part of no days cannot be saved, and a kept rotation can be removed', async () => {
    const kept = { start: '2026-12-07', steps: [{ label: 'On shift', days: 4 }, { label: 'Off', days: 4 }] };
    mocked.updatePerson!.mockResolvedValue(robin());
    render(<PersonShifts person={robin({ rotation: kept })} onSaved={vi.fn()} onStatus={vi.fn()} />);
    expect(rotationWords(kept)).toBe('On shift 4, Off 4, from Dec 7, 2026');
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    fireEvent.change(screen.getAllByLabelText('Days')[0]!, { target: { value: '0' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Remove the rotation' }));
    await waitFor(() => expect(mocked.updatePerson).toHaveBeenCalledWith('local_robin', { clear_rotation: true, entity_id: undefined }, 4));
  });
});
