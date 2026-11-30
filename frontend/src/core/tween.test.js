/**
 * Numbers that move.
 *
 * The three things that make this usable on a wall panel rather than annoying,
 * each of which is a specific way tweening goes wrong: a held finger producing
 * a number that lurches backwards, a boot counting every value up from zero,
 * and a panel that has been asked to stop animating still animating.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { cancelTween, tweenNumber } from './tween.js';

let frames;

/** Drive rAF by hand so the tween is deterministic. */
function installFrames() {
  frames = [];
  let now = 0;
  vi.stubGlobal('requestAnimationFrame', (fn) => {
    frames.push(fn);
    return frames.length;
  });
  vi.stubGlobal('cancelAnimationFrame', (id) => {
    frames[id - 1] = null;
  });
  vi.stubGlobal('performance', { now: () => now });
  return {
    advance(ms) {
      now += ms;
      const pending = frames.slice();
      frames = [];
      for (const fn of pending) fn?.(now);
    },
    get pending() {
      return frames.filter(Boolean).length;
    },
  };
}

function node(text = '') {
  const element = document.createElement('div');
  element.textContent = text;
  document.body.append(element);
  return element;
}

beforeEach(() => {
  document.body.replaceChildren();
  document.documentElement.dataset.tier = 'high';
  vi.stubGlobal('matchMedia', () => ({ matches: false }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.tier;
});

describe('travelling', () => {
  it('moves through the values between where it was and where it is going', () => {
    const clock = installFrames();
    const element = node('20%');

    tweenNumber(element, 80, { format: (value) => `${Math.round(value)}%` });
    clock.advance(0);
    clock.advance(150);

    const midway = Number.parseFloat(element.textContent);
    expect(midway).toBeGreaterThan(20);
    expect(midway).toBeLessThan(80);
  });

  it('arrives exactly, not near enough', () => {
    const clock = installFrames();
    const element = node('20%');

    tweenNumber(element, 67, { format: (value) => `${Math.round(value)}%` });
    clock.advance(0);
    clock.advance(500);

    expect(element.textContent).toBe('67%');
    expect(clock.pending).toBe(0);
  });

  it('formats every intermediate value the same way as the final one', () => {
    // Otherwise a temperature counts through "68.4213" on its way to "69".
    const clock = installFrames();
    const element = node('68.0');
    const seen = [];

    tweenNumber(element, 72, {
      format: (value) => {
        seen.push(value.toFixed(1));
        return value.toFixed(1);
      },
    });
    clock.advance(0);
    clock.advance(100);
    clock.advance(500);

    expect(seen.every((text) => /^\d+\.\d$/.test(text))).toBe(true);
  });
});

describe('not travelling', () => {
  it('does not animate a change too small to see', () => {
    const clock = installFrames();
    const element = node('68');
    tweenNumber(element, 68.2);
    expect(element.textContent).toBe('68.2');
    expect(clock.pending).toBe(0);
  });

  it('does not count up from nothing on the first paint', () => {
    // Every value on a booting panel would otherwise race from zero, which is
    // the single most annoying way to do this.
    const clock = installFrames();
    const element = node('');
    tweenNumber(element, 72, { format: (value) => `${Math.round(value)}°` });
    expect(element.textContent).toBe('72°');
    expect(clock.pending).toBe(0);
  });

  it('treats a jump across most of the range as an arrival, not a change', () => {
    // A sensor coming back from `unavailable`, or a page arriving. Counting is
    // for changes; an arrival is not a change.
    const clock = installFrames();
    const element = node('2');
    tweenNumber(element, 99, { range: 100 });
    expect(element.textContent).toBe('99');
    expect(clock.pending).toBe(0);
  });

  it('still animates a large change within a large range', () => {
    const clock = installFrames();
    const element = node('2');
    tweenNumber(element, 99, { range: 1000 });
    clock.advance(0);
    expect(clock.pending).toBeGreaterThan(0);
  });

  it('replaces a non-numeric value rather than animating to it', () => {
    const clock = installFrames();
    const element = node('68');
    tweenNumber(element, 'Unavailable');
    expect(element.textContent).toBe('Unavailable');
    expect(clock.pending).toBe(0);
  });

  it('does nothing at all without an element', () => {
    expect(() => tweenNumber(null, 5)).not.toThrow();
  });
});

describe('interruption', () => {
  it('continues from where it is, not from where it started', () => {
    // A held finger on a dimmer produces a new target every frame. Restarting
    // from the origin makes the number lurch backwards under the thumb.
    const clock = installFrames();
    const element = node('0');

    tweenNumber(element, 100, { format: (value) => String(Math.round(value)) });
    clock.advance(0);
    clock.advance(200);
    const partway = Number(element.textContent);
    expect(partway).toBeGreaterThan(0);

    tweenNumber(element, 40, { format: (value) => String(Math.round(value)) });
    clock.advance(0);
    clock.advance(16);
    const afterRedirect = Number(element.textContent);

    expect(afterRedirect).toBeLessThan(partway + 5);
    expect(afterRedirect).toBeGreaterThan(30);
  });

  it('leaves only one loop running', () => {
    const clock = installFrames();
    const element = node('0');
    tweenNumber(element, 100);
    clock.advance(0);
    tweenNumber(element, 50);
    tweenNumber(element, 70);
    clock.advance(0);
    expect(clock.pending).toBe(1);
  });

  it('can be cancelled outright', () => {
    const clock = installFrames();
    const element = node('0');
    tweenNumber(element, 100);
    clock.advance(0);
    cancelTween(element);
    clock.advance(500);
    expect(clock.pending).toBe(0);
  });

  it('survives being cancelled twice', () => {
    const element = node('0');
    expect(() => {
      cancelTween(element);
      cancelTween(element);
    }).not.toThrow();
  });
});

describe('a shape travelling with the number (#113)', () => {
  it('reports every in-flight value, and the destination last', () => {
    // The ring's arc rides this: an arc that snaps ahead of a readout that
    // travels means the two disagree for a third of a second.
    const clock = installFrames();
    const element = node('20');
    const seen = [];

    tweenNumber(element, 80, { onFrame: (value) => seen.push(value) });
    clock.advance(0);
    clock.advance(100);
    clock.advance(500);

    expect(seen.length).toBeGreaterThan(1);
    expect(seen.at(-1)).toBe(80);
    for (let i = 1; i < seen.length; i += 1) {
      expect(seen[i]).toBeGreaterThanOrEqual(seen[i - 1]);
    }
  });

  it('still lands the shape when the number does not travel', () => {
    // Low tier, reduced motion, arrivals: the settling call is the contract —
    // a skipped tween must not leave the arc where it was.
    const clock = installFrames();
    document.documentElement.dataset.tier = 'low';
    const element = node('20');
    const seen = [];

    tweenNumber(element, 80, { onFrame: (value) => seen.push(value) });
    expect(seen).toEqual([80]);
    expect(clock.pending).toBe(0);
  });
});

describe('when the panel has asked for stillness', () => {
  it('does not animate under prefers-reduced-motion', () => {
    const clock = installFrames();
    vi.stubGlobal('matchMedia', (query) => ({ matches: query.includes('reduced-motion') }));
    const element = node('20');

    tweenNumber(element, 80);
    expect(element.textContent).toBe('80');
    expect(clock.pending).toBe(0);
  });

  it('does not animate on the low tier', () => {
    // A Pi Zero on a 5" panel has better things to do than count.
    const clock = installFrames();
    document.documentElement.dataset.tier = 'low';
    const element = node('20');

    tweenNumber(element, 80);
    expect(element.textContent).toBe('80');
    expect(clock.pending).toBe(0);
  });
});
