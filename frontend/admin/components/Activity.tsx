/**
 * Settings → Activity (ADMIN-UX-PLAN §9.3): what changed lately, in plain
 * sentences, newest first. A deleted screen, room, rule or board can be put
 * back from here until it expires (7 days; boards 30). It reads again when the
 * admin's event stream says there is something new (hooks/useAdminEvents).
 */

import { useCallback, useEffect, useState } from 'react';

import { api } from '../api';
import type { ActivityItem, ApiError } from '../api';
import { ACTIVITY_EVENT } from '../hooks/useAdminEvents';
import { Button, Empty, Status } from './ui/ad';
import { RESTORED_EVENT, showUndo } from './ui/UndoToast';
import { formatLocale } from '../../src/core/i18n.js';

function when(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(formatLocale(), { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function until(at: string): string {
  const end = new Date(at);
  const days = Math.floor((end.getTime() - Date.now()) / 86_400_000);
  if (days < 1) return `Can be put back until ${end.toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' })}.`;
  return days === 1 ? 'Can be put back for 1 more day.' : `Can be put back for ${days} more days.`;
}

export function Activity() {
  const [items, setItems] = useState<ActivityItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems((await api.activity()).items);
      setError(null);
    } catch (cause) {
      setError((cause as ApiError).message);
    }
  }, []);

  useEffect(() => {
    void load();
    const again = () => void load();
    window.addEventListener(ACTIVITY_EVENT, again);
    window.addEventListener(RESTORED_EVENT, again);
    return () => {
      window.removeEventListener(ACTIVITY_EVENT, again);
      window.removeEventListener(RESTORED_EVENT, again);
    };
  }, [load]);

  async function putBack(item: ActivityItem) {
    if (!item.undo) return;
    setBusy(item.id);
    try {
      const { sentence } = await api.restoreDeleted(item.undo.restore);
      showUndo(sentence, null);
      window.dispatchEvent(new Event(RESTORED_EVENT));
    } catch (cause) {
      setError((cause as ApiError).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="hda-section" aria-labelledby="activity-title">
      <h2 className="hda-h2" id="activity-title">Activity</h2>
      <p className="hda-section__hint">What changed lately. Something deleted can be put back for a while: screens, rooms and rules for 7 days, boards for 30.</p>
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {items === null && !error ? <Status status={{ tone: 'busy', message: 'Reading what changed…' }} /> : null}
      {items && items.length === 0 ? <Empty nothingToDo>Nothing has changed yet.</Empty> : null}
      {items && items.length ? (
        <ol className="hda-activity">
          {items.map((item) => (
            <li key={`${item.at}-${item.sentence}`} className="hda-activity__item">
              <time dateTime={item.at}>{when(item.at)}</time>
              <span className="hda-activity__sentence">
                {item.sentence}
                {item.undo ? <span className="hda-dim hda-small"> {until(item.undo.until)}</span> : null}
              </span>
              {item.undo ? (
                <Button size="sm" onClick={() => void putBack(item)} state={busy === item.id ? 'loading' : 'idle'}>Put it back</Button>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
