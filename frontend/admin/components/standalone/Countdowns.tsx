/**
 * Household → Countdowns: birthdays, trips and big days, counted down on the
 * screens (backend standalone/countdowns.py). With or without Home Assistant.
 */

import { useState } from 'react';

import { api } from '../../api';
import type { CountdownInput, CountdownItem } from '../../api/standalone';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { Section } from '../Shell';
import { Button, Check, Empty, Field, Input } from '../ui/ad';
import { useStandalone } from './Sources';

const BLANK: CountdownInput = { title: '', date: '', yearly: false, show_days: 30, emoji: '', person: '' };

export function Countdowns() {
  const [state, setState] = useStandalone();
  const [draft, setDraft] = useState<CountdownInput>(BLANK);
  const { status, run } = useAction();
  if (!state) return null;

  const add = () => run(t('admin.solo.saving'), async () => {
    setState(await api.addCountdown(draft));
    setDraft(BLANK);
    return t('admin.solo.countdowns.added', { title: draft.title });
  });
  const remove = (item: CountdownItem) => run(t('admin.solo.saving'), async () => {
    setState(await api.removeCountdown(item.id));
    return t('admin.solo.countdowns.removed', { title: item.title });
  });

  return (
    <Section id="countdowns" title={t('admin.solo.countdowns.title')} hint={t('admin.solo.countdowns.hint')}>
      {state.countdowns.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.countdowns.title')}>
          {state.countdowns.map((item) => (
            <li key={item.id} className="hda-list__row">
              <span>
                {item.emoji ? `${item.emoji} ` : ''}<strong>{item.title}</strong>{' '}
                <span className="hda-hint">
                  {item.yearly ? t('admin.solo.countdowns.everyYear', { date: item.date.slice(5) }) : item.date}
                </span>
              </span>
              <Button size="sm" variant="quiet" onClick={() => remove(item)}>{t('admin.solo.countdowns.remove')}</Button>
            </li>
          ))}
        </ul>
      ) : <Empty nothingToDo>{t('admin.solo.countdowns.empty')}</Empty>}
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.countdowns.what')}>
          <Input value={draft.title} maxLength={80} placeholder={t('admin.solo.countdowns.placeholder')}
            onChange={(event) => setDraft({ ...draft, title: event.target.value })} />
        </Field>
        <Field label={t('admin.solo.countdowns.date')}>
          <Input type="date" value={draft.date} onChange={(event) => setDraft({ ...draft, date: event.target.value })} />
        </Field>
        <Field label={t('admin.solo.countdowns.emoji')}>
          <Input value={draft.emoji} maxLength={8} onChange={(event) => setDraft({ ...draft, emoji: event.target.value })} />
        </Field>
        <Field label={t('admin.solo.countdowns.showFrom')}>
          <Input type="number" min={1} max={366} value={draft.show_days}
            onChange={(event) => setDraft({ ...draft, show_days: Math.max(1, Math.min(366, Number(event.target.value) || 30)) })} />
        </Field>
      </div>
      <Check label={t('admin.solo.countdowns.yearly')} checked={draft.yearly}
        onChange={(event) => setDraft({ ...draft, yearly: event.target.checked })} />
      <div className="hda-actions">
        <Button variant="primary" disabled={!draft.title.trim() || !draft.date} onClick={add}>
          {t('admin.solo.countdowns.add')}
        </Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
