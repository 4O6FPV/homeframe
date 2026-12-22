/**
 * Account — the three endpoints that had no caller, and the one form that
 * guards the locks.
 *
 * Pinned: the PIN is write-only and validated before it is sent, clearing it
 * and signing out everywhere ask first, plain sign-out does not, and the
 * password form refuses to submit until it is satisfied.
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
    api: {
      me: vi.fn(),
      updateUser: vi.fn(),
      changePassword: vi.fn(),
      logout: vi.fn(),
      logoutEverywhere: vi.fn(),
      pinStatus: vi.fn(),
      setPin: vi.fn(),
      clearPin: vi.fn(),
    },
  };
});

vi.mock('../api/inbox', () => ({
  inboxApi: {
    myTelegram: vi.fn(async () => ({ enabled: false, bot: '', linked: false })), myTelegramCode: vi.fn(),
    mySignal: vi.fn(async () => ({ enabled: false, bot: '', linked: false })), mySignalCode: vi.fn(),
  },
}));

import { ApiError, api } from '../api';
import { Account } from './Account';
import { ChangePassword, PasswordForm } from './ChangePassword';

const mocked = api as unknown as Record<keyof typeof api, ReturnType<typeof vi.fn>>;
const me = { id: 'alex', name: 'Alex', role: 'admin', must_change_password: false };

let assign: ReturnType<typeof vi.fn>;

beforeEach(() => {
  mocked.me.mockResolvedValue({ user: me });
  mocked.pinStatus.mockResolvedValue({ pin_set: false });
  assign = vi.fn();
  // jsdom refuses real navigation; the screens only need to have asked for it.
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...window.location, assign },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('Sign-in', () => {
  it('shows who you are as an identifier and folds the password form open on request', async () => {
    render(<Account />);
    expect((await screen.findByText('alex')).tagName).toBe('CODE');
    expect(screen.queryByLabelText('Current password')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(screen.getByLabelText('Current password')).toBeTruthy();
  });

  it('saves a new display name through the users endpoint', async () => {
    mocked.updateUser.mockResolvedValue({ user: { ...me, name: 'G' } });
    render(<Account />);
    const input = (await screen.findByLabelText(/Display name/)) as HTMLInputElement;
    await waitFor(() => expect(input.value).toBe('Alex'));
    const save = screen.getAllByRole('button', { name: 'Save' })[0] as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(input, { target: { value: 'G' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocked.updateUser).toHaveBeenCalledWith('alex', { name: 'G' }));
  });
});

describe('PasswordForm', () => {
  it('refuses to submit until the new password is long enough, repeated, and different', async () => {
    mocked.changePassword.mockResolvedValue({ user: me });
    const onDone = vi.fn();
    render(<PasswordForm username="alex" onDone={onDone} />);
    const submit = screen.getByRole('button', { name: 'Change password' }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'old-password-12' } });
    fireEvent.change(screen.getByLabelText(/^New password(?! again)/), { target: { value: 'short' } });
    expect(screen.getByText(/7 more to go/)).toBeTruthy();
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^New password(?! again)/), { target: { value: 'old-password-12' } });
    expect(screen.getByText(/That is the current password/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^New password(?! again)/), { target: { value: 'a-brand-new-one-1' } });
    fireEvent.change(screen.getByLabelText(/New password again/), { target: { value: 'a-brand-new-one-2' } });
    expect(screen.getByText(/These do not match/)).toBeTruthy();
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/New password again/), { target: { value: 'a-brand-new-one-1' } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await waitFor(() => expect(onDone).toHaveBeenCalledWith(me));
    // The username did not change, so it is not sent: renaming somebody to
    // their own name is churn the server would treat as a new record.
    expect(mocked.changePassword).toHaveBeenCalledWith({
      current_password: 'old-password-12',
      new_password: 'a-brand-new-one-1',
      new_username: undefined,
    });
  });

  it('shows the server’s refusal as an alert and stays open', async () => {
    mocked.changePassword.mockRejectedValue(new ApiError('Current password is wrong', 403));
    render(<PasswordForm username="alex" onDone={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'wrong-password-1' } });
    fireEvent.change(screen.getByLabelText(/^New password(?! again)/), { target: { value: 'a-brand-new-one-1' } });
    fireEvent.change(screen.getByLabelText(/New password again/), { target: { value: 'a-brand-new-one-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/Current password is wrong/));
    expect(screen.getByLabelText('Current password')).toBeTruthy();
  });

  it('the gate wears the same form with a continue verb', () => {
    render(<ChangePassword username="alex" onDone={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Choose a password' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Save and continue' })).toBeTruthy();
  });
});

describe('PIN', () => {
  it('sets a PIN only when it is 4–12 digits, and never shows it', async () => {
    mocked.setPin.mockResolvedValue({ ok: true, pin_set: true });
    render(<Account />);
    const input = (await screen.findByLabelText(/^PIN(?! for)/)) as HTMLInputElement;
    expect(input.type).toBe('password');
    const set = screen.getByRole('button', { name: 'Set PIN' }) as HTMLButtonElement;
    expect(set.disabled).toBe(true);
    fireEvent.change(input, { target: { value: '12' } });
    expect(screen.getByText(/2 more to go/)).toBeTruthy();
    expect(set.disabled).toBe(true);
    fireEvent.change(input, { target: { value: '12ab' } });
    expect(screen.getByText(/Digits only/)).toBeTruthy();
    expect(set.disabled).toBe(true);
    fireEvent.change(input, { target: { value: '2468' } });
    expect(set.disabled).toBe(false);
    fireEvent.click(set);
    await waitFor(() => expect(mocked.setPin).toHaveBeenCalledWith('2468'));
    await waitFor(() => expect(screen.getByText('PIN set')).toBeTruthy());
    expect(input.value).toBe('');
    expect(screen.getByRole('button', { name: 'Clear PIN' })).toBeTruthy();
  });

  it('asks for adult PINs while walls still take the household PIN, until one is set (#239)', async () => {
    mocked.pinStatus.mockResolvedValue({ pin_set: false, household_pin: true });
    mocked.setPin.mockResolvedValue({ ok: true, pin_set: true });
    render(<Account />);
    expect(await screen.findByText(/Walls still take the one PIN set before each adult had their own/)).toBeTruthy();
    mocked.pinStatus.mockResolvedValue({ pin_set: true, household_pin: false });
    const input = screen.getByLabelText(/^PIN(?! for)/) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '2468' } });
    fireEvent.click(screen.getByRole('button', { name: 'Set PIN' }));
    await waitFor(() => expect(screen.queryByText(/Walls still take the one PIN/)).toBeNull());
  });

  it('clears only after a confirm', async () => {
    mocked.pinStatus.mockResolvedValue({ pin_set: true });
    mocked.clearPin.mockResolvedValue({ ok: true, pin_set: false });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<Account />);
    const clear = await screen.findByRole('button', { name: 'Clear PIN' });
    fireEvent.click(clear);
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.clearPin).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(clear);
    await waitFor(() => expect(mocked.clearPin).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByText('No PIN')).toBeTruthy());
  });
});

describe('Sessions and sign out', () => {
  it('signs out everywhere only after a confirm, then leaves for the login page', async () => {
    mocked.logoutEverywhere.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<Account />);
    const button = await screen.findByRole('button', { name: 'Sign out everywhere' });
    fireEvent.click(button);
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.logoutEverywhere).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(button);
    await waitFor(() => expect(mocked.logoutEverywhere).toHaveBeenCalled());
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/login'));
  });

  it('plain sign out asks nothing and leaves', async () => {
    mocked.logout.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm');
    render(<Account />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(mocked.logout).toHaveBeenCalled());
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/login'));
    expect(confirm).not.toHaveBeenCalled();
  });
});
