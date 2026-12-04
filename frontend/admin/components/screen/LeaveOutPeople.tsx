/**
 * "Leave these people out" for a Frame or a screensaver (#83, backend
 * pictures/library.py `leave_out`): the Immich people whose photos and
 * clips never show there. The people come from Immich's named people (the
 * same list Pictures offers for an album of one person); the ones left out
 * are listed checked, and unchecking one lets their photos back.
 */

import { useEffect, useState } from 'react';

import { tvHub, type ImmichPerson } from '../../tvhub';
import { t } from '../../../src/core/i18n.js';
import { Check, Field, Select } from '../ui/ad';

/** As many as the server keeps (models/frame.py, models/screensaver.py). */
export const LEAVE_OUT_MOST = 32;

export function LeaveOutPeople({ value, onChange, label, hint }: {
  value: string[];
  onChange: (ids: string[]) => void;
  label: string;
  hint: string;
}) {
  const [people, setPeople] = useState<ImmichPerson[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    tvHub.immichPeople()
      .then((list) => { if (live) setPeople(Array.isArray(list) ? list : []); })
      .catch((cause: Error) => {
        if (!live) return;
        setPeople([]);
        setFailure(t('admin.leaveOut.failed', { error: cause.message }));
      });
    return () => { live = false; };
  }, []);

  const nameOf = (id: string) => people?.find((person) => person.id === id)?.name ?? t('admin.leaveOut.unknown');
  const choosable = (people ?? []).filter((person) => !value.includes(person.id));
  const full = value.length >= LEAVE_OUT_MOST;
  const note = people !== null && !people.length && !failure ? t('admin.leaveOut.noPeople') : hint;

  return (
    <Field label={label} hint={note} error={failure ?? undefined} as="div">
      <div className="hda-row hda-wrap">
        {value.length ? value.map((id) => (
          <Check key={id} label={nameOf(id)} checked onChange={() => onChange(value.filter((other) => other !== id))} />
        )) : <span className="hda-dim">{t('admin.leaveOut.none')}</span>}
      </div>
      {choosable.length && !full ? (
        <Select
          aria-label={t('admin.leaveOut.add')}
          value=""
          onChange={(event) => { if (event.target.value) onChange([...value, event.target.value]); }}
        >
          <option value="">{t('admin.leaveOut.add')}</option>
          {choosable.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
        </Select>
      ) : null}
    </Field>
  );
}
