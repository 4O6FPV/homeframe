/**
 * The built-in drawings a routine's step can carry (#136): brush teeth, get
 * dressed, pack the bag. A child who cannot read yet follows the picture.
 *
 * Drawn in the icon set's own language (core/icons.js: a 24-unit box, one
 * stroked path, round caps), a few of them the set's own glyphs under the
 * name a routine would call them. A step stores the name ("icon:teeth",
 * backend chores/model.py `Routine.pictures`); a name this build does not
 * draw shows no picture, so the list can grow without a migration.
 */

import { ICONS } from './icons.js';

const s = (d) => ({ d, stroke: true });

export const ROUTINE_ICONS = {
  // A toothbrush: the handle, the head, the bristles.
  teeth: s('M3.6 15.6h9.6M13.2 13.8h7.2v3.6h-7.2ZM14.8 13.8v-2.6M16.8 13.8v-2.6M18.8 13.8v-2.6'),
  // A T-shirt: getting dressed, pajamas.
  clothes: s('M8.5 4.5 4 7.5l1.8 3.2L8 9.6v9.9h8V9.6l2.2 1.1L20 7.5l-4.5-3a3.5 3.5 0 0 1-7 0Z'),
  // A backpack, with its handle and front pocket.
  backpack: s('M7.5 8.6a4.5 4.5 0 0 1 9 0v10.1a.8.8 0 0 1-.8.8H8.3a.8.8 0 0 1-.8-.8ZM9.8 4.9a2.2 2.2 0 0 1 4.4 0M9.6 14h4.8v3.1H9.6Z'),
  // An open book: story time, reading, homework.
  book: s('M12 7v12M12 7a1.5 1.5 0 0 0-1.5-1.5h-6v12h6A1.5 1.5 0 0 1 12 19M12 7a1.5 1.5 0 0 1 1.5-1.5h6v12h-6A1.5 1.5 0 0 0 12 19'),
  // A bathtub with its tap.
  bath: s('M3.5 12.5h17v2a4.5 4.5 0 0 1-4.5 4.5H8a4.5 4.5 0 0 1-4.5-4.5ZM6 12.5V6.2a1.7 1.7 0 0 1 3.4 0M7 19l-.8 1.6M17 19l.8 1.6'),
  // A bed, seen from the side, with its pillow.
  bed: s('M3.5 18.5v-11M3.5 14.5h17v4M20.5 14.5v-2.2a2.3 2.3 0 0 0-2.3-2.3h-6.7v4.5M7.3 12.3a1.5 1.5 0 1 0 0-3a1.5 1.5 0 0 0 0 3Z'),
  // A glass of water.
  drink: s('M7 4.5h10l-1.2 15H8.2ZM7.4 9.5h9.2'),
  // The sun: wake up, get out of bed.
  sun: s('M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8ZM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4'),
  // A heart: a hug, a kiss goodnight.
  hug: s('M12 19.5s-7-4.3-7-9.4a3.9 3.9 0 0 1 7-2.3a3.9 3.9 0 0 1 7 2.3c0 5.1-7 9.4-7 9.4Z'),
  // A tap and a drop: wash hands, wash your face.
  wash: s('M4.5 4.5v4.5M4.5 6.5h7a2 2 0 0 1 2 2v1.5M13.5 13.2s-2.2 2.6-2.2 4.1a2.2 2.2 0 0 0 4.4 0c0-1.5-2.2-4.1-2.2-4.1Z'),
  // The icon set's own, under a routine's names.
  eat: ICONS.food,
  moon: ICONS.sleep,
  music: ICONS.music,
  lights: ICONS.light,
  door: ICONS.door,
  tidy: ICONS.checkboxMarked,
  home: ICONS.home,
};

/** The names, in the order the admin offers them. */
export const ROUTINE_ICON_NAMES = Object.keys(ROUTINE_ICONS);

/** The drawing for a step's `{ icon: name }`, or null where this build has none. */
export function routineIcon(name) {
  return Object.hasOwn(ROUTINE_ICONS, name) ? ROUTINE_ICONS[name] : null;
}
