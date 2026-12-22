import { describe, expect, it } from 'vitest';

import { CHUNKS_OVER_ANSWER, createBargeIn, FOLLOW_UP_MS, LOUD_OVER_ANSWER } from './barge-in.js';

const chunk = (level) => new Int16Array(1024).fill(level);

describe('barge-in, the same for every voice backend', () => {
  it('needs speech louder than the echo, for a few chunks, while an answer plays', () => {
    const barge = createBargeIn();
    expect(barge.hear(chunk(2000), false)).toBe('speech');
    expect(barge.hear(chunk(0), false)).toBe('');
    for (let i = 1; i < CHUNKS_OVER_ANSWER; i += 1) expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('speech');
    expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('barge-in');
    // Once per answer.
    expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('speech');
    barge.reset();
    expect(barge.hear(chunk(2000), true)).toBe('speech');
  });

  it('has one follow-up window', () => {
    expect(FOLLOW_UP_MS).toBe(8000);
  });
});
