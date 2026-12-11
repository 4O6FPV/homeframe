import { describe, expect, it } from 'vitest';

import { formatMoney, fromMinor, minorDigits, toMinor } from './money.js';

describe('money (#136)', () => {
  it('knows how many places a currency has', () => {
    expect(minorDigits('USD')).toBe(2);
    expect(minorDigits('JPY')).toBe(0);
    expect(minorDigits('not a code')).toBe(2);
  });

  it('writes the smallest unit as money, in the locale asked for', () => {
    expect(formatMoney(450, 'USD', 'en-US')).toBe('$4.50');
    expect(formatMoney(-1050, 'USD', 'en-US')).toBe('-$10.50');
    expect(formatMoney(450, 'GBP', 'en-GB')).toBe('£4.50');
    expect(formatMoney(500, 'JPY', 'en-US')).toBe('¥500');
    expect(formatMoney(0, 'USD', 'en-US')).toBe('$0.00');
    expect(formatMoney(450, 'not a code', 'en-US')).toBe('4.50 not a code');
  });

  it('reads what was typed back into the smallest unit, without rounding surprises', () => {
    expect(toMinor('4.50', 'USD')).toBe(450);
    expect(toMinor('4,5', 'USD')).toBe(450);
    expect(toMinor('0.07', 'USD')).toBe(7);
    expect(toMinor('-2', 'USD')).toBe(-200);
    expect(toMinor('500', 'JPY')).toBe(500);
    expect(toMinor('', 'USD')).toBeNull();
    expect(toMinor('lots', 'USD')).toBeNull();
    expect(fromMinor(450, 'USD')).toBe('4.50');
    expect(fromMinor(500, 'JPY')).toBe('500');
  });
});
