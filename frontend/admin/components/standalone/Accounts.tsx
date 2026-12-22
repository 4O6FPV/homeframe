/**
 * Calendars by signing in to Google or Microsoft 365 (docs/help/calendar-sign-in.md).
 *
 * Google refuses to send a sign-in back to a home address, so this is the
 * device flow: the server asks for a code, this shows it with the address to
 * type it at, the person signs in on their phone, and this asks the server
 * (which asks the provider, never faster than the provider allows) until it is
 * done. For a Google client that may not ask for calendars that way, the
 * Desktop-app way: a link, then the address the browser landed on pasted back.
 *
 * The household brings its own client ID; the client secret and every token
 * stay on the server. Read-only unless the admin allows changes (#239): the
 * wider permission is asked for only then, at the first sign-in or by
 * signing an account in again (`again`), which keeps its calendars.
 */

import { useEffect, useRef, useState } from 'react';

import { api, ApiError } from '../../api';
import type {
  AccountCalendar, AccountProvider, CalendarAccountInfo, SignInStarted, StandaloneState,
} from '../../api/standalone';
import { sentence } from '../../lib/sentence';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Button, Check, Field, Input, Note, Segmented } from '../ui/ad';

const PROVIDERS: AccountProvider[] = ['google', 'microsoft'];

export function providerName(provider: AccountProvider): string {
  return t(`admin.solo.acct.${provider}`);
}

// --- signing in -----------------------------------------------------------------------

