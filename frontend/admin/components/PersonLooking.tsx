/**
 * Who's looking, for one person (backend rules/looking.py): the name Frigate's
 * face library knows them by, and their own calendars for the greeting a
 * screen gives them and their morning brief (backend brief/). Both save as you
 * leave the field; empty is the default (their Home Assistant name, and the
 * screen's house calendars).
 */

import { useState } from 'react';

import { api } from '../api';
import type { ApiError, PersonInfo } from '../api';
import { Field, Input, SavedTick, useSavedTick } from './ui/ad';
import { showUndo } from './ui/UndoToast';
import { isolate } from '../../src/core/format.js';

type Status = { tone: 'ok' | 'error'; message: string };

const CALENDAR = /^calendar\.[a-z0-9_]+$/;

/** "calendar.a, calendar.b" → ["calendar.a", "calendar.b"]. */
function calendarList(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).map((part) => part.trim()).filter(Boolean))];
}

export function PersonLooking({
  person,
  onSaved,
  onStatus,
}: {
  person: PersonInfo;
  onSaved: (person: PersonInfo) => void;
  onStatus: (status: Status) => void;
}) {
  const [face, setFace] = useState(person.frigate_face ?? '');
  const saved = person.calendars ?? (person.calendar ? [person.calendar] : []);
  const [calendars, setCalendars] = useState(saved.join(', '));
  const list = calendarList(calendars);
  const calendarsOk = list.every((id) => CALENDAR.test(id));

  const [tick, ticked] = useSavedTick();

  async function save(patch: { frigate_face?: string; calendars?: string[] }, message: string) {
    const before = { frigate_face: person.frigate_face ?? '', calendars: saved };
    try {
      const after = await api.updatePerson(person.id, { ...patch, entity_id: person.entity_id }, person.revision);
      onSaved(after);
      ticked();
      // The save model's autosave row (§9.3): a tick here, Undo for 10 s.
      showUndo(message, async () => {
        const back = await api.updatePerson(person.id, { ...before, entity_id: person.entity_id }, after.revision);
        setFace(before.frigate_face);
        setCalendars(before.calendars.join(', '));
        onSaved(back);
      });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="flex flex-wrap items-end gap-sm" aria-label={`Who's looking for ${isolate(person.name)}`}>
      <Field label="Face name in Frigate" className="max-w-56">
        <Input
          size="sm"
          value={face}
          placeholder={person.frigate_face_default ?? ''}
          onChange={(event) => setFace(event.target.value)}
          onBlur={() => {
            if (face.trim() === (person.frigate_face ?? '')) return;
            void save({ frigate_face: face.trim() },
              face.trim() ? `Frigate's “${isolate(face.trim())}” is ${isolate(person.name)}.`
                : `${isolate(person.name)} is matched as “${person.frigate_face_default ?? ''}”.`);
          }}
        />
      </Field>
      <Field label="Their calendars" className="max-w-80">
        <Input
          mono
          size="sm"
          value={calendars}
          placeholder="the screen's calendars"
          onChange={(event) => setCalendars(event.target.value)}
          onBlur={() => {
            if (!calendarsOk || list.join(',') === saved.join(',')) return;
            void save({ calendars: list },
              list.length ? `${isolate(person.name)}'s greeting and morning brief read ${list.join(', ')}.`
                : `${isolate(person.name)}'s greeting reads the screen's calendars.`);
          }}
        />
      </Field>
      <SavedTick show={tick} />
      {!calendarsOk && <span className="hda-field__hint text-alert">calendar.* entities, separated by commas</span>}
    </div>
  );
}
