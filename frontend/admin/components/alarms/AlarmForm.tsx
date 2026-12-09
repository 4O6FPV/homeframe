/**
 * The Alarms page's form (Alarms.tsx): one alarm, every field the screens'
 * own sheet has — when, which days, who it is for, where it rings, how it
 * snoozes and sounds, and the wake routine (lights that rise before it,
 * blinds that open at it). Opens under the table and saves on purpose.
 * What most alarms leave alone (sounds taking turns, snooze, speakers, the
 * wake routine) sits under More, open when the alarm uses any of it.
 */

import { useState } from 'react';

import type { Alarm, AlarmDefaults, AlarmFields, SoundInfo } from '../../api/alarms';
import { Button, Check, EmptyState, Field, FIELD_FLOW, Input, RowForm, Select } from '../ui/ad';
import { bounded, RiseSelect, SoundSelect, SpeakerList, TakeTurns, VolumeSlider, WakeFields } from './fields';
import { formatLocale } from '../../../src/core/i18n.js';

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/** "Once", "Every day", "Weekdays", "Weekends", "Mon, Wed, Fri". */
export function daysWords(days: number[]): string {
  const sorted = [...days].sort((a, b) => a - b);
  const key = sorted.join(',');
  if (!sorted.length) return 'Once';
  if (sorted.length === 7) return 'Every day';
  if (key === '0,1,2,3,4') return 'Weekdays';
  if (key === '5,6') return 'Weekends';
  return sorted.map((d) => DAY_NAMES[d]).join(', ');
}

/** "6:30 AM" from "06:30", in the admin's own clock. */
export function timeWords(time: string): string {
  const [h, m] = time.split(':').map(Number);
  if (h === undefined || m === undefined || Number.isNaN(h) || Number.isNaN(m)) return time;
  return new Date(2000, 0, 1, h, m).toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' });
}

export interface Choice {
  id: string;
  name: string;
}

export const BLANK_ALARM: AlarmFields = {
  label: '',
  time: '07:00',
  days: [0, 1, 2, 3, 4],
  enabled: true,
  person: null,
  panels: [],
  snooze_minutes: 9,
  sound: 'gentle',
  sounds: [],
  rise_seconds: 60,
  volume: 80,
  speakers: [],
  skip_when_away: true,
  skip_next: false,
  wake: { lights: [], brightness: 80, lead_minutes: 0, covers: [] },
};

/** A new alarm in this form starts where one set on a screen does: from the defaults. */
export function newAlarm(defaults: AlarmDefaults | null, panels: Choice[]): AlarmFields {
  const base: AlarmFields = { ...BLANK_ALARM, panels: panels.length === 1 ? [panels[0]!.id] : [] };
  if (!defaults) return base;
  return {
    ...base,
    sound: defaults.sound,
    sounds: [...defaults.sounds],
    rise_seconds: defaults.rise_seconds,
    volume: defaults.volume,
    snooze_minutes: defaults.snooze_minutes,
    skip_when_away: defaults.skip_when_away,
    speakers: [...defaults.speakers],
    wake: { ...BLANK_ALARM.wake, ...defaults.wake },
  };
}

