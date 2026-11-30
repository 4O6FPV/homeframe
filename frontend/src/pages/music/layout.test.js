/**
 * The music face's side column, and music mode's player grids, cannot draw
 * one part over another.
 *
 * jsdom has no layout, so this pins the stylesheet's shape — the thing that
 * broke. USER-REPORTED (a photograph of the kitchen, 2026-11-26): after a
 * search the "Play in" chips, the volume and the result rows were painted on
 * top of each other. The side was a grid of three counted rows (search,
 * rooms, results) holding five children; the filter row pushed the rooms into
 * the shrinking `minmax(0, 1fr)` track and they overflowed over the results.
 */

import { describe, expect, it, vi } from 'vitest';

import { readRuntimeCss } from '../../../tools/runtime-css.mjs';
import { createMusicFace } from './face.js';

const css = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');

/** Every declaration block whose selector list contains `selector` exactly. */
function blocksFor(selector) {
  const out = [];
  for (const match of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = match[1].split(',').map((s) => s.trim());
    if (selectors.includes(selector)) out.push(match[2]);
  }
  return out;
}

const ctx = () => ({
  states: {},
  dashboard: { media_players: [] },
  notify: () => {},
  api: {
    musicStatus: async () => ({ available: true }),
    musicPlayers: async () => ({ players: [] }),
    musicLibrary: async () => ({ results: {} }),
    musicSearch: async () => ({ results: {} }),
  },
});

describe('the music face side column', () => {
  it('is a flex column, never a grid of counted rows', () => {
    const side = blocksFor('.hd-musicface__side').join(';');
    expect(side).toMatch(/display:\s*flex/);
    expect(side).toMatch(/flex-direction:\s*column/);
    expect(side).not.toMatch(/grid-template-rows/);
  });

  it('keeps every child at its own height, and only the results grow', () => {
    expect(blocksFor('.hd-musicface__side > *').join(';')).toMatch(/flex:\s*none/);
    expect(blocksFor('.hd-musicface__side > .hd-musicface__results').join(';')).toMatch(/flex:\s*1 1 auto/);
    // Nothing in the column takes itself out of the flow to sit over the rows.
    for (const part of ['.hd-musicface__where', '.hd-musicface__filters', '.hd-musicopts', '.hd-musicface__results']) {
      expect(blocksFor(part).join(';')).not.toMatch(/position:\s*(absolute|fixed)/);
    }
  });

  it('has the five parts the column was not counting (and the voice room choice, hidden)', () => {
    const face = createMusicFace(ctx());
    const side = face.root.querySelector('.hd-musicface__side');
    expect([...side.children].map((child) => child.className.split(' ')[0])).toEqual([
      'hd-search', 'hd-voice__rooms', 'hd-musicface__filters', 'hd-musicface__where', 'hd-musicface__results', 'hd-musicopts',
    ]);
    face.destroy();
  });
});

describe('music mode places every part of the player', () => {
  for (const layout of ['compact', 'minimal']) {
    it(`${layout}: each part of the player grid has its own area`, () => {
      for (const part of ['art', 'meta', 'transport', 'volrow']) {
        const blocks = blocksFor(`.hd-mm[data-layout='${layout}'] .hd-mm__${part}`).join(';');
        expect(blocks, `${layout} ${part}`).toMatch(/grid-area:/);
      }
      const progress = blocksFor(`.hd-mm[data-layout='${layout}'] .hd-mm__progress`).join(';');
      expect(progress).toMatch(/grid-area:|display:\s*none/);
    });
  }

  it('the two-column screen has two columns for its two children', () => {
    expect(blocksFor(".hd-mm[data-columns='2'] .hd-mm__live").join(';')).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\) minmax\(0, 1.1fr\)/);
    expect(css).not.toMatch(/\.hd-mm[^{]*\{[^}]*grid-template-rows/);
  });
});

describe('a search takes the face (the kitchen, 2026-11-26: "not all crunched")', () => {
  it('steps the library aside and folds where it plays to one line while searching', () => {
    expect(blocksFor(".hd-musicface[data-searching='true'] > .hd-musicstart").join(';')).toMatch(/display:\s*none/);
    expect(css).toMatch(/\.hd-musicface\[data-searching='true'\]:not\(\[data-rooms='open'\]\) \.hd-musicface__where\s*>\s*:not\(\.hd-musicface__summary/);
    expect(blocksFor('.hd-musicface__summary').join(';')).toMatch(/display:\s*none/);
    // The keys up: nothing but the field, the filters and the results.
    expect(css).toMatch(/:root\.hd-kbd-open \.hd-musicface\[data-searching='true'\]:not\(\[data-rooms='open'\]\) \.hd-musicface__where\s*\{\s*display:\s*none/);
  });

  it('is searching while the field has the caret or a query, and not after Clear', async () => {
    const face = createMusicFace(ctx());
    document.body.append(face.root);
    expect(face.root.dataset.searching).toBe('false');
    face._field.focus();
    face._field.dispatchEvent(new Event('focus'));
    expect(face.root.dataset.searching).toBe('true');
    face._field.value = 'harbour';
    face._field.dispatchEvent(new Event('input', { bubbles: true }));
    face._field.blur();
    face._field.dispatchEvent(new Event('blur'));
    expect(face.root.dataset.searching).toBe('true');
    const clear = face.root.querySelector('.hd-musicface__clear');
    expect(clear.hidden).toBe(false);
    // A later tap than the one that focused the field (core/keyboard.js ghost click).
    const later = Date.now() + 2000;
    const now = vi.spyOn(Date, 'now').mockReturnValue(later);
    clear.click();
    now.mockRestore();
    expect(face._field.value).toBe('');
    expect(face.root.dataset.searching).toBe('false');
    face.destroy();
    face.root.remove();
  });

  it('opens the room chips again from its one line, and says where it plays', () => {
    const face = createMusicFace(ctx());
    face._field.dispatchEvent(new Event('focus'));
    const summary = face.root.querySelector('.hd-musicface__summary');
    expect(summary.textContent).toMatch(/Pick where it plays|Plays in/);
    summary.click();
    expect(face.root.dataset.rooms).toBe('open');
    expect(summary.getAttribute('aria-expanded')).toBe('true');
    summary.click();
    expect(face.root.dataset.rooms).toBe('');
    face.destroy();
  });
});

describe('music mode on wall glass', () => {
  it('divides every viewport length by its zoom, so the zoomed screen still fits', () => {
    const mm = css.match(/\.hd-mm[^{]*\{[^}]*\}/g).join('\n');
    for (const length of mm.match(/[\d.]+vh[^;]*/g) ?? []) {
      expect(length, length).toMatch(/var\(--mm-zoom/);
    }
  });

  it('keeps both clocks one fixed width, so a tick never moves the bar', () => {
    expect(blocksFor('.hd-mm__progress').join(';')).toMatch(/grid-template-columns:\s*var\(--mm-time[^;]*minmax\(0, 1fr\) var\(--mm-time/);
    expect(blocksFor('.hd-mm__time').join(';')).toMatch(/tabular-nums/);
  });
});
