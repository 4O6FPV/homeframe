/**
 * Tonight's dinner, as the window's glance says it (pages/window-meals.js).
 * Apart from the meal plan's page (./meals.js), which is loaded on demand
 * (./kitchen.js): the glance is on every window face from the start.
 */

/** A date as the house's calendar has it: "2026-11-02", in local time. */
export function isoDay(date) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/**
 * The glance's line about dinner (pages/window-glance.js): "Tonight: Chili" in
 * the morning brief — what to take out of the freezer — and "Dinner: Chili"
 * through the afternoon and evening. Nothing once dinner is over, and nothing
 * when nothing is planned: an empty line is not news.
 */
export function dinnerLine(dinner, { morning = false, now = new Date(), from = '14:00', until = '21:00' } = {}) {
  const name = dinner?.title || dinner?.recipe?.name;
  if (!name) return '';
  if (morning) return `Tonight: ${name}`;
  const hhmm = now.toTimeString().slice(0, 5);
  return hhmm >= from && hhmm < until ? `Dinner: ${name}` : '';
}