export function AlarmForm({ initial, isNew, panels, people, sounds, saving, onSave, onCancel }: {
  initial: AlarmFields;
  isNew: boolean;
  panels: Choice[];
  people: Choice[];
  /** The sound library; empty while it loads (the alarm's own sound is still offered). */
  sounds: SoundInfo[];
  saving: boolean;
  onSave: (fields: AlarmFields) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<AlarmFields>(initial);
  // Open when the alarm already uses something in there, so nothing it does is hidden.
  const [moreOpen] = useState(() => initial.sounds.length > 0 || initial.speakers.length > 0
    || initial.wake.lights.length > 0 || initial.wake.covers.length > 0 || Boolean(initial.wake.screen));
  const set = (patch: Partial<AlarmFields>) => setDraft((current) => ({ ...current, ...patch }));
  const setWake = (patch: Partial<AlarmFields['wake']>) => setDraft((current) => ({ ...current, wake: { ...current.wake, ...patch } }));
  const toggle = <T,>(list: T[], item: T) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  const timeOk = /^([01]\d|2[0-3]):[0-5]\d$/.test(draft.time);
  const ok = timeOk && draft.panels.length > 0;
  // A panel the alarm names that the list no longer has (removed since): kept, and shown, so a save does not drop it silently.
  const panelChoices = [...panels, ...draft.panels.filter((id) => !panels.some((p) => p.id === id)).map((id) => ({ id, name: id }))];

  return (
    <RowForm title={isNew ? 'A new alarm' : `Alarm · ${timeWords(initial.time)}${initial.label ? ` ${initial.label}` : ''}`}
      hint="When it rings, on which screens, what it sounds like and what the room does to wake you.">
      <div className={FIELD_FLOW}>
        <Field label="Time" error={timeOk ? undefined : 'A time of day, like 06:30'}>
          <Input type="time" value={draft.time} required onChange={(e) => set({ time: e.target.value })} />
        </Field>
        <Field label="Label" hint="Optional: “Work”, “Gym”.">
          <Input value={draft.label} maxLength={60} placeholder="Work" onChange={(e) => set({ label: e.target.value })} />
        </Field>
        <Field label="For">
          <Select value={draft.person ?? ''} onChange={(e) => set({ person: e.target.value || null })}>
            <option value="">Nobody in particular</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            {draft.person && !people.some((p) => p.id === draft.person) ? <option value={draft.person}>{draft.person}</option> : null}
          </Select>
        </Field>
      </div>
      <Field as="div" label="Repeats on" hint="None ticked: it rings once, then switches itself off.">
        <div className="flex flex-wrap gap-sm">
          {DAY_NAMES.map((name, day) => (
            <Check key={name} label={name} checked={draft.days.includes(day)}
              onChange={() => set({ days: toggle(draft.days, day).sort((a, b) => a - b) })} />
          ))}
        </div>
      </Field>
      <Field as="div" label="Rings on" error={draft.panels.length ? undefined : 'Pick at least one screen'}>
        <div className="flex flex-wrap gap-sm">
          {panelChoices.length === 0 ? <EmptyState
              title="No screens yet"
              action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a screen</a>}
            >
              An alarm rings on a screen, so add one first.
            </EmptyState> : panelChoices.map((p) => (
            <Check key={p.id} label={p.name} checked={draft.panels.includes(p.id)} onChange={() => set({ panels: toggle(draft.panels, p.id) })} />
          ))}
        </div>
      </Field>
      <div className={FIELD_FLOW}>
        <SoundSelect library={sounds} value={draft.sound} onChange={(sound) => set({ sound })}
          hint={draft.sounds.length ? 'Taking turns with others (under More).' : undefined} />
        <RiseSelect value={draft.rise_seconds} onChange={(rise_seconds) => set({ rise_seconds })} />
        <VolumeSlider value={draft.volume} onChange={(volume) => set({ volume })} />
      </div>
      <div className="flex flex-wrap gap-md">
        <Check label="On" checked={draft.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        <Check label={draft.person ? 'Skip when they are away' : 'Skip when everybody is away'} checked={draft.skip_when_away}
          onChange={(e) => set({ skip_when_away: e.target.checked })} />
        <Check label="Skip the next one only" checked={draft.skip_next} onChange={(e) => set({ skip_next: e.target.checked })} />
      </div>
      <details open={moreOpen}>
        <summary className="cursor-pointer font-medium">More: take turns, snooze, speakers, wake routine</summary>
        <div className="mt-md grid gap-lg">
          <TakeTurns library={sounds} value={draft.sounds} onChange={(ids) => set({ sounds: ids })} />
          <div className={FIELD_FLOW}>
            <Field label="Snooze (minutes)">
              <Input type="number" inputMode="numeric" min={1} max={30} value={draft.snooze_minutes}
                onChange={(e) => set({ snooze_minutes: bounded(e.target.value, 1, 30) })} />
            </Field>
          </div>
          <SpeakerList value={draft.speakers} onChange={(speakers) => set({ speakers })} />
          <WakeFields value={draft.wake} onChange={setWake} />
        </div>
      </details>
      <div className="flex flex-wrap gap-xs">
        <Button variant="primary" disabled={!ok || saving} state={saving ? 'loading' : 'idle'}
          onClick={() => onSave({ ...draft, label: draft.label.trim() })}>
          {saving ? 'Saving…' : isNew ? 'Add' : 'Save'}
        </Button>
        <Button variant="quiet" onClick={onCancel}>Cancel</Button>
      </div>
    </RowForm>
  );
}

/** The editable fields of an alarm, without its id. */
export function fieldsOf(alarm: Alarm): AlarmFields {
  const { id, ...fields } = alarm;
  void id;
  return { ...BLANK_ALARM, ...fields, wake: { ...BLANK_ALARM.wake, ...fields.wake } };
}
