/**
 * The house menu's own pages, in the window's language: the forecast and where
 * everyone is here; the calendar's next two weeks in window-calendar.js, code
 * loaded on demand (`calendarPart`).
 *
 * They were old board tiles hosted in a wide sheet (2026-10-28): a tile's face
 * fitted to a 600-pixel box, so a fortnight of events sat in small type under
 * an empty header and the forecast filled a third of its sheet. Rows here, the
 * same rows every other sheet uses, sized by the sheet.
 */

import { el } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { conditionLabel, weatherIcon } from '../core/weather.js';
import { alertDetails, alertsOf, healthLevelsOf, levelsDetails } from '../core/weather-alerts.js';
import { faceCircle, hasNumber, row, rowLevel, rowName, rows, section } from './window-parts.js';
import { formatLocale, t } from '../core/i18n.js';
import { lazyPart } from '../core/lazy.js';

/* The calendar sheet (window-calendar.js) is code loaded on demand too: opened
 * by a person from the house menu, and fetched ahead in idle time (core/lazy.js),
 * so the open is the same synchronous build it was. The month view, repeating
 * events, feeds, meals and shifts (#129) outgrew the start-up budget. */
export const calendarPart = lazyPart('calendar', () => import('./window-calendar.js'));

/* The event editor (window-event.js) is code loaded on demand (issue 75): it is
 * opened by a person, from a calendar sheet, and most screens never are. Fetched
 * ahead in idle time (core/lazy.js), so a tap on an event finds it in memory. */
export const eventEditor = lazyPart('event editor', () => import('./window-event.js')
  // Its words with it, in this screen's language (the calendar catalog).
  .then(async (module) => { await module.eventWords(); return module; }));

export const DAY_MS = 86400_000;

export const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());

/** "Today", "Tomorrow", "Friday 30 Oct". */
export function dayName(day, now = new Date()) {
  const diff = Math.round((midnight(day) - midnight(now)) / DAY_MS);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Tomorrow';
  return day.toLocaleDateString(formatLocale(), { weekday: 'long', day: 'numeric', month: 'short' });
}

/** "Today", "Tomorrow", "Friday": a forecast day, no date. */
export function weekday(day, now = new Date()) {
  const diff = Math.round((midnight(day) - midnight(now)) / DAY_MS);
  return diff === 0 || diff === 1 ? dayName(day, now) : day.toLocaleDateString(formatLocale(), { weekday: 'long' });
}

/** The forecast's days from today on: just after midnight a forecast can still
 *  lead with the day that has ended ("Monday" above "Today", 2026-11-03). */
export function daysFromToday(daily, now = new Date()) {
  return (daily ?? []).filter((d) => midnight(new Date(d.datetime)) >= midnight(now));
}

