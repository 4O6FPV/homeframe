/**
 * The fields an alarm and the alarm defaults share (AlarmForm.tsx,
 * AlarmDefaults.tsx): what it sounds like — which sound, or several taken in
 * turn, how slowly it gets louder and how loud it ends up — the speakers that
 * ring it too, and the entity lists the wake routine picks lights and blinds
 * with. Each is a controlled control; the forms keep the draft.
 */

import { t } from '../../../src/core/i18n.js';
import type { AlarmWake, SoundInfo } from '../../api/alarms';
import { EntityPicker } from '../EntityPicker';
import { Check, ChipButton, Field, FIELD_FLOW, FieldGroup, Input, Select } from '../ui/ad';
import { PreviewButton } from './preview';

/** A whole number within bounds, from whatever was typed. */
export function bounded(text: string, min: number, max: number): number {
  const n = Math.round(Number(text));
  return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : min;
}

/** The rise times offered; any other the server holds is offered too, as itself. */
export const RISE_CHOICES = [0, 30, 60, 120, 300, 600, 900] as const;

/** "Off", "30 s", "1 min", "1 min 30 s", "15 min". */
export function riseWords(seconds: number): string {
  if (seconds <= 0) return 'Off';
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (!minutes) return `${rest} s`;
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
}

/** "32 s", "1:05", "—" for a length nobody measured. */
export function lengthWords(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return '—';
  const s = Math.round(seconds);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** The library's alarm sounds, then its sleep sounds. */
export function byKind(sounds: SoundInfo[]): { alarm: SoundInfo[]; sleep: SoundInfo[] } {
  return { alarm: sounds.filter((s) => s.kind === 'alarm'), sleep: sounds.filter((s) => s.kind === 'sleep') };
}

/** What a sound is called, or its id when the library does not have it (removed, or not loaded). */
export function soundName(sounds: SoundInfo[], id: string): string {
  return sounds.find((s) => s.id === id)?.name ?? id;
}

/** One sound from the library, grouped Alarm / Sleep, with a Play button beside it. */
export function SoundSelect({ library, value, onChange, label = 'Sound', hint }: {
  library: SoundInfo[]; value: string; onChange: (id: string) => void; label?: string; hint?: string;
}) {
  const { alarm, sleep } = byKind(library);
  const current = library.find((s) => s.id === value);
  return (
    <Field as="div" label={label} hint={hint ?? current?.description ?? undefined}>
      <div className="flex items-center gap-xs">
        <Select aria-label={label} value={value} className="min-w-0 flex-1" onChange={(e) => onChange(e.target.value)}>
          {!current ? <option value={value}>{value}</option> : null}
          {alarm.length ? <optgroup label="Alarm sounds">{alarm.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</optgroup> : null}
          {sleep.length ? <optgroup label="Sleep sounds">{sleep.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</optgroup> : null}
        </Select>
        {current ? <PreviewButton url={current.url} name={current.name} size="sm" /> : null}
      </div>
    </Field>
  );
}

/**
 * Several sounds taken in turn, a different one each morning. A chip per alarm
 * sound (and any sleep sound already in the set); pressed is in. None pressed:
 * always the one sound.
 */
export function TakeTurns({ library, value, onChange }: {
  library: SoundInfo[]; value: string[]; onChange: (ids: string[]) => void;
}) {
  const offered = [
    ...byKind(library).alarm,
    ...library.filter((s) => s.kind !== 'alarm' && value.includes(s.id)),
    ...value.filter((id) => !library.some((s) => s.id === id)).map((id) => ({ id, name: id })),
  ];
  return (
    <Field as="div" label="Take turns"
      hint={value.length ? `A different one each day: ${value.map((id) => soundName(library, id)).join(', ')}.` : 'None picked: the sound above every day.'}>
      <div className="hda-chips" role="group" aria-label="Sounds that take turns">
        {offered.map((s) => (
          <ChipButton key={s.id} pressed={value.includes(s.id)} tone={value.includes(s.id) ? 'accent' : 'idle'}
            onClick={() => onChange(value.includes(s.id) ? value.filter((id) => id !== s.id) : [...value, s.id])}>
            <bdi>{s.name}</bdi>
          </ChipButton>
        ))}
      </div>
    </Field>
  );
}

/** How long it takes to get from quiet to its volume. */
export function RiseSelect({ value, onChange }: { value: number; onChange: (seconds: number) => void }) {
  const choices: number[] = (RISE_CHOICES as readonly number[]).includes(value) ? [...RISE_CHOICES] : [...RISE_CHOICES, value].sort((a, b) => a - b);
  return (
    <Field label="Gets louder over" hint={value ? 'From a whisper to the volume below.' : 'Rings at the volume below straight away.'}>
      <Select value={String(value)} onChange={(e) => onChange(Number(e.target.value))}>
        {choices.map((s) => <option key={s} value={s}>{s ? riseWords(s) : 'Off — full volume at once'}</option>)}
      </Select>
    </Field>
  );
}

/** 10..100 %, in steps of five, with the number beside the slider. */
export function VolumeSlider({ value, onChange }: { value: number; onChange: (volume: number) => void }) {
  return (
    <Field label="Volume" hint="Of the screen's (or speaker's) full volume.">
      <span className="flex items-center gap-sm">
        <input type="range" min={10} max={100} step={5} value={value} aria-valuetext={`${value} %`}
          className="m-0 h-8 max-[767px]:h-11 w-full min-w-0 max-w-72 flex-1 rounded-[4px] accent-accent focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none"
          onChange={(e) => onChange(bounded(e.target.value, 10, 100))} />
        <output className="w-12 shrink-0 text-end tabular-nums">{value} %</output>
      </span>
    </Field>
  );
}

/** The entities picked so far as removable chips, and a picker to add one. */
export function EntityList({ label, hint, domain, value, onChange, add = `Add a ${domain}` }: {
  label: string; hint: string; domain: string; value: string[]; onChange: (next: string[]) => void;
  /** The picker's own name ("Add a speaker"); "Add a <domain>" by default. */
  add?: string;
}) {
  return (
    <Field as="div" label={label} hint={hint}>
      <div className="grid gap-xs">
        {value.length ? (
          <div className="hda-chips">
            {value.map((id) => (
              <button key={id} type="button" className="hda-chip hda-chip--plain hda-chip--mono group"
                aria-label={`Remove ${id}`} title="Remove" onClick={() => onChange(value.filter((other) => other !== id))}>
                {id}
                <span aria-hidden="true" className="ms-0.5 text-ink-2 group-hover:text-alert">×</span>
              </button>
            ))}
          </div>
        ) : null}
        <EntityPicker label={add} domains={[domain]} value={null} allowClear={false}
          onChange={(id) => { if (id && !value.includes(id)) onChange([...value, id]); }} />
      </div>
    </Field>
  );
}

/** Speakers that ring it too. Said plainly: saved now, rung by a later server. */
export function SpeakerList({ value, onChange }: { value: string[]; onChange: (next: string[]) => void }) {
  return (
    <EntityList label="Speakers" domain="media_player" add="Add a speaker" value={value} onChange={onChange}
      hint="Home Assistant speakers that ring it too, for a room whose screen has none. Its sound rises on them as on the screen." />
  );
}

/** The wake routine: lights that rise before the alarm, blinds that open at it. */
export function WakeFields({ value, onChange }: { value: AlarmWake; onChange: (patch: Partial<AlarmWake>) => void }) {
  return (
    <FieldGroup legend="Wake routine" hint="Optional. Lights rise slowly before the alarm; blinds open when it rings.">
      <EntityList label="Lights" hint="Ramped up from 1 % to the brightness below." domain="light"
        value={value.lights} onChange={(lights) => onChange({ lights })} />
      <div className={FIELD_FLOW}>
        <Field label="Brightness (%)">
          <Input type="number" inputMode="numeric" min={1} max={100} value={value.brightness}
            onChange={(e) => onChange({ brightness: bounded(e.target.value, 1, 100) })} />
        </Field>
        <Field label="Start the lights (minutes before)" hint="0: no light ramp.">
          <Input type="number" inputMode="numeric" min={0} max={60} value={value.lead_minutes}
            onChange={(e) => onChange({ lead_minutes: bounded(e.target.value, 0, 60) })} />
        </Field>
      </div>
      <Field as="div" label={t('admin.alarms.wake.screen.label')} hint={t('admin.alarms.wake.screen.hint')}>
        <Check label={t('admin.alarms.wake.screen.check')} checked={Boolean(value.screen)}
          onChange={(event) => onChange({ screen: event.target.checked })} />
      </Field>
      <EntityList label="Blinds" hint="Opened at alarm time." domain="cover"
        value={value.covers} onChange={(covers) => onChange({ covers })} />
    </FieldGroup>
  );
}
