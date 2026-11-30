/**
 * The Home Assistant integration's tokens: made with a name, shown once,
 * revoked behind a confirm. The list never carries a token.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      listApiTokens: vi.fn(),
      createApiToken: vi.fn(),
      revokeApiToken: vi.fn(),
    },
  };
});

import { api } from '../api';
import { ApiTokens } from './Connections';

const mocked = api as unknown as Record<'listApiTokens' | 'createApiToken' | 'revokeApiToken', ReturnType<typeof vi.fn>>;

const TOKEN = {
  id: 'abc123def456',
  name: 'Home Assistant',
  scope: 'integration',
  created_at: '2026-10-01T10:00:00+00:00',
  created_by: 'admin',
  last_used_at: null,
};

beforeEach(() => {
  mocked.listApiTokens.mockResolvedValue({ tokens: [] });
});

afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('ApiTokens', () => {
  it('makes a named token and shows it once', async () => {
    mocked.createApiToken.mockResolvedValue({ ...TOKEN, token: 'hfm_secret-value' });
    render(<ApiTokens />);
    expect(await screen.findByText('No tokens yet')).toBeTruthy();

    mocked.listApiTokens.mockResolvedValue({ tokens: [TOKEN] });
    fireEvent.click(screen.getByRole('button', { name: 'New token' }));

    expect((await screen.findByTestId('api-token')).textContent).toBe('hfm_secret-value');
    expect(mocked.createApiToken).toHaveBeenCalledWith('Home Assistant');
    await screen.findByText('Home Assistant', { selector: 'td' });

    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByTestId('api-token')).toBeNull();
    expect(screen.queryByText('hfm_secret-value')).toBeNull();
  });

  it('revokes only after the confirm', async () => {
    mocked.listApiTokens.mockResolvedValue({ tokens: [TOKEN] });
    mocked.revokeApiToken.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<ApiTokens />);

    fireEvent.click(await screen.findByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.revokeApiToken).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    mocked.listApiTokens.mockResolvedValue({ tokens: [] });
    fireEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(mocked.revokeApiToken).toHaveBeenCalledWith(TOKEN.id));
    expect(await screen.findByText('No tokens yet')).toBeTruthy();
  });

  it('cannot make a token with no name', async () => {
    render(<ApiTokens />);
    await screen.findByText('No tokens yet');
    fireEvent.change(screen.getByLabelText(/New token's name/), { target: { value: '  ' } });
    expect((screen.getByRole('button', { name: 'New token' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
