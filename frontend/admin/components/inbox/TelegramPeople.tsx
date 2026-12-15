/**
 * Inbox settings → Telegram (#136): who may send to the household's bot. Each
 * person is linked with a one-time code (15 minutes, once), which they send to
 * the bot from their own Telegram; anyone can be unlinked here.
 */

import { useCallback, useEffect, useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { inboxApi, type TelegramCode, type TelegramState } from '../../api/inbox';
import { Button, Field, Note, Select, Status } from '../ui/ad';

type Said = { tone: 'busy' | 'ok' | 'error'; message: string } | null;

/** "Send /start K7QF2M9X to @house_bot within 15 minutes." Pure, for the test. */
export function codeLine(made: TelegramCode, name: string): string {
  return made.bot
    ? t('admin.inbox.telegram.codeFor', { name, code: made.code, bot: `@${made.bot}` })
    : t('admin.inbox.telegram.codeForBot', { name, code: made.code });
}

export function TelegramPeople() {
  const [state, setState] = useState<TelegramState | null>(null);
  const [person, setPerson] = useState('');
  const [made, setMade] = useState<{ code: TelegramCode; name: string } | null>(null);
  const [said, setSaid] = useState<Said>(null);

  const load = useCallback(() => {
    inboxApi.telegram().then(setState).catch((problem) => setSaid({ tone: 'error', message: String(problem?.message ?? problem) }));
  }, []);
  useEffect(load, [load]);

  if (!state) return <Status status={said} />;

  const people = state.people.filter((p) => !state.linked.some((l) => l.user === p.id));
  const makeCode = async () => {
    const chosen = state.people.find((p) => p.id === person);
    if (!chosen) return;
    setSaid(null);
    try {
      setMade({ code: await inboxApi.telegramCode(chosen.id), name: chosen.name });
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };
  const unlink = async (user: string) => {
    try {
      await inboxApi.telegramUnlink(user);
      load();
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {state.error ? <Status status={{ tone: 'error', message: state.error }} /> : null}
      {state.bot ? <p className="m-0 text-sm text-ink-2">{t('admin.inbox.telegram.bot', { bot: `@${state.bot}` })}</p> : null}
      {state.linked.length ? (
        <ul className="m-0 flex list-none flex-col gap-1 p-0" aria-label={t('admin.inbox.telegram.linked')}>
          {state.linked.map((p) => (
            <li key={p.user} className="flex items-center gap-3">
              <span className="flex-1">{p.name}</span>
              <Button size="sm" variant="quiet" onClick={() => unlink(p.user)} aria-label={t('admin.inbox.telegram.unlinkNamed', { name: p.name })}>
                {t('admin.inbox.telegram.unlink')}
              </Button>
            </li>
          ))}
        </ul>
      ) : <p className="m-0 text-sm text-ink-2">{t('admin.inbox.telegram.nobody')}</p>}
      {people.length ? (
        <div className="flex flex-wrap items-end gap-2">
          <Field label={t('admin.inbox.telegram.who')}>
            <Select value={person} onChange={(e) => { setPerson(e.target.value); setMade(null); }}>
              <option value="">{t('admin.inbox.telegram.choose')}</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          <Button size="sm" disabled={!person} onClick={makeCode}>{t('admin.inbox.telegram.makeCode')}</Button>
        </div>
      ) : null}
      {made ? (
        <Note tone="accent">
          <span className="block">{codeLine(made.code, made.name)}</span>
          {made.code.link ? (
            <a href={made.code.link} target="_blank" rel="noopener noreferrer">{t('admin.inbox.telegram.openLink')}</a>
          ) : null}
        </Note>
      ) : null}
      <Status status={said} />
    </div>
  );
}
