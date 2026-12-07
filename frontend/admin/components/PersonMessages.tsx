/**
 * Messages for a person or a room (backend messages/, docs/MESSAGES.md).
 *
 * Household → **Send a message**: to a person (the screen nearest them, else
 * their phone, else it waits until they are home; or only their phone, or
 * both) or to a room, with whether it is urgent (it shows even on screens in
 * their night), silent (no chime) and how long it waits to be seen; the
 * screens it appears on, when the sender chooses them (#127); who sees
 * the words of a private one; and whether screens chime.
 *
 * Settings → Activity → **Messages**: the last ones sent, where each one is or
 * why it waits, and where it was seen. One still waiting or showing can be
 * taken back.
 */

import { useCallback, useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, MessageDeliver, MessagePrivacy, MessagesOverview, SentMessage } from '../api';
import { formatLocale, t } from '../../src/core/i18n.js';
import { useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Empty, Field, Segmented, Select, Status, Textarea } from './ui/ad';

/** How long a message waits to be seen, in hours. */
const WAITS = [1, 4, 24, 72, 168] as const;

/** Tells the history to read again after a send (they can be on one page). */
export const MESSAGES_EVENT = 'homeframe-messages-changed';

function useOverview(): [MessagesOverview | null, string | null, () => void] {
  const [overview, setOverview] = useState<MessagesOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    // Through a promise: an admin built without this API says so in a line.
    Promise.resolve().then(() => api.messages()).then((body) => {
      setOverview(body);
      setError(null);
    }).catch((cause: ApiError) => setError(cause.message));
  }, []);
  useEffect(() => {
    load();
    window.addEventListener(MESSAGES_EVENT, load);
    return () => window.removeEventListener(MESSAGES_EVENT, load);
  }, [load]);
  return [overview, error, load];
}

function waitsFor(hours: number): string {
  return hours < 24 ? t('admin.messages.waits.hours', { count: hours }) : t('admin.messages.waits.days', { count: hours / 24 });
}

/** Where it went, in a sentence for the status line. */
function outcome(message: SentMessage): string {
  return message.status === 'showing'
    ? t('admin.messages.sent.showing', { reason: message.reason })
    : t('admin.messages.sent.waiting', { reason: message.reason });
}

