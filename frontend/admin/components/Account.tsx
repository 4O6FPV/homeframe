/**
 * Your account.
 *
 * There was nowhere to change a password. The endpoint did not exist and
 * neither did a screen for it, so the only way to alter the credential that
 * guards the locks, the garage and every camera was a shell on the server.
 *
 * Four sections, each one thing: the sign-in itself (who you are, the same
 * password form as the first-login gate, folded open only when asked for —
 * a settings page that leads with three password boxes reads as a security
 * problem rather than a settings page); the sessions this account holds
 * elsewhere; the PIN that guards sensitive actions on a wall (FR-SEC-5); and
 * the way out. The endpoints behind the last three existed before this screen
 * did, and until now had no caller — logging out meant clearing cookies.
 */

import { useEffect, useState } from 'react';

import { api, ApiError, type AdminUser } from '../api';
import { AccountTelegram } from './AccountTelegram';
import { PasswordForm } from './ChangePassword';
import { Section } from './Shell';
import { Button, Chip, Field, Id, Input, Note, Select, Status } from './ui/ad';
import { LanguageHints, languageHintIds } from './HouseAppearance';
import { languageChoices, languageName } from './languages';
import { t } from '../../src/core/i18n.js';
import { applyHouseLanguage, setPersonLocale } from '../../src/core/locale.js';
import { confirmDialog } from './ui/confirm';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** Where sign-out lands. Assigned, not replaced, so Back still works. */
/** To the sign-in form — or, for a proxy sign-in, to the proxy's own sign-out,
 * so signing out here does not leave the proxy half signed in to sign us
 * straight back in. */
function leave(redirect?: string) {
  window.location.assign(redirect || '/login');
}

// --- sign-in ----------------------------------------------------------------

function SignIn() {
  const [user, setUser] = useState<AdminUser | null>(null);
  const [name, setName] = useState('');
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);
  const [savingName, setSavingName] = useState(false);

  useEffect(() => {
    api.me()
      .then(({ user: found }) => {
        setUser(found);
        setName(found.name);
      })
      .catch((cause) => {
        // Said: the fields below stay disabled, and a quiet reason is no reason.
        setStatus({ tone: 'error', message: `Could not read your account: ${cause instanceof ApiError ? cause.message : String(cause)}` });
      });
  }, []);

  const saveName = async () => {
    if (!user || name.trim() === user.name || !name.trim()) return;
    setSavingName(true);
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const { user: updated } = await api.updateUser(user.id, { name: name.trim() });
      setUser((current) => (current ? { ...current, name: updated.name } : current));
      setName(updated.name);
      setStatus({ tone: 'ok', message: 'Saved.' });
    } catch (cause) {
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Could not save the name' });
    } finally {
      setSavingName(false);
    }
  };

  const nameDirty = user !== null && name.trim() !== user.name && name.trim().length > 0;

  return (
    <Section
      id="account-signin"
      title="Sign-in"
      hint="Who this admin session belongs to."
      actions={user?.role ? <Chip tone="ok">{user.role}</Chip> : null}
    >
      <div className="hda-fields hda-fields--pair">
        {/* Read-only, so not a `Field`: a label with nothing to label is a lie
            to a screen reader. Same classes, a `div`. */}
        <div className="hda-field">
          <span className="hda-field__label">Username</span>
          <p className="m-0 flex min-h-(--control-h) items-center text-base"><Id className="text-base text-ink">{user?.id ?? '—'}</Id></p>
          <span className="hda-field__hint">Changed together with the password, below.</span>
        </div>
        <Field label="Display name" hint="How the band and the audit trail name you.">
          <div className="hda-row flex-nowrap">
            <Input
              value={name}
              maxLength={80}
              className="hda-grow"
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') void saveName();
              }}
              disabled={user === null}
            />
            <Button onClick={saveName} disabled={!nameDirty || savingName} state={savingName ? 'loading' : 'idle'}>
              {savingName ? 'Saving…' : 'Save'}
            </Button>
          </div>
        </Field>
      </div>

      {open && user ? (
        <PasswordForm
          username={user.id}
          autoFocus
          onCancel={() => setOpen(false)}
          onDone={(updated) => {
            setUser(updated);
            setOpen(false);
            // Says what actually happened rather than "Saved": everyone else
            // being signed out is a consequence people should hear about from
            // us rather than discover on another device.
            setStatus({ tone: 'ok', message: 'Password changed. Every other session has been signed out.' });
          }}
        />
      ) : (
        <div className="hda-row">
          <Button onClick={() => setOpen(true)} disabled={user === null}>
            Change password
          </Button>
        </div>
      )}
      <Status status={status} />
    </Section>
  );
}

