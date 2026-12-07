/**
 * How an event repeats (#129): the event editor's choices as an iCalendar
 * RRULE, a calendar's RRULE back as those choices, and the rule in plain
 * words ("Every 2 weeks on Monday and Wednesday, until June 30").
 *
 * The choices are the ones every family calendar app offers: daily, weekly on
 * chosen days, monthly on the date or on "the second Tuesday" (or the last
 * one), yearly; every 1 to 99 of them; ending never, on a date, or after a
 * number of times. The server checks the same set (backend
 * core/calendar_repeat.py) before Home Assistant is sent it.
 *
 * Days are this screen's days. A weekly event's weekday is the weekday of its
 * start here, and UNTIL for a timed event is the end of that last day here,
 * in UTC (RFC 5545 asks a zoned start's UNTIL to be UTC). The clock changes
 * are the calendar's to keep: Home Assistant stores the start in its own named
 * zone, so a 9:00 event stays at 9:00 across them.
 */

import { formatLocale, t } from '../core/i18n.js';
import './calendar-words.js';

export const FREQS = ['none', 'daily', 'weekly', 'monthly', 'yearly'];
/** RFC 5545's weekdays, by `Date#getDay()` (Sunday 0). */
export const WEEKDAYS = ['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'];
export const MAX_INTERVAL = 99;
export const MAX_COUNT = 730;

const pad = (n) => String(n).padStart(2, '0');
const DAY_MS = 86400_000;

/** Which of its weekday in its month a date is: 1 for the first Tuesday … 5. */
export const nthOfMonth = (d) => Math.ceil(d.getDate() / 7);
/** Whether a date is the last of its weekday in its month. */
export const lastOfMonth = (d) => d.getDate() + 7 > new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();

/** The editor's starting choices: no repeat; a week on the start's own day; ten times. */
export function noRepeat(start) {
  const until = new Date(start.getFullYear(), start.getMonth() + 3, start.getDate());
  return { freq: 'none', interval: 1, days: [start.getDay()], monthBy: 'date', ends: 'never', until, count: 10, custom: '' };
}

/** A calendar's rule as its parts: { FREQ: 'WEEKLY', BYDAY: 'MO,WE', … }. */
export function ruleParts(rule) {
  const out = {};
  const text = String(rule ?? '').trim().replace(/^RRULE:/i, '');
  for (const piece of text.split(';')) {
    const [key, value] = piece.split('=');
    if (key && value) out[key.trim().toUpperCase()] = value.trim().toUpperCase();
  }
  return out;
}

/* A rule's UNTIL as the last day it covers, here: a date stays that day; a
 * UTC time is the day it falls on here. */
function untilDay(value) {
  const found = /^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z)?)?$/.exec(value ?? '');
  if (!found) return null;
  const [, y, m, d, hh, mm, ss, z] = found;
  if (!hh) return new Date(Number(y), Number(m) - 1, Number(d));
  const at = z
    ? new Date(Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss)))
    : new Date(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss));
  return new Date(at.getFullYear(), at.getMonth(), at.getDate());
}

/**
 * The editor's choices for a calendar's rule. A rule the editor cannot make
 * (BYSETPOS, several months, hours) keeps its words as `custom`: shown, and
 * sent again unchanged unless somebody picks another repeat.
 */
export function repeatFromRule(rule, start) {
  const base = noRepeat(start);
  const parts = ruleParts(rule);
  const freq = String(parts.FREQ ?? '').toLowerCase();
  if (!FREQS.includes(freq) || freq === 'none') return base;
  const out = { ...base, freq, interval: Math.min(MAX_INTERVAL, Math.max(1, Number(parts.INTERVAL) || 1)) };
  const known = new Set(['FREQ', 'INTERVAL', 'BYDAY', 'BYMONTHDAY', 'COUNT', 'UNTIL', 'WKST']);
  let custom = Object.keys(parts).some((key) => !known.has(key));
  if (parts.BYDAY) {
    const days = parts.BYDAY.split(',');
    if (freq === 'weekly') {
      out.days = days.map((day) => WEEKDAYS.indexOf(day)).filter((i) => i >= 0);
      custom ||= out.days.length !== days.length;
    } else if (freq === 'monthly' && days.length === 1) {
      const [, nth, day] = /^([+-]?\d)?([A-Z]{2})$/.exec(days[0]) ?? [];
      const n = Number(nth);
      out.monthBy = n === -1 ? 'last' : 'weekday';
      custom ||= WEEKDAYS.indexOf(day) !== start.getDay() || !(n === -1 || n === nthOfMonth(start));
    } else {
      custom = true;
    }
  }
  if (parts.BYMONTHDAY) custom ||= freq !== 'monthly' || Number(parts.BYMONTHDAY) !== start.getDate();
  if (parts.COUNT) {
    out.ends = 'count';
    out.count = Math.min(MAX_COUNT, Math.max(1, Number(parts.COUNT) || 1));
  } else if (parts.UNTIL) {
    const until = untilDay(parts.UNTIL);
    if (until) Object.assign(out, { ends: 'until', until });
    else custom = true;
  }
  if (custom) out.custom = String(rule).replace(/^RRULE:/i, '');
  return out;
}

