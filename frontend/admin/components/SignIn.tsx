/** Signed out: one sentence and the way in — or, on a fresh install, the first account. */

import { useState } from 'react';

import { api, ApiError } from '../api';
import { MIN_LENGTH } from './ChangePassword';
import { Button, Field, Input, Status } from './ui/ad';
import { withBase } from '../lib/base';

export function SignInNotice() {
  const next = encodeURIComponent(`${window.location.pathname}${window.location.hash}`);
  return (
    <div className="hda-boot p-lg">
      <h1 className="hda-h2 text-ink">Sign in to continue</h1>
      <p className="m-0">The admin needs an admin session.</p>
      <a className="hda-btn hda-btn--primary mt-sm justify-self-center" href={withBase(`/login?next=${next}`)}>Sign in</a>
    </div>
  );
}

/** Same rule as the server's: a letter or digit, then letters, digits, `_` and `-`. */
const USERNAME = /^[a-zA-Z0-9][a-zA-Z0-9_-]*$/;

/**
 * A fresh install has nobody to sign in as. The first account is created here,
 * signed straight in, and taken to Connections — Home Assistant is the next
 * thing it needs. The server closes this for good once any account exists.
 */
export function FirstRun() {
  const [username, setUsername] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const badName = username.length > 0 && !USERNAME.test(username);
  const tooShort = password.length > 0 && password.length < MIN_LENGTH;
  const mismatch = confirm.length > 0 && confirm !== password;
  const ready = USERNAME.test(username) && password.length >= MIN_LENGTH && confirm === password;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api.createAdmin({ username, display_name: name.trim(), password });
      // Straight into the guided setup (components/SetupGuide.tsx).
      window.location.hash = '#/settings/guide';
      window.location.reload();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not create it');
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-full place-items-center bg-paper p-xl text-ink">
      <div className="hda-surface grid w-full max-w-[32rem] gap-md">
        <h1 className="hda-h2">Welcome</h1>
        <p className="m-0 text-sm text-ink-2">
          Nobody has an account here yet. Make the first one — it can change everything, so give it a
          password you keep somewhere safe. Home Assistant comes next.
        </p>
        <form className="hda-stack" onSubmit={submit}>
          <div className="hda-fields hda-fields--pair">
            <Field
              label="Username"
              hint="Letters, digits, _ and -."
              error={badName ? 'Start with a letter or digit; then letters, digits, _ or -.' : undefined}
            >
              <Input
                mono
                autoComplete="username"
                value={username}
                onChange={(event) => setUsername(event.target.value.trim())}
                aria-invalid={badName || undefined}
                maxLength={64}
                required
                autoFocus
              />
            </Field>
            <Field label="Your name" hint="How the admin greets you. Optional.">
              <Input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} maxLength={128} />
            </Field>
          </div>
          <div className="hda-fields hda-fields--pair">
            <Field label="Password" hint={tooShort ? `${MIN_LENGTH - password.length} more to go` : `At least ${MIN_LENGTH} characters.`}>
              <Input
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
            </Field>
            <Field label="Password again" error={mismatch ? 'These do not match.' : undefined}>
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
          <div className="hda-row">
            <Button type="submit" variant="primary" disabled={!ready || busy} state={busy ? 'loading' : 'idle'}>
              {busy ? 'Creating…' : 'Create account'}
            </Button>
            <Status status={error ? { tone: 'error', message: error } : null} className="hda-grow" />
          </div>
        </form>
      </div>
    </div>
  );
}
