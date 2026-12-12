/**
 * One class name, one component.
 *
 * CSS has a single global namespace and no import graph, so two modules can
 * each invent `.hd-rooms` and neither will ever know. This has now happened
 * three times in one project:
 *
 *   - `.hd-status` was the connection pill; the summary strip reused it and
 *     rendered as a 166x1080 lozenge down the middle of the dashboard.
 *   - `.hd-group__count` was the group tile's percentage readout; the group
 *     editor reused it and put its entity count 46px above its own row.
 *   - `.hd-rooms` was the speaker list in the media screen; the room rail
 *     reused it, inherited `flex-direction: column`, and stacked nine pills
 *     inside a 40px strip so only the first was visible.
 *
 * Every one took a DOM probe to find, because the markup was right and the CSS
 * was right — they just belonged to different components. The
 * admin-versus-runtime check catches this across those two stylesheets; this
 * one catches it *within* the runtime, where the collisions actually happened.
 *
 * Scoped to class names used as a *component root* — `class: 'hd-x'` on an
 * element being built. Modifier and child classes are shared on purpose all
 * over the place, and flagging those would make the check noise.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { dirname } from 'node:path';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

/**
 * Names two components may legitimately both build.
 *
 * Shared *scaffolding*, produced by a helper that several widgets call, rather
 * than two components that happen to have chosen the same word.
 */
const SHARED_SCAFFOLDING = new Set([
  // The window sheets' one empty-state line (window.css `.hd-win__empty`):
  // a sheet's empty words, styled once, written by the calendar and the rooms.
  'hd-win__empty',
  // The window sheets' leading time column (window.css `.hd-win__agenda-time`):
  // a calendar row's time and a forecast row's day, one column style. Both
  // sheets were one module until the calendar's code went on demand.
  'hd-win__agenda-time',
  // A custom tile's card (#42, pages/window-custom.js) is the room's tile card
  // and its label, drawn by the board, with a frame where the value would be.
  'hd-win__tile',
  'hd-win__tile-label',
  'hd-tile',
  'hd-tile__icon',
  'hd-tile__header',
  'hd-tile__labels',
  'hd-tile__name',
  'hd-tile__value',
  // The foot slot `createTile` hands out lazily (`refs.foot`): one shared
  // scaffold node, so the widgets that align their last line all build it.
  'hd-tile__foot',
  'hd-widget',
  'hd-slider',
  'hd-slider__fill',
  'hd-iconbtn',
  'hd-btn',
  'hd-overlay',
  'hd-sheet',
  'hd-detail__section',
  'hd-detail__label',
  'hd-detail__split',
  'hd-detail__dial',
  'hd-detail__ringtap',
  'hd-entity-list',
  // One component with two call sites, which is the distinction this test
  // exists to draw. The logbook is rendered both inside the entity detail
  // screen and as a widget of its own; the empty line is shared across every
  // detail body. Neither is two components that happened to choose the same
  // word.
  'hd-logbook',
  'hd-logbook__entry',
  'hd-logbook__what',
  'hd-logbook__when',
  'hd-detail__empty',
  'hd-select',
  // The one styled text field (see runtime.css "text inputs, dates,
  // dropdowns"): every widget that takes typed input is meant to build it, so
  // two widgets building it is the design, not a collision.
  'hd-input',
]);

function sourceFiles(dir, found = []) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      sourceFiles(path, found);
    } else if (name.endsWith('.js') && !name.endsWith('.test.js')) {
      found.push(path);
    }
  }
  return found;
}

/** Class names this file builds an element with. */
function rootClassesIn(path) {
  const source = readFileSync(path, 'utf8');
  const names = new Set();
  // `class: 'hd-x'` and `class: ['hd-x', ...]` — the two shapes `el()` takes.
  for (const match of source.matchAll(/class:\s*(?:\[\s*)?'(hd-[\w-]+)'/g)) {
    names.add(match[1]);
  }
  return names;
}

describe('component root class names', () => {
  it('are not claimed by two different modules', () => {
    const owners = new Map();
    for (const path of sourceFiles(here)) {
      for (const name of rootClassesIn(path)) {
        if (SHARED_SCAFFOLDING.has(name)) continue;
        if (!owners.has(name)) owners.set(name, []);
        owners.get(name).push(path.slice(here.length + 1));
      }
    }

    const collisions = [...owners]
      .filter(([, files]) => files.length > 1)
      .map(([name, files]) => `${name}: ${files.join(', ')}`)
      .sort();

    expect(
      collisions,
      'one class name built by two modules — rename one, or add it to ' +
        'SHARED_SCAFFOLDING if it really is produced by a shared helper',
    ).toEqual([]);
  });

  it('finds enough to be worth asserting', () => {
    // Without this, a bad path makes the check above pass by finding nothing.
    const files = sourceFiles(here);
    expect(files.length).toBeGreaterThan(20);
    expect(rootClassesIn(join(here, 'widgets', 'rooms.js')).has('hd-rooms')).toBe(true);
  });
});
