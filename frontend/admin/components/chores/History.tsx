/**
 * Who did a chore when (#136, backend chores/service.py `history`): one
 * chore's turns, or one person's chores, newest first. Read when it opens, so
 * a page with a long household does not ask for every person's at once.
 */

import { useEffect, useState } from 'react';

import { choresApi, type HistoryLine } from '../../api/chores';
import { isolate } from '../../../src/core/format.js';
import { formatLocale, t } from '../../../src/core/i18n.js';
import { Button } from '../ui/ad';

/** "Tue, Dec 8, 5:12 PM", in the admin's own language and time zone. */
function whenWords(at: string): string {
  const moment = new Date(at);
  if (Number.isNaN(moment.getTime())) return at;
  return moment.toLocaleString(formatLocale(), {
    weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

/** One line: "Sam · Tue, Dec 8, 5:12 PM", with "for Robin" when they stood
 *  in, "swapped with Robin" for a traded turn, or "Robin was away". */
export function historyWords(line: HistoryLine, show: 'person' | 'chore'): string {
  const who = show === 'person'
    ? isolate(line.person_name || t('admin.chores.history.gone'))
    : isolate(line.name);
  const words = t('admin.chores.history.line', { who, when: whenWords(line.at) });
  if (!line.for) return words;
  const name = isolate(line.for_name || t('admin.chores.history.gone'));
  if (line.why === 'swap') return t('admin.chores.history.swap', { line: words, name });
  if (line.why === 'away') return t('admin.chores.history.away', { line: words, name });
  return t('admin.chores.history.for', { line: words, name });
}

export function ChoreHistory({ chore, person, title, onClose }: {
  chore?: string;
  person?: string;
  title: string;
  onClose?: () => void;
}) {
  const [lines, setLines] = useState<HistoryLine[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    choresApi.history({ chore, person })
      .then((body) => { if (live) setLines(body.entries); })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [chore, person]);
  const show = chore ? 'person' : 'chore';
  return (
    <div className="flex flex-col gap-2xs" role="group" aria-label={title}>
      <strong className="text-sm" dir="auto">{title}</strong>
      {failed && <p className="hda-field__hint">{t('admin.chores.history.failed')}</p>}
      {!failed && lines === null && <p className="hda-field__hint">{t('admin.chores.history.loading')}</p>}
      {lines !== null && lines.length === 0 && <p className="hda-field__hint">{t('admin.chores.history.empty')}</p>}
      {lines !== null && lines.length > 0 && (
        <ul className="m-0 grid list-none gap-2xs p-0 text-sm">
          {lines.map((line) => <li key={line.id} dir="auto">{historyWords(line, show)}</li>)}
        </ul>
      )}
      {onClose && <div><Button size="tiny" onClick={onClose}>{t('admin.chores.history.close')}</Button></div>}
    </div>
  );
}

/** People → a person's row: "Chores done", opened on demand. */
export function PersonChoreHistory({ id, name }: { id: string; name: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-col gap-sm">
      <div className="flex flex-wrap items-center gap-sm text-xs">
        <Button size="tiny" aria-expanded={open} onClick={() => setOpen((now) => !now)}>{t('admin.chores.history.open')}</Button>
      </div>
      {open && <ChoreHistory person={id} title={t('admin.chores.history.person', { name: isolate(name) })} />}
    </div>
  );
}