/** "20270630" (all day) or "20270701T065959Z" (the end of that day here, in UTC). */
export function untilValue(day, allDay) {
  if (allDay) return `${day.getFullYear()}${pad(day.getMonth() + 1)}${pad(day.getDate())}`;
  const last = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 23, 59, 59);
  return last.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
}

/** The rule for the editor's choices, or null when it does not repeat. */
export function ruleFor(repeat, start, allDay) {
  if (!repeat || repeat.freq === 'none') return null;
  if (repeat.custom) return repeat.custom;
  const parts = [`FREQ=${repeat.freq.toUpperCase()}`];
  if (repeat.interval > 1) parts.push(`INTERVAL=${repeat.interval}`);
  if (repeat.freq === 'weekly') {
    const days = [...new Set(repeat.days?.length ? repeat.days : [start.getDay()])].sort((a, b) => a - b);
    parts.push(`BYDAY=${days.map((day) => WEEKDAYS[day]).join(',')}`);
  } else if (repeat.freq === 'monthly') {
    const day = WEEKDAYS[start.getDay()];
    if (repeat.monthBy === 'weekday') parts.push(`BYDAY=${nthOfMonth(start)}${day}`);
    else if (repeat.monthBy === 'last') parts.push(`BYDAY=-1${day}`);
    else parts.push(`BYMONTHDAY=${start.getDate()}`);
  }
  if (repeat.ends === 'count') parts.push(`COUNT=${repeat.count}`);
  if (repeat.ends === 'until' && repeat.until) parts.push(`UNTIL=${untilValue(repeat.until, allDay)}`);
  return parts.join(';');
}

/** The editor's last day of a repeat may not be before the event's own. */
export function clampUntil(until, start) {
  const first = new Date(start.getFullYear(), start.getMonth(), start.getDate());
  return until < first ? first : until;
}

/* A weekday's name in this screen's language: 2026-11-01 was a Sunday. */
const dayName = (day, style = 'long') => new Date(2026, 10, 1 + day).toLocaleDateString(formatLocale(), { weekday: style });
/** "Mon", for the weekly choice's chips. */
export const shortDay = (day) => dayName(day, 'short');

function joined(items) {
  try {
    return new Intl.ListFormat(formatLocale(), { type: 'conjunction' }).format(items);
  } catch {
    return items.join(', ');
  }
}

const ORDINAL = ['', 'first', 'second', 'third', 'fourth', 'fifth'];

/**
 * A rule in plain words, "" for none. `start` is the occurrence it was read
 * with (a monthly or yearly rule with no day of its own repeats on its start's).
 */
export function describeRule(rule, start = new Date()) {
  const parts = ruleParts(rule);
  const freq = String(parts.FREQ ?? '').toLowerCase();
  if (!FREQS.includes(freq) || freq === 'none') return '';
  const n = Math.max(1, Number(parts.INTERVAL) || 1);
  let said;
  if (freq === 'daily') {
    said = t('calendar.repeat.daily', { n });
  } else if (freq === 'weekly') {
    const days = (parts.BYDAY ?? WEEKDAYS[start.getDay()]).split(',')
      .map((day) => WEEKDAYS.indexOf(day.replace(/^[+-]?\d/, ''))).filter((i) => i >= 0)
      .sort((a, b) => a - b);
    const weekdays = days.length === 5 && days.every((day, i) => day === i + 1);
    said = weekdays
      ? t('calendar.repeat.weekdays', { n })
      : t('calendar.repeat.weekly', { n, days: joined(days.map((day) => dayName(day))) });
  } else if (freq === 'monthly') {
    const [, nth, day] = /^([+-]?\d)?([A-Z]{2})$/.exec(parts.BYDAY ?? '') ?? [];
    if (day && nth) {
      const which = Number(nth) === -1 ? 'last' : ORDINAL[Number(nth)] ?? 'last';
      said = t('calendar.repeat.monthlyWeekday', { n, nth: which, weekday: dayName(WEEKDAYS.indexOf(day)) });
    } else {
      const date = Number(parts.BYMONTHDAY) || start.getDate();
      said = date === -1 ? t('calendar.repeat.monthlyLast', { n }) : t('calendar.repeat.monthlyDate', { n, date });
    }
  } else {
    said = t('calendar.repeat.yearly', { n, date: start.toLocaleDateString(formatLocale(), { month: 'long', day: 'numeric' }) });
  }
  if (parts.COUNT) return t('calendar.repeat.count', { rule: said, count: Number(parts.COUNT) });
  const until = untilDay(parts.UNTIL);
  if (until) {
    const sameYear = until.getFullYear() === start.getFullYear() || until - start < 300 * DAY_MS;
    return t('calendar.repeat.until', {
      rule: said,
      date: until.toLocaleDateString(formatLocale(), { month: 'long', day: 'numeric', ...(sameYear ? {} : { year: 'numeric' }) }),
    });
  }
  return said;
}

/** Whether an event is one of a series: one with a rule, or an occurrence of one. */
export const isRepeating = (event) => Boolean(event?.rrule || event?.recurrence_id);
