/**
 * Larger text (runtime/text-size.js): whose step wins, a phone's OS size, and
 * the multiplier landing on the document element.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { applyTextSize, MAX_TEXT_SCALE, TEXT_SCALES, textScaleFor } from './text-size.js';

afterEach(() => {
  document.documentElement.style.removeProperty('--hd-text-scale');
  document.documentElement.style.removeProperty('--hd-text-step');
  delete document.documentElement.dataset.textSize;
});

describe('whose text size a screen draws at', () => {
  it('is the screen’s step, or standard when nothing was said', () => {
    expect(textScaleFor(null)).toBe(1);
    expect(textScaleFor({ screen: 'large' })).toBe(TEXT_SCALES.large);
    expect(textScaleFor({ screen: 'nonsense' })).toBe(1);
  });
  it('is the person’s own over the screen’s', () => {
    expect(textScaleFor({ screen: 'larger', person: 'standard' })).toBe(1);
    expect(textScaleFor({ screen: 'standard', person: 'larger' })).toBe(TEXT_SCALES.larger);
  });
  it('on a phone, also the OS’s own text size, never under standard and never past the cap', () => {
    expect(textScaleFor({ screen: 'standard' }, { phone: true, os: 1.25 })).toBe(1.25);
    expect(textScaleFor({ person: 'large' }, { phone: true, os: 1.25 })).toBe(1.5);
    expect(textScaleFor({ person: 'larger' }, { phone: true, os: 2 })).toBe(MAX_TEXT_SCALE);
    expect(textScaleFor({ screen: 'standard' }, { phone: true, os: 0.8 })).toBe(1);
    // A wall does not read the OS: its browser's defaults are nobody's choice.
    expect(textScaleFor({ screen: 'standard' }, { phone: false, os: 1.5 })).toBe(1);
  });
});

describe('applying it', () => {
  it('sets the multiplier and names the step on the document', () => {
    expect(applyTextSize({ screen: 'larger' })).toBe(TEXT_SCALES.larger);
    const root = document.documentElement;
    expect(root.style.getPropertyValue('--hd-text-scale')).toBe(String(TEXT_SCALES.larger));
    expect(root.dataset.textSize).toBe('larger');
    // The rem-sized phone rules read the step too.
    expect(root.style.getPropertyValue('--hd-text-step')).toBe(String(TEXT_SCALES.larger));
  });
  it('takes it away again at standard, so the stylesheet’s own 1 holds', () => {
    applyTextSize({ screen: 'large' });
    applyTextSize({ screen: 'standard' });
    expect(document.documentElement.style.getPropertyValue('--hd-text-scale')).toBe('');
    expect(document.documentElement.dataset.textSize).toBeUndefined();
  });
});
