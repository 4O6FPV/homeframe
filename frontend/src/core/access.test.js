import { describe, expect, it } from 'vitest';

import { refusalWords } from './access.js';

describe('a profile\'s refusal, in words (docs/PERMISSIONS.md)', () => {
  it('says each reason calmly', () => {
    expect(refusalWords({ code: 'not_permitted', reason: 'ask_adult' })).toBe('Ask an adult');
    expect(refusalWords({ code: 'not_permitted', reason: 'not_here' })).toBe('Not available on this screen');
    expect(refusalWords({ code: 'not_permitted', reason: 'media_time' })).toBe('Not TV time right now');
    expect(refusalWords({ code: 'not_permitted', reason: 'ended' })).toBe('Guest access has ended');
  });
  it('is nothing for any other answer, or a reason it does not know', () => {
    expect(refusalWords({ code: 'not_allowed', reason: 'ask_adult' })).toBe(null);
    expect(refusalWords({ code: 'not_permitted', reason: 'something new' })).toBe(null);
    expect(refusalWords(null)).toBe(null);
  });
});
