/**
 * People → Add someone: a household member kept by Homeframe, with no Home
 * Assistant person (backend api/people.py `add_person`). Their photo, calendars
 * and chores then work like anyone's; only home or away needs Home Assistant.
 */

import { useState } from 'react';

import { api, type PersonInfo } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { Button, Check, Field, Input } from '../ui/ad';

export function AddPerson({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('');
  const [kid, setKid] = useState(false);
  const { status, run } = useAction();
  const add = () => run(t('admin.solo.saving'), async () => {
    await api.addPerson({ name: name.trim(), kid });
    setName('');
    setKid(false);
    onAdded();
    return t('admin.solo.people.added', { name: name.trim() });
  });
  return (
    <div className="hda-solo-add" aria-label={t('admin.solo.people.add')}>
      <p className="hda-hint m-0">{t('admin.solo.people.hint')}</p>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.people.name')}>
          <Input value={name} maxLength={64} onChange={(event) => setName(event.target.value)} />
        </Field>
      </div>
      <Check label={t('admin.solo.people.kid')} checked={kid} onChange={(event) => setKid(event.target.checked)} />
      <div className="hda-actions">
        <Button disabled={!name.trim()} onClick={add}>{t('admin.solo.people.add')}</Button>
      </div>
      <StatusLine status={status} />
    </div>
  );
}

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/**
 * Their colour on the screens (their calendar's events, their chores): a
 * colour picker, saved when it closes. Their avatar is their photo, uploaded
 * and framed on the same row.
 */
export function PersonColour({ person, onSaved, onStatus }: {
  person: PersonInfo; onSaved: (next: PersonInfo) => void; onStatus: (status: Feedback) => void;
}) {
  const save = async (colour: string) => {
    if (colour.toLowerCase() === (person.colour ?? '').toLowerCase()) return;
    try {
      const saved = await api.updatePerson(
        person.id, { colour, ...(person.in_ha ? { entity_id: person.entity_id } : {}) }, person.revision);
      onSaved(saved);
      onStatus({ tone: 'ok', message: t('admin.solo.people.coloured', { name: person.name }) });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as Error).message });
    }
  };
  return (
    <label className="flex items-center gap-2xs">
      <span>{t('admin.solo.people.colour')}</span>
      <input
        type="color"
        className="h-11 w-12 cursor-pointer rounded border border-rule bg-transparent p-0"
        defaultValue={person.colour ?? '#4f8ef7'}
        aria-label={t('admin.solo.people.colourOf', { name: person.name })}
        onBlur={(event) => void save(event.target.value)}
      />
    </label>
  );
}
