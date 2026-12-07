/**
 * The event editor's repeat (#129): how often, on which days, and until when,
 * as chips and steppers a finger wide (pages/window-event.js holds it).
 *
 * Chips, not a form: a wall has no keyboard, and the choices are the handful
 * every family calendar offers (widgets/calendar-repeat.js has them and the
 * rule they make). A rule made elsewhere that this cannot show (the third
 * weekday of every other month, by the hour) is said in words and kept as it
 * is until somebody picks another repeat.
 */

import { el, setText } from '../core/dom.js';
import { formatLocale, t } from '../core/i18n.js';
import { chip, chips, label, row, rowLevel, rowName, rows } from './window-parts.js';
import {
  FREQS, MAX_COUNT, MAX_INTERVAL, clampUntil, describeRule, lastOfMonth, nthOfMonth, shortDay,
} from '../widgets/calendar-repeat.js';
import { weekStartDay } from '../widgets/calendar-week.js';

const ORDINAL = ['', 'first', 'second', 'third', 'fourth', 'fifth'];
const UNIT = { daily: 'calendar.repeat.days', weekly: 'calendar.repeat.weeks', monthly: 'calendar.repeat.months', yearly: 'calendar.repeat.years' };

const addDays = (d, days) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + days);
const addMonths = (d, months) => new Date(d.getFullYear(), d.getMonth() + months, d.getDate());

/** A pressed chip says so (aria-pressed), the way the editor's other choices do. */
function choiceChip(text, on, pick, opts = {}) {
  const node = chip(text, pick, { solid: on, ...opts });
  node.setAttribute('aria-pressed', on ? 'true' : 'false');
  return node;
}

function stepRow(name, onLess, onMore, lessLabel, moreLabel) {
  const value = rowLevel();
  const node = row([rowName(name), value,
    chip('−', onLess, { label: lessLabel }), chip('+', onMore, { label: moreLabel })], ['hd-win__row--solo', 'hd-win__row--step']);
  return { node, value };
}

/**
 * @param {object} options
 * @param {() => object} options.get        the choices now (calendar-repeat.js noRepeat's shape)
 * @param {(next: object) => void} options.set new choices; the editor repaints
 * @param {() => Date} options.start        the event's start, whose day a repeat keeps
 * @param {() => boolean} options.enabled   whether it may be changed (the calendar's rights)
 * @returns {{ node: HTMLElement, paint: () => void }}
 */
