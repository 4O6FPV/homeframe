/**
 * Each person's commutes, in the morning brief's settings (backend
 * models/person.py `Commute`): the places they go, each with its own drive
 * time. Their brief shows every one compactly ("Office 14 min · Downtown 19
 * min") and puts first the one today's calendar names, by the place's name or
 * one of its words in an event's place or title.
 *
 * Commutes belong to the person, not to one brief, so they save on their own
 * (Save commutes), apart from the brief's form.
 */

import { useState } from 'react';
import { Plus, X } from 'lucide-react';

import { api } from '../../api';
import type { ApiError, Commute, PersonInfo } from '../../api';
import { Button, Field, FieldGroup, Input, SavedTick, Status, useSavedTick } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

const ENTITY = /^[a-z0-9_]+\.[a-z0-9_]+$/;
const MAX = 6;

type Row = { name: string; sensor: string; keywords: string };

const toRows = (commutes: Commute[] | undefined): Row[] =>
  (commutes ?? []).map((c) => ({ name: c.name, sensor: c.sensor, keywords: c.keywords.join(', ') }));

const toCommutes = (rows: Row[]): Commute[] => rows
  .filter((row) => row.name.trim() || row.sensor.trim())
  .map((row) => ({
    name: row.name.trim(),
    sensor: row.sensor.trim(),
    keywords: row.keywords.split(',').map((word) => word.trim()).filter(Boolean),
  }));

function PersonCommutes({ person, onSaved }: { person: PersonInfo; onSaved: (person: PersonInfo) => void }) {
  const [rows, setRows] = useState<Row[]>(() => toRows(person.brief?.commutes));
  const [status, setStatus] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);
  const [tick, saved] = useSavedTick();
  const commutes = toCommutes(rows);
  const dirty = JSON.stringify(commutes) !== JSON.stringify(person.brief?.commutes ?? []);
  const wrong = commutes.some((c) => !c.name || !ENTITY.test(c.sensor));
  const set = (index: number, patch: Partial<Row>) => setRows((all) => all.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  async function save() {
    setStatus(null);
    try {
      const brief = { travel_time: null, sleep_duration: null, everywhere: false, ...person.brief, commutes };
      const after = await api.updatePerson(person.id, { brief, entity_id: person.entity_id }, person.revision);
      onSaved(after);
      setRows(toRows(after.brief?.commutes));
      saved();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="hda-brief__commutes" aria-label={t('admin.brief.commutes.for', { name: person.name })}>
      <h3 className="hda-h3">{person.name}</h3>
      {rows.length === 0 ? <p className="hda-dim hda-small">{t('admin.brief.commutes.none')}</p> : null}
      {rows.map((row, index) => (
        <div key={index} className="flex flex-wrap items-end gap-sm">
          <Field label={t('admin.brief.commutes.place')} className="max-w-48">
            <Input size="sm" value={row.name} maxLength={40} placeholder={t('admin.brief.commutes.placeExample')} onChange={(event) => set(index, { name: event.target.value })} />
          </Field>
          <Field label={t('admin.brief.commutes.sensor')} className="max-w-64">
            <Input mono size="sm" value={row.sensor} placeholder="sensor.office_travel_time" onChange={(event) => set(index, { sensor: event.target.value.trim() })} />
          </Field>
          <Field label={t('admin.brief.commutes.words')} className="max-w-64">
            <Input size="sm" value={row.keywords} placeholder={t('admin.brief.commutes.wordsExample')} onChange={(event) => set(index, { keywords: event.target.value })} />
          </Field>
          <Button
            size="sm"
            variant="quiet"
            icon
            aria-label={t('admin.brief.commutes.remove', { place: row.name || String(index + 1) })}
            onClick={() => setRows((all) => all.filter((_, i) => i !== index))}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
      ))}
      <div className="hda-row items-center gap-sm">
        <Button size="sm" variant="quiet" disabled={rows.length >= MAX} onClick={() => setRows((all) => [...all, { name: '', sensor: '', keywords: '' }])}>
          <Plus aria-hidden="true" />{t('admin.brief.commutes.add')}
        </Button>
        <Button size="sm" disabled={!dirty || wrong} onClick={() => void save()}>{t('admin.brief.commutes.save')}</Button>
        <SavedTick show={tick && !dirty} />
        {dirty && wrong ? <span className="hda-field__hint text-alert">{t('admin.brief.commutes.wrong')}</span> : null}
        <Status status={status} />
      </div>
    </div>
  );
}

/** The commutes of the people a brief is for. */
export function BriefCommutes({ people, onPersonSaved }: { people: PersonInfo[]; onPersonSaved: (person: PersonInfo) => void }) {
  const theirs = people.filter((p) => p.entity_id.startsWith('person.'));
  if (!theirs.length) return null;
  return (
    <FieldGroup legend={t('admin.brief.commutes.legend')} hint={t('admin.brief.commutes.hint')}>
      {theirs.map((person) => <PersonCommutes key={`${person.id}-${person.revision ?? 0}`} person={person} onSaved={onPersonSaved} />)}
    </FieldGroup>
  );
}
