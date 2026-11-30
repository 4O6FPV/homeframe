/**
 * One person's morning brief (backend brief/): the travel-time sensor that
 * says when to leave for their first event with a place, the sleep sensor
 * that says how they slept, and who may see it. Both sensors are optional;
 * unset, the brief leaves that line out. A brief shows on the screens in the
 * room they are in, on a screen that recognises them and on their own phone;
 * "every screen" lets it show house-wide.
 */

import { useState } from 'react';

import { api } from '../api';
import type { ApiError, PersonBrief as Brief, PersonInfo } from '../api';
import { Check, Field, Input, SavedTick, useSavedTick } from './ui/ad';
import { showUndo } from './ui/UndoToast';
import { isolate } from '../../src/core/format.js';

type Status = { tone: 'ok' | 'error'; message: string };

const ENTITY = /^[a-z0-9_]+\.[a-z0-9_]+$/;
const EMPTY: Brief = { travel_time: null, sleep_duration: null, everywhere: false };

export function PersonBrief({
  person,
  onSaved,
  onStatus,
}: {
  person: PersonInfo;
  onSaved: (person: PersonInfo) => void;
  onStatus: (status: Status) => void;
}) {
  const brief = person.brief ?? EMPTY;
  const [travel, setTravel] = useState(brief.travel_time ?? '');
  const [sleep, setSleep] = useState(brief.sleep_duration ?? '');
  const travelOk = travel === '' || ENTITY.test(travel);
  const sleepOk = sleep === '' || ENTITY.test(sleep);

  const [tick, saved] = useSavedTick();

  async function save(patch: Partial<Brief>, message: string) {
    const before = brief;
    try {
      const after = await api.updatePerson(person.id, { brief: { ...brief, ...patch }, entity_id: person.entity_id });
      onSaved(after);
      saved();
      // The save model's autosave row (§9.3): a tick here, Undo for 10 s.
      showUndo(message, async () => {
        // Only this field goes back, and only over this save (not over an
        // edit somebody made since).
        const field = Object.keys(patch)[0] as keyof Brief;
        const back = await api.updatePerson(
          person.id, { brief: { ...(after.brief ?? brief), [field]: before[field] }, entity_id: person.entity_id }, after.revision,
        );
        setTravel(before.travel_time ?? '');
        setSleep(before.sleep_duration ?? '');
        onSaved(back);
      });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="flex flex-wrap items-end gap-sm" aria-label={`Morning brief for ${isolate(person.name)}`}>
      <Field label="Travel time sensor" className="max-w-64">
        <Input
          mono
          size="sm"
          value={travel}
          placeholder="none: no leave-by"
          onChange={(event) => setTravel(event.target.value.trim())}
          onBlur={() => {
            if (!travelOk || travel === (brief.travel_time ?? '')) return;
            void save({ travel_time: travel || null },
              travel ? `${isolate(person.name)}'s brief says when to leave, from ${travel}.` : `${isolate(person.name)}'s brief has no leave-by.`);
          }}
        />
      </Field>
      <Field label="Sleep duration sensor" className="max-w-64">
        <Input
          mono
          size="sm"
          value={sleep}
          placeholder="none: not said"
          onChange={(event) => setSleep(event.target.value.trim())}
          onBlur={() => {
            if (!sleepOk || sleep === (brief.sleep_duration ?? '')) return;
            void save({ sleep_duration: sleep || null },
              sleep ? `${isolate(person.name)}'s brief says how they slept, from ${sleep}.` : `${isolate(person.name)}'s brief leaves sleep out.`);
          }}
        />
      </Field>
      <Check
        label="Their brief on every screen"
        checked={brief.everywhere}
        onChange={(event) => void save({ everywhere: event.target.checked },
          event.target.checked ? `${isolate(person.name)}'s brief may show on every screen.`
            : `${isolate(person.name)}'s brief shows only where they are and on their phone.`)}
      />
      <SavedTick show={tick} />
      {(!travelOk || !sleepOk) && <span className="hda-field__hint text-alert">An entity id, like sensor.name</span>}
    </div>
  );
}
