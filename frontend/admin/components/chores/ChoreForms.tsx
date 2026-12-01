/**
 * The Chores page's forms (Chores.tsx): a chore, a routine, a reward. Each
 * opens under its table as a RowForm and saves on purpose — a half-typed
 * schedule never reaches the walls.
 */

import { useState } from 'react';

import type { Chore, ChoreMember, DueWindow, Reward, Routine, Schedule, ScheduleKind } from '../../api/chores';
import { Button, Check, Field, FIELD_FLOW, Input, RowForm, Segmented, Select, Textarea } from '../ui/ad';
import { formatLocale } from '../../../src/core/i18n.js';

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/** "Every day", "Weekdays", "Sat, Sun", "On 7 Nov". */
export function scheduleWords(schedule: Schedule): string {
  if (schedule.kind === 'daily') return 'Every day';
  if (schedule.kind === 'weekdays') return 'Weekdays';
  if (schedule.kind === 'weekly') return schedule.days.map((d) => DAY_NAMES[d]).join(', ');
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
        <Segmented label="How often" value={value.kind} options={KINDS} onChange={(kind) => onChange({ ...value, kind })} />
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

function PersonSelect({ label, value, people, onChange }: {
  label: string; value: string; people: ChoreMember[]; onChange: (id: string) => void;
}) {
  return (
    <Field label={label}>
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        {!value && <option value="">Choose…</option>}
        {people.map((p) => <option key={p.id} value={p.id}>{p.name}{p.kid ? ' (kid)' : ''}</option>)}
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
  return (s.kind !== 'weekly' || s.days.length > 0) && (s.kind !== 'once' || Boolean(s.date));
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

export function ChoreForm({ initial, people, isNew, saving, onSave, onCancel }: FormProps<Chore>) {
  const [draft, setDraft] = useState(initial);
  const ok = Boolean(draft.name.trim() && draft.assignee) && scheduleOk(draft.schedule) && windowOk(draft.window);
  return (
    <RowForm title={isNew ? 'A new chore' : `Chore · ${initial.name}`} hint="Who does it, how often, by when, and what it is worth.">
      <div className={FIELD_FLOW}>
        <Field label="Chore"><Input value={draft.name} placeholder="Feed the cat" maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
        <PersonSelect label="For" value={draft.assignee} people={people} onChange={(assignee) => setDraft({ ...draft, assignee })} />
        <PointsField label="Points" value={draft.points} onChange={(points) => setDraft({ ...draft, points })} />
      </div>
      <div className={FIELD_FLOW}>
        <ScheduleFields value={draft.schedule} onChange={(schedule) => setDraft({ ...draft, schedule })} />
        <WindowFields value={draft.window} onChange={(window) => setDraft({ ...draft, window })} />
      </div>
      <Actions ok={ok} saving={saving} isNew={isNew} onSave={() => onSave({ ...draft, name: draft.name.trim() })} onCancel={onCancel} />
    </RowForm>
  );
}

export function RoutineForm({ initial, people, isNew, saving, onSave, onCancel }: FormProps<Routine>) {
  const [draft, setDraft] = useState(initial);
  const [stepsText, setStepsText] = useState(initial.steps.join('\n'));
  const steps = stepsText.split('\n').map((s) => s.trim()).filter(Boolean);
  const ok = Boolean(draft.name.trim() && draft.person) && steps.length > 0 && steps.length <= 20
    && steps.every((s) => s.length <= 60) && scheduleOk(draft.schedule) && windowOk(draft.window);
  return (
    <RowForm title={isNew ? 'A new routine' : `Routine · ${initial.name}`} hint="A checklist in order — getting ready, bedtime. Points come once, when the last step is ticked.">
      <div className={FIELD_FLOW}>
        <Field label="Routine"><Input value={draft.name} placeholder="Bedtime" maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
        <PersonSelect label="For" value={draft.person} people={people} onChange={(person) => setDraft({ ...draft, person })} />
        <PointsField label="Points when done" value={draft.points} onChange={(points) => setDraft({ ...draft, points })} />
      </div>
      <Field label="Steps" hint="One a line, in order. Up to 20.">
        <Textarea rows={5} value={stepsText} placeholder={'Pajamas\nTeeth\nStory'} onChange={(e) => setStepsText(e.target.value)} />
      </Field>
      <div className={FIELD_FLOW}>
        <ScheduleFields value={draft.schedule} onChange={(schedule) => setDraft({ ...draft, schedule })} />
        <WindowFields value={draft.window} onChange={(window) => setDraft({ ...draft, window })} />
      </div>
      <Actions ok={ok} saving={saving} isNew={isNew} onSave={() => onSave({ ...draft, name: draft.name.trim(), steps })} onCancel={onCancel} />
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
