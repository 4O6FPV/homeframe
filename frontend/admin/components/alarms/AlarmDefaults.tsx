/**
 * Alarms > Defaults: what every new alarm starts from, so a bedside screen
 * only asks for the time and the days (backend GET/PUT /api/alarms/defaults).
 * Any screen used as a bedside gets these: the sound (or several taking
 * turns), how slowly it gets louder and how loud it ends up, snooze, skipping
 * while away, the wake routine, speakers, and whose an alarm set on each
 * screen is. Saved on purpose, with a Status that says so.
 */

import { useEffect, useState } from 'react';

import type { AlarmDefaults as Defaults, SoundInfo } from '../../api/alarms';
import { Section } from '../Shell';
import { Button, Check, Empty, EmptyState, Field, FIELD_FLOW, FieldGroup, Input, Select, Status } from '../ui/ad';
import type { Choice } from './AlarmForm';
import { bounded, EntityList, RiseSelect, SoundSelect, SpeakerList, TakeTurns, VolumeSlider, WakeFields } from './fields';
import { isolate } from '../../../src/core/format.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

export function AlarmDefaults({ defaults, sounds, panels, people, onSave }: {
  /** As the server holds them; null while they load. */
  defaults: Defaults | null;
  sounds: SoundInfo[];
  panels: Choice[];
  people: Choice[];
  /** Saves and answers with what the server now holds. */
  onSave: (next: Defaults) => Promise<Defaults>;
}) {
  const [draft, setDraft] = useState<Defaults | null>(defaults);
  const [status, setStatus] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);

  // The first load (and a save) replaces the draft; nothing is being typed over then.
  useEffect(() => setDraft(defaults), [defaults]);

  if (!draft) {
    return <Section id="alarm-defaults" title="Defaults"><p className="hda-empty" data-nothing-to-do="">Loading…</p></Section>;
  }

  const set = (patch: Partial<Defaults>) => setDraft((current) => (current ? { ...current, ...patch } : current));
  const setWake = (patch: Partial<Defaults['wake']>) => setDraft((current) => (current ? { ...current, wake: { ...current.wake, ...patch } } : current));
  const setPerson = (panel: string, person: string) => {
    const next = { ...draft.person_by_panel };
    if (person) next[panel] = person;
    else delete next[panel];
    set({ person_by_panel: next });
  };
  const setSleepSpeaker = (panel: string, entity: string | undefined) => {
    const next = { ...(draft.sleep_speaker_by_panel ?? {}) };
    if (entity) next[panel] = entity;
    else delete next[panel];
    set({ sleep_speaker_by_panel: next });
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(defaults);
  // A screen the mapping names that the list no longer has: shown, so it can be cleared.
  const bedtime = { enabled: false, sound: 'rain-light', volume: 30, minutes: 60, ...draft.bedtime_sound };
  const setBedtime = (patch: Partial<typeof bedtime>) => set({ bedtime_sound: { ...bedtime, ...patch } });
  const sleepSounds = sounds.filter((s) => s.kind === 'sleep');
  const rows = [...panels, ...Object.keys(draft.person_by_panel).filter((id) => !panels.some((p) => p.id === id)).map((id) => ({ id, name: id }))];

  async function save() {
    if (!draft) return;
    setSaving(true);
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      await onSave(draft);
      setStatus({ tone: 'ok', message: 'Saved. New alarms set on a screen start from these.' });
    } catch (error) {
      setStatus({ tone: 'error', message: (error as Error).message });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Section id="alarm-defaults" title="Defaults"
      hint="What an alarm set on a bedside screen starts from: the screen only asks for the time and the days. Alarms already set keep their own.">
      <FieldGroup legend="Sound">
        <div className={FIELD_FLOW}>
          <SoundSelect library={sounds} value={draft.sound} onChange={(sound) => set({ sound })}
            hint={draft.sounds.length ? 'Used when none take turns.' : undefined} />
          <RiseSelect value={draft.rise_seconds} onChange={(rise_seconds) => set({ rise_seconds })} />
          <VolumeSlider value={draft.volume} onChange={(volume) => set({ volume })} />
        </div>
        <TakeTurns library={sounds} value={draft.sounds} onChange={(ids) => set({ sounds: ids })} />
      </FieldGroup>
      <FieldGroup legend="Snooze and away">
        <div className={FIELD_FLOW}>
          <Field label="Snooze (minutes)">
            <Input type="number" inputMode="numeric" min={1} max={30} value={draft.snooze_minutes}
              onChange={(e) => set({ snooze_minutes: bounded(e.target.value, 1, 30) })} />
          </Field>
        </div>
        <Check label="Skip while its person is away (everybody, for an alarm that is nobody's)" checked={draft.skip_when_away}
          onChange={(e) => set({ skip_when_away: e.target.checked })} />
      </FieldGroup>
      <WakeFields value={draft.wake} onChange={setWake} />
      <FieldGroup legend="Speakers">
        <SpeakerList value={draft.speakers} onChange={(speakers) => set({ speakers })} />
      </FieldGroup>
      <FieldGroup legend="Sleep sound at bedtime"
        hint="A tablet beside a bed starts this when its person gets into bed (what its night follows), once a night. Off unless ticked.">
        <Check label="Start a sleep sound when getting into bed" checked={bedtime.enabled}
          onChange={(e) => setBedtime({ enabled: e.target.checked })} />
        <div className={FIELD_FLOW}>
          <Field label="Bedtime sound">
            <Select aria-label="Bedtime sleep sound" value={bedtime.sound} disabled={!bedtime.enabled}
              onChange={(e) => setBedtime({ sound: e.target.value })}>
              {sleepSounds.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              {!sleepSounds.some((s) => s.id === bedtime.sound) ? <option value={bedtime.sound}>{bedtime.sound}</option> : null}
            </Select>
          </Field>
          <Field label="Bedtime volume (%)">
            <Input type="number" inputMode="numeric" min={1} max={100} value={bedtime.volume} disabled={!bedtime.enabled}
              onChange={(e) => setBedtime({ volume: bounded(e.target.value, 1, 100) })} />
          </Field>
          <Field label="Bedtime length (minutes, 0 = until the alarm)">
            <Input type="number" inputMode="numeric" min={0} max={720} value={bedtime.minutes} disabled={!bedtime.enabled}
              onChange={(e) => setBedtime({ minutes: bounded(e.target.value, 0, 720) })} />
          </Field>
        </div>
      </FieldGroup>
      <FieldGroup legend="Where sleep sounds play"
        hint="On the screen itself unless a speaker is named: then the speaker plays it and the screen stays quiet. For a screen with no speaker of its own, or a better one in the room.">
        {rows.length === 0 ? <EmptyState
            title="No screens yet"
            action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a screen</a>}
          >
            Alarms ring on screens, so each screen needs to be added before it can be set up here.
          </EmptyState> : (
          <div className={FIELD_FLOW}>
            {rows.map((panel) => {
              const speaker = draft.sleep_speaker_by_panel?.[panel.id];
              return (
                <EntityList key={panel.id} label={panel.name} hint={speaker ? 'Plays on this speaker.' : 'Plays on the screen.'}
                  domain="media_player" add="Play on a speaker" value={speaker ? [speaker] : []}
                  onChange={(next) => setSleepSpeaker(panel.id, next[next.length - 1])} />
              );
            })}
          </div>
        )}
      </FieldGroup>
      <FieldGroup legend="Whose alarms each screen sets"
        hint="An alarm set on this screen is this person's: skipped while they are away. Nobody: the alarm is nobody's in particular.">
        {rows.length === 0 ? <EmptyState
            title="No screens yet"
            action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a screen</a>}
          >
            Alarms ring on screens, so each screen needs to be added before it can be set up here.
          </EmptyState> : (
          <div className={FIELD_FLOW}>
            {rows.map((panel) => {
              const person = draft.person_by_panel[panel.id] ?? '';
              return (
                <Field key={panel.id} label={panel.name}>
                  <Select aria-label={`Whose alarms ${isolate(panel.name)} sets`} value={person} onChange={(e) => setPerson(panel.id, e.target.value)}>
                    <option value="">Nobody in particular</option>
                    {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    {person && !people.some((p) => p.id === person) ? <option value={person}>{person}</option> : null}
                  </Select>
                </Field>
              );
            })}
          </div>
        )}
      </FieldGroup>
      <div className="flex flex-wrap items-center gap-xs">
        <Button variant="primary" disabled={!dirty || saving} state={saving ? 'loading' : 'idle'} onClick={() => void save()}>
          {saving ? 'Saving…' : 'Save defaults'}
        </Button>
        <Button variant="quiet" disabled={!dirty || saving} onClick={() => { setDraft(defaults); setStatus(null); }}>Undo changes</Button>
      </div>
      <Status status={status} />
    </Section>
  );
}
