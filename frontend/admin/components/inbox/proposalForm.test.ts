/** The inbox's proposals in words and their edit form (#52, proposalForm.ts). */

import { describe, expect, it } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import type { Proposal } from '../../api/inbox';
import { eventEdits, eventForm, sureness, waitingLine, whenText } from './proposalForm';

registerCatalog('en', adminWords);

const base: Proposal = {
  id: 'p1', kind: 'event', status: 'proposed', title: 'Spring concert', confidence: 0.9,
  source: 'Spring Concert, 6:30 PM', who: [], warnings: [],
};

describe('the edit form', () => {
  it('edits the wall-clock time and sends it without an offset', () => {
    const p = { ...base, all_day: false, start: '2026-03-12T18:30:00-07:00', end: '2026-03-12T19:45:00-07:00', calendar: 'calendar.family' };
    const form = eventForm(p);
    expect(form).toMatchObject({ date: '2026-03-12', startTime: '18:30', endTime: '19:45', allDay: false });
    expect(eventEdits({ ...form, startTime: '19:00', endTime: '20:00' }, p)).toMatchObject({
      start: '2026-03-12T19:00', end: '2026-03-12T20:00', all_day: false, calendar: 'calendar.family', rrule: '',
    });
  });

  it('ends an evening that runs past midnight the next day', () => {
    const p = { ...base, all_day: false, start: '2026-03-13T19:00:00-07:00', end: '2026-03-13T20:00:00-07:00' };
    expect(eventEdits({ ...eventForm(p), endTime: '01:00' }, p).end).toBe('2026-03-14T01:00');
  });

  it('shows an all-day event’s last day and sends the day after it', () => {
    const p = { ...base, all_day: true, start: '2026-03-09', end: '2026-03-12' };
    const form = eventForm(p);
    expect(form.endDate).toBe('2026-03-11');
    expect(eventEdits(form, p)).toMatchObject({ start: '2026-03-09', end: '2026-03-12', all_day: true });
  });

  it('keeps the repeat unless it is unticked', () => {
    const p = { ...base, all_day: true, start: '2026-03-03', end: '2026-03-04', rrule: 'FREQ=WEEKLY;BYDAY=TU' };
    expect(eventEdits(eventForm(p), p).rrule).toBe('FREQ=WEEKLY;BYDAY=TU');
    expect(eventEdits({ ...eventForm(p), repeats: false }, p).rrule).toBe('');
  });
});

describe('the words', () => {
  it('says when, for an event, a list item and a meal', () => {
    expect(whenText({ ...base, all_day: true, start: '2026-03-09', end: '2026-03-12' })).toMatch(/–.*\(All day\)$/);
    expect(whenText({ ...base, all_day: false, start: '2026-03-12T18:30:00-07:00', end: '2026-03-12T19:45:00-07:00' })).toMatch(/·.*–/);
    expect(whenText({ ...base, kind: 'todo', due: '2026-03-06' })).toMatch(/^Due /);
    expect(whenText({ ...base, kind: 'todo' })).toBe('');
    expect(whenText({ ...base, kind: 'meal', date: '2026-03-12', slot: 'dinner' })).toMatch(/· Dinner$/);
  });

  it('says how sure the reader was in a word', () => {
    expect(sureness(0.95)).toEqual({ word: 'Sure', tone: 'ok' });
    expect(sureness(0.7).word).toBe('Likely');
    expect(sureness(0.4)).toEqual({ word: 'Check this', tone: 'warn' });
  });

  it('counts what still waits', () => {
    const waiting = [base, { ...base, id: 'p2' }, { ...base, id: 'p3', status: 'approved' as const }];
    expect(waitingLine(waiting, 'the school flyer')).toBe('2 things from the school flyer');
    expect(waitingLine([base], '')).toBe('1 thing from this');
  });
});
