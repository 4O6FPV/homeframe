/**
 * The household inbox's proposals in words, and their edit form's values
 * (#52). Pure, for the tests: no React here.
 *
 * Times come from the server in the house's zone with their offset
 * ("2026-03-12T18:30:00-07:00"); the form edits the wall-clock part, and
 * sends it back without an offset, which the server puts in the house's zone
 * again (backend inbox/decide.py `_local`), daylight saving included.
 */

import { t } from '../../../src/core/i18n.js';
import type { Proposal } from '../../api/inbox';

export interface EventForm {
  title: string;
  allDay: boolean;
  date: string;
  endDate: string;
  startTime: string;
  endTime: string;
  location: string;
  calendar: string;
  repeats: boolean;
}

export interface TodoForm { title: string; list: string; due: string }
export interface MealForm { title: string; date: string; slot: string }

function addDays(day: string, days: number): string {
  const [y, m, d] = day.split('-').map(Number);
  const moved = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, (d ?? 1) + days));
  return moved.toISOString().slice(0, 10);
}

export function eventForm(p: Proposal): EventForm {
  const start = p.start ?? '';
  const end = p.end ?? '';
  const allDay = !!p.all_day;
  return {
    title: p.title,
    allDay,
    date: start.slice(0, 10),
    // An all-day end is exclusive (the day after); the form shows the last day.
    endDate: allDay && end ? addDays(end.slice(0, 10), -1) : end.slice(0, 10),
    startTime: allDay ? '' : start.slice(11, 16),
    endTime: allDay ? '' : end.slice(11, 16),
    location: p.location ?? '',
    calendar: p.calendar ?? '',
    repeats: !!p.rrule,
  };
}

/** The form's values as the edits the server takes. */
export function eventEdits(form: EventForm, p: Proposal): Partial<Proposal> {
  const last = form.endDate && form.endDate >= form.date ? form.endDate : form.date;
  let start: string;
  let end: string;
  if (form.allDay) {
    start = form.date;
    end = addDays(last, 1);
  } else {
    start = `${form.date}T${form.startTime || '00:00'}`;
    const endTime = form.endTime || form.startTime || '00:00';
    // "7 PM to 1 AM" ends the next day.
    const endDay = last === form.date && endTime <= (form.startTime || '00:00') ? addDays(form.date, 1) : last;
    end = `${endDay}T${endTime}`;
  }
  return {
    title: form.title.trim(),
    all_day: form.allDay,
    start,
    end,
    location: form.location.trim(),
    calendar: form.calendar,
    rrule: form.repeats ? (p.rrule ?? '') : '',
  };
}

export function todoForm(p: Proposal): TodoForm {
  return { title: p.title, list: p.list ?? '', due: p.due ?? '' };
}

export function mealForm(p: Proposal): MealForm {
  return { title: p.title, date: p.date ?? '', slot: p.slot ?? 'dinner' };
}

function day(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return new Date(y ?? 1970, (m ?? 1) - 1, d ?? 1).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

function clock(iso: string): string {
  const [h, m] = iso.slice(11, 16).split(':').map(Number);
  return new Date(2000, 0, 1, h ?? 0, m ?? 0).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}

/** "Thu, Mar 12 · 6:30 PM – 7:45 PM", "Mon, Mar 9 – Wed, Mar 11 (all day)". */
export function whenText(p: Proposal): string {
  if (p.kind === 'meal') return p.date ? `${day(p.date)} · ${t(`admin.inbox.slot.${p.slot ?? 'dinner'}`)}` : '';
  if (p.kind === 'todo') return p.due ? t('admin.inbox.due', { day: day(p.due) }) : '';
  const start = p.start ?? '';
  const end = p.end ?? '';
  if (!start) return '';
  if (p.all_day) {
    const last = end ? addDays(end.slice(0, 10), -1) : start;
    return last > start ? `${day(start)} – ${day(last)} (${t('admin.inbox.allDay')})` : `${day(start)} (${t('admin.inbox.allDay')})`;
  }
  const sameDay = end.slice(0, 10) === start.slice(0, 10);
  return sameDay || !end
    ? `${day(start)} · ${clock(start)}${end ? ` – ${clock(end)}` : ''}`
    : `${day(start)} ${clock(start)} – ${day(end)} ${clock(end)}`;
}

/** How sure the reader was, in a word, and the chip's tone. */
export function sureness(confidence: number): { word: string; tone: 'ok' | 'idle' | 'warn' } {
  if (confidence >= 0.85) return { word: t('admin.inbox.sure'), tone: 'ok' };
  if (confidence >= 0.6) return { word: t('admin.inbox.likely'), tone: 'idle' };
  return { word: t('admin.inbox.check'), tone: 'warn' };
}

/** "3 things from the school flyer" / "1 thing from …" for what still waits. */
export function waitingLine(proposals: Proposal[] | undefined, title: string): string {
  const count = (proposals ?? []).filter((p) => p.status === 'proposed').length;
  return t('admin.inbox.waiting', { count, title: title || t('admin.inbox.thisItem') });
}
