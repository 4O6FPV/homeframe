/**
 * The window's day in words (pages/window.js): night or morning by the clock
 * and the sleep entity, the clock split for its type, and the weather and
 * calendar lines the glance shows. Pure: states, forecasts and events in, text out.
 */

import { formatTime, isolate, shortTime } from '../core/format.js';
import { t } from '../core/i18n.js';
import { previewPins } from '../runtime/preview-pins.js';

const WET = new Set(['rainy', 'pouring', 'lightning-rainy', 'snowy', 'snowy-rainy', 'hail']);
const CONDITION = {
  'clear-night': 'clear', cloudy: 'cloudy', fog: 'foggy', hail: 'hail', lightning: 'stormy',
  'lightning-rainy': 'thunderstorms', partlycloudy: 'partly cloudy', pouring: 'pouring',
  rainy: 'rain', snowy: 'snow', 'snowy-rainy': 'sleet', sunny: 'sunny', windy: 'windy',
  'windy-variant': 'windy', exceptional: 'unusual weather',
};

/** Is it night for this face: the sleep entity's night states, else the clock. */
/* The admin's preview of the night face (api/admin_test.py `night`): until
 * this time this screen is at night whatever the hour. */
let nightPreviewUntil = 0;

/** Night for `seconds` from now (0 ends it). Returns when it ends. */
export function previewNight(seconds, now = Date.now()) {
  nightPreviewUntil = seconds > 0 ? now + seconds * 1000 : 0;
  return nightPreviewUntil;
}

export function isNightFor(config = {}, states = {}, now = new Date()) {
  if (nightPreviewUntil && now.getTime() < nightPreviewUntil) return true;
  const night = config.night ?? {};
  const s = night.entity ? states?.[night.entity]?.state : undefined;
  if (s && s !== 'unknown' && s !== 'unavailable') {
    if ((night.states ?? ['asleep']).includes(s)) return true;
  }
  const hhmm = now.toTimeString().slice(0, 5);
  const from = night.from ?? '23:00';
  const until = night.until ?? '06:00';
  return from > until ? hhmm >= from || hhmm < until : hhmm >= from && hhmm < until;
}

/** "5:40 PM" -> ["5:40", "PM"]; a 24-hour clock has no suffix. */
export function splitClock(text) {
  const match = /^(.*?)(\s*[AaPp]\.?\s?[Mm]\.?)$/.exec(text ?? '');
  return match ? [match[1].trim(), match[2].replace(/\./g, '').trim().toUpperCase()] : [text ?? '', ''];
}

/** "54°, partly cloudy · rain from 8 PM" from the weather state and its hourly forecast. */
export function weatherLine(state, hourly = [], now = new Date()) {
  if (!state || state.state === 'unavailable' || state.state === 'unknown') return '';
  const temp = state.attributes?.temperature;
  const parts = [`${temp !== undefined && temp !== null && Number.isFinite(Number(temp)) ? `${Math.round(temp)}°, ` : ''}${CONDITION[state.state] ?? state.state}`];
  if (!WET.has(state.state)) {
    const soon = hourly.find((hour) => {
      const at = new Date(hour.datetime);
      return at > now && at - now < 12 * 3600_000 && WET.has(hour.condition);
    });
    if (soon) parts.push(`${CONDITION[soon.condition] ?? 'rain'} from ${isolate(shortTime(new Date(soon.datetime)))}`);
  }
  return parts.join(' · ');
}

/** The day's next thing, in words: "Take trash out at 8 PM", "Tomorrow: Sam working". */
export function nextEventLine(events = [], now = new Date()) {
  return nextEventLines(events, now, 1)[0] ?? '';
}

/** The next `count` things, today or tomorrow, in words. */
/* An event on several people's calendars once (#81): the same title at the
 * same moment, however each calendar wrote its time. */