// --- sessions ---------------------------------------------------------------

function Sessions() {
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);

  const signOutEverywhere = async () => {
    const agreed = await confirmDialog({
      title: 'Sign out everywhere?',
      body: 'Every browser and phone signed in as this account is signed out, this one included, and every AI assistant this account connected is disconnected. You sign in again next.',
      action: 'Sign out everywhere',
    });
    if (!agreed) return;
    setPending(true);
    setStatus({ tone: 'busy', message: 'Signing out…' });
    try {
      const out = await api.logoutEverywhere();
      leave(out?.redirect);
    } catch (cause) {
      setPending(false);
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Could not sign out' });
    }
  };

  return (
    <Section
      id="account-sessions"
      title="Sessions"
      hint="A session is a signed cookie, so a phone you lent out or a browser you forgot stays signed in until it expires — or until this."
    >
      <div className="hda-row">
        <Button variant="danger" onClick={signOutEverywhere} disabled={pending} state={pending ? 'loading' : 'idle'}>
          {pending ? 'Signing out…' : 'Sign out everywhere'}
        </Button>
        <Status status={status} className="hda-grow" />
      </div>
    </Section>
  );
}

// --- PIN (FR-SEC-5) -----------------------------------------------------------

const PIN_MIN = 4;
const PIN_MAX = 12;

function Pin() {
  const [pinSet, setPinSet] = useState<boolean | null>(null);
  // Walls still take the household PIN, from before each adult had their own.
  const [householdPin, setHouseholdPin] = useState(false);
  const [pin, setPin] = useState('');
  const [pending, setPending] = useState<'set' | 'clear' | null>(null);
  const [status, setStatus] = useState<Feedback>(null);

  useEffect(() => {
    api.pinStatus()
      .then((body) => {
        setPinSet(body.pin_set);
        setHouseholdPin(Boolean(body.household_pin));
      })
      // Unknown, not "no PIN": a PIN that exists must not be reported missing.
      .catch((cause) => setStatus({
        tone: 'error',
        message: `Could not read whether a PIN is set: ${cause instanceof ApiError ? cause.message : String(cause)}`,
      }));
  }, []);

  // Digits only, the server's rule too (`UserStore.set_pin`); said under the
  // field so the button does not have to explain why it is quiet.
  const digits = /^\d*$/.test(pin);
  const valid = digits && pin.length >= PIN_MIN && pin.length <= PIN_MAX;
  const tooShort = digits && pin.length > 0 && pin.length < PIN_MIN;

  const set = async () => {
    if (!valid) return;
    setPending('set');
    setStatus({ tone: 'busy', message: 'Setting…' });
    try {
      const body = await api.setPin(pin);
      setPinSet(body.pin_set);
      setPin('');
      void api.pinStatus().then((now) => setHouseholdPin(Boolean(now.household_pin))).catch(() => undefined);
      setStatus({ tone: 'ok', message: pinSet ? 'PIN replaced.' : 'PIN set. Screens now ask for it before sensitive actions.' });
    } catch (cause) {
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Could not set the PIN' });
    } finally {
      setPending(null);
    }
  };

  const clear = async () => {
    const agreed = await confirmDialog({
      title: 'Clear the PIN?',
      body: 'Screens stop asking for one before sensitive actions.',
      action: 'Clear PIN',
    });
    if (!agreed) return;
    setPending('clear');
    setStatus({ tone: 'busy', message: 'Clearing…' });
    try {
      const body = await api.clearPin();
      setPinSet(body.pin_set);
      setPin('');
      setStatus({ tone: 'ok', message: 'PIN cleared.' });
    } catch (cause) {
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Could not clear the PIN' });
    } finally {
      setPending(null);
    }
  };

  return (
    <Section
      id="account-pin"
      title="PIN for sensitive actions"
      hint={t('admin.account.pin.hint')}
      actions={pinSet === null ? null : pinSet ? <Chip tone="ok">PIN set</Chip> : <Chip>No PIN</Chip>}
    >
      {householdPin ? (
        <Note tone="alert">
          {t('admin.account.pin.householdPin')}
        </Note>
      ) : null}
      <form
        className="hda-stack"
        onSubmit={(event) => {
          event.preventDefault();
          void set();
        }}
      >
        <Field
          label={pinSet ? 'New PIN' : 'PIN'}
          hint={tooShort ? `${PIN_MIN - pin.length} more to go` : `${PIN_MIN} to ${PIN_MAX} digits.`}
          error={digits ? undefined : 'Digits only.'}
          // A PIN is twelve digits at most; the field says so by its width.
          className="max-w-56"
        >
          <Input
            type="password"
            inputMode="numeric"
            pattern="[0-9]*"
            aria-invalid={digits ? undefined : true}
            autoComplete="off"
            value={pin}
            minLength={PIN_MIN}
            maxLength={PIN_MAX}
            placeholder={pinSet ? '••••' : ''}
            onChange={(event) => setPin(event.target.value)}
          />
        </Field>
        <div className="hda-row">
          <Button type="submit" variant="primary" disabled={!valid || pending !== null} state={pending === 'set' ? 'loading' : 'idle'}>
            {pending === 'set' ? 'Setting…' : pinSet ? 'Replace PIN' : 'Set PIN'}
          </Button>
          {pinSet ? (
            <Button variant="danger" onClick={clear} disabled={pending !== null} state={pending === 'clear' ? 'loading' : 'idle'}>
              {pending === 'clear' ? 'Clearing…' : 'Clear PIN'}
            </Button>
          ) : null}
        </div>
      </form>
      <Status status={status} />
    </Section>
  );
}

