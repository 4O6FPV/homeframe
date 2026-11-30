/**
 * Every board spec runs under a pinned clock.
 *
 * The runtime has a phase, and a spec that opens a board without pinning the
 * clock measures a different board after sunset than at noon — three of them
 * failed at night on a pristine HEAD while every unit suite was green. The
 * fix is `pinAfternoon(page)` from e2e/fixtures/clock.mjs before every
 * `/dashboards/` goto; this is what keeps the next spec from forgetting it.
 *
 * It reports what it examined as well as what it found (the exemptions-eat-
 * the-check rule): a census that matched no spec would pass for the wrong
 * reason, so the count of board specs is pinned to a floor.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

const E2E = resolve(import.meta.dirname, '..', 'e2e');

const specs = readdirSync(E2E)
  .filter((name) => name.endsWith('.spec.mjs'))
  .map((name) => ({ name, source: readFileSync(join(E2E, name), 'utf8') }));

/** A spec that opens a board: it navigates to /dashboards/ or the short-cards sheet. */
const boardSpecs = specs.filter(
  ({ source }) => source.includes('/dashboards/') || source.includes('short-cards.html'),
);

const PINS = ['pinAfternoon(', 'page.clock.install('];

describe('every board spec pins the clock', () => {
  it('examines the board specs, not an empty list', () => {
    // Fourteen as of 2026-09-15. A drop below ten means the detection above
    // stopped matching, not that the suite shrank.
    expect(boardSpecs.length).toBeGreaterThanOrEqual(10);
  });

  it('pins the clock before opening a board', () => {
    const unpinned = boardSpecs
      .filter(({ source }) => !PINS.some((pin) => source.includes(pin)))
      .map(({ name }) => name);
    expect(
      unpinned,
      'a board spec without pinAfternoon(page) measures a different board after sunset',
    ).toEqual([]);
  });

  it('imports the helper it calls', () => {
    const missing = specs
      .filter(({ source }) => source.includes('pinAfternoon('))
      .filter(({ source }) => !/from '\.\/fixtures\/clock\.mjs'/.test(source))
      .map(({ name }) => name);
    expect(missing).toEqual([]);
  });

  it('pins before the first goto, never after', () => {
    // A pin after navigation is an init script that never ran: the page is
    // already on the wall-clock. Every helper call has to precede the first
    // goto in the same function body, which this approximates by position in
    // the file for specs whose only pin is in a shared open() helper.
    const late = boardSpecs
      .filter(({ source }) => source.includes('pinAfternoon('))
      .filter(({ source }) => {
        const firstPin = source.indexOf('pinAfternoon(');
        const firstGoto = source.indexOf('.goto(');
        return firstGoto !== -1 && firstGoto < firstPin;
      })
      .map(({ name }) => name);
    expect(late, 'pinAfternoon(page) must run before the first goto').toEqual([]);
  });
});