function once(events) {
  const seen = new Set();
  return events.filter((event) => {
    const key = `${String(event.summary ?? '').trim().toLowerCase()}|${new Date(event.start?.dateTime ?? event.start?.date ?? event.start).getTime()}`;
    return !seen.has(key) && seen.add(key);
  });
}

/* A bare date ("2026-12-04", how Home Assistant sends an all-day event) is
 * that day here, from midnight: not midnight UTC, and not "at 12 AM" (#129). */
const BARE_DATE = /^\d{4}-\d\d-\d\d$/;
const whenOf = (value) => (typeof value === 'string' && BARE_DATE.test(value) ? new Date(`${value}T00:00:00`) : new Date(value));
const allDayOf = (event) => Boolean(event.start?.date && !event.start?.dateTime)
  || (typeof event.start === 'string' && BARE_DATE.test(event.start));

export function nextEventLines(events = [], now = new Date(), count = 1) {
  const upcoming = once(events)
    .map((event) => ({ event, start: whenOf(event.start?.dateTime ?? event.start?.date ?? event.start) }))
    .filter(({ event, start }) => {
      const end = whenOf(event.end?.dateTime ?? event.end?.date ?? event.end ?? start);
      return !Number.isNaN(start.getTime()) && end > now;
    })
    .sort((a, b) => a.start - b.start);
  const out = [];
  for (const { event, start } of upcoming) {
    if (out.length >= count) break;
    // Isolated: a right-to-left title keeps "at 8 PM" after it (UI sign-off).
    const summary = isolate(String(event.summary ?? '').replace(/!+$/, '').trim());
    const allDay = allDayOf(event);
    // An all-day event of several days that began before today is today's.
    const sameDay = start.toDateString() === now.toDateString() || (allDay && start < now);
    // The calendar's tomorrow, not 24 h from now (the night before spring forward is 23 h long).
    const next = new Date(now); next.setDate(next.getDate() + 1);
    const tomorrow = next.toDateString() === start.toDateString();
    // Isolated too: "8 م" keeps its place after "at" in a left-to-right sentence.
    const when = allDay ? '' : isolate(shortTime(start));
    if (sameDay) out.push(allDay ? `Today: ${summary}` : `${summary} at ${when}`);
    else if (tomorrow) out.push(allDay ? `Tomorrow: ${summary}` : `Tomorrow: ${summary} at ${when}`);
    else break;
  }
  return out;
}

/** The next hours for a big screen: [{ at: "11 AM", temp: "48°", wet: "40%" }]. */
export function hourStrip(hourly = [], now = new Date(), count = 6) {
  return hourly
    .filter((hour) => new Date(hour.datetime) > now)
    .slice(0, count)
    .map((hour) => {
      const rain = Number(hour.precipitation_probability);
      return {
        at: shortTime(new Date(hour.datetime)),
        temp: Number.isFinite(Number(hour.temperature)) ? `${Math.round(hour.temperature)}°` : '',
        wet: rain >= 30 ? `${Math.round(rain)}%` : '',
      };
    });
}

/** Is it the morning brief's time: the window, and nobody still asleep. */
export function isMorningFor(config = {}, states = {}, now = new Date()) {
  if (config.morning === false) return false;
  // The admin's brief preview shows the morning at any hour (runtime/preview-pins.js).
  if (previewPins().morning) return true;
  const morning = config.morning ?? {};
  const hhmm = now.toTimeString().slice(0, 5);
  if (!(hhmm >= (morning.from ?? '05:00') && hhmm < (morning.until ?? '10:00'))) return false;
  // The board's night entity (made from the house's sleep entity, Setup → Look → Night).
  const sleep = config.night?.entity ? states?.[config.night.entity]?.state : undefined;
  // In the house's words (Setup → Look → Night), carried on the board's night.
  const notYet = [...(config.night?.states ?? ['asleep']), ...(config.night?.drowsy ?? ['drowsy'])];
  return !notYet.includes(sleep);
}

