import { describe, expect, it } from 'vitest';
import { toBritish } from './spelling.js';

describe('British spelling from US English (core/spelling.js)', () => {
  it('changes the words that differ, keeping case', () => {
    expect(toBritish('Color the center gray; we organized it while traveling toward the theater.'))
      .toBe('Colour the centre grey; we organised it while travelling toward the theatre.');
    expect(toBritish('FAVORITES')).toBe('FAVOURITES');
    expect(toBritish('Analyzed, canceled, labeled, behavioral, uncolored, recognizable'))
      .toBe('Analysed, cancelled, labelled, behavioural, uncoloured, recognisable');
  });

  it('never guesses at a word with two meanings, or a word that only looks like one', () => {
    expect(toBritish('Check the program, the licensed font and the meter')).toBe('Check the program, the licensed font and the meter');
    expect(toBritish('Colorado, laboratory, humorous, size, seize')).toBe('Colorado, laboratory, humorous, size, seize');
  });
});
