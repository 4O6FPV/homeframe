/**
 * Household → Inbox (#52): drop a school flyer, a PDF or paste an email, and
 * what it asks of the family comes back as proposals to approve, edit or
 * reject. A photo can also be added by its link (kept as the link, not a copy).
 * The phones' Share to Homeframe, the email mailbox and the Telegram bot land
 * here too. What an AI assistant asked an adult for (more access, a rule, a
 * copy of a board) waits here as well.
 * With nobody set to read it, the inbox is a list of things to file by hand.
 */

import { useCallback, useEffect, useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { byoApi, type DocumentDestination } from '../../api/byo';
import { inboxApi, type InboxChoices, type InboxItem } from '../../api/inbox';
import { Section } from '../Shell';
import { Button, Empty, Field, FileButton, Input, Status, Textarea } from '../ui/ad';
import { AssistantRequests } from '../automation/Access';
import { InboxItemCard } from './InboxItemCard';
import { InboxSettings } from './InboxSettings';

const ACCEPT = 'image/jpeg,image/png,image/webp,image/gif,application/pdf';
/** While something is being read, ask again this often. */
const BUSY_POLL_MS = 2_000;
const IDLE_POLL_MS = 60_000;

export function busyReading(items: InboxItem[]): boolean {
  return items.some((item) => ['queued', 'reading'].includes(item.reading?.state ?? '')
    || (item.proposals ?? []).some((p) => p.status === 'writing'));
}

function DropZone({ onFile }: { onFile: (file: File) => void }) {
  const [over, setOver] = useState(false);
  return (
    <div
      className={`flex min-h-24 flex-col items-center justify-center gap-2 rounded border-2 border-dashed p-4 text-center ${over ? 'border-accent bg-paper-3' : 'border-rule'}`}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const file = e.dataTransfer.files?.[0];
        if (file) onFile(file);
      }}
      data-testid="inbox-drop"
    >
      <span className="text-sm text-ink-2">{t('admin.inbox.drop')}</span>
      <FileButton accept={ACCEPT} size="sm" label={t('admin.inbox.choose')} onFile={onFile}>{t('admin.inbox.choose')}</FileButton>
    </div>
  );
}

export function InboxPage() {
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [reading, setReading] = useState(false);
  const [choices, setChoices] = useState<InboxChoices | null>(null);
  const [destinations, setDestinations] = useState<DocumentDestination[]>([]);
  const [text, setText] = useState('');
  const [link, setLink] = useState('');
  const [said, setSaid] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const answer = await inboxApi.inbox();
      setItems(answer.items);
      setReading(!!answer.reading);
    } catch (problem) {
      setSaid({ tone: 'error', message: t('admin.inbox.unread', { error: problem instanceof Error ? problem.message : String(problem) }) });
    }
  }, []);

  useEffect(() => {
    load();
    inboxApi.choices().then(setChoices).catch(() => setChoices(null));
    byoApi.documentDestinations().then((said) => setDestinations(said.destinations)).catch(() => setDestinations([]));
  }, [load]);

  const busy = busyReading(items ?? []);
  useEffect(() => {
    const timer = window.setInterval(load, busy ? BUSY_POLL_MS : IDLE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [load, busy]);

  const add = async (work: () => Promise<unknown>) => {
    setSaid({ tone: 'busy', message: t('admin.inbox.adding') });
    try {
      await work();
      setSaid({ tone: 'ok', message: t(reading ? 'admin.inbox.addedReading' : 'admin.inbox.added') });
      await load();
      return true;
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
      return false;
    }
  };

  const pending = (items ?? []).filter((item) => item.status === 'pending');
  const finished = (items ?? []).filter((item) => item.status !== 'pending').slice(0, 10);

  return (
    <>
      <Section title={t('admin.inbox.title')} hint={t(reading ? 'admin.inbox.hintReading' : 'admin.inbox.hintOff')}>
        <DropZone onFile={(file) => add(() => inboxApi.upload(file))} />
        <form
          className="mt-3 flex flex-col gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (text.trim() && await add(() => inboxApi.addText(text))) setText('');
          }}
        >
          <Field label={t('admin.inbox.paste')}>
            <Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder={t('admin.inbox.pasteHint')} />
          </Field>
          <div><Button type="submit" size="sm" disabled={!text.trim()}>{t('admin.inbox.addText')}</Button></div>
        </form>
        <form
          className="mt-3 flex flex-col gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (link.trim() && await add(() => inboxApi.addLink(link.trim()))) setLink('');
          }}
        >
          <Field label={t('admin.inbox.link')} hint={t('admin.inbox.linkHint')}>
            <Input type="url" inputMode="url" autoComplete="off" value={link} onChange={(e) => setLink(e.target.value)} />
          </Field>
          <div><Button type="submit" size="sm" disabled={!link.trim()}>{t('admin.inbox.addLink')}</Button></div>
        </form>
        <Status status={said} />
        <p className="text-sm text-ink-2">{t('admin.inbox.privacy')}</p>
      </Section>
      <AssistantRequests />
      <Section title={t('admin.inbox.waitingTitle')}>
        {items && !pending.length ? <Empty nothingToDo>{t('admin.inbox.empty')}</Empty> : null}
        <ul className="m-0 flex list-none flex-col p-0" aria-label={t('admin.inbox.list')}>
          {pending.map((item) => <InboxItemCard key={item.id} item={item} choices={choices} reading={reading} onChanged={load} destinations={destinations} />)}
        </ul>
      </Section>
      {finished.length ? (
        <Section title={t('admin.inbox.finished')}>
          <ul className="m-0 flex list-none flex-col p-0" aria-label={t('admin.inbox.finished')}>
            {finished.map((item) => <InboxItemCard key={item.id} item={item} choices={choices} reading={reading} onChanged={load} destinations={destinations} />)}
          </ul>
        </Section>
      ) : null}
      <InboxSettings choices={choices} onSaved={load} />
    </>
  );
}