export function repeatRows({ get, set, start, enabled = () => true }) {
  const change = (patch) => { if (enabled()) set({ ...get(), ...patch, custom: '' }); };
  const often = chips([]);
  often.setAttribute('role', 'group');
  often.setAttribute('aria-label', t('calendar.repeat.label'));
  const days = chips([], 'hd-win__repeat-days');
  days.setAttribute('role', 'group');
  days.setAttribute('aria-label', t('calendar.repeat.onDays'));
  const monthly = chips([]);
  const ends = chips([]);
  ends.setAttribute('role', 'group');
  ends.setAttribute('aria-label', t('calendar.repeat.ends'));
  const custom = el('p', { class: 'hd-win__repeat-custom' });

  const every = stepRow(t('calendar.repeat.every'),
    () => change({ interval: Math.max(1, get().interval - 1) }),
    () => change({ interval: Math.min(MAX_INTERVAL, get().interval + 1) }),
    t('calendar.repeat.moreOften'), t('calendar.repeat.lessOften'));
  const lastDay = stepRow(t('calendar.repeat.lastDay'),
    () => change({ until: clampUntil(addDays(get().until, -1), start()) }),
    () => change({ until: addDays(get().until, 1) }),
    t('calendar.repeat.dayEarlier'), t('calendar.repeat.dayLater'));
  const lastMonth = stepRow(t('calendar.repeat.lastMonth'),
    () => change({ until: clampUntil(addMonths(get().until, -1), start()) }),
    () => change({ until: addMonths(get().until, 1) }),
    t('calendar.repeat.monthEarlier'), t('calendar.repeat.monthLater'));
  const times = stepRow(t('calendar.repeat.times'),
    () => change({ count: Math.max(1, get().count - 1) }),
    () => change({ count: Math.min(MAX_COUNT, get().count + 1) }),
    t('calendar.repeat.fewer'), t('calendar.repeat.more'));

  const daysLabel = label(t('calendar.repeat.onDays'));
  const endsLabel = label(t('calendar.repeat.ends'));
  const steps = rows([every.node]);
  const endSteps = rows([lastDay.node, lastMonth.node, times.node]);

  function paint() {
    const now = get();
    const first = start();
    const on = now.freq !== 'none';
    often.replaceChildren(...FREQS.map((freq) => choiceChip(t(`calendar.repeat.choice.${freq}`), now.freq === freq,
      () => change({ freq, days: freq === 'weekly' && !now.days.length ? [first.getDay()] : now.days }))));
    custom.hidden = !now.custom;
    setText(custom, now.custom ? t('calendar.repeat.custom', { rule: describeRule(now.custom, first) }) : '');
    const shown = on && !now.custom;
    steps.hidden = !shown;
    setText(every.value, shown ? t(UNIT[now.freq], { n: now.interval }) : '');
    // Weekly: the week's days in the order this screen's language starts a week.
    const weekly = shown && now.freq === 'weekly';
    daysLabel.hidden = !weekly;
    days.hidden = !weekly;
    const firstDay = weekStartDay();
    days.replaceChildren(...(weekly ? Array.from({ length: 7 }, (_, i) => (firstDay + i) % 7).map((day) => {
      const picked = now.days.includes(day);
      return choiceChip(shortDay(day), picked, () => {
        const next = picked ? now.days.filter((d) => d !== day) : [...now.days, day];
        // A week with no day is no repeat: the last one stays.
        if (next.length) change({ days: next });
      }, { label: new Date(2026, 10, 1 + day).toLocaleDateString(formatLocale(), { weekday: 'long' }) });
    }) : []));
    // Monthly: on the date, or on its weekday's place in the month (and "the last" when it is that).
    const byMonth = shown && now.freq === 'monthly';
    monthly.hidden = !byMonth;
    const weekday = first.toLocaleDateString(formatLocale(), { weekday: 'long' });
    monthly.replaceChildren(...(byMonth ? [
      choiceChip(t('calendar.repeat.byDate', { date: first.getDate() }), now.monthBy === 'date', () => change({ monthBy: 'date' })),
      nthOfMonth(first) <= 4 ? choiceChip(t('calendar.repeat.byWeekday', { nth: ORDINAL[nthOfMonth(first)], weekday }),
        now.monthBy === 'weekday', () => change({ monthBy: 'weekday' })) : null,
      lastOfMonth(first) ? choiceChip(t('calendar.repeat.byWeekday', { nth: 'last', weekday }),
        now.monthBy === 'last', () => change({ monthBy: 'last' })) : null,
    ].filter(Boolean) : []));
    endsLabel.hidden = !on;
    ends.hidden = !on;
    ends.replaceChildren(...(on ? [
      choiceChip(t('calendar.repeat.endsNever'), now.ends === 'never', () => change({ ends: 'never' })),
      choiceChip(t('calendar.repeat.endsOn'), now.ends === 'until', () => change({ ends: 'until', until: clampUntil(now.until, first) })),
      choiceChip(t('calendar.repeat.endsAfter'), now.ends === 'count', () => change({ ends: 'count' })),
    ] : []));
    endSteps.hidden = !on || now.ends === 'never';
    lastDay.node.hidden = now.ends !== 'until';
    lastMonth.node.hidden = now.ends !== 'until';
    times.node.hidden = now.ends !== 'count';
    setText(lastDay.value, now.until.toLocaleDateString(formatLocale(), { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }));
    setText(lastMonth.value, now.until.toLocaleDateString(formatLocale(), { month: 'long' }));
    setText(times.value, t('calendar.repeat.timesValue', { count: now.count }));
    for (const node of [often, days, monthly, ends]) {
      for (const button of node.querySelectorAll('button')) button.disabled = !enabled();
    }
  }

  const node = el('div', {
    class: 'hd-win__repeat',
    children: [label(t('calendar.repeat.label')), often, custom, steps, daysLabel, days, monthly, endsLabel, ends, endSteps],
  });
  return { node, paint };
}
