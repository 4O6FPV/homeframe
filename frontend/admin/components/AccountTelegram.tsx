/**
 * Account → Telegram or Signal (#136): on someone's own phone (or any browser
 * they are signed in to), a one-time code that links their Telegram (or Signal)
 * to the household's bot (or number), how long it still works, and how to send
 * it. Shown only when the house has it on (Inbox settings).
 */

import { useEffect, useState } from 'react';

import { t } from '../../src/core/i18n.js';
import type { Messenger, TelegramCode } from '../api/inbox';
import { messenger } from './inbox/TelegramPeople';
import { Section } from './Shell';
import { Button, Note, Status } from './ui/ad';

/** "14:05": what is left of a code, never below zero. Pure, for the test. */
export function timeLeft(expires: number, now = Date.now()): string {
  const seconds = Math.max(0, Math.floor(expires - now / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

export function AccountTelegram({ on = 'telegram' }: { on?: Messenger }) {
  const api = messenger(on);
  const words = `admin.account.${on}`;
  const [mine, setMine] = useState<{ enabled: boolean; bot: string; linked: boolean } | null>(null);
  const [made, setMade] = useState<TelegramCode | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.mine().then(setMine).catch(() => setMine(null));
  }, [on]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!made) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [made]);

  if (!mine?.enabled) return null;
  const expired = made ? made.expires * 1000 <= now : false;
  const bot = on === 'signal' ? mine.bot : mine.bot ? `@${mine.bot}` : t(`${words}.yourBot`);
  const make = async () => {
    setError(null);
    try {
      setMade(await api.myCode());
      setNow(Date.now());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  };

  return (
    <Section id={`account-${on}`} title={t(`${words}.title`)} hint={t(`${words}.hint`, { bot })}>
      {mine.linked ? <p className="m-0 text-sm">{t(`${words}.linked`, { bot })}</p> : null}
      {made && !expired ? (
        <Note tone="accent">
          <span className="block text-2xl font-semibold tracking-widest" data-testid={`${on}-code`}>{made.code}</span>
          <span className="block">{t(`${words}.send`, { code: made.code, bot })}</span>
          <span className="block text-sm">{t(`${words}.left`, { time: timeLeft(made.expires, now) })}</span>
          {made.link ? (
            <div className="mt-2">
              <a className="hda-btn hda-btn--sm" href={made.link} target="_blank" rel="noopener noreferrer">
                {t(`${words}.open`)}
              </a>
            </div>
          ) : null}
        </Note>
      ) : null}
      {made && expired ? <p className="m-0 text-sm text-ink-2">{t(`${words}.expired`)}</p> : null}
      {!made || expired ? (
        <div>
          <Button onClick={make}>{t(`${words}.${mine.linked ? 'relink' : 'get'}`)}</Button>
        </div>
      ) : null}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
    </Section>
  );
}
