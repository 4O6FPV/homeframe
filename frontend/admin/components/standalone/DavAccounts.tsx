/**
 * Apple iCloud, Nextcloud and any CalDAV account (docs/help/icloud-calendar.md,
 * nextcloud.md, caldav.md; backend api/connections.py).
 *
 * A user name and an app password, never the account's own password: the
 * server finds the account's calendars, the household picks which to show,
 * and events added on a screen or a phone land in the calendar they were
 * added to. The app password is kept encrypted on the server and never comes
 * back here.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { DavCollection, DavProvider } from '../../api/byo';
import type { DavAccountInfo, StandaloneState } from '../../api/standalone';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Button, Check, Field, Input, Note, Segmented } from '../ui/ad';

const PROVIDERS: DavProvider[] = ['icloud', 'nextcloud', 'caldav'];
const HELP: Record<DavProvider, string> = { icloud: 'icloud-calendar', nextcloud: 'nextcloud', caldav: 'caldav' };

export function davName(provider: DavProvider): string {
  return t(`admin.solo.dav.${provider}`);
}

// --- connecting -------------------------------------------------------------------------

export function ConnectDav({ onDone, onCancel }: {
  onDone: (next: StandaloneState, accountId: string) => void;
  onCancel: () => void;
}) {
  const [provider, setProvider] = useState('icloud' as DavProvider);
  const [url, setUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const { status, run } = useAction();
  const ready = Boolean(username.trim() && password && (provider === 'icloud' || url.trim()));

  const connect = () => run(t('admin.solo.dav.connecting'), async () => {
    const answer = await api.connectDav({
      provider, username: username.trim(), password, ...(provider === 'icloud' ? {} : { url: url.trim() }),
    });
    setPassword('');
    onDone(answer.standalone, answer.account);
    return t('admin.solo.dav.connected', { count: answer.calendars.length });
  });

  return (
    <div className="hda-solo-add" role="group" aria-label={t('admin.solo.dav.connect')}>
      <Field as="div" label={t('admin.solo.dav.provider')}>
        <Segmented
          label={t('admin.solo.dav.provider')}
          value={provider}
          onChange={(next) => setProvider(next)}
          options={PROVIDERS.map((value) => ({ value, label: davName(value) }))}
        />
      </Field>
      <Note>
        {t(`admin.solo.dav.${provider}.intro`)}{' '}
        <HelpLink article={HELP[provider]}>{t('admin.solo.dav.help')}</HelpLink>
      </Note>
      <div className="hda-fields hda-fields--pair">
        {provider === 'icloud' ? null : (
          <Field label={t(`admin.solo.dav.${provider}.url`)} hint={t(`admin.solo.dav.${provider}.urlHint`)}>
            <Input mono value={url} autoComplete="off" spellCheck={false} placeholder="https://"
              onChange={(event) => setUrl(event.target.value)} />
          </Field>
        )}
        <Field label={t(`admin.solo.dav.${provider}.username`)}>
          <Input value={username} autoComplete="off" spellCheck={false} onChange={(event) => setUsername(event.target.value)} />
        </Field>
        <Field label={t('admin.solo.dav.password')} hint={t(`admin.solo.dav.${provider}.passwordHint`)}>
          <Input type="password" value={password} autoComplete="off" onChange={(event) => setPassword(event.target.value)} />
        </Field>
      </div>
      <div className="hda-actions">
        <Button variant="primary" disabled={!ready} onClick={connect}>{t('admin.solo.dav.connect')}</Button>
        <Button variant="quiet" onClick={onCancel}>{t('admin.solo.cancel')}</Button>
      </div>
      <StatusLine status={status} />
    </div>
  );
}

// --- a connected account ------------------------------------------------------------------

export function DavAccountRow({ account, open: openAtFirst, onChange }: {
  account: DavAccountInfo;
  open?: boolean;
  onChange: (next: StandaloneState) => void;
}) {
  const [open, setOpen] = useState(Boolean(openAtFirst));
  const [renewing, setRenewing] = useState(false);
  const [password, setPassword] = useState('');
  const [calendars, setCalendars] = useState<DavCollection[] | null>(null);
  /** Calendars the household wants to look at only: nothing is written to them. */
  const [locked, setLocked] = useState<Record<string, boolean>>({});
  const { status, run } = useAction();

  useEffect(() => {
    if (!open || calendars !== null) return;
    void run(t('admin.solo.acct.loading'), async () => {
      setCalendars((await api.davCollections(account.id)).calendars);
      return '';
    });
  }, [open, calendars, account.id, run]);

  const add = (calendar: DavCollection) => run(t('admin.solo.saving'), async () => {
    onChange(await api.addDavCalendar(account.id, { url: calendar.url, writable: !locked[calendar.url] }));
    setCalendars((list) => list?.map((c) => (c.url === calendar.url ? { ...c, added: true } : c)) ?? null);
    return t('admin.solo.acct.addedNamed', { name: calendar.name });
  });
  const renew = () => run(t('admin.solo.dav.connecting'), async () => {
    onChange(await api.changeDavPassword(account.id, password));
    setPassword('');
    setRenewing(false);
    setCalendars(null);
    return t('admin.solo.dav.renewed');
  });
  const disconnect = () => run(t('admin.solo.saving'), async () => {
    onChange(await api.disconnectDav(account.id));
    return t('admin.solo.dav.disconnected');
  });

  const title = account.label || davName(account.provider);
  return (
    <li className="hda-list__row hda-solo-cal">
      <span className="hda-solo-cal__lead">
        <strong>{title}</strong>
        <span className="hda-hint">
          {davName(account.provider)} · {t('admin.solo.acct.calendars', { count: account.calendars })}
          {account.error ? ` · ${account.error}` : ''}
        </span>
      </span>
      <Button size="sm" variant="quiet" aria-expanded={open} onClick={() => setOpen((now) => !now)}>
        {t('admin.solo.acct.choose')}
      </Button>
      <Button size="sm" variant="quiet" aria-expanded={renewing} onClick={() => setRenewing((now) => !now)}>
        {t('admin.solo.dav.newPassword')}
      </Button>
      <Button size="sm" variant="danger" onClick={disconnect}>{t('admin.solo.acct.disconnect')}</Button>
      {renewing ? (
        <div className="hda-fields hda-fields--pair hda-solo-cal__edit">
          <Field label={t('admin.solo.dav.password')} hint={t('admin.solo.dav.newPasswordHint')}>
            <Input type="password" value={password} autoComplete="off" onChange={(event) => setPassword(event.target.value)} />
          </Field>
          <div className="hda-actions">
            <Button disabled={!password} onClick={renew}>{t('admin.solo.dav.usePassword')}</Button>
          </div>
        </div>
      ) : null}
      {open && calendars ? (
        <ul className="hda-list hda-solo-cal__edit" aria-label={t('admin.solo.acct.list', { account: title })}>
          {calendars.map((calendar) => (
            <li key={calendar.url} className="hda-list__row">
              <span className="hda-solo-swatch" style={{ background: calendar.colour || undefined }} aria-hidden="true" />
              <span>{calendar.name}{calendar.writable ? '' : ` · ${t('admin.solo.dav.readOnly')}`}</span>
              {calendar.added
                ? <span className="hda-hint">{t('admin.solo.acct.added')}</span>
                : (
                  <>
                    {calendar.writable ? (
                      <Check
                        label={t('admin.solo.dav.writable')}
                        checked={!locked[calendar.url]}
                        onChange={(event) => setLocked((now) => ({ ...now, [calendar.url]: !event.target.checked }))}
                      />
                    ) : null}
                    <Button size="sm" aria-label={t('admin.solo.acct.addNamed', { name: calendar.name })} onClick={() => add(calendar)}>
                      {t('admin.solo.acct.add')}
                    </Button>
                  </>
                )}
            </li>
          ))}
        </ul>
      ) : null}
      <StatusLine status={status} />
    </li>
  );
}
