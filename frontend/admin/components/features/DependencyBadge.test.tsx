import { describe, expect, it } from 'vitest';
import { stateWord } from './DependencyBadge';

describe('stateWord', () => {
  it('says "Not set up", not "Found", when nothing can tell whether the house has it', () => {
    expect(stateWord({ state: 'found', checked: true, presence_known: false })).toBe('Not set up');
  });

  it('keeps "Found, not set up" for something that was seen', () => {
    expect(stateWord({ state: 'found', checked: true })).toBe('Found, not set up');
  });

  it('says "Not checked" when the stage could not be told', () => {
    expect(stateWord({ state: 'missing', checked: false })).toBe('Not checked');
  });
});
