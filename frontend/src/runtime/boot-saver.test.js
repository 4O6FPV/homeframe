import { describe, expect, it } from 'vitest';

import { isZoomed } from './boot-saver.js';

describe('a wall left pinched bigger', () => {
  it('is zoomed past its own size, not at it or without a visual viewport', () => {
    expect(isZoomed({ scale: 1 })).toBe(false);
    expect(isZoomed({ scale: 1.01 })).toBe(false);
    expect(isZoomed({ scale: 1.6 })).toBe(true);
    expect(isZoomed(undefined)).toBe(false);
  });
});