/** The weather sheet: now, today in a line, then a row a day. */
export function weatherSheet(weatherId, forecast, dayLine) {
  const icon = el('span', { class: 'hd-win__wx-icon' });
  const temp = el('span', { class: 'hd-win__wx-temp' });
  const said = el('span', { class: 'hd-win__wx-said' });
  const today = el('span', { class: 'hd-win__wx-today' });
  const now = el('div', {
    class: 'hd-win__wx-now',
    children: [icon, el('div', { class: 'hd-win__wx-words', children: [el('div', { children: [temp, said] }), today] })],
  });
  const list = rows([]);
  const days = section({ title: 'Next days', children: [list] });
  // Official alerts in full (core/weather-alerts.js): the sheet scrolls.
  const official = section({ title: t('weather.alert.title'), icon: 'alert', children: [] });
  official.hidden = true;
  // DWD's UV index and heat stress (#240), after the next days.
  const levelsPart = section({ title: t('weather.levels.title'), icon: 'temperature', children: [] });
  levelsPart.hidden = true;
  let last = '';
  const paint = (states) => {
    const s = states?.[weatherId];
    const { daily, hourly } = forecast();
    const alerts = alertsOf(s);
    const levels = healthLevelsOf(s);
    const key = JSON.stringify([s?.state, s?.attributes?.temperature, daily.length, daily[0]?.datetime, dayLine(daily, hourly), alerts, levels]);
    if (key === last) return;
    last = key;
    official.hidden = !alerts.length;
    official.replaceChildren(official.firstChild, alertDetails(alerts));
    levelsPart.hidden = !levels;
    levelsPart.replaceChildren(levelsPart.firstChild, ...(levels ? [levelsDetails(levels)] : []));
    days.hidden = !daily.length;
    const known = s && s.state !== 'unavailable' && s.state !== 'unknown';
    icon.replaceChildren(...(known ? [weatherIcon(s.state, { size: 96 })] : []));
    temp.textContent = known && s.attributes?.temperature !== undefined ? `${Math.round(s.attributes.temperature)}°` : '—';
    said.textContent = known ? conditionLabel(s.state) : 'No weather';
    today.textContent = dayLine(daily, hourly);
    list.replaceChildren(...daysFromToday(daily).slice(0, 7).map((d) => {
      const at = new Date(d.datetime);
      const rain = d.precipitation_probability;
      const level = rowLevel();
      level.textContent = [
        rain ? `${Math.round(rain)}% rain` : null,
        hasNumber(d.temperature) ? `${Math.round(d.temperature)}°${hasNumber(d.templow) ? ` / ${Math.round(d.templow)}°` : ''}` : null,
      ].filter(Boolean).join(' · ');
      return row([
        el('span', { class: 'hd-win__agenda-time', text: weekday(at) }),
        el('span', { class: 'hd-win__wx-small', children: [weatherIcon(d.condition, { size: 32 })] }),
        rowName(conditionLabel(d.condition)),
        level,
      ], ['hd-win__row--solo']);
    }));
  };
  return { title: 'Weather', icon: 'weather', wide: true, sections: [now, official, days, levelsPart], paint };
}

/** "Home since 3:12 PM", "Away", "At Work since 9:02 AM". */
export function whereLine(state, now = new Date()) {
  if (!state || state.state === 'unknown' || state.state === 'unavailable') return 'Not known';
  const since = state.last_changed ? new Date(state.last_changed) : null;
  const when = since && !Number.isNaN(since.getTime())
    ? (now - since < DAY_MS && since.getDate() === now.getDate()
      ? ` since ${formatTime(since)}`
      : ` since ${since.toLocaleDateString(formatLocale(), { weekday: 'short' })}`)
    : '';
  if (state.state === 'home') return `Home${when}`;
  if (state.state === 'not_home') return `Away${when}`;
  return `At ${isolate(state.state)}${when}`;  // a zone's name
}

/** "Home since 8:05 AM · phone 80%": where, and the phone's battery when there is one. */
export function personLine(state, battery, now = new Date()) {
  const where = whereLine(state, now);
  const pct = Number(battery?.state);
  return battery && battery.state !== '' && Number.isFinite(pct) ? `${where} · phone ${Math.round(pct)}%` : where;
}

/** Everyone, a row each: their face, their name, where and since when, their phone's battery. */
export function peopleSection(people, nameOf, faceOf, phoneOf = () => null) {
  const lines = people.map((id) => {
    const face = faceCircle();
    const where = rowLevel();
    const name = rowName();
    return { id, face, where, name, node: row([face, name, where], ['hd-win__row--solo', 'hd-win__row--person']) };
  });
  // Rows straight under the sheet's own "People": a "Family" heading over them said it twice.
  const node = rows(lines.map((l) => l.node));
  const paint = (states) => lines.forEach((l) => {
    const s = states?.[l.id];
    l.name.textContent = nameOf(l.id, s);
    const phone = phoneOf(l.id);
    l.where.textContent = personLine(s, phone ? states?.[phone] : null);
    l.node.classList.toggle('is-home', s?.state === 'home');
    const img = faceOf(l.id, s);
    if (l.face.firstChild !== img) l.face.replaceChildren(img);
  });
  return { node, paint };
}
