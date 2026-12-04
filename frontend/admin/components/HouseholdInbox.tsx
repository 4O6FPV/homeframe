/**
 * The household inbox on Home (#127): photos and PDFs shared to Homeframe from
 * someone's phone, waiting for somebody to act on them. Open one, then mark it
 * done or delete it. Shown only while something waits. Reading them for events,
 * list items and chores to confirm is #52's.
 */

import { useCallback, useEffect, useState } from 'react';

import { t } from '../../src/core/i18n.js';
import { inboxApi, type InboxItem } from '../api/inbox';
import { Section } from './Shell';
import { Button, Status } from './ui/ad';
import { confirmDialog } from './ui/confirm';

function when(at: number, now = Date.now()): string {
  const date = new Date(at * 1000);
  const sameDay = date.toDateString() === new Date(now).toDateString();
  return sameDay
    ? date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

/** "Sam · a PDF · 9:30 AM": who shared what, and when. Pure, for the test. */
export function inboxLine(item: Pick<InboxItem, 'by_name' | 'kind' | 'at'>, now = Date.now()): string {
  return [item.by_name || t('admin.inbox.someone'), t(item.kind === 'pdf' ? 'admin.inbox.pdf' : 'admin.inbox.photo'), when(item.at, now)].join(' · ');
}

export function HouseholdInbox() {
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const said = await inboxApi.inbox();
      setItems(said.items.filter((item) => item.status === 'pending'));
      setError(null);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 60_000);
    return () => window.clearInterval(timer);
  }, [load]);

  // Nothing waiting, or never read (an older server): no section at all.
  if (!items?.length) return null;

  const done = async (item: InboxItem) => {
    try {
      await inboxApi.markInbox(item.id, 'done');
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  };
  const remove = async (item: InboxItem) => {
    const name = item.by_name || t('admin.inbox.someone');
    if (!(await confirmDialog({ title: t('admin.inbox.deleteAsk', { name }), body: t('admin.inbox.deleteWhy') }))) return;
    try {
      await inboxApi.deleteInbox(item.id);
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  };

  return (
    <Section title={t('admin.inbox.title')}>
      <p className="text-sm text-ink-2">{t('admin.inbox.why')}</p>
      {error ? <Status status={{ tone: 'error', message: t('admin.inbox.unread', { error }) }} /> : null}
      <ul className="m-0 flex list-none flex-col p-0" aria-label={t('admin.inbox.list')}>
        {(items ?? []).map((item) => (
          <li key={item.id} className="flex min-h-12 flex-wrap items-center gap-3 border-b border-rule py-3 last:border-b-0">
            {item.kind === 'photo' ? (
              <img
                src={inboxApi.inboxFileUrl(item.id)}
                alt=""
                className="h-12 w-12 shrink-0 rounded object-cover"
                loading="lazy"
              />
            ) : null}
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">{item.note || item.name || t(item.kind === 'pdf' ? 'admin.inbox.aPdf' : 'admin.inbox.aPhoto')}</span>
              <span className="block text-sm text-ink-2">{inboxLine(item)}</span>
            </span>
            <a className="hda-btn hda-btn--sm" href={inboxApi.inboxFileUrl(item.id)} target="_blank" rel="noopener noreferrer">
              {t('admin.inbox.open')}
            </a>
            <Button size="sm" variant="primary" onClick={() => done(item)}>{t('admin.inbox.done')}</Button>
            <Button size="sm" variant="quiet" onClick={() => remove(item)} aria-label={t('admin.inbox.deleteNamed', { name: item.by_name || t('admin.inbox.someone') })}>
              {t('admin.inbox.delete')}
            </Button>
          </li>
        ))}
      </ul>
    </Section>
  );
}
