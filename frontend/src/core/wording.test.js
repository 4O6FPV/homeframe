import { describe, expect, it } from 'vitest';
import { sinceText } from './alerts.js';
import { formatRelative } from './format.js';

describe('times in words, at their edges', () => {
  const now = Date.UTC(2026, 10, 28, 12, 0, 0);
  it('rounds up into the next unit instead of saying 60 of the last', () => {
    expect(sinceText(58 * 60)).toBe('1 hour');
    expect(sinceText(56 * 60)).toBe('55 min');
    expect(formatRelative(now - 59.6 * 60_000, now)).toBe('1 hour ago');
    expect(formatRelative(now - 23.7 * 3_600_000, now)).toBe('1 day ago');
  });
  it('says a time ahead as "in", never "-5 minutes ago"', () => {
    expect(formatRelative(now + 5 * 60_000, now)).toBe('in 5 minutes');
    expect(formatRelative(now + 10_000, now)).toBe('in a moment');
    expect(formatRelative(now - 2 * 60_000, now)).toBe('2 minutes ago');
  });
});