/** "Rain until 11, then clearing · high 58°, low 47°" from today's forecast. */
export function dayWeatherLine(daily = [], hourly = [], now = new Date()) {
  const today = daily.find((d) => new Date(d.datetime).toDateString() === now.toDateString()) ?? daily[0];
  const ahead = hourly
    .map((h) => ({ at: new Date(h.datetime), wet: WET.has(h.condition), condition: h.condition }))
    .filter((h) => h.at >= new Date(now.getTime() - 3600_000) && h.at.toDateString() === now.toDateString());
  const parts = [];
  const hour = (d) => shortTime(d);
  if (ahead.length) {
    const firstWet = ahead.findIndex((h) => h.wet);
    if (firstWet === 0) {
      const dryAt = ahead.find((h) => !h.wet);
      const word = CONDITION[ahead[0].condition] ?? 'rain';
      parts.push(dryAt ? `${word[0].toUpperCase()}${word.slice(1)} until ${hour(dryAt.at)}, then clearing`
        : `${word[0].toUpperCase()}${word.slice(1)} all day`);
    } else if (firstWet > 0) {
      parts.push(`${(CONDITION[ahead[firstWet].condition] ?? 'rain').replace(/^./, (c) => c.toUpperCase())} from ${isolate(hour(ahead[firstWet].at))}`);
    } else {
      parts.push(`${(CONDITION[today?.condition] ?? 'Dry').replace(/^./, (c) => c.toUpperCase())}, no rain`);
    }
  }
  const high = today?.temperature;
  const low = today?.templow;
  if (high !== undefined && high !== null) parts.push(`high ${Math.round(high)}°${low !== undefined && low !== null ? `, low ${Math.round(low)}°` : ''}`);
  return parts.join(' · ');
}

/** Today's first `count` timed events, "8 AM · Sam working". */
export function todayLines(events = [], now = new Date(), count = 2) {
  // An all-day date is the local day ("2026-11-01" alone parses as UTC midnight, the day before west of it).
  const startOf = (event) => (event.start?.date && !event.start?.dateTime
    ? new Date(`${event.start.date}T00:00:00`)
    : new Date(event.start?.dateTime ?? event.start?.date ?? event.start));
  return once(events)
    .map((event) => ({ event, start: startOf(event) }))
    .filter(({ event, start }) => {
      const end = whenOf(event.end?.dateTime ?? event.end?.date ?? event.end ?? start);
      return !Number.isNaN(start.getTime()) && end > now && start.toDateString() === now.toDateString();
    })
    .sort((a, b) => a.start - b.start)
    .slice(0, count)
    .map(({ event, start }) => {
      const summary = isolate(String(event.summary ?? '').replace(/!+$/, '').trim());
      return event.start?.date && !event.start?.dateTime ? `Today: ${summary}` : `${shortTime(start)} · ${summary}`;
    });
}

/**
 * "Sam leaves by 7:29 AM" from a `*_leave_by` sensor (its state is the time).
 * With the house's `states`, gone once Sam has left (`person.sam` not home):
 * "Sam leaves by 7:23 AM" still showed at 7:29 with Sam out of the door
 * (2026-11-03). Past the time and still home, it says so.
 */
export function leaveByLine(id, state, now = new Date(), states = null) {
  const value = state?.state;
  if (!value || ['unknown', 'unavailable', ''].includes(value)) return '';
  const who = (state.attributes?.friendly_name ?? id.split('.')[1]).replace(/\s*leave by$/i, '').replace(/_leave_by$/, '').replace(/_/g, ' ');
  const person = states?.[`person.${who.trim().toLowerCase().replace(/\s+/g, '_')}`];
  if (person && person.state !== 'home') return '';
  const name = isolate(`${who.charAt(0).toUpperCase()}${who.slice(1)}`);
  // Gone once the time has passed: "Sam leaves by 7:24 AM" still showed at
  // 9:33 (2026-10-28). Fifteen minutes' grace for a late start.
  const at = /^(\d{1,2}):(\d{2})\s*(am|pm)?$/i.exec(String(value).trim());
  if (at) {
    const hour = at[3] ? (Number(at[1]) % 12) + (at[3].toLowerCase() === 'pm' ? 12 : 0) : Number(at[1]);
    const by = new Date(now);
    by.setHours(hour, Number(at[2]), 0, 0);
    const late = now.getTime() - by.getTime();
    if (late > 15 * 60_000) return '';
    if (late > 0) return `${name} was due to leave at ${value}`;
  }
  return `${name} leaves by ${value}`;
}

