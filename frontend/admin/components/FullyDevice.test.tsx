/**
 * The Add-Fully-Kiosk flow (#114).
 *
 * What a person could get burned by, pinned:
 *
 * - Add is gated on a *successful* test of the *current* credentials — a
 *   record registered against a typo'd address is a tablet that never answers,
 *   and editing the address or password must re-demand the evidence.
 * - The password is write-only: after a successful add the field is empty and
 *   the value appears nowhere in the DOM.
 * - A failed test is a message, not a dead button and a mystery.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  api: {
    testFully: vi.fn(),
    createFullyPanel: vi.fn(),
  },
}));

import { api } from '../api';
import { AddFully } from './FullyDevice';

const mocked = api as unknown as {
  testFully: ReturnType<typeof vi.fn>;
  createFullyPanel: ReturnType<typeof vi.fn>;
};

const HEALTHY_TEST = {
  ok: true,
  device_name: 'Lenovo Tab M10',
  app_version: '1.57.2',
  battery_level: 76,
  screen_on: true,
};

const CREATED = {
  panel: { id: 'hall', name: 'Hall tablet', kind: 'fully', has_token: true, dashboard_id: null },
  token: 'tok-once',
  kiosk_url: 'http://server/panel?token=tok-once',
  device_configured: true,
  device_error: null,
  note: 'The tablet has been pointed at its kiosk URL.',
};

function fillForm() {
  fireEvent.change(screen.getByPlaceholderText('hall-tablet'), { target: { value: 'hall' } });
  fireEvent.change(screen.getByPlaceholderText('Hall tablet'), {
    target: { value: 'Hall tablet' },
  });
  fireEvent.change(screen.getByPlaceholderText('192.0.2.40'), {
    target: { value: '192.0.2.40' },
  });
  fireEvent.change(screen.getByLabelText('Remote admin password'), {
    target: { value: 'admin-pw' },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('the add flow', () => {
  it('gates Add on a successful test', async () => {
    mocked.testFully.mockResolvedValue(HEALTHY_TEST);
    render(<AddFully onCreated={vi.fn()} />);
    fillForm();

    const add = screen.getByRole('button', { name: 'Add device' });
    expect(add).toHaveProperty('disabled', true);

    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByRole('status').textContent).toContain('Lenovo Tab M10');
    });
    expect(screen.getByRole('status').textContent).toContain('Fully 1.57.2');
    expect(add).toHaveProperty('disabled', false);
    expect(mocked.testFully).toHaveBeenCalledWith({
      host: '192.0.2.40',
      password: 'admin-pw',
    });
  });

  it('re-demands a test when the credentials change', async () => {
    mocked.testFully.mockResolvedValue(HEALTHY_TEST);
    render(<AddFully onCreated={vi.fn()} />);
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add device' })).toHaveProperty('disabled', false);
    });

    // A different password is different evidence.
    fireEvent.change(screen.getByLabelText('Remote admin password'), {
      target: { value: 'other-pw' },
    });
    expect(screen.getByRole('button', { name: 'Add device' })).toHaveProperty('disabled', true);
  });

  it('a failed test is a message, not a mystery', async () => {
    mocked.testFully.mockResolvedValue({ ok: false, error: 'Fully refused the command: Please login' });
    render(<AddFully onCreated={vi.fn()} />);
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByText(/Please login/)).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'Add device' })).toHaveProperty('disabled', true);
  });

  it('registers, hands the kiosk URL up, and forgets the password', async () => {
    mocked.testFully.mockResolvedValue(HEALTHY_TEST);
    mocked.createFullyPanel.mockResolvedValue(CREATED);
    const onCreated = vi.fn();
    const { container } = render(<AddFully onCreated={onCreated} />);
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add device' })).toHaveProperty('disabled', false);
    });

    fireEvent.click(screen.getByRole('button', { name: 'Add device' }));
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith({
        id: 'hall',
        token: 'tok-once',
        url: 'http://server/panel?token=tok-once',
        note: 'The tablet has been pointed at its kiosk URL.',
      });
    });
    expect(mocked.createFullyPanel).toHaveBeenCalledWith({
      id: 'hall',
      name: 'Hall tablet',
      host: '192.0.2.40',
      password: 'admin-pw',
    });

    // Write-only: the field is empty and the value is nowhere in the DOM.
    expect((screen.getByLabelText('Remote admin password') as HTMLInputElement).value).toBe('');
    expect(container.innerHTML).not.toContain('admin-pw');
  });

  it('a rejected registration reports the server error', async () => {
    mocked.testFully.mockResolvedValue(HEALTHY_TEST);
    mocked.createFullyPanel.mockRejectedValue(new Error("Panel 'hall' already exists"));
    render(<AddFully onCreated={vi.fn()} />);
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add device' })).toHaveProperty('disabled', false);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add device' }));
    await waitFor(() => {
      expect(screen.getByText(/already exists/)).toBeTruthy();
    });
  });
});
