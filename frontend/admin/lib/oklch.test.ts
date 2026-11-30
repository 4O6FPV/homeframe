/** The editor's colour maths (lib/oklch.ts): only ever the schema's own string. */

import { describe, expect, it } from 'vitest';

import { channelTrack, formatOklch, parseOklch, withChannel } from './oklch';

describe('oklch', () => {
  it('reads and writes the canonical oklch(L% C H) string', () => {
    expect(parseOklch('oklch(91% 0.014 82)')).toEqual({ l: 91, c: 0.014, h: 82, a: 1 });
    expect(formatOklch({ l: 91, c: 0.014, h: 82, a: 1 })).toBe('oklch(91% 0.014 82)');
    expect(formatOklch({ l: 50, c: 0.1, h: 10, a: 0.5 })).toBe('oklch(50% 0.1 10 / 0.5)');
  });
  it('refuses anything else, so no CSS can arrive through a colour', () => {
    expect(parseOklch('#fff')).toBe(null);
    expect(parseOklch('oklch(50% 0.1 10); background: url(x)')).toBe(null);
    expect(parseOklch('oklch(150% 0.1 10)')).toBe(null);
  });
  it('moves one channel and clamps it to the schema’s range', () => {
    expect(withChannel('oklch(91% 0.014 82)', 'l', 88)).toBe('oklch(88% 0.014 82)');
    expect(withChannel('oklch(91% 0.014 82)', 'c', 0.9)).toBe('oklch(91% 0.4 82)');
    expect(withChannel('oklch(91% 0.014 82)', 'h', 400)).toBe('oklch(91% 0.014 360)');
  });
  it('draws a slider’s track along its own channel', () => {
    expect(channelTrack('oklch(50% 0.1 200)', 'l')).toBe(
      'linear-gradient(to right, oklch(0% 0.1 200), oklch(25% 0.1 200), oklch(50% 0.1 200), oklch(75% 0.1 200), oklch(100% 0.1 200))',
    );
  });
});
