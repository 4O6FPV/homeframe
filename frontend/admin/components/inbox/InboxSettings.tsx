/**
 * Inbox settings (#52): who reads the inbox (off, Home Assistant's AI Task, or
 * an AI server of the household's own), how long originals are kept, and the
 * optional email mailbox, and whether wall screens offer what waits (decided
 * there with an adult's PIN; off unless checked), and the household's own
 * Telegram bot and Signal number (each off unless checked). A key, a password or a token is never shown back: the form
 * says one is stored, and an empty field keeps it.
 */

import { useEffect, useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { inboxApi, type InboxChoices, type InboxSettings as Settings } from '../../api/inbox';
import { Section } from '../Shell';
import { Button, Check, Field, FieldGroup, Input, Segmented, Select, Status, Textarea } from '../ui/ad';
import { TelegramPeople } from './TelegramPeople';

type Said = { tone: 'busy' | 'ok' | 'error'; message: string } | null;

export function sendersText(senders: string[]): string {
  return senders.join('\n');
}

export function sendersList(text: string): string[] {
  return text.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean);
}

export function InboxSettings({ choices, onSaved }: { choices: InboxChoices | null; onSaved: () => void }) {
  const [form, setForm] = useState<Settings | null>(null);
  const [key, setKey] = useState('');
  const [password, setPassword] = useState('');
  const [token, setToken] = useState('');
  const [senders, setSenders] = useState('');
  const [said, setSaid] = useState<Said>(null);
  /** As last saved: Signal's people and Test need the saved address and number. */
  const [stored, setStored] = useState<Settings | null>(null);

  useEffect(() => {
    inboxApi.settings().then((loaded) => {
      setForm(loaded);
      setStored(loaded);
      setSenders(sendersText(loaded.email.senders));
    }).catch((problem) => setSaid({ tone: 'error', message: String(problem?.message ?? problem) }));
  }, []);

  if (!form) return <Section title={t('admin.inbox.settings.title')}><Status status={said} /></Section>;

  const set = (change: Partial<Settings>) => setForm({ ...form, ...change });
  const signal = form.signal ?? { enabled: false, url: '', number: '' };
  const signalSaved = Boolean(stored?.signal?.enabled && stored.signal.url && stored.signal.number);
  const setMail = (change: Partial<Settings['email']>) => setForm({ ...form, email: { ...form.email, ...change } });

  const save = async () => {
    setSaid({ tone: 'busy', message: t('admin.inbox.settings.saving') });
    try {
      const { has_openai_key: _k, has_imap_password: _p, has_telegram_token: _t, ...rest } = form;
      const saved = await inboxApi.saveSettings({
        ...rest,
        email: { ...form.email, senders: sendersList(senders) },
        openai_key: key ? key : null,
        imap_password: password ? password : null,
        telegram_token: token ? token.trim() : null,
      });
      setForm(saved);
      setStored(saved);
      setKey('');
      setPassword('');
      setToken('');
      setSaid({ tone: 'ok', message: t('admin.inbox.settings.saved') });
      onSaved();
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };
  const test = async (which: 'reader' | 'email' | 'telegram' | 'signal') => {
    setSaid({ tone: 'busy', message: t(which === 'reader' ? 'admin.inbox.settings.testing' : 'admin.inbox.settings.checking') });
    try {
      const answer = which === 'reader' ? await inboxApi.testReader()
        : which === 'email' ? await inboxApi.testEmail()
          : which === 'signal' ? await inboxApi.testSignal() : await inboxApi.testTelegram();
      setSaid({ tone: answer.ok ? 'ok' : 'error', message: answer.message });
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };

  return (
    <Section title={t('admin.inbox.settings.title')}>
      <Field as="div" label={t('admin.inbox.settings.who')} hint={t('admin.inbox.settings.whoHint')}>
        <Segmented
          label={t('admin.inbox.settings.who')}
          value={form.provider}
          onChange={(provider) => set({ provider })}
          options={[
            { value: 'off', label: t('admin.inbox.settings.off') },
            { value: 'ha', label: t('admin.inbox.settings.ha') },
            { value: 'openai', label: t('admin.inbox.settings.openai') },
          ]}
        />
      </Field>
      {form.provider === 'ha' ? (
        <Field label={t('admin.inbox.settings.entity')} hint={t('admin.inbox.settings.entityHint')}>
          <Select value={form.ha_entity} onChange={(e) => set({ ha_entity: e.target.value })}>
            <option value="">{t('admin.inbox.settings.haDefault')}</option>
            {(choices?.ai_tasks ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select>
        </Field>
      ) : null}
      {form.provider === 'openai' ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('admin.inbox.settings.url')} hint={t('admin.inbox.settings.urlHint')}>
            <Input value={form.openai_url} placeholder="http://192.0.2.10:11434/v1" onChange={(e) => set({ openai_url: e.target.value })} />
          </Field>
          <Field label={t('admin.inbox.settings.model')}>
            <Input value={form.openai_model} placeholder="llava" onChange={(e) => set({ openai_model: e.target.value })} />
          </Field>
          <Field label={t('admin.inbox.settings.key')} hint={form.has_openai_key ? t('admin.inbox.settings.keyStored') : t('admin.inbox.settings.keyHint')}>
            <Input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
          </Field>
        </div>
      ) : null}
      {form.provider !== 'off' ? (
        <>
          <Check label={t('admin.inbox.settings.autoRead')} checked={form.auto_read} onChange={(e) => set({ auto_read: e.target.checked })} />
          <Field label={t('admin.inbox.settings.calendar')} hint={t('admin.inbox.settings.calendarHint')}>
            <Select value={form.default_calendar} onChange={(e) => set({ default_calendar: e.target.value })}>
              <option value="">{t('admin.inbox.settings.calendarFirst')}</option>
              {(choices?.calendars ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          </Field>
        </>
      ) : null}
      <Field label={t('admin.inbox.settings.retention')} hint={t('admin.inbox.settings.retentionHint')}>
        <Input type="number" min={0} max={3650} value={form.retention_days} onChange={(e) => set({ retention_days: Number(e.target.value) || 0 })} />
      </Field>
      <FieldGroup legend={t('admin.inbox.settings.email')} hint={t('admin.inbox.settings.emailHint')}>
        <Check label={t('admin.inbox.settings.emailOn')} checked={form.email.enabled} onChange={(e) => setMail({ enabled: e.target.checked })} />
        {form.email.enabled ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t('admin.inbox.settings.host')}><Input value={form.email.host} placeholder="imap.example.com" onChange={(e) => setMail({ host: e.target.value })} /></Field>
            <Field label={t('admin.inbox.settings.port')}><Input type="number" value={form.email.port} onChange={(e) => setMail({ port: Number(e.target.value) || 993 })} /></Field>
            <Field label={t('admin.inbox.settings.username')}><Input value={form.email.username} autoComplete="off" onChange={(e) => setMail({ username: e.target.value })} /></Field>
            <Field label={t('admin.inbox.settings.password')} hint={form.has_imap_password ? t('admin.inbox.settings.keyStored') : undefined}>
              <Input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Field label={t('admin.inbox.settings.folder')}><Input value={form.email.folder} onChange={(e) => setMail({ folder: e.target.value })} /></Field>
            <Field label={t('admin.inbox.settings.every')}><Input type="number" min={2} value={form.email.every_minutes} onChange={(e) => setMail({ every_minutes: Number(e.target.value) || 10 })} /></Field>
            <Field className="sm:col-span-2" label={t('admin.inbox.settings.senders')} hint={t('admin.inbox.settings.sendersHint')}>
              <Textarea rows={3} value={senders} onChange={(e) => setSenders(e.target.value)} />
            </Field>
          </div>
        ) : null}
      </FieldGroup>
      <FieldGroup legend={t('admin.inbox.telegram.title')} hint={t('admin.inbox.telegram.hint')}>
        <Check
          label={t('admin.inbox.telegram.on')}
          checked={Boolean(form.telegram?.enabled)}
          onChange={(e) => set({ telegram: { enabled: e.target.checked } })}
        />
        {form.telegram?.enabled ? (
          <>
            <Field label={t('admin.inbox.telegram.token')} hint={form.has_telegram_token ? t('admin.inbox.settings.keyStored') : t('admin.inbox.telegram.tokenHint')}>
              <Input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
            </Field>
            {form.has_telegram_token ? <TelegramPeople /> : null}
          </>
        ) : null}
      </FieldGroup>
      <FieldGroup legend={t('admin.inbox.signal.title')} hint={t('admin.inbox.signal.hint')}>
        <Check
          label={t('admin.inbox.signal.on')}
          checked={Boolean(form.signal?.enabled)}
          onChange={(e) => set({ signal: { ...signal, enabled: e.target.checked } })}
        />
        {form.signal?.enabled ? (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t('admin.inbox.signal.url')} hint={t('admin.inbox.signal.urlHint')}>
                <Input value={signal.url} autoComplete="off" onChange={(e) => set({ signal: { ...signal, url: e.target.value } })} />
              </Field>
              <Field label={t('admin.inbox.signal.number')} hint={t('admin.inbox.signal.numberHint')}>
                <Input type="tel" value={signal.number} autoComplete="off" onChange={(e) => set({ signal: { ...signal, number: e.target.value } })} />
              </Field>
            </div>
            {signalSaved ? <TelegramPeople on="signal" /> : null}
          </>
        ) : null}
      </FieldGroup>
      <FieldGroup legend={t('admin.inbox.settings.wall')} hint={t('admin.inbox.settings.wallHint')}>
        <Check label={t('admin.inbox.settings.wallOn')} checked={Boolean(form.wall_approvals)} onChange={(e) => set({ wall_approvals: e.target.checked })} />
      </FieldGroup>
      {/* The privacy note is said once, where things are added (InboxPage). */}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={save}>{t('admin.inbox.settings.save')}</Button>
        {form.provider !== 'off' ? <Button onClick={() => test('reader')}>{t('admin.inbox.settings.test')}</Button> : null}
        {form.email.enabled ? <Button onClick={() => test('email')}>{t('admin.inbox.settings.testEmail')}</Button> : null}
        {form.telegram?.enabled && form.has_telegram_token ? <Button onClick={() => test('telegram')}>{t('admin.inbox.telegram.test')}</Button> : null}
        {signalSaved ? <Button onClick={() => test('signal')}>{t('admin.inbox.signal.test')}</Button> : null}
      </div>
      <Status status={said} />
    </Section>
  );
}
