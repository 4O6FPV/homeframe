/**
 * The demo's clock: the captured house moved to now, and the parts of it that
 * hang on the visitor's own day (the calendar, the forecast, the sun) made
 * fresh, in the visitor's time zone, so the demo is the same house at any hour
 * and in any country.
 */

const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 86_400_000;

/**
 * A function moving a captured value to now: every timestamp in it (ISO
 * strings, epoch seconds and milliseconds near the capture) by how long ago the
 * capture was, dates by whole days, so "checked in 10 s ago" stays 10 s ago.
 */
export function shifter(capturedAt, now = Date.now()) {
  const at = Date.parse(capturedAt);
  if (!Number.isFinite(at)) return (value) => value;
  const delta = now - at;
  const days = Math.round(delta / DAY_MS);
  const nearMs = (n) => Math.abs(n - at) < 120 * DAY_MS;
  const nearS = (n) => Math.abs(n * 1000 - at) < 120 * DAY_MS;
  const shift = (value) => {
    if (Array.isArray(value)) return value.map(shift);
    if (value && typeof value === 'object') {
      const out = {};
      for (const [key, inner] of Object.entries(value)) out[key] = shift(inner);
      return out;
    }
    if (typeof value === 'string') {
      if (ISO.test(value)) {
        const t = Date.parse(value);
        if (!Number.isFinite(t)) return value;
        // Keep the shape the server wrote: UTC with its offset.
        return new Date(t + delta).toISOString().replace('Z', value.endsWith('Z') ? 'Z' : '+00:00');
      }
      if (DAY.test(value)) {
        const t = Date.parse(`${value}T12:00:00Z`);
        return new Date(t + days * DAY_MS).toISOString().slice(0, 10);
      }
      return value;
    }
    if (typeof value === 'number' && value > 1e9) {
      if (value > 1e12 && nearMs(value)) return value + delta;
      if (value < 1e11 && nearS(value)) return value + delta / 1000;
    }
    return value;
  };
  return shift;
}

/** Midnight today, the visitor's own, plus `days`, at `hour:minute`. */
function local(days, hour = 0, minute = 0, from = new Date()) {
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate() + days, hour, minute);
  return d;
}

const dateOnly = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** The demo house's calendars (demo/house.py `_events`), on the visitor's days. */
export function calendarEvents(now = new Date()) {
  const at = (days, hour, minute = 0) => local(days, hour, minute, now).toISOString();
  const allDay = (days) => dateOnly(local(days, 0, 0, now));
  const event = (uid, summary, start, end, location = '', entity = 'calendar.family') => ({
    uid, summary, start, end, description: '', location, entity_id: entity,
  });
  return [
    event('f1', 'Dentist (Sam)', at(0, 15, 30), at(0, 16, 15), 'Main Street Clinic'),
    event('f2', 'Dinner with the neighbors', at(0, 19), at(0, 21)),
    event('f3', 'Trash out', allDay(1), allDay(2)),
    event('f4', 'Swimming lesson (Jamie)', at(1, 17), at(1, 18), 'Leisure Center'),
    event('f5', 'Book club', at(2, 20), at(2, 22)),
    event('f6', 'Grandparents visit', allDay(5), allDay(7)),
    event('s1', 'School trip: science museum', at(1, 9), at(1, 15), '', 'calendar.school'),
    event('s2', "Parents' evening", at(3, 18), at(3, 19, 30), '', 'calendar.school'),
  ];
}

/** Events between two instants, for the calendars asked for. */
export function eventsBetween(entityIds, start, end, now = new Date()) {
  const from = Date.parse(start);
  const to = Date.parse(end);
  const want = new Set(entityIds);
  return calendarEvents(now).filter((event) => {
    if (want.size && !want.has(event.entity_id)) return false;
    const s = Date.parse(event.start.length === 10 ? `${event.start}T00:00:00` : event.start);
    const e = Date.parse(event.end.length === 10 ? `${event.end}T00:00:00` : event.end);
    return (!Number.isFinite(from) || e > from) && (!Number.isFinite(to) || s < to);
  });
}

const CONDITIONS = ['partlycloudy', 'sunny', 'rainy', 'cloudy', 'sunny', 'partlycloudy', 'rainy'];

/** The demo house's forecast (demo/house.py `_forecasts`), from now. */
export function forecast(type, now = new Date()) {
  if (type === 'hourly') {
    return Array.from({ length: 24 }, (_, i) => {
      const d = new Date(now.getTime() + i * 3_600_000);
      d.setMinutes(0, 0, 0);
      const hour = d.getHours();
      const warm = hour >= 11 && hour <= 17 ? 2 : hour >= 22 || hour <= 5 ? -3 : 0;
      return { datetime: d.toISOString(), condition: i < 6 ? 'partlycloudy' : 'cloudy', temperature: 12 + warm, precipitation_probability: 10 };
    });
  }
  return Array.from({ length: 7 }, (_, i) => ({
    datetime: local(i, 12, 0, now).toISOString(),
    condition: CONDITIONS[i],
    temperature: 13 + (i % 3),
    templow: 5 + (i % 2),
    precipitation_probability: CONDITIONS[i] === 'rainy' ? 60 : 10,
  }));
}

/** Whether the sun is up at the demo house: the visitor's 07:00 to 18:30. */
export function sunUp(now = new Date()) {
  const minutes = now.getHours() * 60 + now.getMinutes();
  return minutes >= 7 * 60 && minutes < 18 * 60 + 30;
}
