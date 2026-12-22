/**
 * One thing in the household inbox (#52): what was shared, by whom, how far
 * reading got, and what it proposed, each to approve, edit or reject.
 */

import { useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { byoApi, type DocumentDestination } from '../../api/byo';
import { inboxApi, type InboxChoices, type InboxItem, type Proposal } from '../../api/inbox';
import { Button, Status } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { ProposalCard } from './ProposalCard';
import { waitingLine } from './proposalForm';

function when(at: number, now = Date.now()): string {
  const date = new Date(at * 1000);
  const sameDay = date.toDateString() === new Date(now).toDateString();
  return sameDay
    ? date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

const KIND_WORD = { pdf: 'admin.inbox.pdf', photo: 'admin.inbox.photo', text: 'admin.inbox.text' } as const;
const KIND_NAME = { pdf: 'admin.inbox.aPdf', photo: 'admin.inbox.aPhoto', text: 'admin.inbox.aText' } as const;

/** "Sam · a PDF · 9:30 AM": who shared what, and when. Pure, for the test. */
export function inboxLine(item: Pick<InboxItem, 'by_name' | 'kind' | 'at' | 'via' | 'link_host'>, now = Date.now()): string {
  return [
    item.by_name || t('admin.inbox.someone'),
    t(KIND_WORD[item.kind] ?? 'admin.inbox.photo'),
    item.link_host ? t('admin.inbox.linkOn', { host: item.link_host }) : '',
    item.via === 'email' ? t('admin.inbox.byEmail') : '',
    item.via === 'telegram' ? t('admin.inbox.byTelegram') : '',
    item.via === 'signal' ? t('admin.inbox.bySignal') : '',
    when(item.at, now),
  ].filter(Boolean).join(' · ');
}

export function itemName(item: InboxItem): string {
  return item.note || item.name || t(KIND_NAME[item.kind] ?? 'admin.inbox.aPhoto');
}

/**
 * Whether an item can still be stored in Paperless-ngx or a Nextcloud folder:
 * only its original is stored, so not a pasted text, not a photo kept as its
 * link, not one the retention setting already deleted, and not one stored before.
 */
export function canStore(item: InboxItem): boolean {
  return item.kind !== 'text' && !item.link_host && item.file !== false && !item.filed;
}

const SERVICE_NAME: Record<string, string> = { paperless: 'Paperless-ngx', nextcloud: 'Nextcloud' };

export function InboxItemCard({ item, choices, reading, onChanged, destinations = [] }: {
  item: InboxItem;
  choices: InboxChoices | null;
  /** Whether anything reads the inbox (Inbox settings). */
  reading: boolean;
  onChanged: () => void | Promise<void>;
  /** Where a document can be stored (Paperless-ngx, a Nextcloud folder): none unless connected. */
  destinations?: DocumentDestination[];
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (key: string, work: () => Promise<unknown>) => {
    setBusy(key);
    setError(null);
    try {
      await work();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setBusy(null);
      await onChanged();
    }
  };
  const decide = (p: Proposal, action: 'approve' | 'reject', edits?: Partial<Proposal>) =>
    run(p.id, () => inboxApi.decide(item.id, p.id, action, edits));
  const remove = async () => {
    const name = item.by_name || t('admin.inbox.someone');
    if (!(await confirmDialog({ title: t('admin.inbox.deleteAsk', { name }), body: t('admin.inbox.deleteWhy') }))) return;
    await run('delete', () => inboxApi.deleteInbox(item.id));
  };
  const state = item.reading?.state ?? 'none';
  const proposals = item.proposals ?? [];
  const waiting = proposals.some((p) => p.status === 'proposed');
  return (
    <li className="border-b border-rule py-4 last:border-b-0">
      <div className="flex flex-wrap items-center gap-3">
        {item.kind === 'photo' && item.file !== false ? (
          <img src={inboxApi.inboxFileUrl(item.id)} alt="" className="h-14 w-14 shrink-0 rounded object-cover" loading="lazy" />
        ) : null}
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{item.title ? `${itemName(item)} — ${item.title}` : itemName(item)}</span>
          <span className="block text-sm text-ink-2">{inboxLine(item)}</span>
          {waiting ? <span className="block text-sm">{waitingLine(proposals, item.title ?? '')}</span> : null}
        </span>
        {item.file !== false && item.kind !== 'text' ? (
          <a className="hda-btn hda-btn--sm" href={inboxApi.inboxFileUrl(item.id)} target="_blank" rel="noopener noreferrer">{t('admin.inbox.open')}</a>
        ) : null}
        {reading && state !== 'queued' && state !== 'reading' ? (
          <Button size="sm" onClick={() => run('read', () => inboxApi.read(item.id))}>
            {t(state === 'none' ? 'admin.inbox.read' : 'admin.inbox.readAgain')}
          </Button>
        ) : null}
        {canStore(item) ? destinations.map((destination) => (
          <Button
            key={`${destination.service}:${destination.account}`}
            size="sm"
            disabled={busy === 'store'}
            onClick={() => run('store', () => byoApi.storeDocument(item.id, { service: destination.service, account: destination.account }))}
          >
            {t('admin.inbox.storeIn', { service: destination.name })}
          </Button>
        )) : null}
        {item.status === 'pending' ? (
          <Button size="sm" variant={proposals.length ? 'default' : 'primary'} onClick={() => run('done', () => inboxApi.markInbox(item.id, 'done'))}>{t('admin.inbox.done')}</Button>
        ) : null}
        <Button size="sm" variant="quiet" onClick={remove} aria-label={t('admin.inbox.deleteNamed', { name: item.by_name || t('admin.inbox.someone') })}>
          {t('admin.inbox.delete')}
        </Button>
      </div>
      {item.filed ? (
        <p className="mt-1 text-sm text-ink-2">{t('admin.inbox.storedIn', { service: SERVICE_NAME[item.filed.service] ?? item.filed.service })}</p>
      ) : null}
      {item.kind === 'text' && item.text ? <p className="mt-2 line-clamp-3 whitespace-pre-line text-sm text-ink-2">{item.text}</p> : null}
      {state === 'queued' || state === 'reading' ? <Status status={{ tone: 'busy', message: t('admin.inbox.reading') }} /> : null}
      {state === 'failed' ? <Status status={{ tone: 'error', message: item.reading?.error ?? t('admin.inbox.readFailed') }} /> : null}
      {state === 'read' && !proposals.length ? <p className="text-sm text-ink-2">{t('admin.inbox.nothingFound')}</p> : null}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {proposals.length ? (
        <ul className="m-0 mt-2 list-none p-0 pl-0 sm:pl-4" aria-label={t('admin.inbox.proposalsFor', { name: itemName(item) })}>
          {proposals.map((p) => (
            <ProposalCard
              key={p.id}
              proposal={p}
              choices={choices}
              busy={busy === p.id || p.status === 'writing'}
              onApprove={(edits) => decide(p, 'approve', edits)}
              onReject={() => decide(p, 'reject')}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}
