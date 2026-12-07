import { describe, expect, it } from 'vitest';
import { captionText, memoryText, photoLine } from './photo-caption.js';

describe('what a photo says about itself (#122)', () => {
  it('names a memory by its kind, the year never grouped', () => {
    expect(memoryText({ kind: 'this_day', year: 2021, years: 5 })).toBe('On this day · 2021');
    expect(memoryText({ kind: 'this_week', year: 2019, years: 7 })).toBe('This week in 2019');
    expect(memoryText({ kind: 'birthday', name: 'Sam' })).toBe('Sam’s birthday');
  });

  it('says nothing for no memory, or one it does not know', () => {
    expect(memoryText(null)).toBe('');
    expect(memoryText({ kind: 'this_day' })).toBe('');
    expect(memoryText({ kind: 'anniversary', year: 2020 })).toBe('');
    expect(memoryText({ kind: 'birthday' })).toBe('');
  });

  it('joins the memory and the caption, either alone when the other is missing', () => {
    const info = { taken: '2021-12-04', place: 'Portland, Oregon' };
    expect(captionText(info, 'en-US')).toBe('December 4, 2021 · Portland, Oregon');
    expect(photoLine({ kind: 'this_day', year: 2021 }, info, 'en-US'))
      .toBe('On this day · 2021 · December 4, 2021 · Portland, Oregon');
    expect(photoLine({ kind: 'birthday', name: 'Sam' }, null)).toBe('Sam’s birthday');
    expect(photoLine(null, { taken: '2024-07-04', place: null }, 'en-US')).toBe('July 4, 2024');
    expect(photoLine(null, null)).toBe('');
  });
});