/* --- the morning brief (backend brief/assemble.py): one person's, or the house's --- */

/** "54° · high 58°, low 47° · 40% rain" from a brief's weather; '' with nothing to say. */
export function briefWeatherLine(weather) {
  if (!weather) return '';
  const parts = [];
  const now = [Number.isFinite(weather.temperature) ? `${weather.temperature}°` : '',
    weather.condition ? CONDITION[weather.condition] ?? weather.condition : ''].filter(Boolean).join(', ');
  if (now) parts.push(now);
  if (Number.isFinite(weather.high)) {
    parts.push(Number.isFinite(weather.low)
      ? t('brief.weather.highLow', { high: weather.high, low: weather.low })
      : t('brief.weather.high', { high: weather.high }));
  }
  if (Number.isFinite(weather.rain_chance) && weather.rain_chance >= 20) {
    parts.push(t('brief.weather.rainChance', { chance: weather.rain_chance }));
  }
  return parts.join(' · ');
}

/** "Slept 7h 20m" from minutes ("Alex slept 7h 20m" with a name); '' without. */
export function sleepLine(sleep, name = '') {
  const minutes = Math.round(Number(sleep?.minutes));
  if (!Number.isFinite(minutes) || minutes <= 0) return '';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  const duration = h && m
    ? t('brief.sleep.hoursMinutes', { hours: h, minutes: m })
    : h ? t('brief.sleep.hours', { hours: h }) : t('brief.sleep.minutes', { minutes: m });
  return name ? t('brief.sleep.whose', { name, duration }) : t('brief.sleep.line', { duration });
}

/** "Leave by 8:10 AM for Dentist · 25 min drive", "Sam leaves by …"; '' a quarter of an hour after. */
export function briefLeaveLine(leave, now = new Date(), states = null) {
  const at = Number(leave?.at_ms);
  if (!Number.isFinite(at) || at <= 0 || now.getTime() - at > 15 * 60_000) return '';
  // Gone once they have left, as leaveByLine.
  const person = leave.name && states?.[`person.${String(leave.name).trim().toLowerCase().replace(/\s+/g, '_')}`];
  if (person && person.state !== 'home') return '';
  const when = formatTime(new Date(at));
  const late = now.getTime() > at;
  const hasDrive = Number.isFinite(leave.minutes) && leave.minutes > 0;
  const key = 'brief.leave.'
    + (leave.name ? 'named' : 'unnamed')
    + (late ? 'Late' : '')
    + (leave.event ? 'For' : '')
    + (hasDrive ? 'Drive' : '');
  return t(key, {
    name: leave.name,
    time: when,
    event: leave.event,
    minutes: hasDrive ? Math.round(leave.minutes) : 0,
  });
}

/**
 * A person's drive times, compactly, from the brief's `commutes`: "Office 14
 * min · Downtown 19 min"; the one today's calendar names first and said as
 * where they go: "To Downtown today: 19 min · Office 14 min". '' without.
 */
export function commuteLine(commutes) {
  const places = (commutes ?? []).filter((c) => c?.name && Number.isFinite(c.minutes) && c.minutes > 0);
  if (!places.length) return '';
  return places.map((c, i) => t(i === 0 && c.today ? 'brief.commute.today' : 'brief.commute.place',
    { place: c.name, minutes: Math.round(c.minutes) })).join(' · ');
}