// --- language -----------------------------------------------------------------

/** Their own language: this admin and their phone. "house" is the house's (Design → Look). */
function Language() {
  const [choice, setChoice] = useState<string | null | undefined>(undefined);
  const [status, setStatus] = useState<Feedback>(null);
  useEffect(() => {
    api.me().then(({ user }) => setChoice(user.locale ?? null)).catch(() => setChoice(null));
  }, []);
  const choose = async (value: string) => {
    const locale = value === 'house' ? null : value;
    setStatus({ tone: 'busy', message: t('admin.account.language.saving') });
    try {
      const { user } = await api.setMyLocale(locale);
      setChoice(user.locale ?? null);
      setPersonLocale(user.locale ?? null);
      // Dates and spelling in this admin follow at once.
      await applyHouseLanguage(await api.getAppearance().catch(() => null));
      setStatus({ tone: 'ok', message: t('admin.account.language.saved') });
    } catch (cause) {
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : t('admin.account.language.failed') });
    }
  };
  return (
    <Section id="account-language" title={t('admin.account.language.title')} hint={t('admin.account.language.hint')}>
      <Select
        aria-label={t('admin.account.language.title')}
        aria-describedby={choice ? languageHintIds(choice, 'admin', 'account-language') || undefined : undefined}
        value={choice === undefined ? 'house' : choice ?? 'house'}
        disabled={choice === undefined}
        onChange={(event) => void choose(event.target.value)}
      >
        <option value="house">{t('admin.account.language.house')}</option>
        {languageChoices('admin').map((option) => (
          <option key={option.value} value={option.value} dir="auto">{option.label}</option>
        ))}
        {choice && !languageChoices('admin').some((option) => option.value === choice) && (
          <option value={choice} dir="auto">{languageName(choice)}</option>
        )}
      </Select>
      {choice && <LanguageHints tag={choice} surface="admin" id="account-language" />}
      <Status status={status} />
    </Section>
  );
}

// --- sign out -----------------------------------------------------------------

function SignOut() {
  const [pending, setPending] = useState(false);
  return (
    <Section id="account-signout" title="Sign out" hint="This browser only. Other sessions stay signed in.">
      <div className="hda-row">
        <Button
          onClick={async () => {
            setPending(true);
            // The endpoint has existed all along; this is its first caller —
            // until now the only way out of the admin was to clear cookies.
            const out = await api.logout().catch(() => null);
            leave(out?.redirect);
          }}
          disabled={pending}
          state={pending ? 'loading' : 'idle'}
        >
          {pending ? 'Signing out…' : 'Sign out'}
        </Button>
      </div>
    </Section>
  );
}

export function Account() {
  return (
    <>
      <SignIn />
      <Sessions />
      <Pin />
      <Language />
      <AccountTelegram />
      <AccountTelegram on="signal" />
      <SignOut />
    </>
  );
}
