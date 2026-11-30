/**
 * The way in: a fresh install makes its first account here (and is not sent
 * round the sign-in loop), a signed-out admin is sent to sign in, and a server
 * that is down says so instead of asking for a sign-in.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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
    SIGNED_OUT_EVENT: 'hadash:signed-out',
    api: { me: vi.fn(), setupStatus: vi.fn(), createAdmin: vi.fn() },
  };
});

import { ApiError, api } from '../api';
import { App } from '../App';
import { FirstRun } from './SignIn';

const mocked = api as unknown as Record<'me' | 'setupStatus' | 'createAdmin', ReturnType<typeof vi.fn>>;
let reload: ReturnType<typeof vi.fn>;

beforeEach(() => {
  reload = vi.fn();
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...window.location, hash: '', reload },
  });
});

afterEach(() => {
  for (const fn of Object.values(mocked)) fn.mockReset();
});

/** By the start of the label: a field's hint sits inside its label. */
function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(new RegExp(`^${label}(?! again)`)), { target: { value } });
}

describe('FirstRun', () => {
  it('holds the button until the account is valid, then creates it and goes to the guided setup', async () => {
    mocked.createAdmin.mockResolvedValue({ user: { id: 'alex', name: 'Alex' }, csrf_token: 'x' });
    render(<FirstRun />);
    const create = screen.getByRole('button', { name: 'Create account' }) as HTMLButtonElement;

    fill('Username', '-alex');
    expect(screen.getByText(/Start with a letter or digit/)).toBeTruthy();
    fill('Username', 'alex');
    fill('Your name', ' Alex ');
    fill('Password', 'short');
    expect(screen.getByText('7 more to go')).toBeTruthy();
    fill('Password', 'a long enough one');
    fill('Password again', 'a long enough');
    expect(screen.getByText('These do not match.')).toBeTruthy();
    expect(create.disabled).toBe(true);

    fill('Password again', 'a long enough one');
    expect(create.disabled).toBe(false);
    fireEvent.click(create);

    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(mocked.createAdmin).toHaveBeenCalledWith({ username: 'alex', display_name: 'Alex', password: 'a long enough one' });
    expect(window.location.hash).toBe('#/settings/guide');
  });

  it('says why the server refused', async () => {
    mocked.createAdmin.mockRejectedValue(new ApiError('Setup has already been completed', 409));
    render(<FirstRun />);
    fill('Username', 'alex');
    fill('Password', 'a long enough one');
    fill('Password again', 'a long enough one');
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByText('Setup has already been completed')).toBeTruthy();
    expect(reload).not.toHaveBeenCalled();
  });
});

describe('App before sign-in', () => {
  it('shows the first-run screen on a fresh install', async () => {
    mocked.me.mockRejectedValue(new ApiError('Not signed in', 401));
    mocked.setupStatus.mockResolvedValue({ setup_complete: false, ha_configured: false });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Welcome' })).toBeTruthy();
  });

  it('asks for a sign-in once an account exists', async () => {
    mocked.me.mockRejectedValue(new ApiError('Not signed in', 401));
    mocked.setupStatus.mockResolvedValue({ setup_complete: true, ha_configured: true });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Sign in to continue' })).toBeTruthy();
  });

  it('shows the sign-in when a session ends while the admin is open', async () => {
    mocked.me.mockResolvedValue({ user: { id: 'alex', name: 'Alex', role: 'admin', must_change_password: false } });
    render(<App />);
    // Signed in first (the rest of this mock answers nothing, so the page stops at its load error).
    await screen.findByRole('heading', { name: 'The admin could not load' });
    window.dispatchEvent(new Event('hadash:signed-out'));
    expect(await screen.findByRole('heading', { name: 'Sign in to continue' })).toBeTruthy();
  });

  it('says the server failed instead of asking for a sign-in', async () => {
    mocked.me.mockRejectedValue(new ApiError('502 Bad Gateway', 502));
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'The admin could not load' })).toBeTruthy();
    expect(screen.getByText('502 Bad Gateway')).toBeTruthy();
    expect(mocked.setupStatus).not.toHaveBeenCalled();
  });
});