/**
 * A brief's events in the calendar shape the day's lines read (todayLines).
 * The brief has no ends: an all-day one lasts the day, a timed one counts as
 * under way for half an hour, and is not news after that.
 */
export function briefEvents(brief) {
  return (brief?.events ?? []).filter((event) => event?.title && event.start).map((event) => {
    if (event.all_day) {
      const day = String(event.start).slice(0, 10);
      const next = new Date(`${day}T12:00:00`);
      next.setDate(next.getDate() + 1);
      const end = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`;
      return { summary: event.title, start: { date: day }, end: { date: end } };
    }
    const end = new Date(new Date(event.start).getTime() + 30 * 60_000).toISOString();
    return { summary: event.title, start: { dateTime: event.start }, end: { dateTime: end } };
  });
}

/** The house's events and the brief's, once each (the same title at the same time). */
export function withBriefEvents(events = [], brief = null) {
  const key = (event) => `${String(event.summary ?? '').trim()}|${new Date(event.start?.dateTime ?? event.start?.date ?? event.start).getTime()}`;
  const seen = new Set(events.map(key));
  return [...events, ...briefEvents(brief).filter((event) => !seen.has(key(event)) && seen.add(key(event)))];
}

/**
 * One person's morning, as the window's lines ([icon, text]): the day's
 * weather (the forecast's own line when the face has one), how they slept,
 * when to leave, their first events, and notes for them. Pieces the brief
 * does not have are not lines.
 */
export function personBriefLines(brief, { now = new Date(), dayWeather = '', count = 2, states = null } = {}) {
  const out = [];
  const weather = dayWeather || briefWeatherLine(brief?.weather);
  if (weather) out.push(['weather', weather]);
  const slept = sleepLine(brief?.sleep);
  if (slept) out.push(['sleep', slept]);
  for (const leave of brief?.leave_by ?? []) {
    const text = briefLeaveLine(leave, now, states);
    if (text) out.push(['car', text]);
  }
  const commute = commuteLine(brief?.commutes);
  if (commute) out.push(['car', commute]);
  for (const text of todayLines(briefEvents(brief), now, count)) out.push(['calendar', text]);
  for (const note of (brief?.notes ?? []).slice(0, 2)) out.push(['textBox', isolate(note)]);
  return out;
}

/** "Alex" from a person's brief, for "Good morning, Alex"; '' for the house's. */
export function briefFirstName(brief) {
  return String(brief?.person?.name ?? '').trim().split(/\s+/)[0] ?? '';
}

/** Whose brief it is, by first name: everyone in the room's, the one person's, or nobody (the house's). */
export function briefNames(brief) {
  const people = brief?.people?.length ? brief.people : brief?.person ? [brief] : [];
  return people.map(briefFirstName).filter(Boolean);
}

/** "Alex", "Alex and Sam", "Alex, Sam and Kim"; '' for nobody. */
export function joinNames(names = []) {
  // Drawn ("Good morning, Alex and Sam"): each name isolated from the words around it.
  const shown = names.map(isolate);
  if (shown.length < 2) return shown.join('');
  return `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`;
}

const eventKey = (event) => `${String(event.summary ?? '').trim().toLowerCase()}|${new Date(event.start?.dateTime ?? event.start?.date ?? event.start).getTime()}`;

/**
 * Everyone in the room's morning (the bedroom, both in bed), as the window's
 * lines: the weather once, the house's events once (the face's own calendars
 * and the brief's shared ones), then each person's lines, named. `budget` is
 * how many lines past the weather the screen gives it, about what one person's
 * brief fills: the house's events take a third, and the people share the rest a
 * line at a time, each one's most useful first (when to leave, their first
 * event, how they slept, a note, more events), so nobody is crowded out and a
 * wall does not overflow. Drawn grouped by person, in the brief's order.
 */
export function roomBriefLines(brief, { now = new Date(), dayWeather = '', budget = 4, events = [], states = null } = {}) {
  const out = [];
  const weather = dayWeather || briefWeatherLine(brief?.weather);
  if (weather) out.push(['weather', weather]);
  const house = withBriefEvents(events, brief);
  const said = new Set(house.map(eventKey));
  const houseLines = todayLines(house, now, Math.max(1, Math.floor(budget / 3)));
  for (const text of houseLines) out.push(['calendar', text]);
  // Each person's lines as [priority, place, icon, text]: priority picks, place draws.
  const queues = (brief?.people ?? []).map((person) => {
    const name = briefFirstName(person);
    const shown = isolate(name);
    const lines = [];
    const slept = sleepLine(person.sleep, name);
    if (slept) lines.push([2, 0, 'sleep', slept]);
    for (const leave of person.leave_by ?? []) {
      const text = briefLeaveLine({ name, ...leave }, now, states);
      if (text) lines.push([0, 1, 'car', text]);
    }
    const commute = commuteLine(person.commutes);
    if (commute) lines.push([2, 1, 'car', name ? t('brief.commute.whose', { name, line: commute }) : commute]);
    const theirs = briefEvents(person).filter((event) => !said.has(eventKey(event)));
    todayLines(theirs, now, 3).forEach((text, i) => lines.push([i ? 4 : 1, 2 + i, 'calendar', name ? `${shown} · ${text}` : text]));
    (person.notes ?? []).slice(0, 2).forEach((note, i) => lines.push([i ? 5 : 3, 5 + i, 'textBox', name ? `${shown} · ${isolate(note)}` : isolate(note)]));
    return lines.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  });
  const taken = queues.map(() => []);
  let left = budget - houseLines.length;
  for (let round = 0; left > 0 && queues.some((lines) => lines.length > round); round += 1) {
    queues.forEach((lines, i) => {
      if (left > 0 && lines[round]) {
        taken[i].push(lines[round]);
        left -= 1;
      }
    });
  }
  for (const lines of taken) {
    for (const [, , icon, text] of lines.sort((a, b) => a[1] - b[1])) out.push([icon, text]);
  }
  return out;
}

/**
 * The trip countdown's line (backend trips/): "Vietnam in 4 days", "Vietnam ·
 * day 3 of 15". The server says it; the brief's copy stands in until the
 * countdown's own read answers. '' with no trip.
 */
export function tripLine(trip, brief = null) {
  return String(trip?.text ?? brief?.trip ?? '').trim();
}

/**
 * Trash day (backend standalone/trash.py, #157): "Trash goes out tomorrow"
 * from the evening before, "Trash and recycling day today" on the day, and
 * "…, moved for a holiday" when one moved it. '' when the server says nothing
 * is due.
 */
export function trashLine(trash) {
  if (trash?.when !== 'today' && trash?.when !== 'tomorrow') return '';
  const line = t(`trash.${trash.when}`, { recycling: trash.recycling ? 'yes' : 'no' });
  // A holiday moved it a day (#136): said, so nobody puts the bins out on the usual day.
  return trash.moved ? t('trash.moved', { line }) : line;
}

/**
 * The household's countdowns (backend standalone/countdowns.py), soonest
 * first: "Mia's birthday in 4 days", "Tomorrow: Lisbon", "Today: Mia's
 * birthday". At most `max` lines; [] with none showing.
 */
export function countdownLines(countdowns, max = 1) {
  const out = [];
  for (const item of Array.isArray(countdowns) ? countdowns : []) {
    const title = isolate(`${item?.emoji ? `${item.emoji} ` : ''}${String(item?.title ?? '').trim()}`);
    const days = Number(item?.days);
    if (!String(item?.title ?? '').trim() || !Number.isFinite(days) || days < 0) continue;
    out.push(days === 0 ? t('countdown.today', { title })
      : days === 1 ? t('countdown.tomorrow', { title })
      : t('countdown.in', { title, count: days }));
    if (out.length >= max) break;
  }
  return out;
}
