/**
 * Choose a password before anything else.
 *
 * Shown when the account is carrying `must_change_password` — set by the
 * first-run wizard and by `adminctl reset`, both of which *issue* a password
 * rather than letting somebody choose one. An issued password has been typed
 * by an installer and printed to a terminal, which means somebody other than
 * the owner has seen it.
 *
 * A gate rather than a prompt. The whole builder is behind it: no navigating
 * past, no "later". A reminder that can be dismissed is a reminder that is
 * always dismissed, and the account it is protecting controls the locks.
 *
 * The username field is optional and pre-filled. Renaming and re-passwording
 * are one errand at this moment — it is the only time somebody is thinking
 * about their account at all — but nobody should be made to change a username
 * they are happy with just because they were made to change a password.
 *
 * The form itself is `PasswordForm`, and the Account screen renders the same
 * one: somebody who has been made to change a password once should recognise
 * the fields when they come back to do it on purpose.
 */

import { useState } from 'react';

import { api, ApiError, type AdminUser } from '../api';
import { Button, Field, Input, Status } from './ui/ad';

/** Matches the server. Stated here so the field can say so before submitting. */
export const MIN_LENGTH = 12;

/**
 * Current password, new password twice, and the username — the one form both
 * the gate and the Account screen use. Says why it is disabled under the field
 * that is the reason, and again on the server because a disabled button is
 * not a constraint.
 */
export function PasswordForm({
  username,
  onDone,
  submitLabel = 'Change password',
  busyLabel = 'Changing…',
  autoFocus = false,
  onCancel,
}: {
  username: string;
  /** Called with the server's view of the account once the change has landed. */
  onDone: (user: AdminUser) => void;
  submitLabel?: string;
  busyLabel?: string;
  autoFocus?: boolean;
  /** When given, a quiet Cancel sits beside the submit. */
  onCancel?: () => void;
}) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [newUsername, setNewUsername] = useState(username);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const tooShort = newPassword.length > 0 && newPassword.length < MIN_LENGTH;
  const mismatch = confirm.length > 0 && confirm !== newPassword;
  const same = newPassword.length > 0 && newPassword === currentPassword;
  const ready =
    currentPassword.length > 0 &&
    newPassword.length >= MIN_LENGTH &&
    confirm === newPassword &&
    !same;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const { user } = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        // Only sent when it actually changed: the server treats a rename as a
        // new record, and renaming somebody to their own name is churn.
        new_username: newUsername !== username ? newUsername : undefined,
      });
      onDone(user);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not change it');
      setBusy(false);
    }
  };

  return (
    <form className="hda-stack max-w-160" onSubmit={submit}>
      <Field label="Current password">
        <Input
          type="password"
          autoComplete="current-password"
          value={currentPassword}
          onChange={(event) => setCurrentPassword(event.target.value)}
          required
          autoFocus={autoFocus}
        />
      </Field>

      <div className="hda-fields hda-fields--pair">
        <Field
          label="New password"
          hint={tooShort ? `${MIN_LENGTH - newPassword.length} more to go` : `At least ${MIN_LENGTH} characters.`}
          error={same ? 'That is the current password.' : undefined}
        >
          <Input
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            aria-invalid={same || undefined}
            required
          />
        </Field>
        <Field label="New password again" error={mismatch ? 'These do not match.' : undefined}>
          <Input
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
            aria-invalid={mismatch || undefined}
            required
          />
        </Field>
      </div>

      <Field label="New username" hint="Keep it if you like it.">
        <Input
          type="text"
          mono
          autoComplete="username"
          value={newUsername}
          onChange={(event) => setNewUsername(event.target.value.trim())}
        />
      </Field>

      <div className="hda-row">
        <Button type="submit" variant="primary" disabled={!ready || busy} state={busy ? 'loading' : 'idle'}>
          {busy ? busyLabel : submitLabel}
        </Button>
        {onCancel ? (
          <Button variant="quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        ) : null}
        <Status status={error ? { tone: 'error', message: error } : null} className="hda-grow" />
      </div>
    </form>
  );
}

/** The gate. Nothing of the builder renders behind it. */
export function ChangePassword({
  username,
  onDone,
}: {
  username: string;
  onDone: () => void;
}) {
  return (
    <div className="grid min-h-full place-items-center bg-paper p-xl text-ink">
      <div className="hda-surface grid w-full max-w-[32rem] gap-md">
        <h1 className="hda-h2">Choose a password</h1>
        <p className="m-0 text-sm text-ink-2">
          This one was issued rather than chosen — it has been typed by whoever set this up and shown on a
          screen. Pick your own before going on.
        </p>
        <PasswordForm
          username={username}
          onDone={() => onDone()}
          submitLabel="Save and continue"
          busyLabel="Saving…"
          autoFocus
        />
      </div>
    </div>
  );
}
