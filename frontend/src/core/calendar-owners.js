/**
 * Whose calendar is whose, and which of them this screen is showing (#57).
 *
 * A wall calendar with a color per calendar stops working past two people:
 * nobody remembers that teal is Sam's. So the calendar is drawn by *lane*,
 * a person or a calendar with a name, and the same lanes give the legend, the
 * side-by-side columns and the show/hide toggles their entries.
 *
 * This file is what a screen loads at start: the colors and the loader. The
 * lanes, the legend, the toggles' state and the side-by-side view are
 * widgets/calendar-people.js, fetched the first time a calendar of more than
 * one calendar is drawn (NFR-2: the start-up budget has no room for them).
 *
 * The mapping is the one the admin already keeps (People → a person's
 * calendars, and their color): no second list to keep in step.
 *
 *   - A calendar one person owns is that person's lane, in their color.
 *   - Once anybody owns a calendar, every calendar nobody (or more than one
 *     person) owns is the household's: one "Family" lane. A house calendar,
 *     the bins, the school holidays: things everyone shares.
 *   - With no one mapped at all, each calendar is its own lane, named and
 *     colored as it always was: a house that never set people up still gets
 *     a legend that says which color is which calendar.
 *
 * What a screen hides is per screen and for a while: tapping a lane off keeps
 * it off on this screen (the tile and the full calendar agree) until the
 * screen next rests, then it is back to the board's own default
 * (`Dashboard.calendar_hidden`, Setup → the board → This room). A busy work
 * calendar hidden for the afternoon should not stay hidden for a month
 * because nobody remembered which wall it was hidden on.
 */

import { lazyPart } from './lazy.js';

/** Distinct hues spaced around the wheel; stable per calendar entity. */
const PALETTE = [
  '#4b8bf5', '#f5a524', '#3fb950', '#e8595c',
  '#a371f7', '#31c7c7', '#f778ba', '#d29922',
];

export const HEX = /^#[0-9a-f]{6}$/i;

/** A calendar's own color (Homeframe's linked calendars carry one: backend
 * standalone/), else one hashed from its entity so it is stable without setup. */
export function colourFor(entityId, own = '') {
  if (typeof own === 'string' && HEX.test(own)) return own;
  const id = String(entityId ?? '');
  let hash = 0;
  for (let index = 0; index < id.length; index += 1) {
    hash = (hash * 31 + id.charCodeAt(index)) >>> 0;
  }
  return PALETTE[hash % PALETTE.length];
}

// --- the family view, fetched when first needed --------------------------

/* A part of the runtime (core/lazy.js): fetched ahead in idle time after the
 * first paint like the others, so it is usually in before anyone looks; its
 * stylesheet and words with it. */
const family = lazyPart('family calendar', () => import('../widgets/calendar-people.js')
  .then(async (module) => {
    await module.styled();
    return module;
  }));

/** The lanes, legend and side-by-side view (widgets/calendar-people.js) once
 * loaded, else null. A calendar of one calendar never needs them. */
export function familyView() {
  return family.loaded;
}

/**
 * Fetch them (the code, its stylesheet and its words), once. An on-demand
 * chunk, not part of what a screen loads at start (NFR-2).
 */
export function loadFamilyView() {
  return family.load();
}
