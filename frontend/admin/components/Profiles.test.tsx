/**
 * The device-profiles card, against a stubbed API.
 *
 * The contract under test is the one the admin standardized on: the primary
 * Save is disabled until the form is dirty, a backend refusal lands on the
 * field it names, and a successful save reports how many panels it reached —
 * because a profile edit relays out every board on that profile, and "saved"
 * with no evidence is the state that has somebody staring at a wall.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { DeviceProfile } from '../types';

// `vi.hoisted`, because the `vi.mock` factory below is hoisted above any
// ordinary top-level `const` and would find these uninitialized.
const { listProfiles, saveProfile } = vi.hoisted(() => ({
  listProfiles: vi.fn(),
  saveProfile: vi.fn(),
}));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: { ...real.api, listProfiles, saveProfile },
  };
});

// Imported after the mock so the component sees the stubbed api.
import { ApiError } from '../api';
import { Profiles } from './Profiles';

const PROFILE: DeviceProfile = {
  id: 'small-5in',
  name: '5" 800×480',
  width: 800,
  height: 480,
  orientation: 'landscape',
  scale: 1.25,
  diagonal_inches: 5,
  max_band: 1,
  grid: { columns: 3, row_height: 36, gap: 6 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
  device_class: 'pi-hdmi',
  performance_tier: 'low',
  schema_version: 1,
};

beforeEach(() => {
  vi.clearAllMocks();
  listProfiles.mockResolvedValue({ profiles: [PROFILE] });
});

async function openEditor() {
  render(<Profiles />);
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
  return screen.getByTestId('profile-editor');
}

describe('the profiles card', () => {
  it('lists what each profile decides: size, grid, bands, tier', async () => {
    render(<Profiles />);
    const row = (await screen.findByText('5" 800×480')).closest('tr')!;
    expect(row.textContent).toContain('800×480');
    expect(row.textContent).toContain('3 × 36px');
    // A band-1 panel renders band 1, and the cell says "1" rather than "1–1".
    expect(within(row).getByText('1', { selector: 'td' })).toBeTruthy();
    expect(row.textContent).toContain('low');
  });

  it('says that a profile edit reaches every board on it', async () => {
    render(<Profiles />);
    expect(
      await screen.findByText(/every board for that size is laid out again/),
    ).toBeTruthy();
  });
});

describe('the save contract', () => {
  it('offers nothing to save until the form is dirty', async () => {
    await openEditor();
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toHaveProperty('disabled', true);

    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '5' } });
    expect(save).toHaveProperty('disabled', false);

    // Typed back to what the record says: nothing to save again.
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '3' } });
    expect(save).toHaveProperty('disabled', true);
  });

  it('sends numbers where the model wants numbers, and reports the reach', async () => {
    saveProfile.mockImplementation(async (profile: DeviceProfile) => ({
      ...profile,
      panels_reloaded: 2,
    }));
    await openEditor();

    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '5' } });
    fireEvent.change(screen.getByLabelText('Diagonal, inches'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(saveProfile).toHaveBeenCalledTimes(1));
    const sent = saveProfile.mock.calls[0]?.[0] as DeviceProfile;
    expect(sent.grid.columns).toBe(5);
    expect(sent.diagonal_inches).toBeNull();
    expect(sent.id).toBe('small-5in');

    // The count, not just "saved" — the save reloaded walls.
    expect(await screen.findByText(/2 panels reloaded/)).toBeTruthy();
  });

  it('refuses an emptied number locally instead of saving a zero', async () => {
    await openEditor();
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Needs a number')).toBeTruthy();
    expect(saveProfile).not.toHaveBeenCalled();
  });

  it('puts a backend 422 on the field it names', async () => {
    saveProfile.mockRejectedValue(
      new ApiError('validation failed', 422, {
        detail: [{ loc: ['body', 'scale'], msg: 'Input should be less than or equal to 4' }],
      }),
    );
    await openEditor();

    fireEvent.change(screen.getByLabelText('Scale'), { target: { value: '9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const error = await screen.findByText('Input should be less than or equal to 4');
    // Inline, inside the field's own label — not a toast naming "body.scale".
    expect(error.closest('label')?.textContent).toContain('Scale');
    // The editor stays open with the bad value still there to fix.
    expect(screen.getByTestId('profile-editor')).toBeTruthy();
  });
});
