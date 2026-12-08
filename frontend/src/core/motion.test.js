/**
 * The motion ladder.
 *
 * What is worth protecting here is not that things animate — it is that they
 * *stop* animating on the hardware and for the people who need them to. A
 * missing transition is invisible; a Pi Zero dropping frames on a wall reads as
 * a broken screen.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  applyOrigin,
  currentTier,
  motionProfile,
  originFrom,
  prefersReducedMotion,
  scrollBehavior,
  settleRepaint,
  stagger,
} from './motion.js';

/** A window whose reduced-motion answer is ours to set. */
function viewWith({ reduced = false, width = 1920, height = 1080 } = {}) {
  return {
    matchMedia: () => ({ matches: reduced }),
    innerWidth: width,
    innerHeight: height,
  };
}

function docWithTier(tier) {
  const doc = document.implementation.createHTMLDocument('t');
  if (tier) doc.documentElement.dataset.tier = tier;
  return doc;
}

function cards(count) {
  return Array.from({ length: count }, () => document.createElement('div'));
}

const delayOf = (element) => element.style.getPropertyValue('--hd-enter-delay');

beforeEach(() => {
  document.body.replaceChildren();
  delete document.documentElement.dataset.tier;
});

describe('reading the tier', () => {
  it('takes it from the document', () => {
    expect(currentTier(docWithTier('low'))).toBe('low');
    expect(currentTier(docWithTier('high'))).toBe('high');
  });

  it('assumes the middle rung rather than the best one when nothing says', () => {
    // Guessing `high` on unknown hardware is how a Pi Zero ends up compositing
    // twenty transforms. Guessing `low` would make a good panel look cheap.
    expect(currentTier(docWithTier(null))).toBe('standard');
    expect(currentTier(docWithTier('nonsense'))).toBe('standard');
  });
});

describe('what each tier may spend', () => {
  it('gives the top tier transforms and a stagger', () => {
    const profile = motionProfile(docWithTier('high'), viewWith());
    expect(profile.transforms).toBe(true);
    expect(profile.stagger).toBeGreaterThan(0);
  });

  it('shortens the stagger a rung down rather than removing it', () => {
    const high = motionProfile(docWithTier('high'), viewWith());
    const standard = motionProfile(docWithTier('standard'), viewWith());
    expect(standard.stagger).toBeGreaterThan(0);
    expect(standard.stagger).toBeLessThan(high.stagger);
  });

  it('spends no transforms at all on the bottom rung', () => {
    const profile = motionProfile(docWithTier('low'), viewWith());
    expect(profile.transforms).toBe(false);
    expect(profile.stagger).toBe(0);
  });
});

describe('reduced motion', () => {
  it('is read from the view', () => {
    expect(prefersReducedMotion(viewWith({ reduced: true }))).toBe(true);
    expect(prefersReducedMotion(viewWith({ reduced: false }))).toBe(false);
    // A programmatic scroll jumps for a person who asked for less motion.
    expect(scrollBehavior(viewWith({ reduced: true }))).toBe('auto');
    expect(scrollBehavior(viewWith({ reduced: false }))).toBe('smooth');
  });

  it('does not assume a preference where nothing can answer', () => {
    // A panel whose Chromium has no matchMedia should animate normally rather
    // than silently losing every transition.
    expect(prefersReducedMotion({})).toBe(false);
  });

  it('outranks the tier, however good the hardware', () => {
    // Somebody who has asked for less motion has asked for it on the fast
    // panel too.
    const profile = motionProfile(docWithTier('high'), viewWith({ reduced: true }));
    expect(profile.transforms).toBe(false);
    expect(profile.stagger).toBe(0);
  });
});

