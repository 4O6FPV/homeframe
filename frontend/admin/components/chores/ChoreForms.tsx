/**
 * The Chores page's forms (Chores.tsx): a chore, a routine, a reward. Each
 * opens under its table as a RowForm and saves on purpose — a half-typed
 * schedule never reaches the walls.
 */

import { useState } from 'react';

import type {
  Chore, ChoreMember, ChoreSuggestions, DueWindow, Pet, Reward, Routine, Schedule, ScheduleKind,
} from '../../api/chores';
import { blankTrigger, HouseFields, TriggerFields, triggerOk } from './HouseForms';
import { StepPictures } from './StepPictures';
import { Button, Check, Field, FIELD_FLOW, Input, RowForm, Segmented, Select, Textarea } from '../ui/ad';
import { formatLocale, t } from '../../../src/core/i18n.js';

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/** "Every day", "Weekdays", "Sat, Sun", "Tue, every other week", "On 7 Nov". */
export function scheduleWords(schedule: Schedule): string {
  if (schedule.kind === 'daily') return 'Every day';
  if (schedule.kind === 'weekdays') return 'Weekdays';
  if (schedule.kind === 'weekly') {
    const days = schedule.days.map((d) => DAY_NAMES[d]).join(', ');
    return days + everyWords(schedule.every ?? 1);
  }
  if (!schedule.date) return 'Once';
  const [y, m, d] = schedule.date.split('-').map(Number);
  return `On ${new Date(y!, m! - 1, d!).toLocaleDateString(formatLocale(), { day: 'numeric', month: 'short' })}`;
}

/** "by 18:00", "15:00–18:00", "" — the due window in a table cell. */
export function windowWords(window: DueWindow): string {
  if (window.start && window.end) return `${window.start}–${window.end}`;
  if (window.end) return `by ${window.end}`;
  if (window.start) return `from ${window.start}`;
  return '';
}

/** ", every other week", ", every 3 weeks", or nothing for every week. */
function everyWords(every: number): string {
  if (every <= 1) return '';
  return t('admin.chores.repeats.suffix', { count: every });
}

const EVERY = [1, 2, 3, 4];

