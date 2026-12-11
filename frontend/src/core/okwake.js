/**
 * The ok-to-wake clock's stages (#136): which picture a child's screen shows.
 *
 * `night` (a moon) from the night face's start, `almost` (a sun coming up)
 * for the last minutes before the wake time, `ok` (a full sun) from the wake
 * time for as long as the household set. Outside those the clock has no say.
 *
 * The server works the same answer out (backend rules/okwake.py) and rests
 * the screen for it; the page is handed the numbers with that rest and turns
 * the picture itself, by its own clock corrected to the server's, so a server
 * that cannot be reached at the wake time does not hold the sun back.
 *
 * Times are "HH:MM" on the wall clock, read in this screen's time zone (the
 * house's: a bedside screen is in the house), and built with `new Date(y, m,
 * d, h, min)`, so "07:00" is seven on the morning the clocks change as on any
 * other. Which wake time applies is the morning's: Saturday's and Sunday's
 * are the weekend's, whatever evening the night began on.
 *
 * Pure: no DOM, no clock of its own.
 */

export const STAGES = ['night', 'almost', 'ok'];

function hhmm(value) {
  const match = /^(\d{1,2}):(\d{2})$/.exec(String(value ?? ''));
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  return hours < 24 && minutes < 60 ? [hours, minutes] : null;
}

function minutes(value, most) {
  const number = Math.round(Number(value));
  return Number.isFinite(number) ? Math.min(most, Math.max(0, number)) : 0;
}

/** Whether `schedule` has what a night needs: a start and both wake times. */
export function validSchedule(schedule) {
  return Boolean(schedule && hhmm(schedule.start) && hhmm(schedule.weekday) && hhmm(schedule.weekend));
}

/**
 * The night that ends on the morning of `day` (a local Date; only its date is
 * read): `{ start, almost, wake, end }` in epoch ms, or null.
 */
export function okWakeWindow(schedule, day) {
  if (!validSchedule(schedule)) return null;
  const weekend = day.getDay() === 0 || day.getDay() === 6;
  const [wakeHours, wakeMinutes] = hhmm(weekend ? schedule.weekend : schedule.weekday);
  const [startHours, startMinutes] = hhmm(schedule.start);
  const at = (offset, hours, mins) =>
    new Date(day.getFullYear(), day.getMonth(), day.getDate() + offset, hours, mins, 0, 0).getTime();
  const wake = at(0, wakeHours, wakeMinutes);
  let start = at(0, startHours, startMinutes);
  // The evening before, the usual case: 19:00 for a 07:00 wake.
  if (start >= wake) start = at(-1, startHours, startMinutes);
  const almost = Math.max(start, wake - minutes(schedule.almost_minutes, 60) * 60_000);
  const end = wake + Math.max(1, minutes(schedule.ok_minutes, 240)) * 60_000;
  return { start, almost, wake, end };
}

/** This morning's night and tomorrow morning's, in that order. */
export function okWakeWindows(schedule, nowMs) {
  const now = new Date(nowMs);
  return [0, 1]
    .map((offset) => okWakeWindow(schedule, new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset, 12)))
    .filter(Boolean);
}

/** The stage at `nowMs` by the clock alone: 'night', 'almost', 'ok' or null. */
export function okWakeStage(schedule, nowMs) {
  for (const window of okWakeWindows(schedule, nowMs)) {
    if (nowMs < window.start || nowMs >= window.end) continue;
    if (nowMs >= window.wake) return 'ok';
    return nowMs >= window.almost ? 'almost' : 'night';
  }
  return null;
}

/**
 * The picture to show while the server has this screen resting on the clock.
 *
 * Inside a night it is the clock's own stage. Outside one the server knows
 * something the clock does not: the room went to sleep before the start (the
 * moon, early), or the OK time has just run out and the word that it has is
 * late or lost (the sun stays). Whichever edge is nearer says which.
 */
export function okWakeFace(schedule, nowMs) {
  const stage = okWakeStage(schedule, nowMs);
  if (stage) return stage;
  const windows = okWakeWindows(schedule, nowMs);
  if (!windows.length) return null;
  const ended = Math.max(...windows.map((w) => (w.end <= nowMs ? w.end : -Infinity)));
  const upcoming = Math.min(...windows.map((w) => (w.start > nowMs ? w.start : Infinity)));
  return nowMs - ended < upcoming - nowMs ? 'ok' : 'night';
}