describe('staggering a board', () => {
  it('delays each card a little more than the last', () => {
    const list = cards(3);
    stagger(list, { doc: docWithTier('high'), view: viewWith() });
    const delays = list.map((card) => parseInt(delayOf(card), 10));
    expect(delays[0]).toBe(0);
    expect(delays[1]).toBeGreaterThan(delays[0]);
    expect(delays[2]).toBeGreaterThan(delays[1]);
  });

  it('caps the delay so a big board does not take a second to assemble', () => {
    // A flat per-index delay puts the twentieth card half a second behind the
    // first, which stops reading as choreography and starts reading as slow.
    const list = cards(30);
    stagger(list, { doc: docWithTier('high'), view: viewWith() });
    const last = parseInt(delayOf(list[29]), 10);
    const twentieth = parseInt(delayOf(list[19]), 10);
    expect(last).toBe(twentieth);
    expect(last).toBeLessThan(400);
  });

  it('leaves nothing behind on a tier that does not stagger', () => {
    // Not merely "sets no delay": a card re-used from a previous render would
    // otherwise keep the delay it was given last time, and a board that
    // dropped to `low` mid-session would keep assembling slowly forever.
    const list = cards(3);
    stagger(list, { doc: docWithTier('high'), view: viewWith() });
    expect(delayOf(list[2])).not.toBe('');

    stagger(list, { doc: docWithTier('low'), view: viewWith() });
    expect(delayOf(list[2])).toBe('');
  });

  it('survives an empty board', () => {
    expect(() => stagger([], { doc: docWithTier('high'), view: viewWith() })).not.toThrow();
  });
});

describe('growing a screen from the card that was touched', () => {
  function cardAt({ left, top, width, height }) {
    const element = document.createElement('div');
    element.getBoundingClientRect = () => ({
      left, top, width, height, right: left + width, bottom: top + height, x: left, y: top,
    });
    return element;
  }

  const options = { doc: docWithTier('high'), view: viewWith() };

  it('moves from the card centre to the screen centre', () => {
    // A card in the top-left has to travel down and right, so both offsets are
    // negative — the animation starts there and ends at nothing.
    const origin = originFrom(cardAt({ left: 100, top: 100, width: 300, height: 200 }), options);
    expect(origin.x).toBe(100 + 150 - 960);
    expect(origin.y).toBe(100 + 100 - 540);
  });

  it('is centred for a card already in the middle', () => {
    const origin = originFrom(cardAt({ left: 810, top: 440, width: 300, height: 200 }), options);
    expect(origin.x).toBe(0);
    expect(origin.y).toBe(0);
  });

  it('takes one scale, not two', () => {
    // Scaling x and y independently stretches the type inside during the
    // transition, which is far more noticeable than the screen being slightly
    // the wrong shape for 200ms.
    const origin = originFrom(cardAt({ left: 0, top: 0, width: 480, height: 108 }), options);
    expect(origin.scale).toBeCloseTo(0.25, 4);
  });

  it('declines rather than scaling from nothing', () => {
    // A detached or collapsed card gives a degenerate scale, and scaling a
    // screen from zero is a flash rather than a transition.
    expect(originFrom(cardAt({ left: 0, top: 0, width: 0, height: 0 }), options)).toBeNull();
    expect(originFrom(null, options)).toBeNull();
    expect(originFrom(document.createElement('div'), options)).toBeNull();
  });

  it('declines on a tier with no transforms to spend', () => {
    const card = cardAt({ left: 100, top: 100, width: 300, height: 200 });
    expect(originFrom(card, { doc: docWithTier('low'), view: viewWith() })).toBeNull();
  });

  it('declines when somebody asked for less motion', () => {
    const card = cardAt({ left: 100, top: 100, width: 300, height: 200 });
    expect(
      originFrom(card, { doc: docWithTier('high'), view: viewWith({ reduced: true }) }),
    ).toBeNull();
  });

  it('declines rather than dividing by a viewport of zero', () => {
    const card = cardAt({ left: 0, top: 0, width: 300, height: 200 });
    const blank = document.implementation.createHTMLDocument('t');
    blank.documentElement.dataset.tier = 'high';
    expect(
      originFrom(card, { doc: blank, view: { matchMedia: () => ({ matches: false }) } }),
    ).toBeNull();
  });
});

describe('applying an origin', () => {
  it('writes the properties the stylesheet reads, and flags the element', () => {
    const element = document.createElement('div');
    expect(applyOrigin(element, { x: -12, y: 40, scale: 0.25 })).toBe(true);
    expect(element.style.getPropertyValue('--hd-from-x')).toBe('-12px');
    expect(element.style.getPropertyValue('--hd-from-y')).toBe('40px');
    expect(element.style.getPropertyValue('--hd-from-scale')).toBe('0.25');
    // The flag is what selects the grow keyframes; without it the plain fade
    // still applies, which is what the screen did before any of this.
    expect(element.dataset.grown).toBe('true');
  });

  it('leaves the element alone when there is no origin', () => {
    const element = document.createElement('div');
    expect(applyOrigin(element, null)).toBe(false);
    expect(element.dataset.grown).toBeUndefined();
    expect(element.getAttribute('style')).toBeFalsy();
  });
});