export function SignIn({ onDone, onCancel, again }: {
  onDone: (next: StandaloneState, accountId: string) => void;
  onCancel: () => void;
  /** Sign this account in again, to allow changes: its own client, no fields to fill. */
  again?: CalendarAccountInfo;
}) {
  const [provider, setProvider] = useState((again?.provider ?? 'google') as AccountProvider);
  const [clientId, setClientId] = useState('');
  const [secret, setSecret] = useState('');
  const [tenant, setTenant] = useState('');
  const [method, setMethod] = useState<'device' | 'paste'>('device');
  /** Microsoft: sign in for Microsoft To Do lists as well (docs/help/microsoft-to-do.md). */
  const [tasks, setTasks] = useState(false);
  /** Let Homeframe add, change and delete events (the wider permission). */
  const [writes, setWrites] = useState(Boolean(again));
  const [flow, setFlow] = useState<SignInStarted | null>(null);
  const [pasted, setPasted] = useState('');
  const { status, setStatus, run } = useAction();
  const done = useRef(onDone);
  done.current = onDone;

  const ready = Boolean(again) || (clientId.trim().length >= 8 && (provider !== 'google' || secret.trim().length > 0));

  const start = () => run(t('admin.solo.acct.starting'), async () => {
    const started = await api.startSignIn(again
      ? { provider, account: again.id, method, ...(writes ? { writes: true } : {}) }
      : {
        provider,
        client_id: clientId.trim(),
        ...(provider === 'google' ? { client_secret: secret.trim() } : { tenant: tenant.trim() || 'common', ...(tasks ? { tasks: true } : {}) }),
        ...(writes ? { writes: true } : {}),
        method,
      });
    if (started.code === 'scope_refused') {
      setMethod('paste');
      throw new ApiError(t('admin.solo.acct.scopeRefused'), 422);
    }
    setFlow(started);
    return started.method === 'device' ? t('admin.solo.acct.waiting') : '';
  });

  // Ask the server until the person has signed in (the server keeps to the
  // provider's interval however often it is asked).
  useEffect(() => {
    if (!flow || flow.method !== 'device') return undefined;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ask = async (delay: number) => {
      timer = setTimeout(async () => {
        if (stopped) return;
        try {
          const answer = await api.pollSignIn(flow.flow);
          if (stopped) return;
          if (answer.state === 'done' && answer.standalone && answer.account) {
            setFlow(null);
            setStatus({ tone: 'ok', message: again ? t('admin.solo.acct.againDone') : t('admin.solo.acct.connected') });
            done.current(answer.standalone, answer.account);
            return;
          }
          if (answer.state === 'pending') {
            void ask(answer.interval ?? flow.interval ?? 5);
            return;
          }
          setFlow(null);
          if (answer.code === 'scope_refused') setMethod('paste');
          setStatus({
            tone: 'error',
            message: answer.code === 'scope_refused'
              ? t('admin.solo.acct.scopeRefused')
              : answer.error || t('admin.solo.acct.expired'),
          });
        } catch (error) {
          if (stopped) return;
          setFlow(null);
          setStatus({ tone: 'error', message: error instanceof Error ? error.message : String(error) });
        }
      }, Math.max(1, delay) * 1000);
    };
    void ask(flow.interval ?? 5);
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [flow, setStatus, again]);

  const finish = () => flow && run(t('admin.solo.acct.finishing'), async () => {
    const answer = await api.finishSignIn(flow.flow, pasted.trim());
    if (answer.standalone && answer.account) {
      setFlow(null);
      onDone(answer.standalone, answer.account);
    }
    return again ? t('admin.solo.acct.againDone') : t('admin.solo.acct.connected');
  });

  return (
    <div className="hda-solo-add" role="group" aria-label={again ? t('admin.solo.acct.againNamed', { account: again.label || providerName(again.provider) }) : t('admin.solo.acct.signIn')}>
      <Note>
        {again ? t('admin.solo.acct.againIntro') : t('admin.solo.acct.intro')}{' '}
        <HelpLink article="calendar-sign-in">{t('admin.solo.acct.help')}</HelpLink>
      </Note>
      {again ? null : (
        <Field as="div" label={t('admin.solo.acct.provider')}>
          <Segmented
            label={t('admin.solo.acct.provider')}
            value={provider}
            onChange={(next) => { setProvider(next); setFlow(null); setMethod('device'); }}
            options={PROVIDERS.map((value) => ({ value, label: providerName(value) }))}
          />
        </Field>
      )}
      {flow || again ? null : (
        <div className="hda-fields hda-fields--pair">
          <Field label={t('admin.solo.acct.clientId')}>
            <Input mono value={clientId} autoComplete="off" spellCheck={false}
              onChange={(event) => setClientId(event.target.value)} />
          </Field>
          {provider === 'google' ? (
            <Field label={t('admin.solo.acct.clientSecret')} hint={t('admin.solo.acct.clientSecretHint')}>
              <Input type="password" value={secret} autoComplete="off"
                onChange={(event) => setSecret(event.target.value)} />
            </Field>
          ) : (
            <>
              <Field label={t('admin.solo.acct.tenant')} hint={t('admin.solo.acct.tenantHint')}>
                <Input value={tenant} autoComplete="off" spellCheck={false}
                  onChange={(event) => setTenant(event.target.value)} />
              </Field>
              <Field as="div" label={t('admin.solo.tasks.msLabel')} hint={t('admin.solo.tasks.msHint')}>
                <Check label={t('admin.solo.tasks.msAlso')} checked={tasks} onChange={(event) => setTasks(event.target.checked)} />
              </Field>
            </>
          )}
        </div>
      )}
      {flow ? null : (
        <Field as="div" label={t('admin.solo.acct.writesLabel')} hint={t(`admin.solo.acct.writesHint.${provider}`)}>
          <Check label={t('admin.solo.acct.writesAlso')} checked={writes} onChange={(event) => setWrites(event.target.checked)} />
        </Field>
      )}
      {flow?.method === 'device' ? (
        <div className="hda-fields" aria-live="polite">
          <p className="m-0">
            {t('admin.solo.acct.codeIntro')}{' '}
            <a href={flow.verification_url} target="_blank" rel="noreferrer noopener">{flow.verification_url}</a>
          </p>
          <p className="m-0">
            {sentence('admin.solo.acct.code', { code: <strong className="hda-solo-code">{flow.user_code}</strong> })}
          </p>
        </div>
      ) : null}
      {flow?.method === 'paste' ? (
        <div className="hda-fields">
          <p className="m-0">{t('admin.solo.acct.linkIntro')}</p>
          <p className="m-0">
            <a className="hda-btn" href={flow.auth_url} target="_blank" rel="noreferrer noopener">{t('admin.solo.acct.openLink')}</a>
          </p>
          <Field label={t('admin.solo.acct.pasted')}>
            <Input mono value={pasted} autoComplete="off" spellCheck={false}
              onChange={(event) => setPasted(event.target.value)} />
          </Field>
        </div>
      ) : null}
      <div className="hda-actions">
        {flow?.method === 'paste'
          ? <Button variant="primary" disabled={!pasted.trim()} onClick={finish}>{t('admin.solo.acct.finish')}</Button>
          : flow ? null : (
            <Button variant="primary" disabled={!ready} onClick={start}>
              {method === 'paste' ? t('admin.solo.acct.getLink') : t('admin.solo.acct.getCode')}
            </Button>
          )}
        {provider === 'google' && !flow ? (
          <Button variant="quiet" onClick={() => setMethod(method === 'paste' ? 'device' : 'paste')}>
            {method === 'paste' ? t('admin.solo.acct.useCode') : t('admin.solo.acct.useLink')}
          </Button>
        ) : null}
        <Button variant="quiet" onClick={() => { setFlow(null); onCancel(); }}>{t('admin.solo.cancel')}</Button>
      </div>
      <StatusLine status={status} />
    </div>
  );
}

// --- a signed-in account ------------------------------------------------------------------

export function AccountRow({ account, open: openAtFirst, onChange }: {
  account: CalendarAccountInfo;
  open?: boolean;
  onChange: (next: StandaloneState) => void;
}) {
  const [open, setOpen] = useState(Boolean(openAtFirst));
  /** Signing it in again, to allow changes. */
  const [widening, setWidening] = useState(false);
  const [calendars, setCalendars] = useState<AccountCalendar[] | null>(null);
  const { status, setStatus, run } = useAction();

  useEffect(() => {
    if (!open || calendars !== null) return;
    void run(t('admin.solo.acct.loading'), async () => {
      setCalendars((await api.accountCalendars(account.id)).calendars);
      return '';
    });
  }, [open, calendars, account.id, run]);

  const add = (calendar: AccountCalendar) => run(t('admin.solo.saving'), async () => {
    onChange(await api.addAccountCalendar(account.id, { remote_id: calendar.remote_id }));
    setCalendars((list) => list?.map((c) => (c.remote_id === calendar.remote_id ? { ...c, added: true } : c)) ?? null);
    return t('admin.solo.acct.addedNamed', { name: calendar.name });
  });
  const disconnect = () => run(t('admin.solo.saving'), async () => {
    onChange(await api.disconnectAccount(account.id));
    return account.provider === 'microsoft'
      ? t('admin.solo.acct.disconnectedMicrosoft')
      : t('admin.solo.acct.disconnected');
  });

  return (
    <li className="hda-list__row hda-solo-cal">
      <span className="hda-solo-cal__lead">
        <strong>{account.label || providerName(account.provider)}</strong>
        <span className="hda-hint">
          {providerName(account.provider)} · {t('admin.solo.acct.calendars', { count: account.calendars })}
          {account.tasks ? ` · ${t('admin.solo.tasks.msOn')}` : ''}
          {` · ${account.writes ? t('admin.solo.acct.writesOn') : t('admin.solo.acct.readOnly')}`}
          {account.signed_out ? ` · ${t('admin.solo.acct.signedOut')}` : ''}
        </span>
      </span>
      <Button size="sm" variant="quiet" aria-expanded={open} onClick={() => setOpen((now) => !now)}>
        {t('admin.solo.acct.choose')}
      </Button>
      {account.writes || widening ? null : (
        <Button size="sm" variant="quiet" onClick={() => setWidening(true)}>{t('admin.solo.acct.allowChanges')}</Button>
      )}
      <Button size="sm" variant="danger" onClick={disconnect}>{t('admin.solo.acct.disconnect')}</Button>
      {widening ? (
        <div className="hda-solo-cal__edit">
          <SignIn
            again={account}
            onDone={(next) => {
              onChange(next);
              setWidening(false);
              setStatus({ tone: 'ok', message: t('admin.solo.acct.againDone') });
            }}
            onCancel={() => setWidening(false)}
          />
        </div>
      ) : null}
      {open && calendars ? (
        <ul className="hda-list hda-solo-cal__edit" aria-label={t('admin.solo.acct.list', { account: account.label || providerName(account.provider) })}>
          {calendars.map((calendar) => (
            <li key={calendar.remote_id} className="hda-list__row">
              <span className="hda-solo-swatch" style={{ background: calendar.colour || undefined }} aria-hidden="true" />
              <span>
                {calendar.name}{calendar.primary ? ` · ${t('admin.solo.acct.primary')}` : ''}
                {account.writes && calendar.writable === false ? ` · ${t('admin.solo.dav.readOnly')}` : ''}
              </span>
              {calendar.added
                ? <span className="hda-hint">{t('admin.solo.acct.added')}</span>
                : (
                  <Button size="sm" aria-label={t('admin.solo.acct.addNamed', { name: calendar.name })} onClick={() => add(calendar)}>
                    {t('admin.solo.acct.add')}
                  </Button>
                )}
            </li>
          ))}
        </ul>
      ) : null}
      <StatusLine status={status} />
    </li>
  );
}
