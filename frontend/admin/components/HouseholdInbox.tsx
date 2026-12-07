/**
 * The household inbox on Home (#127, #52): what waits, shown only while
 * something does. Each item says who shared it and, once it is read, how many
 * proposals wait ("3 things from the school flyer"); Review opens Household →
 * Inbox, where they are approved, edited or rejected.
 */

import { useCallback, useEffect, useState } from 'react';

import { t } from '../../src/core/i18n.js';
import { byoApi, type DocumentDestination } from '../api/byo';
import { inboxApi, type InboxItem } from '../api/inbox';
import { Section } from './Shell';
import { Button, Status } from './ui/ad';
import { canStore, inboxLine, itemName } from './inbox/InboxItemCard';
import { waitingLine } from './inbox/proposalForm';

export { inboxLine } from './inbox/InboxItemCard';

const REVIEW = '#/household/inbox';

export function HouseholdInbox() {
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** Where a document can be stored (Paperless-ngx, a Nextcloud folder): none unless connected. */
  const [destinations, setDestinations] = useState<DocumentDestination[]>([]);
  const [storing, setStoring] = useState('');

  useEffect(() => {
    byoApi.documentDestinations().then((said) => setDestinations(said.destinations)).catch(() => setDestinations([]));
  }, []);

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
  const store = async (item: InboxItem, destination: DocumentDestination) => {
    setStoring(item.id);
    try {
      await byoApi.storeDocument(item.id, { service: destination.service, account: destination.account });
      await load();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setStoring('');
    }
  };

  return (
    <Section title={t('admin.inbox.title')}>
      <p className="text-sm text-ink-2">{t('admin.inbox.why')}</p>
      {error ? <Status status={{ tone: 'error', message: t('admin.inbox.unread', { error }) }} /> : null}
      {destinations.length ? <p className="text-sm text-ink-2">{t('admin.inbox.storeWhy')}</p> : null}
      <ul className="m-0 flex list-none flex-col p-0" aria-label={t('admin.inbox.list')}>
        {items.map((item) => {
          const waiting = (item.proposals ?? []).some((p) => p.status === 'proposed');
          return (
            <li key={item.id} className="flex min-h-12 flex-wrap items-center gap-3 border-b border-rule py-3 last:border-b-0">
              {item.kind === 'photo' && item.file !== false ? (
                <img src={inboxApi.inboxFileUrl(item.id)} alt="" className="h-12 w-12 shrink-0 rounded object-cover" loading="lazy" />
              ) : null}
              <span className="min-w-0 flex-1">
                <span className="block font-semibold">{itemName(item)}</span>
                <span className="block text-sm text-ink-2">{inboxLine(item)}</span>
                {waiting ? <span className="block text-sm">{waitingLine(item.proposals, item.title ?? '')}</span> : null}
              </span>
              {item.file !== false && item.kind !== 'text' ? (
                <a className="hda-btn hda-btn--sm" href={inboxApi.inboxFileUrl(item.id)} target="_blank" rel="noopener noreferrer">
                  {t('admin.inbox.open')}
                </a>
              ) : null}
              {canStore(item) ? destinations.map((destination) => (
                <Button
                  key={`${destination.service}:${destination.account}`}
                  size="sm"
                  disabled={storing === item.id}
                  onClick={() => store(item, destination)}
                >
                  {t('admin.inbox.storeIn', { service: destination.name })}
                </Button>
              )) : null}
              <a className={`hda-btn hda-btn--sm${waiting ? ' hda-btn--primary' : ''}`} href={REVIEW}>{t('admin.inbox.review')}</a>
              {waiting ? null : <Button size="sm" onClick={() => done(item)}>{t('admin.inbox.done')}</Button>}
            </li>
          );
        })}
      </ul>
    </Section>
  );
}
