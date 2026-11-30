import { describe, expect, it } from 'vitest';

import { previewPins } from './preview-pins.js';

describe('the admin preview pins', () => {
  it('pins the morning and whose brief for a session load', () => {
    expect(previewPins('?phase=day&morning=1&person=person.alex')).toMatchObject({ morning: true, person: 'person.alex', draft: false });
  });
  it('are ignored on a wall (a token in the URL)', () => {
    expect(previewPins('?token=abc&morning=1&person=person.alex&draft=1&theme=linen&rest=1&device=tv'))
      .toEqual({ morning: false, person: null, draft: false, theme: null, device: null, rest: false });
  });
  it('take only a person entity', () => {
    expect(previewPins('?person=../../etc')).toMatchObject({ morning: false, person: null, draft: false });
  });
  it('pins the draft for a session load', () => {
    expect(previewPins('?draft=1').draft).toBe(true);
  });
  it('pin a theme, its device and the resting face for a session load', () => {
    expect(previewPins('?theme=linen&device=tv&rest=1')).toMatchObject({ theme: 'linen', device: 'tv', rest: true });
    expect(previewPins('?theme=draft').theme).toBe('draft');
  });
  it('take only a theme id, and a device or rest only with a theme', () => {
    expect(previewPins('?theme=</style>').theme).toBe(null);
    expect(previewPins('?device=tv&rest=1')).toMatchObject({ theme: null, device: null, rest: false });
    expect(previewPins('?theme=linen&device=fridge').device).toBe(null);
  });
});
