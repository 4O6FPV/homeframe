/**
 * `Ring`, against the thermostat arc it was lifted from.
 *
 * The numbers are the point: a dash length that is not exactly the sweep
 * renders a 270-degree arc as 225, and an offset written as a rotation grows
 * the layout box by root-two. Both were live bugs. Drawing only — the part
 * has no drag, deliberately, because the tile and the sheet disagree on the
 * policy and a part that picked one would change the other.
 */

import { describe, expect, it } from 'vitest';

import { Ring } from './ring.js';

const R = 42;
const CIRCUMFERENCE = 2 * Math.PI * R;
const SWEEP = CIRCUMFERENCE * 0.75;

const arcOf = (ring) => ring.root.querySelector('.hd-dial__fill');
const drawnOf = (ring) => Number(arcOf(ring).style.strokeDasharray.split(' ')[0]);

describe('Ring — the geometry is the thermostat\'s', () => {
  it('builds a 100x100 viewBox with a track and a fill', () => {
    const ring = Ring();
    const svg = ring.root.querySelector('svg');
    expect(svg.getAttribute('viewBox')).toBe('0 0 100 100');
    expect(ring.root.querySelectorAll('circle').length).toBe(2);
    expect(ring.root.querySelector('.hd-dial__track')).not.toBeNull();
    expect(arcOf(ring)).not.toBeNull();
  });

  it('matches the thermostat circle attribute for attribute', () => {
    const circle = arcOf(Ring());
    expect(circle.getAttribute('cx')).toBe('50');
    expect(circle.getAttribute('cy')).toBe('50');
    expect(circle.getAttribute('r')).toBe('42');
    expect(circle.getAttribute('fill')).toBe('none');
    expect(circle.getAttribute('stroke-linecap')).toBe('round');
    expect(circle.getAttribute('stroke-width')).toBe('6');
  });

  it('sends a custom rim through the cascade, not through the attribute', () => {
    // `ring.css` declares `stroke-width: var(--hd-dial-rim)`, and author CSS
    // beats a presentation attribute — so a `stroke` written only as an
    // attribute is inert in a browser (measured: the attribute said 14 and
    // Chromium drew 6) while jsdom, which has no cascade, reports it
    // working. The default writes nothing, so the token stays the authority.
    const plain = Ring();
    expect(plain.root.style.getPropertyValue('--hd-dial-rim')).toBe('');
    expect(arcOf(plain).getAttribute('stroke-width')).toBe('6');

    const thick = Ring({ stroke: 14 });
    expect(thick.root.style.getPropertyValue('--hd-dial-rim')).toBe('14');
    expect(arcOf(thick).getAttribute('stroke-width')).toBe('14');
  });

  it('starts the stroke with a dash offset, never a rotation', () => {
    // A rotated element reports a rotated bounding box: a 335px dial
    // measuring 397px tall is 16px of spill and 16px of stolen taps.
    const circle = arcOf(Ring());
    expect(circle.getAttribute('stroke-dashoffset'))
      .toBe(String(-CIRCUMFERENCE * (135 / 360)));
    expect(circle.getAttribute('transform')).toBeNull();
    expect(Ring().root.querySelector('svg').getAttribute('transform')).toBeNull();
  });

  it('tiles the dash over exactly one circumference', () => {
    const [dash, gap] = arcOf(Ring()).getAttribute('stroke-dasharray').split(' ').map(Number);
    expect(dash).toBeCloseTo(SWEEP, 4);
    expect(dash + gap).toBeCloseTo(CIRCUMFERENCE, 4);
  });
});

describe('Ring — set()', () => {
  it('draws nothing at zero and the whole sweep at one', () => {
    const ring = Ring();
    ring.set(0);
    expect(arcOf(ring).style.strokeDasharray.startsWith('0 ')).toBe(true);
    ring.set(1);
    expect(drawnOf(ring)).toBeCloseTo(SWEEP, 4);
  });

  it('draws half the sweep at a half', () => {
    const ring = Ring();
    ring.set(0.5);
    expect(drawnOf(ring)).toBeCloseTo(SWEEP / 2, 4);
  });

  it('hides the fill for null — an off dial is not an empty gauge', () => {
    const ring = Ring();
    ring.set(0.5);
    expect(arcOf(ring).style.opacity).toBe('1');
    ring.set(null);
    expect(arcOf(ring).style.opacity).toBe('0');
  });

  it('clamps out-of-range fractions', () => {
    const ring = Ring();
    ring.set(2);
    expect(drawnOf(ring)).toBeCloseTo(SWEEP, 4);
    ring.set(-1);
    expect(drawnOf(ring)).toBeCloseTo(0, 4);
  });
});

describe('Ring — the frame', () => {
  it('carries hd-dial and its data-part, and never hd-ring', () => {
    // `hd-ring` is not free: detail/ring.js builds `hd-ring__hole`, and
    // `hd-detail__dial` in SHARED_SCAFFOLDING says the vocabulary agrees.
    const ring = Ring();
    expect(ring.root.classList.contains('hd-dial')).toBe(true);
    expect(ring.root.classList.contains('hd-ring')).toBe(false);
    expect(ring.root.getAttribute('data-part')).toBe('ring');
  });

  it('carries a caption it can rewrite', () => {
    const ring = Ring({ caption: '68' });
    const caption = ring.root.querySelector('.hd-dial__caption');
    expect(caption.textContent).toBe('68');
    ring.setCaption('70');
    expect(caption.textContent).toBe('70');
  });

  it('honours another sweep without losing the tiling', () => {
    const half = Ring({ sweep: 180, start: 180 });
    const [dash, gap] = arcOf(half).getAttribute('stroke-dasharray').split(' ').map(Number);
    expect(dash).toBeCloseTo(CIRCUMFERENCE / 2, 4);
    expect(dash + gap).toBeCloseTo(CIRCUMFERENCE, 4);
    expect(arcOf(half).getAttribute('stroke-dashoffset'))
      .toBe(String(-CIRCUMFERENCE * (180 / 360)));
  });
});
