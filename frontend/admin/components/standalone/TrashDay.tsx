/**
 * Household → Countdowns → Trash day (#157): the weekday the trash goes out,
 * with recycling every week or every other week (backend standalone/trash.py).
 * The screens say it from the evening before and on the day. Off until a
 * weekday is picked; picking one turns the `trash_day` feature on.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { TrashDayInput } from '../../api/standalone';
import { formatLocale, t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { Section } from '../Shell';
import { Button, Field, Input, Select } from '../ui/ad';
import { useStandalone } from './Sources';

const BLANK: TrashDayInput = { weekday: null, recycling: 'never', recycling_starts: null, evening_from: '17:00', holidays: [] };

/** Monday 0 to Sunday 6, named in the admin's language (5 January 2026 is a Monday). */
function weekdayName(day: number): string {
  return new Date(2026, 0, 5 + day).toLocaleDateString(formatLocale(), { weekday: 'long' });
}

/** "Monday, December 14" from YYYY-MM-DD, in the browser's own time zone. */
function dayWords(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' });
}

export function TrashDay() {
  const [state, setState] = useStandalone();
  const [draft, setDraft] = useState<TrashDayInput>(BLANK);
  const [holiday, setHoliday] = useState('');
  const { status, run } = useAction();
  const saved = state?.trash;
  useEffect(() => {
    if (saved) {
      setDraft({ weekday: saved.weekday, recycling: saved.recycling, recycling_starts: saved.recycling_starts, evening_from: saved.evening_from, holidays: saved.holidays ?? [] });
    }
  }, [saved?.weekday, saved?.recycling, saved?.recycling_starts, saved?.evening_from, (saved?.holidays ?? []).join(',')]);
  if (!state) return null;

  const on = draft.weekday !== null;
  const holidays = draft.holidays ?? [];
  const addHoliday = () => {
    if (!holiday || holidays.includes(holiday)) return;
    setDraft({ ...draft, holidays: [...holidays, holiday].sort() });
    setHoliday('');
  };
  const needsWeek = on && draft.recycling === 'alternate' && !draft.recycling_starts;
  const save = () => run(t('admin.solo.saving'), async () => {
    setState(await api.setTrashDay(on ? draft : { ...BLANK, evening_from: draft.evening_from }));
    return on ? t('admin.solo.trash.saved', { day: weekdayName(draft.weekday!) }) : t('admin.solo.trash.off');
  });

  return (
    <Section id="trash-day" title={t('admin.solo.trash.title')} hint={t('admin.solo.trash.hint')}>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.trash.weekday')}>
          <Select value={draft.weekday === null ? '' : String(draft.weekday)}
            onChange={(event) => setDraft({ ...draft, weekday: event.target.value === '' ? null : Number(event.target.value) })}>
            <option value="">{t('admin.solo.trash.none')}</option>
            {[0, 1, 2, 3, 4, 5, 6].map((day) => <option key={day} value={day}>{weekdayName(day)}</option>)}
          </Select>
        </Field>
        {on && (
          <Field label={t('admin.solo.trash.recycling')}>
            <Select value={draft.recycling}
              onChange={(event) => setDraft({ ...draft, recycling: event.target.value as TrashDayInput['recycling'] })}>
              <option value="never">{t('admin.solo.trash.recycling.never')}</option>
              <option value="every">{t('admin.solo.trash.recycling.every')}</option>
              <option value="alternate">{t('admin.solo.trash.recycling.alternate')}</option>
            </Select>
          </Field>
        )}
        {on && draft.recycling === 'alternate' && (
          <Field label={t('admin.solo.trash.starts')} hint={t('admin.solo.trash.starts.hint')}
            error={needsWeek ? t('admin.solo.trash.starts.missing') : undefined}>
            <Input type="date" value={draft.recycling_starts ?? ''}
              onChange={(event) => setDraft({ ...draft, recycling_starts: event.target.value || null })} />
          </Field>
        )}
        {on && (
          <Field label={t('admin.solo.trash.evening')}>
            <Input type="time" value={draft.evening_from}
              onChange={(event) => setDraft({ ...draft, evening_from: event.target.value || '17:00' })} />
          </Field>
        )}
      </div>
      {on && (
        <Field label={t('admin.solo.trash.holidays')} hint={t('admin.solo.trash.holidays.hint')} as="div">
          {holidays.length === 0 ? <p className="hda-hint">{t('admin.solo.trash.holidays.none')}</p> : (
            <ul className="m-0 grid list-none gap-2xs p-0">
              {holidays.map((day) => (
                <li key={day} className="flex flex-wrap items-center gap-sm">
                  <span dir="auto">{dayWords(day)}</span>
                  <Button size="tiny" aria-label={t('admin.solo.trash.holidays.remove', { day: dayWords(day) })}
                    onClick={() => setDraft({ ...draft, holidays: holidays.filter((one) => one !== day) })}>
                    {t('admin.solo.trash.holidays.removeShort')}
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-end gap-sm">
            <Field label={t('admin.solo.trash.holidays.day')}>
              <Input type="date" value={holiday} onChange={(event) => setHoliday(event.target.value)} />
            </Field>
            <Button disabled={!holiday} onClick={addHoliday}>{t('admin.solo.trash.holidays.add')}</Button>
          </div>
        </Field>
      )}
      {saved?.next && (
        <p className="hda-hint" dir="auto">
          {t('admin.solo.trash.next', { day: dayWords(saved.next), recycling: saved.next_recycling ? 'yes' : 'no' })}
          {saved.next_moved ? ` ${t('admin.solo.trash.next.moved')}` : ''}
        </p>
      )}
      <div className="hda-actions">
        <Button variant="primary" disabled={needsWeek} onClick={save}>{t('admin.solo.trash.save')}</Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
