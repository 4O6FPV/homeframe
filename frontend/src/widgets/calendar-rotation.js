/**
 * A person's shift rotation on the family calendar (#129): "4 on, 4 off",
 * "2 days, 2 nights, 4 off", kept on their People record (backend
 * models/shift_rotation.py) and shown as a light band in their column, and a line
 * under each day of the list.
 *
 * Counted in calendar days from the rotation's start, by each day's date (UTC
 * midnights of the two dates), never by 24-hour spans: on the day the clocks
 * change a day is 23 or 25 hours long, and dividing by 24 hours put the whole
 * pattern a day out from then on. The cycle runs back before its start too.
 */

const DAY_MS = 86400_000;

/** The label of the step `day` (a local Date) falls in, or ''. */
export function shiftOn(rotation, day) {
  const steps = Array.isArray(rotation?.steps) ? rotation.steps.filter((step) => Number(step?.days) > 0) : [];
  const found = /^(\d{4})-(\d\d)-(\d\d)$/.exec(String(rotation?.start ?? ''));
  if (!found || !steps.length || !(day instanceof Date) || Number.isNaN(day.getTime())) return '';
  const length = steps.reduce((sum, step) => sum + Number(step.days), 0);
  const from = Date.UTC(Number(found[1]), Number(found[2]) - 1, Number(found[3]));
  const to = Date.UTC(day.getFullYear(), day.getMonth(), day.getDate());
  let offset = ((Math.round((to - from) / DAY_MS) % length) + length) % length;
  for (const step of steps) {
    if (offset < Number(step.days)) return String(step.label ?? '').trim();
    offset -= Number(step.days);
  }
  return '';
}

/** A lane's shift on a day: its person's rotation, '' for a lane with none. */
export const laneShift = (lane, day) => (lane?.rotation ? shiftOn(lane.rotation, day) : '');

/** The day's shifts, lane by lane: each lane's name, its color and the label, for those with one. */
export function dayShifts(lanes, day, hidden = null) {
  return (lanes ?? [])
    .filter((lane) => !hidden || !lane.calendars.every((id) => hidden.has(id)))
    .map((lane) => ({ name: lane.name, colour: lane.colour, label: laneShift(lane, day) }))
    .filter((shift) => shift.label);
}
