/**
 * The house's own Home Assistant scripts: every one optional, empty on a new
 * install, saved with the revision the page loaded.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: { getHaHooks: vi.fn(), saveHaHooks: vi.fn() },
}));

// A plain box per picker: the real one loads Home Assistant's entities.
vi.mock('./EntityPicker', () => ({
  EntityPicker: ({ label, value, onChange }: { label: string; value: string | null; onChange: (id: string | null) => void }) => (
    <input aria-label={label} value={value ?? ''} onChange={(event) => onChange(event.target.value || null)} />
  ),
}));

import { api } from '../api';
import { HaHooks } from './Connections';

const mocked = api as unknown as Record<'getHaHooks' | 'saveHaHooks', ReturnType<typeof vi.fn>>;

const HOOKS = [
  { id: 'tv_action', label: 'TV one-press buttons and turning a TV off', was: 'script.homeframe_action' },
  { id: 'tv_listen', label: "TV search: ask this room's voice assistant", was: 'script.homeframe_listen' },
];

afterEach(() => vi.clearAllMocks());

describe('HaHooks', () => {
  it('starts empty and saves only what was set, from the loaded revision', async () => {
    mocked.getHaHooks.mockResolvedValue({ scripts: {}, revision: 3, hooks: HOOKS });
    mocked.saveHaHooks.mockResolvedValue({ scripts: { tv_listen: 'script.ask' }, revision: 4, hooks: HOOKS });
    render(<HaHooks />);

    const listen = await screen.findByLabelText("TV search: ask this room's voice assistant");
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect((screen.getByLabelText('TV one-press buttons and turning a TV off') as HTMLInputElement).value).toBe('');

    fireEvent.change(listen, { target: { value: 'script.ask' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocked.saveHaHooks).toHaveBeenCalledWith({ tv_listen: 'script.ask' }, 3));
    expect(await screen.findByText(/The TVs have been sent the change/)).toBeTruthy();
  });
});
