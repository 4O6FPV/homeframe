import { describe, expect, it } from 'vitest';
import {
  CROP_LIMIT, TRANSITIONS, blurUrl, fitFor, inWindow, inkFor, pageLevel, refOf, transitionFor,
} from './frame-look.js';

describe('fitFor: never black bars', () => {
  it('crops a photo close to the screen shape and fills one far from it', () => {
    expect(fitFor('auto', 4 / 3, 16 / 9)).toBe('crop');
    expect(fitFor('auto', 3 / 4, 16 / 9)).toBe('fill');       // portrait on landscape
    expect(fitFor('auto', 16 / 9, 9 / 16)).toBe('fill');      // landscape on a portrait screen
    expect(fitFor('auto', 16 / 9 * CROP_LIMIT, 16 / 9)).toBe('crop');
  });
  it('does what the Frame was told, and crops when it cannot tell', () => {
    expect(fitFor('blur', 16 / 9, 16 / 9)).toBe('fill');
    expect(fitFor('crop', 1 / 3, 16 / 9)).toBe('crop');
    expect(fitFor('auto', Number.NaN, 16 / 9)).toBe('crop');
  });
});

describe('transitionFor', () => {
  it('keeps a chosen transition and falls back to a fade for an unknown one', () => {
    expect(transitionFor('slide')).toBe('slide');
    expect(transitionFor('spin')).toBe('crossfade');
  });
  it('is a plain fade whatever was chosen when motion is reduced', () => {
    for (const name of [...TRANSITIONS, 'shuffle']) {
      expect(transitionFor(name, { motion: false })).toBe('crossfade');
    }
  });
  it('shuffles among the others, never the one just used', () => {
    for (let i = 0; i < 20; i += 1) {
      const picked = transitionFor('shuffle', { last: 'blur', random: () => i / 20 });
      expect(TRANSITIONS).toContain(picked);
      expect(picked).not.toBe('blur');
    }
  });
});

describe('inkFor: words that read over the photo', () => {
  const tone = {
    bl: [0.02, 0.05, '#101820', '#e8eef4'],   // dark and quiet
    tr: [0.9, 0.3, '#1e1e10', '#f4f0e0'],     // bright and busy
  };
  it('is light over a dark corner, on a deep scrim of its own color', () => {
    expect(inkFor(tone, 'bottom_left')).toEqual({ ink: 'light', scrim: '#101820', strength: 0.38 });
  });
  it('is dark over a light corner, on a pale scrim, stronger where it is busy', () => {
    const { ink, scrim, strength } = inkFor(tone, 'top_right');
    expect([ink, scrim]).toEqual(['dark', '#f4f0e0']);
    expect(strength).toBeGreaterThan(0.6);
  });
  it('without tone, light words on the screen\'s own scrim', () => {
    expect(inkFor(undefined, 'bottom_left')).toEqual({ ink: 'light', scrim: null, strength: 0.5 });
  });
});

describe('the page dim', () => {
  const at = (h, m = 0) => new Date(2026, 11, 2, h, m);
  it('knows windows that wrap midnight', () => {
    expect(inWindow({ start: '22:00', end: '06:00' }, at(23))).toBe(true);
    expect(inWindow({ start: '22:00', end: '06:00' }, at(5, 59))).toBe(true);
    expect(inWindow({ start: '22:00', end: '06:00' }, at(12))).toBe(false);
    expect(inWindow({ start: '20:00', end: '22:00' }, at(21))).toBe(true);
    expect(inWindow({ start: 'x', end: '22:00' }, at(21))).toBe(false);
  });
  it('takes the darker of the dim window and a level the server sent', () => {
    const dim = { start: '20:00', end: '22:00', level: 40 };
    expect(pageLevel({ dim, now: at(21) })).toBe(0.4);
    expect(pageLevel({ dim, sent: 15, now: at(21) })).toBe(0.15);
    expect(pageLevel({ dim, now: at(12) })).toBe(1);
  });
  it('leaves dimming to a backlight that can do it', () => {
    expect(pageLevel({ dim: { start: '00:00', end: '23:59', level: 10 }, sent: 10, pageDims: false })).toBe(1);
  });
});

describe('urls and refs', () => {
  it('asks for the blurred fill of the same picture', () => {
    expect(blurUrl('/api/wallpapers/img/i/abc?size=hd')).toBe('/api/wallpapers/img/i/abc?size=blur');
    expect(blurUrl('/x/y')).toBe('/x/y?size=blur');
    expect(blurUrl(null)).toBe('');
  });
  it('splits a manifest id into its kind and ref', () => {
    expect(refOf({ id: 'i_9f2e-11' })).toEqual(['i', '9f2e-11']);
    expect(refOf({ id: 'b_sea_side.jpg' })).toEqual(['b', 'sea_side.jpg']);
    expect(refOf({})).toEqual([null, null]);
  });
});
