import { describe, expect, it } from 'vitest';

import { firstChars } from './format.js';
import { initialsFor } from '../widgets/people.js';
import { initialsOf } from '../runtime/ambient.js';

describe('initials by what a person sees', () => {
  it('never cut an emoji, a flag or an astral character in half', () => {
    expect(firstChars('🐶 Rex')).toBe('🐶');
    expect(firstChars('👩‍👩‍👧 Family')).toBe('👩‍👩‍👧');
    expect(firstChars('🇺🇸 Trip')).toBe('🇺🇸');
    expect(firstChars('𠮷田')).toBe('𠮷');
    expect(firstChars('')).toBe('');
    expect(firstChars(null)).toBe('');
  });

  it('two-letter initials hold whole characters too', () => {
    for (const fn of [initialsFor, initialsOf]) {
      expect(fn('🐶')).toBe('🐶');
      expect(fn('Ana 𠮷田')).toBe('A𠮷');
      expect(fn('Sam Lee')).toBe('SL');
      expect(fn('Alex')).toBe('AL');
    }
  });
});