describe('settleRepaint — a repaint that reaches every swapchain buffer', () => {
  it('nudges a paint-only property for a few frames, then leaves no trace', () => {
    const node = document.createElement('div');
    document.body.append(node);
    const frames = [];
    const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      frames.push(cb);
      return frames.length;
    });
    try {
      settleRepaint(node, 4);
      // Drain the queued frames as a browser would.
      while (frames.length) frames.shift()();
      expect(node.style.opacity).toBe('');
    } finally {
      raf.mockRestore();
      node.remove();
    }
  });

  it('stops touching a node that has left the document', () => {
    const node = document.createElement('div');
    document.body.append(node);
    const frames = [];
    const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      frames.push(cb);
      return frames.length;
    });
    try {
      settleRepaint(node, 4);
      frames.shift()();
      node.remove();
      while (frames.length) frames.shift()();
      expect(node.style.opacity).toBe('');
    } finally {
      raf.mockRestore();
    }
  });

  /** Every write to `opacity`, in order — a frame that writes nothing leaves no entry. */
  function recordOpacity(node) {
    const writes = [];
    const style = node.style;
    // The prototype's own accessor, not setProperty: jsdom's setProperty
    // assigns through the property and would recurse into this setter.
    const real = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(style), 'opacity');
    Object.defineProperty(style, 'opacity', {
      configurable: true,
      get: () => real.get.call(style),
      set: (value) => {
        writes.push(value);
        real.set.call(style, value);
      },
    });
    return writes;
  }

  /** Queue rAF callbacks and drain them the way a browser would, one frame at a time. */
  function queueFrames() {
    const frames = [];
    const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      frames.push(cb);
      return frames.length;
    });
    return {
      frames,
      drain(count = Infinity) {
        let done = 0;
        while (frames.length && done < count) {
          frames.shift()();
          done += 1;
        }
      },
      restore: () => raf.mockRestore(),
    };
  }

  it('damages the region on every promised frame, then presents one clean one', () => {
    // MEASURED on the kitchen (2026-09-15): `left % 2 ? '0.995' : ''` counted
    // down from four wrote the value already there on steps 1 and 3, so only
    // two of the promised four frames damaged anything — one buffer short of
    // the chain, and the clock's old minute came back after 0.4s.
    const node = document.createElement('div');
    document.body.append(node);
    const writes = recordOpacity(node);
    const { drain, restore } = queueFrames();
    try {
      settleRepaint(node, 4);
      drain();
      expect(writes).toHaveLength(5);
      expect(writes.at(-1)).toBe('');
      const nudges = writes.slice(0, 4);
      for (const value of nudges) expect(value).not.toBe('');
      for (let i = 1; i < nudges.length; i += 1) expect(nudges[i]).not.toBe(nudges[i - 1]);
      expect(node.style.opacity).toBe('');
    } finally {
      restore();
      node.remove();
    }
  });

  it('two overlapping settles never write the same value twice in a row', () => {
    // ambient.paint() is also called from onAlerts and onPeopleLoaded, so a
    // second chain can start within frames of the minute's; two chains that
    // alternate between the same two values write no-op frames.
    const node = document.createElement('div');
    document.body.append(node);
    const writes = recordOpacity(node);
    const { drain, restore } = queueFrames();
    try {
      settleRepaint(node, 4);
      drain(1);
      settleRepaint(node, 4);
      drain();
      expect(writes.length).toBeGreaterThanOrEqual(5);
      for (let i = 1; i < writes.length; i += 1) expect(writes[i]).not.toBe(writes[i - 1]);
      expect(writes.at(-1)).toBe('');
      expect(node.style.opacity).toBe('');
    } finally {
      restore();
      node.remove();
    }
  });

  it('spends nothing on the low tier, which has no stale-buffer class to cure', () => {
    // The desk runs --disable-gpu: software compositing, no swapchain, and a
    // Pi Zero has better things to do with five frames a minute.
    document.documentElement.dataset.tier = 'low';
    const node = document.createElement('div');
    document.body.append(node);
    const { frames, restore } = queueFrames();
    try {
      settleRepaint(node, 4);
      expect(frames).toHaveLength(0);
      expect(node.style.opacity).toBe('');
    } finally {
      restore();
      delete document.documentElement.dataset.tier;
      node.remove();
    }
  });
});