export function SendMessage() {
  const [overview, error] = useOverview();
  const [to, setTo] = useState('');
  const [text, setText] = useState('');
  const [urgent, setUrgent] = useState(false);
  const [hours, setHours] = useState(24);
  const [silent, setSilent] = useState(false);
  // null: the person's own default (People → the person), until one is picked.
  const [where, setWhere] = useState<MessageDeliver | null>(null);
  // null: where the rules say; else the screens chosen (#127).
  const [chosen, setChosen] = useState<string[] | null>(null);
  const { status, run, busy } = useAction();
  const privacy = useAction();
  const chime = useAction();

  const people = overview?.people ?? [];
  const rooms = overview?.rooms ?? [];
  const person = to.startsWith('person:') ? people.find((p) => `person:${p.entity_id}` === to) : undefined;
  const noPhone = person !== undefined && person.phone === false;
  // What the control shows: the pick, else their default (a phone default with no phone reads as where they are).
  const shown: MessageDeliver = where ?? (person?.deliver && !(noPhone && person.deliver === 'phone') ? person.deliver : 'auto');
  // The screens it can be sent to: a room's own, or any for a person; none for "their phone".
  const room = to.startsWith('room:') ? to.slice(5) : null;
  const offered = (overview?.screens ?? []).filter((screen) => room === null || screen.room === room);
  const canChoose = Boolean(to) && offered.length > 0 && !(person && shown === 'phone');
  const choosing = canChoose && chosen !== null;
  const toggle = (id: string, on: boolean) =>
    setChosen((now) => (on ? [...(now ?? []), id] : (now ?? []).filter((item) => item !== id)));

  const send = () => {
    const [kind, id] = [to.slice(0, to.indexOf(':')), to.slice(to.indexOf(':') + 1)];
    void run(t('admin.messages.sending'), async () => {
      const who = kind === 'room' ? { room: id } : { person: id };
      const how = kind === 'person' && where ? { deliver: where } : {};
      const quiet = silent ? { silent: true } : {};
      const on = choosing && chosen?.length ? { screens: chosen } : {};
      const { message } = await api.sendMessage({ ...who, text: text.trim(), urgent, hours, ...how, ...quiet, ...on });
      setText('');
      setUrgent(false);
      setSilent(false);
      window.dispatchEvent(new Event(MESSAGES_EVENT));
      return outcome(message);
    });
  };

  const savePrivacy = (value: MessagePrivacy) => {
    void privacy.run(t('admin.messages.privacy.saving'), async () => {
      await api.saveMessageSettings(value);
      window.dispatchEvent(new Event(MESSAGES_EVENT));
      return t('admin.messages.privacy.saved');
    });
  };

  const saveChime = (value: boolean) => {
    void chime.run(t('admin.messages.privacy.saving'), async () => {
      await api.saveMessageChime(value);
      window.dispatchEvent(new Event(MESSAGES_EVENT));
      return t('admin.messages.privacy.saved');
    });
  };

  return (
    <Section id="send-message" title={t('admin.messages.title')} hint={t('admin.messages.hint')}>
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      <Field label={t('admin.messages.to')} htmlFor="send-message-to">
        <Select id="send-message-to" value={to} onChange={(event) => { setTo(event.target.value); setWhere(null); setChosen(null); }}>
          <option value="">{t('admin.messages.toPick')}</option>
          {people.length ? (
            <optgroup label={t('admin.messages.people')}>
              {people.map((person) => <option key={person.entity_id} value={`person:${person.entity_id}`}>{person.name}</option>)}
            </optgroup>
          ) : null}
          {rooms.length ? (
            <optgroup label={t('admin.messages.rooms')}>
              {rooms.map((room) => <option key={room.id} value={`room:${room.id}`}>{room.name}</option>)}
            </optgroup>
          ) : null}
        </Select>
      </Field>
      <Field label={t('admin.messages.message')} htmlFor="send-message-text">
        <Textarea id="send-message-text" rows={2} maxLength={300} placeholder={t('admin.messages.placeholder')}
          value={text} onChange={(event) => setText(event.target.value)} />
      </Field>
      {person ? (
        <Field as="div" label={t('admin.messages.where')} hint={noPhone ? t('admin.messages.where.noPhone', { name: person.name }) : undefined}>
          <Segmented<MessageDeliver>
            label={t('admin.messages.where')}
            value={shown}
            onChange={setWhere}
            options={[
              { value: 'auto', label: t('admin.messages.where.auto') },
              { value: 'phone', label: t('admin.messages.where.phone'), disabled: noPhone },
              { value: 'both', label: t('admin.messages.where.both') },
            ]}
          />
        </Field>
      ) : null}
      {canChoose ? (
        <Field as="div" label={t('admin.messages.screens')} hint={choosing ? t('admin.messages.screens.hint') : undefined}>
          <Check label={t('admin.messages.screens.choose')} checked={choosing}
            onChange={(event) => setChosen(event.target.checked ? [] : null)} />
          {choosing ? (
            <div className="hda-stack" role="group" aria-label={t('admin.messages.screens')}>
              {offered.map((screen) => (
                <Check key={screen.id}
                  label={[screen.name, screen.room_name, screen.online ? '' : t('admin.messages.screens.closed')].filter(Boolean).join(' · ')}
                  checked={chosen?.includes(screen.id) ?? false}
                  onChange={(event) => toggle(screen.id, event.target.checked)} />
              ))}
            </div>
          ) : null}
        </Field>
      ) : null}
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.messages.waits')} htmlFor="send-message-hours">
          <Select id="send-message-hours" value={String(hours)} onChange={(event) => setHours(Number(event.target.value))}>
            {WAITS.map((value) => <option key={value} value={value}>{waitsFor(value)}</option>)}
          </Select>
        </Field>
        <Check label={t('admin.messages.urgent')} checked={urgent} onChange={(event) => setUrgent(event.target.checked)} />
      </div>
      <Check label={t('admin.messages.silent')} checked={silent} onChange={(event) => setSilent(event.target.checked)} />
      <div className="hda-row">
        <Button variant="primary" disabled={!to || !text.trim() || busy || (choosing && !chosen?.length)} onClick={send}>{t('admin.messages.send')}</Button>
        <Status status={status} className="hda-grow" />
      </div>
      <Field label={t('admin.messages.privacy')} htmlFor="send-message-privacy" hint={t('admin.messages.privacy.hint')}>
        <Select id="send-message-privacy" value={overview?.settings.privacy ?? 'away'} disabled={!overview || privacy.busy}
          onChange={(event) => savePrivacy(event.target.value as MessagePrivacy)}>
          <option value="away">{t('admin.messages.privacy.away')}</option>
          <option value="always">{t('admin.messages.privacy.always')}</option>
          <option value="never">{t('admin.messages.privacy.never')}</option>
        </Select>
      </Field>
      <Status status={privacy.status} />
      <Check label={t('admin.messages.chime')} checked={overview?.settings.chime ?? true} disabled={!overview || chime.busy}
        onChange={(event) => saveChime(event.target.checked)} />
      <p className="hda-dim hda-small">{t('admin.messages.chime.hint')}</p>
      <Status status={chime.status} />
    </Section>
  );
}

