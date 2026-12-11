/**
 * A pet's meals (#157): whether it has been fed for the meal it is on now.
 *
 * The server sends each pet's feedings today (`fed`: `{ at, by, by_name }`,
 * oldest first) and, where the house set them, its meal times (`meals`:
 * "HH:MM", in order). With meal times the "fed" mark starts again at each
 * meal; a feeding up to an hour early counts for the meal it comes before.
 * With none, a feeding lasts the day, as it always did.
 */

/** A feeding this long before a meal time is that meal's. */
export const EARLY_MINUTES = 60;

const minutesOf = (hhmm) => {
  const [h, m] = String(hhmm).split(':').map(Number);
  return h * 60 + m;
};

/**
 * Where a pet's day stands at `now`:
 * `{ fed, last, next, waiting }`. `fed`: fed for the meal it is on now (or
 * today, with no meal times). `last`: that feeding, or null. `next`: the next
 * meal time today ("HH:MM") or null. `waiting`: not fed, and no meal is due
 * yet (before the first one's time).
 */
export function petMeal(pet, now = new Date()) {
  const fed = Array.isArray(pet?.fed) ? pet.fed : [];
  const meals = (Array.isArray(pet?.meals) ? pet.meals : []).map(minutesOf).filter(Number.isFinite).sort((a, b) => a - b);
  if (!meals.length) {
    const last = fed[fed.length - 1] ?? null;
    return { fed: Boolean(last), last, next: null, waiting: false };
  }
  const at = now.getHours() * 60 + now.getMinutes();
  // The meal it is on: the latest one whose early window has opened.
  let on = -1;
  meals.forEach((meal, index) => { if (at >= meal - EARLY_MINUTES) on = index; });
  const from = on < 0 ? 0 : Math.max(0, meals[on] - EARLY_MINUTES);
  const mine = fed.filter((f) => {
    const when = new Date(f.at);
    return when.getHours() * 60 + when.getMinutes() >= from;
  });
  const last = mine[mine.length - 1] ?? null;
  const ahead = meals.find((meal) => meal > at);
  const pad = (n) => String(n).padStart(2, '0');
  return {
    fed: Boolean(last),
    last,
    next: ahead === undefined ? null : `${pad(Math.floor(ahead / 60))}:${pad(ahead % 60)}`,
    waiting: !last && (on < 0 || at < meals[on]),
  };
}
