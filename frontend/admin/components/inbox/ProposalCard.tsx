/**
 * One thing the household inbox's reader proposed (#52): an event, a list item
 * or a meal, with how sure it was and the words it came from. Approve adds it
 * to the house as you; Edit changes it first; Reject keeps it out. Nothing is
 * added until somebody presses Approve.
 */

import { useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import type { InboxChoices, Proposal } from '../../api/inbox';
import { Button, Check, Chip, Field, Input, Select } from '../ui/ad';
import {
  eventEdits, eventForm, mealForm, sureness, todoForm, whenText,
  type EventForm, type MealForm, type TodoForm,
} from './proposalForm';

const SLOTS = ['breakfast', 'lunch', 'dinner', 'side'] as const;

function nameOf(list: { id: string; name: string }[] | undefined, id: string | undefined): string {
  return list?.find((entry) => entry.id === id)?.name ?? id ?? '';
}

export interface ProposalCardProps {
  proposal: Proposal;
  choices: InboxChoices | null;
  busy: boolean;
  onApprove: (edits?: Partial<Proposal>) => void;
  onReject: () => void;
}

function EventEditor({ form, set, choices }: { form: EventForm; set: (next: EventForm) => void; choices: InboxChoices | null }) {
  return (
    <>
      <Check label={t('admin.inbox.allDay')} checked={form.allDay} onChange={(e) => set({ ...form, allDay: e.target.checked })} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t('admin.inbox.date')}><Input type="date" value={form.date} onChange={(e) => set({ ...form, date: e.target.value })} /></Field>
        <Field label={t('admin.inbox.endDate')}><Input type="date" value={form.endDate} onChange={(e) => set({ ...form, endDate: e.target.value })} /></Field>
        {form.allDay ? null : (
          <>
            <Field label={t('admin.inbox.starts')}><Input type="time" value={form.startTime} onChange={(e) => set({ ...form, startTime: e.target.value })} /></Field>
            <Field label={t('admin.inbox.ends')}><Input type="time" value={form.endTime} onChange={(e) => set({ ...form, endTime: e.target.value })} /></Field>
          </>
        )}
      </div>
      <Field label={t('admin.inbox.where')}><Input value={form.location} onChange={(e) => set({ ...form, location: e.target.value })} /></Field>
      <Field label={t('admin.inbox.calendar')}>
        <Select value={form.calendar} onChange={(e) => set({ ...form, calendar: e.target.value })}>
          {(choices?.calendars ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          {form.calendar && !choices?.calendars.some((c) => c.id === form.calendar) ? <option value={form.calendar}>{form.calendar}</option> : null}
        </Select>
      </Field>
    </>
  );
}

function Editor({ proposal, choices, onDone, onCancel }: {
  proposal: Proposal;
  choices: InboxChoices | null;
  onDone: (edits: Partial<Proposal>) => void;
  onCancel: () => void;
}) {
  const [event, setEvent] = useState<EventForm>(() => eventForm(proposal));
  const [todo, setTodo] = useState<TodoForm>(() => todoForm(proposal));
  const [meal, setMeal] = useState<MealForm>(() => mealForm(proposal));
  const title = proposal.kind === 'event' ? event.title : proposal.kind === 'todo' ? todo.title : meal.title;
  const setTitle = (value: string) => {
    if (proposal.kind === 'event') setEvent({ ...event, title: value });
    else if (proposal.kind === 'todo') setTodo({ ...todo, title: value });
    else setMeal({ ...meal, title: value });
  };
  const edits = (): Partial<Proposal> => (
    proposal.kind === 'event' ? eventEdits(event, proposal)
      : proposal.kind === 'todo' ? { title: todo.title.trim(), list: todo.list, due: todo.due }
        : { title: meal.title.trim(), date: meal.date, slot: meal.slot }
  );
  return (
    <form
      className="mt-3 flex flex-col gap-3 rounded border border-rule p-3"
      onSubmit={(e) => { e.preventDefault(); onDone(edits()); }}
      aria-label={t('admin.inbox.editNamed', { title: proposal.title })}
    >
      <Field label={t('admin.inbox.what')}><Input value={title} onChange={(e) => setTitle(e.target.value)} required /></Field>
      {proposal.kind === 'event' ? (
        <>
          <EventEditor form={event} set={setEvent} choices={choices} />
          {proposal.rrule ? (
            <Check label={t('admin.inbox.keepRepeat', { repeat: proposal.repeat ?? '' })} checked={event.repeats} onChange={(e) => setEvent({ ...event, repeats: e.target.checked })} />
          ) : null}
        </>
      ) : null}
      {proposal.kind === 'todo' ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('admin.inbox.listField')}>
            <Select value={todo.list} onChange={(e) => setTodo({ ...todo, list: e.target.value })}>
              {(choices?.lists ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.inbox.dueDate')}><Input type="date" value={todo.due} onChange={(e) => setTodo({ ...todo, due: e.target.value })} /></Field>
        </div>
      ) : null}
      {proposal.kind === 'meal' ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('admin.inbox.date')}><Input type="date" value={meal.date} onChange={(e) => setMeal({ ...meal, date: e.target.value })} /></Field>
          <Field label={t('admin.inbox.meal')}>
            <Select value={meal.slot} onChange={(e) => setMeal({ ...meal, slot: e.target.value })}>
              {SLOTS.map((slot) => <option key={slot} value={slot}>{t(`admin.inbox.slot.${slot}`)}</option>)}
            </Select>
          </Field>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="sm">{t('admin.inbox.approveEdited')}</Button>
        <Button size="sm" variant="quiet" onClick={onCancel}>{t('admin.inbox.cancel')}</Button>
      </div>
    </form>
  );
}

export function ProposalCard({ proposal, choices, busy, onApprove, onReject }: ProposalCardProps) {
  const [editing, setEditing] = useState(false);
  const sure = sureness(proposal.confidence);
  const where = proposal.kind === 'event' ? nameOf(choices?.calendars, proposal.calendar)
    : proposal.kind === 'todo' ? nameOf(choices?.lists, proposal.list)
      : t('admin.inbox.mealPlan');
  const decided = proposal.status === 'approved' || proposal.status === 'rejected';
  const details = [whenText(proposal), proposal.location, proposal.repeat].filter(Boolean).join(' · ');
  return (
    <li className={`border-b border-rule py-3 last:border-b-0 ${proposal.status === 'rejected' ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-start gap-3">
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <Chip tone="plain">{t(`admin.inbox.kind.${proposal.kind}`)}</Chip>
            <span className="font-semibold">{proposal.title}</span>
            {decided ? null : <Chip tone={sure.tone} title={t('admin.inbox.confidence', { percent: Math.round(proposal.confidence * 100) })}>{sure.word}</Chip>}
          </span>
          {details ? <span className="block text-sm">{details}</span> : null}
          <span className="block text-sm text-ink-2">
            {[where ? t('admin.inbox.goesTo', { where }) : '', proposal.who.length ? t('admin.inbox.for', { who: proposal.who.map((w) => w.name).join(', ') }) : ''].filter(Boolean).join(' · ')}
          </span>
          {proposal.source ? <q className="mt-1 block text-sm italic text-ink-2">{proposal.source}</q> : null}
          {proposal.warnings.map((w) => <span key={w} className="block text-sm text-ink-2">{w}</span>)}
          {proposal.error ? <span className="block text-sm text-alert" role="alert">{proposal.error}</span> : null}
          {decided ? (
            <span className="block text-sm text-ink-2">
              {t(proposal.status === 'approved' ? 'admin.inbox.approvedBy' : 'admin.inbox.rejectedBy', { name: proposal.decided_by ?? '' })}
            </span>
          ) : null}
        </span>
        {decided || editing ? null : (
          <span className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" state={busy ? 'loading' : 'idle'} onClick={() => onApprove()} aria-label={t('admin.inbox.approveNamed', { title: proposal.title })}>
              {proposal.status === 'writing' ? t('admin.inbox.adding') : t('admin.inbox.approve')}
            </Button>
            <Button size="sm" onClick={() => setEditing(true)} aria-label={t('admin.inbox.editNamed', { title: proposal.title })}>{t('admin.inbox.edit')}</Button>
            <Button size="sm" variant="quiet" onClick={onReject} aria-label={t('admin.inbox.rejectNamed', { title: proposal.title })}>{t('admin.inbox.reject')}</Button>
          </span>
        )}
      </div>
      {editing ? (
        <Editor
          proposal={proposal}
          choices={choices}
          onCancel={() => setEditing(false)}
          onDone={(edits) => { setEditing(false); onApprove(edits); }}
        />
      ) : null}
    </li>
  );
}
