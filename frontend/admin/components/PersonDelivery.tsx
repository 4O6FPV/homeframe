/**
 * Messages for one person (backend messages/, docs/MESSAGES.md): where a
 * message to them goes when it does not say (where they are, their phone, or
 * both), and the notifications that reach their phone at once: the Home
 * Assistant app's notify service (one that looks like theirs is suggested from
 * their device trackers) and an ntfy topic, with its access token kept
 * encrypted on the server and never shown again, and when a message goes to
 * the phone: always, only while they are away, or only an urgent one. Each
 * saves as you leave it.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, PersonInfo, PersonPush, PushChoices, PushWhen } from '../api';
import { Button, Field, Input, SavedTick, Select, useSavedTick } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Status = { tone: 'ok' | 'error'; message: string };
type Deliver = 'auto' | 'phone' | 'both';

const TOPIC = /^[A-Za-z0-9_-]{1,64}$/;
const SERVER = /^https?:\/\/[^\s/?#]+(\/[^\s?#]*)?$/;
const EMPTY: PersonPush = { ha_notify: null, ntfy_url: null, ntfy_topic: null };

export function PersonDelivery({
  person,
  onSaved,
  onStatus,
}: {
  person: PersonInfo;
  onSaved: (person: PersonInfo) => void;
  onStatus: (status: Status) => void;
}) {
  const saved = person.push ?? EMPTY;
  const [open, setOpen] = useState(Boolean(saved.ha_notify || saved.ntfy_url));
  const [choices, setChoices] = useState<PushChoices | null>(null);
  const [server, setServer] = useState(saved.ntfy_url ?? '');
  const [topic, setTopic] = useState(saved.ntfy_topic ?? '');
  const [token, setToken] = useState('');
  const [tick, ticked] = useSavedTick();
  const name = isolate(person.name);

  useEffect(() => {
    if (!open || choices) return;
    // Through a promise: an admin built without this API keeps the plain fields.
    Promise.resolve().then(() => api.personPush(person.id, person.entity_id)).then(setChoices)
      .catch(() => setChoices({ services: [], suggested: null, ntfy_token_set: false }));
  }, [open, choices, person.id, person.entity_id]);

  async function save(patch: { deliver?: Deliver; push?: PersonPush; ntfy_token?: string }, message: string) {
    try {
      const after = await api.updatePerson(person.id, { ...patch, entity_id: person.entity_id }, person.revision);
      onSaved(after);
      ticked();
      onStatus({ tone: 'ok', message });
      if (patch.ntfy_token !== undefined) {
        setToken('');
        setChoices((current) => (current ? { ...current, ntfy_token_set: Boolean(patch.ntfy_token) } : current));
      }
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  const savePush = (next: PersonPush, message: string) => void save({ push: next }, message);
  const serverOk = !server.trim() || SERVER.test(server.trim());
  const topicOk = !topic.trim() || TOPIC.test(topic.trim());
  const services = choices?.services ?? [];
  const listed = saved.ha_notify && !services.includes(saved.ha_notify) ? [saved.ha_notify, ...services] : services;

  return (
    <div className="grid gap-xs" aria-label={t('admin.person.messages.label', { name })}>
      <div className="flex flex-wrap items-end gap-sm">
        <Field label={t('admin.person.deliver')} htmlFor={`deliver-${person.id}`} className="max-w-56">
          <Select
            id={`deliver-${person.id}`}
            className="hda-input--sm"
            value={person.deliver ?? 'auto'}
            onChange={(event) => {
              const value = event.target.value as Deliver;
              void save({ deliver: value }, value === 'auto' ? t('admin.person.deliver.said.auto', { name })
                : value === 'phone' ? t('admin.person.deliver.said.phone', { name }) : t('admin.person.deliver.said.both', { name }));
            }}
          >
            <option value="auto">{t('admin.person.deliver.auto')}</option>
            <option value="phone">{t('admin.messages.where.phone')}</option>
            <option value="both">{t('admin.messages.where.both')}</option>
          </Select>
        </Field>
        <Button size="tiny" aria-expanded={open} onClick={() => setOpen((current) => !current)}>
          {t('admin.person.push')}
        </Button>
        <SavedTick show={tick} />
      </div>
      {open && (
        <div className="flex flex-wrap items-end gap-sm" aria-label={t('admin.person.push.label', { name })}>
          <Field label={t('admin.person.push.ha')} htmlFor={`ha-notify-${person.id}`} className="max-w-72"
            hint={choices?.suggested && saved.ha_notify !== choices.suggested ? t('admin.person.push.suggested', { service: choices.suggested }) : undefined}>
            <Select
              id={`ha-notify-${person.id}`}
              className="hda-input--sm"
              value={saved.ha_notify ?? ''}
              onChange={(event) => {
                const value = event.target.value || null;
                savePush({ ...saved, ha_notify: value },
                  value ? t('admin.person.push.ha.saved', { name, service: value }) : t('admin.person.push.ha.none', { name }));
              }}
            >
              <option value="">{t('admin.person.push.none')}</option>
              {listed.map((service) => <option key={service} value={service}>{service}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.person.push.ntfyServer')} htmlFor={`ntfy-url-${person.id}`} className="max-w-72"
            error={serverOk ? undefined : t('admin.person.push.ntfyServer.bad')}>
            <Input
              id={`ntfy-url-${person.id}`}
              size="sm"
              mono
              value={server}
              placeholder="https://ntfy.sh"
              onChange={(event) => setServer(event.target.value)}
              onBlur={() => {
                const value = server.trim().replace(/\/+$/, '') || null;
                if (!serverOk || value === (saved.ntfy_url ?? null)) return;
                savePush({ ...saved, ntfy_url: value }, value ? t('admin.person.push.ntfyServer.saved', { name }) : t('admin.person.push.ntfy.none', { name }));
              }}
            />
          </Field>
          <Field label={t('admin.person.push.ntfyTopic')} htmlFor={`ntfy-topic-${person.id}`} className="max-w-48"
            error={topicOk ? undefined : t('admin.person.push.ntfyTopic.bad')}>
            <Input
              id={`ntfy-topic-${person.id}`}
              size="sm"
              mono
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              onBlur={() => {
                const value = topic.trim() || null;
                if (!topicOk || value === (saved.ntfy_topic ?? null)) return;
                savePush({ ...saved, ntfy_topic: value }, value ? t('admin.person.push.ntfyTopic.saved', { name }) : t('admin.person.push.ntfyTopic.none', { name }));
              }}
            />
          </Field>
          <Field label={t('admin.person.push.ntfyToken')} htmlFor={`ntfy-token-${person.id}`} className="max-w-56"
            hint={choices?.ntfy_token_set ? t('admin.person.push.ntfyToken.kept') : t('admin.person.push.ntfyToken.hint')}>
            <Input
              id={`ntfy-token-${person.id}`}
              size="sm"
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              onBlur={() => {
                if (!token.trim()) return;
                void save({ ntfy_token: token.trim() }, t('admin.person.push.ntfyToken.saved', { name }));
              }}
            />
          </Field>
          <Field label={t('admin.person.push.when')} htmlFor={`push-when-${person.id}`} className="max-w-64"
            hint={t('admin.person.push.when.hint')}>
            <Select
              id={`push-when-${person.id}`}
              className="hda-input--sm"
              value={saved.when ?? 'away'}
              onChange={(event) => {
                const value = event.target.value as PushWhen;
                savePush({ ...saved, when: value }, t(`admin.person.push.when.said.${value}`, { name }));
              }}
            >
              <option value="always">{t('admin.person.push.when.always')}</option>
              <option value="away">{t('admin.person.push.when.away')}</option>
              <option value="urgent">{t('admin.person.push.when.urgent')}</option>
            </Select>
          </Field>
          {choices?.ntfy_token_set && (
            <Button size="tiny" onClick={() => void save({ ntfy_token: '' }, t('admin.person.push.ntfyToken.forgotten', { name }))}>
              {t('admin.person.push.ntfyToken.forget')}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