function when(seconds: number): string {
  const date = new Date(seconds * 1000);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(formatLocale(), { weekday: 'short', hour: 'numeric', minute: '2-digit' });
}

/** What became of it, in a sentence. */
function fate(message: SentMessage): string {
  switch (message.status) {
    case 'showing': return t('admin.messages.sent.showing', { reason: message.reason });
    case 'waiting': return t('admin.messages.sent.waiting', { reason: message.reason });
    case 'seen': return message.seen_on
      ? t('admin.messages.fate.seenOn', { screen: message.seen_on, at: when(message.finished_at ?? 0) })
      : t('admin.messages.fate.seen');
    case 'expired': return t('admin.messages.fate.expired');
    default: return t('admin.messages.fate.canceled');
  }
}

export function MessageHistory() {
  const [overview, error, load] = useOverview();
  const { status, run, busy } = useAction();

  const takeBack = (message: SentMessage) => {
    void run(t('admin.messages.takingBack'), async () => {
      await api.cancelMessage(message.id);
      load();
      return t('admin.messages.takenBack');
    });
  };

  const messages = overview?.messages ?? [];
  return (
    <Section id="message-history" title={t('admin.messages.history')} hint={t('admin.messages.history.hint')}>
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {overview && !messages.length ? <Empty nothingToDo>{t('admin.messages.history.none')}</Empty> : null}
      {messages.length ? (
        <ol className="hda-activity">
          {messages.map((message) => (
            <li key={message.id} className="hda-activity__item">
              <time dateTime={new Date(message.sent_at * 1000).toISOString()}>{when(message.sent_at)}</time>
              <span className="hda-activity__sentence">
                {t('admin.messages.history.line', { name: message.to_name, text: message.text })}
                <span className="hda-dim hda-small">
                  {' '}{message.sender ? t('admin.messages.history.from', { name: message.sender }) : ''}{' '}{fate(message)}
                </span>
              </span>
              {message.status === 'waiting' || message.status === 'showing' ? (
                <Button size="sm" disabled={busy} onClick={() => takeBack(message)}>{t('admin.messages.takeBack')}</Button>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
      <Status status={status} />
    </Section>
  );
}
