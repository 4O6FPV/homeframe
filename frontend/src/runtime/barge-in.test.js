import { describe, expect, it } from 'vitest';

import {
  CHUNKS_OVER_ANSWER, createBargeIn, ECHO_LEARN, ECHO_MARGIN, FOLLOW_UP_MS, LOUD_OVER_ANSWER,
} from './barge-in.js';

const chunk = (level) => new Int16Array(1024).fill(level);

describe('barge-in, the same for every voice backend', () => {
  it('needs speech louder than the echo, for a few chunks, while an answer plays', () => {
    const barge = createBargeIn();
    expect(barge.hear(chunk(2000), false)).toBe('speech');
    expect(barge.hear(chunk(0), false)).toBe('');
    // The answer's first chunks only learn its echo (here: none).
    for (let i = 0; i < ECHO_LEARN; i += 1) expect(barge.hear(chunk(0), true)).toBe('');
    for (let i = 1; i < CHUNKS_OVER_ANSWER; i += 1) expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('speech');
    expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('barge-in');
    // Once per answer.
    expect(barge.hear(chunk(LOUD_OVER_ANSWER), true)).toBe('speech');
    barge.reset();
    expect(barge.hear(chunk(2000), true)).toBe('speech');
  });

  it('follows a loud answer\'s own echo, so the answer does not stop itself', () => {
    const barge = createBargeIn();
    // The satellite's answer, heard at 6000 in the microphone (no echo cancellation).
    for (let i = 0; i < 80; i += 1) expect(barge.hear(chunk(6000), true)).not.toBe('barge-in');
    expect(barge.echo).toBeGreaterThan(5000);
    // Somebody talking over it, well louder than that.
    const over = Math.ceil(barge.echo * ECHO_MARGIN) + 100;
    let heard = '';
    for (let i = 0; i < CHUNKS_OVER_ANSWER; i += 1) heard = barge.hear(chunk(Math.min(32767, over)), true);
    expect(heard).toBe('barge-in');
  });

  it('has one follow-up window', () => {
    expect(FOLLOW_UP_MS).toBe(8000);
  });
});