/** Today as YYYY-MM-DD in the browser's own time zone. */
function today(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

const KINDS: Array<{ value: ScheduleKind; label: string }> = [
  { value: 'daily', label: 'Every day' },
  { value: 'weekdays', label: 'Weekdays' },
  { value: 'weekly', label: 'Some days' },
  { value: 'once', label: 'Once' },
];

function ScheduleFields({ value, onChange }: { value: Schedule; onChange: (next: Schedule) => void }) {
  const toggle = (day: number) => onChange({
    ...value, days: value.days.includes(day) ? value.days.filter((d) => d !== day) : [...value.days, day].sort(),
  });
  return (
    <>
      <Field label="How often" as="div">
        <Segmented label="How often" value={value.kind} options={KINDS}
          onChange={(kind) => onChange(kind === 'weekly' ? { ...value, kind } : { ...value, kind, every: 1, starts: null })} />
      </Field>
      {value.kind === 'weekly' && (
        <Field label="On" as="div" error={value.days.length ? undefined : 'Pick at least one day'}>
          <div className="flex flex-wrap gap-sm">
            {DAY_NAMES.map((name, day) => (
              <Check key={name} label={name} checked={value.days.includes(day)} onChange={() => toggle(day)} />
            ))}
          </div>
        </Field>
      )}
      {value.kind === 'weekly' && (
        <Field label={t('admin.chores.repeats.label')}>
          <Select value={String(value.every ?? 1)} onChange={(event) => {
            const every = Number(event.target.value);
            onChange({ ...value, every, starts: every > 1 ? (value.starts || today()) : null });
          }}>
            {EVERY.map((n) => (
              <option key={n} value={n}>{t('admin.chores.repeats.option', { count: n })}</option>
            ))}
          </Select>
        </Field>
      )}
      {value.kind === 'weekly' && (value.every ?? 1) > 1 && (
        <Field label={t('admin.chores.repeats.starts')} hint={t('admin.chores.repeats.starts.hint')}
          error={value.starts ? undefined : t('admin.chores.repeats.starts.missing')}>
          <Input type="date" value={value.starts ?? ''} onChange={(event) => onChange({ ...value, starts: event.target.value || null })} />
        </Field>
      )}
      {value.kind === 'once' && (
        <Field label="On the day">
          <Input type="date" value={value.date ?? ''} onChange={(event) => onChange({ ...value, date: event.target.value || null })} />
        </Field>
      )}
    </>
  );
}

function WindowFields({ value, onChange }: { value: DueWindow; onChange: (next: DueWindow) => void }) {
  const invalid = Boolean(value.start && value.end && value.start >= value.end);
  return (
    <>
      <Field label="From" hint="Before this it waits quietly. Optional.">
        <Input type="time" value={value.start ?? ''} onChange={(event) => onChange({ ...value, start: event.target.value || null })} />
      </Field>
      <Field label="Done by" hint="After this it shows as late. Optional." error={invalid ? 'Done by has to be after From' : undefined}>
        <Input type="time" value={value.end ?? ''} onChange={(event) => onChange({ ...value, end: event.target.value || null })} />
      </Field>
    </>
  );
}

/** Where a person's id would be on a chore that is up for grabs (backend chores/model.py ANYONE). */
export const ANYONE = 'anyone';

function PersonSelect({ label, value, people, onChange, anyone = false, hint }: {
  label: string; value: string; people: ChoreMember[]; onChange: (id: string) => void; anyone?: boolean; hint?: string;
}) {
  return (
    <Field label={label} hint={hint}>
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        {!value && <option value="">Choose…</option>}
        {people.map((p) => <option key={p.id} value={p.id}>{p.name}{p.kid ? ' (kid)' : ''}</option>)}
        {anyone && <option value={ANYONE}>{t('admin.chores.anyone.option')}</option>}
      </Select>
    </Field>
  );
}

function PointsField({ label, value, onChange, min = 0 }: { label: string; value: number; onChange: (n: number) => void; min?: number }) {
  return (
    <Field label={label}>
      <Input type="number" inputMode="numeric" min={min} max={100000} value={value}
        onChange={(event) => onChange(Math.max(min, Math.round(Number(event.target.value) || 0)))} />
    </Field>
  );
}

function scheduleOk(s: Schedule): boolean {
  return (s.kind !== 'weekly' || s.days.length > 0) && (s.kind !== 'once' || Boolean(s.date))
    && ((s.every ?? 1) <= 1 || Boolean(s.starts));
}
function windowOk(w: DueWindow): boolean {
  return !(w.start && w.end && w.start >= w.end);
}

interface FormProps<T> {
  initial: T;
  people: ChoreMember[];
  isNew: boolean;
  saving: boolean;
  onSave: (item: T) => void;
  onCancel: () => void;
}

function Actions({ ok, saving, isNew, onSave, onCancel }: { ok: boolean; saving: boolean; isNew: boolean; onSave: () => void; onCancel: () => void }) {
  return (
    <div className="flex flex-wrap gap-xs">
      <Button variant="primary" disabled={!ok || saving} state={saving ? 'loading' : 'idle'} onClick={onSave}>
        {saving ? 'Saving…' : isNew ? 'Add' : 'Save'}
      </Button>
      <Button variant="quiet" onClick={onCancel}>Cancel</Button>
    </div>
  );
}

type MadeBy = 'calendar' | 'sensor';

export function ChoreForm({ initial, people, isNew, saving, onSave, onCancel, pets = [], suggestions = null }:
  FormProps<Chore> & { pets?: Pet[]; suggestions?: ChoreSuggestions | null }) {
  const [draft, setDraft] = useState(initial);
  // A sensor makes it (#145): then there is no schedule to get right, only the trigger.
  const trigger = draft.trigger ?? null;
  const ok = Boolean(draft.name.trim() && draft.assignee)
    && (trigger ? triggerOk(trigger) : scheduleOk(draft.schedule) && windowOk(draft.window));
  const made: Array<{ value: MadeBy; label: string }> = [
    { value: 'calendar', label: t('admin.chores.house.made.calendar') },
    { value: 'sensor', label: t('admin.chores.house.made.sensor') },
  ];
  return (
    <RowForm title={isNew ? 'A new chore' : `Chore · ${initial.name}`} hint="Who does it, how often, by when, and what it is worth.">
      <div className={FIELD_FLOW}>
        <Field label="Chore"><Input value={draft.name} placeholder="Feed the cat" maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
        <PersonSelect label="For" value={draft.assignee} people={people} anyone
          hint={draft.assignee === ANYONE ? t('admin.chores.anyone.hint') : undefined}
          onChange={(assignee) => setDraft(assignee === ANYONE
            ? { ...draft, assignee, rotation: [], skip_away: false } : { ...draft, assignee })} />
        <PointsField label="Points" value={draft.points} onChange={(points) => setDraft({ ...draft, points })} />
      </div>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.chores.house.made.label')} as="div" hint={t('admin.chores.house.made.hint')}>
          <Segmented label={t('admin.chores.house.made.label')} value={trigger ? 'sensor' : 'calendar'} options={made}
            onChange={(next) => setDraft({ ...draft, trigger: next === 'sensor' ? (trigger ?? blankTrigger) : null })} />
        </Field>
      </div>
      <div className={FIELD_FLOW}>
        {trigger ? (
          <TriggerFields value={trigger} suggestions={suggestions} onChange={(next) => setDraft({ ...draft, trigger: next })} />
        ) : (
          <>
            <ScheduleFields value={draft.schedule} onChange={(schedule) => setDraft({ ...draft, schedule })} />
            <WindowFields value={draft.window} onChange={(window) => setDraft({ ...draft, window })} />
          </>
        )}
      </div>
      <div className={FIELD_FLOW}>
        <HouseFields value={draft} people={people} pets={pets} onChange={setDraft} />
      </div>
      <Actions ok={ok} saving={saving} isNew={isNew} onSave={() => onSave({ ...draft, name: draft.name.trim() })} onCancel={onCancel} />
    </RowForm>
  );
}

export function RoutineForm({ initial, people, isNew, saving, onSave, onCancel }: FormProps<Routine>) {
  const [draft, setDraft] = useState(initial);
  const [stepsText, setStepsText] = useState(initial.steps.join('\n'));
  const steps = stepsText.split('\n').map((s) => s.trim()).filter(Boolean);
  // A step's picture, by its words: a step moved in the list keeps its own.
  const [pictures, setPictures] = useState<Record<string, string>>(
    () => Object.fromEntries(initial.steps.map((step, index) => [step, initial.pictures?.[index] ?? ''])),
  );
  const ok = Boolean(draft.name.trim() && draft.person) && steps.length > 0 && steps.length <= 20
    && steps.every((s) => s.length <= 60) && scheduleOk(draft.schedule) && windowOk(draft.window);
  const homework = draft.kind === 'homework';
  return (
    <RowForm
      title={homework ? (isNew ? t('admin.chores.homework.new') : t('admin.chores.homework.edit', { name: initial.name })) : isNew ? 'A new routine' : `Routine · ${initial.name}`}
      hint={homework ? t('admin.chores.homework.hint') : 'A checklist in order — getting ready, bedtime. Points come once, when the last step is ticked.'}
    >
      <div className={FIELD_FLOW}>
        <Field label={homework ? t('admin.chores.homework.name') : 'Routine'}><Input value={draft.name} placeholder={homework ? undefined : 'Bedtime'} maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
        <PersonSelect label="For" value={draft.person} people={people} onChange={(person) => setDraft({ ...draft, person })} />
        <PointsField label="Points when done" value={draft.points} onChange={(points) => setDraft({ ...draft, points })} />
      </div>
      <Field label={homework ? t('admin.chores.homework.subjects') : 'Steps'} hint={homework ? t('admin.chores.homework.subjectsHint') : 'One a line, in order. Up to 20.'}>
        <Textarea rows={5} value={stepsText} placeholder={homework ? undefined : 'Pajamas\nTeeth\nStory'} onChange={(e) => setStepsText(e.target.value)} />
      </Field>
      {homework ? (
        <Field as="div" label={t('admin.chores.homework.checkLabel')} hint={t('admin.chores.homework.checkHint')}>
          <Check label={t('admin.chores.homework.checkOn')} checked={Boolean(draft.check)} onChange={(e) => setDraft({ ...draft, check: e.target.checked })} />
        </Field>
      ) : null}
      {steps.length ? <StepPictures steps={steps} pictures={pictures} onChange={setPictures} /> : null}
      <Field as="div" label={t('admin.chores.routine.oneAtATime')} hint={t('admin.chores.routine.oneAtATimeHint')}>
        <Check label={t('admin.chores.routine.oneAtATimeOn')} checked={Boolean(draft.one_at_a_time)} onChange={(e) => setDraft({ ...draft, one_at_a_time: e.target.checked })} />
      </Field>
      <div className={FIELD_FLOW}>
        <ScheduleFields value={draft.schedule} onChange={(schedule) => setDraft({ ...draft, schedule })} />
        <WindowFields value={draft.window} onChange={(window) => setDraft({ ...draft, window })} />
      </div>
      <Actions ok={ok} saving={saving} isNew={isNew} onSave={() => onSave({ ...draft, name: draft.name.trim(), steps, pictures: steps.map((step) => pictures[step] ?? '') })} onCancel={onCancel} />
    </RowForm>
  );
}

export function RewardForm({ initial, people, isNew, saving, onSave, onCancel }: FormProps<Reward>) {
  const [draft, setDraft] = useState(initial);
  const ok = Boolean(draft.name.trim()) && draft.cost >= 1;
  const toggle = (id: string) => setDraft({
    ...draft, people: draft.people.includes(id) ? draft.people.filter((p) => p !== id) : [...draft.people, id],
  });
  return (
    <RowForm title={isNew ? 'A new reward' : `Reward · ${initial.name}`} hint="What points buy. Spending always needs a grown-up: their phone, or their PIN on a wall.">
      <div className={FIELD_FLOW}>
        <Field label="Reward"><Input value={draft.name} placeholder="Pick the film" maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
        <PointsField label="Costs" min={1} value={draft.cost} onChange={(cost) => setDraft({ ...draft, cost })} />
      </div>
      <Field label="Who can spend on it" as="div" hint="Nobody ticked is everybody.">
        <div className="flex flex-wrap gap-sm">
          {people.map((p) => <Check key={p.id} label={p.name} checked={draft.people.includes(p.id)} onChange={() => toggle(p.id)} />)}
        </div>
      </Field>
      <Actions ok={ok} saving={saving} isNew={isNew} onSave={() => onSave({ ...draft, name: draft.name.trim() })} onCancel={onCancel} />
    </RowForm>
  );
}
