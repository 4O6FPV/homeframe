/**
 * Account → Telegram (#136): on someone's own phone (or any browser they are
 * signed in to), a one-time code that links their Telegram to the household's
 * bot, how long it still works, and how to send it. Shown only when the house
 * has the bot on (Inbox settings).
 */

import { useEffect, useState } from 'react';

import { t } from '../../src/core/i18n.js';
import { inboxApi, type TelegramCode } from '../api/inbox';
import { Section } from './Shell';
import { Button, Note, Status } from './ui/ad';

/** "14:05": what is left of a code, never below zero. Pure, for the test. */
export function timeLeft(expires: number, now = Date.now()): string {
  const seconds = Math.max(0, Math.floor(expires - now / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

export function AccountTelegram() {
  const [mine, setMine] = useState<{ enabled: boolean; bot: string; linked: boolean } | null>(null);
  const [made, setMade] = useState<TelegramCode | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    inboxApi.myTelegram().then(setMine).catch(() => setMine(null));
  }, []);
  useEffect(() => {
    if (!made) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [made]);

  if (!mine?.enabled) return null;
  const expired = made ? made.expires * 1000 <= now : false;
  const bot = mine.bot ? `@${mine.bot}` : t('admin.account.telegram.yourBot');
  const make = async () => {
    setError(null);
    try {
      setMade(await inboxApi.myTelegramCode());
      setNow(Date.now());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  };

  return (
    <Section id="account-telegram" title={t('admin.account.telegram.title')} hint={t('admin.account.telegram.hint', { bot })}>
      {mine.linked ? <p className="m-0 text-sm">{t('admin.account.telegram.linked', { bot })}</p> : null}
      {made && !expired ? (
        <Note tone="accent">
          <span className="block text-2xl font-semibold tracking-widest" data-testid="telegram-code">{made.code}</span>
          <span className="block">{t('admin.account.telegram.send', { code: made.code, bot })}</span>
          <span className="block text-sm">{t('admin.account.telegram.left', { time: timeLeft(made.expires, now) })}</span>
          {made.link ? (
            <div className="mt-2">
              <a className="hda-btn hda-btn--sm" href={made.link} target="_blank" rel="noopener noreferrer">
                {t('admin.account.telegram.open')}
              </a>
            </div>
          ) : null}
        </Note>
      ) : null}
      {made && expired ? <p className="m-0 text-sm text-ink-2">{t('admin.account.telegram.expired')}</p> : null}
      {!made || expired ? (
        <div>
          <Button onClick={make}>{t(mine.linked ? 'admin.account.telegram.relink' : 'admin.account.telegram.get')}</Button>
        </div>
      ) : null}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
    </Section>
  );
}
