/**
 * Cover limits.
 *
 * The assertion that matters most is the one about `open_cover`: a service that
 * takes no argument cannot honour a limit, and clamping only the sliders would
 * leave the buttons — which is how most people open a blind — driving straight
 * past it.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  _resetCoverLimits,
  closeCall,
  describePosition,
  fromVisible,
  groupCloseCalls,
  groupOpenCalls,
  groupPositionCalls,
  isLimited,
  loadCoverLimits,
  openCall,
  rangeFor,
  toVisible,
  memberPositionCalls,
} from './covers.js';

const BIG = 'cover.big_main_window';
const SKY = 'cover.skylight';

function withLimits(body) {
  return loadCoverLimits(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(body) }),
  );
}

beforeEach(() => {
  _resetCoverLimits();
});

describe('before anything is loaded', () => {
  it('assumes full travel', () => {
    expect(rangeFor(BIG)).toEqual({ min: 0, max: 100 });
    expect(isLimited(BIG)).toBe(false);
  });
});

describe('loading', () => {
  it('applies the house default to every cover', async () => {
    await withLimits({ default: { min: 0, max: 83 }, per_entity: {} });
    expect(rangeFor(BIG).max).toBe(83);
    expect(rangeFor('cover.anything').max).toBe(83);
  });

  it('lets one cover disagree', async () => {
    await withLimits({
      default: { min: 0, max: 83 },
      per_entity: { [SKY]: { min: 0, max: 40 } },
    });
    expect(rangeFor(SKY).max).toBe(40);
    expect(rangeFor(BIG).max).toBe(83);
  });

  it('means no limits when it cannot reach the server', async () => {
    // A blind that moves its full travel is the behaviour without this feature,
    // which is the right thing to fall back to.
    await loadCoverLimits(() => Promise.reject(new Error('offline')));
    expect(rangeFor(BIG)).toEqual({ min: 0, max: 100 });
  });

  it('does not retry on every render after a failure', async () => {
    const fetcher = vi.fn(() => Promise.reject(new Error('offline')));
    await loadCoverLimits(fetcher);
    await loadCoverLimits(fetcher);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('asks once however many cards want it', async () => {
    const fetcher = vi.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ default: { min: 0, max: 83 } }) }),
    );
    await Promise.all([loadCoverLimits(fetcher), loadCoverLimits(fetcher)]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});

describe('the range is the scale', () => {
  beforeEach(async () => {
    await withLimits({ default: { min: 20, max: 83 }, per_entity: {} });
  });

  it('maps the top of the card to the top of the blind', () => {
    // Dragging a card to 100 should mean *this* blind's maximum, so the number
    // on the card is the number you set.
    expect(fromVisible(BIG, 100)).toBe(83);
    expect(fromVisible(BIG, 0)).toBe(20);
    expect(fromVisible(BIG, 50)).toBe(52);
  });

  it('shows a blind at its maximum as full', () => {
    expect(toVisible(BIG, 83)).toBe(100);
    expect(toVisible(BIG, 20)).toBe(0);
  });

  it('clamps a position that is already outside the range', () => {
    // A blind somebody moved by hand, or one that was open before the limit
    // was set.
    expect(toVisible(BIG, 95)).toBe(100);
    expect(toVisible(BIG, 5)).toBe(0);
  });

  it('has nothing to show for a cover with no position', () => {
    expect(toVisible(BIG, null)).toBeNull();
    expect(toVisible(BIG, undefined)).toBeNull();
  });

  it('does not divide by zero for a pinned cover', async () => {
    await _resetCoverLimits();
    await withLimits({ default: { min: 50, max: 50 }, per_entity: {} });
    expect(toVisible(BIG, 50)).toBe(100);
    expect(toVisible(BIG, 10)).toBe(0);
    expect(fromVisible(BIG, 70)).toBe(50);
  });
});

describe('opening and closing', () => {
  it('uses open_cover when there is nothing to limit', async () => {
    // It is the right service, it is what an integration optimises for, and
    // some covers move faster for it.
    await withLimits({ default: { min: 0, max: 100 }, per_entity: {} });
    expect(openCall(BIG)).toEqual(['open_cover', {}]);
    expect(closeCall(BIG)).toEqual(['close_cover', {}]);
  });

  it('stops using open_cover the moment there is a limit', async () => {
    // `open_cover` takes no argument and means fully. This is the case a
    // slider-only clamp misses entirely.
    await withLimits({ default: { min: 0, max: 83 }, per_entity: {} });
    expect(openCall(BIG)).toEqual(['set_cover_position', { position: 83 }]);
    // Closing is still unlimited here, so it keeps the cheaper service.
    expect(closeCall(BIG)).toEqual(['close_cover', {}]);
  });

  it('honours a floor on closing', async () => {
    await withLimits({ default: { min: 15, max: 100 }, per_entity: {} });
    expect(closeCall(BIG)).toEqual(['set_cover_position', { position: 15 }]);
  });
});

describe('a group of covers', () => {
  it('sends one call when they all agree', async () => {
    // Six calls arrive staggered and make the blinds move like a wave.
    await withLimits({ default: { min: 0, max: 83 }, per_entity: {} });
    const calls = groupOpenCalls([BIG, 'cover.b', 'cover.c']);
    expect(calls).toHaveLength(1);
    expect(calls[0]).toEqual(['set_cover_position', { position: 83 }, [BIG, 'cover.b', 'cover.c']]);
  });

  it('splits only as far as the limits actually differ', async () => {
    // The alternative is honouring the strictest limit on every cover, which
    // leaves a blind that could open fully sitting at somebody else's maximum.
    await withLimits({
      default: { min: 0, max: 83 },
      per_entity: { [SKY]: { min: 0, max: 40 } },
    });
    const calls = groupOpenCalls([BIG, 'cover.b', SKY]);
    expect(calls).toHaveLength(2);
    expect(calls.find((c) => c[1].position === 83)[2]).toEqual([BIG, 'cover.b']);
    expect(calls.find((c) => c[1].position === 40)[2]).toEqual([SKY]);
  });

  it('groups a dragged position the same way', async () => {
    await withLimits({
      default: { min: 0, max: 100 },
      per_entity: { [SKY]: { min: 0, max: 50 } },
    });
    const calls = groupPositionCalls([BIG, SKY], 100);
    expect(calls).toHaveLength(2);
    expect(calls.find((c) => c[2].includes(BIG))[1].position).toBe(100);
    expect(calls.find((c) => c[2].includes(SKY))[1].position).toBe(50);
  });

  it('closes as one call when nothing has a floor', async () => {
    await withLimits({ default: { min: 0, max: 83 }, per_entity: {} });
    expect(groupCloseCalls([BIG, 'cover.b'])).toEqual([
      ['close_cover', {}, [BIG, 'cover.b']],
    ]);
  });
});

describe('what a percentage on a blind means', () => {
  /**
   * Asked out loud: "we prob want to humanize it so like 80% but what does that
   * mean 80% open or 80% closed". Home Assistant's convention is that 100 is fully
   * open — a fact about Home Assistant, not about blinds, and nobody standing in
   * front of a wall panel knows it.
   */
  it('says which end it means', () => {
    expect(describePosition(80)).toBe('80% open');
    expect(describePosition(20)).toBe('20% open');
  });

  it('uses words where a number would be silly', () => {
    // "100% open" reads like a measurement of something that is simply open.
    expect(describePosition(100)).toBe('Open');
    expect(describePosition(0)).toBe('Closed');
    expect(describePosition(3)).toBe('Almost closed');
    expect(describePosition(98)).toBe('Almost open');
  });

  it('keeps the number in the short form, where space is tight', () => {
    // A tile's state line sits beside the name. The direction still survives —
    // it is the whole reason the function exists.
    expect(describePosition(3, { style: 'short' })).toBe('3% open');
    expect(describePosition(98, { style: 'short' })).toBe('98% open');
    // The extremes stay words in both: they are shorter, not longer.
    expect(describePosition(0, { style: 'short' })).toBe('Closed');
    expect(describePosition(100, { style: 'short' })).toBe('Open');
  });

  it('rounds rather than showing a blind at 79.6% open', () => {
    expect(describePosition(79.6)).toBe('80% open');
  });

  it('says nothing when there is nothing to say', () => {
    // A cover with no position reports open/closed only, and inventing "0% open"
    // would claim a precision it does not have. `Number(null)` is 0, not NaN, so
    // null has to be rejected before the arithmetic — the same trap that once set
    // sliders to zero on a state update.
    expect(describePosition(null)).toBeNull();
    expect(describePosition(undefined)).toBeNull();
    expect(describePosition('')).toBeNull();
    expect(describePosition('nope')).toBeNull();
  });

  it('clamps rather than reporting an impossible position', () => {
    expect(describePosition(140)).toBe('Open');
    expect(describePosition(-20)).toBe('Closed');
  });
});

describe('memberPositionCalls — per-cover targets, batched by landing spot', () => {
  it('covers that agree share one call; ones that differ get their own', () => {
    const calls = memberPositionCalls([
      ['cover.a', 60],
      ['cover.b', 60],
      ['cover.c', 25],
    ]);
    expect(calls).toEqual([
      ['set_cover_position', { position: 60 }, ['cover.a', 'cover.b']],
      ['set_cover_position', { position: 25 }, ['cover.c']],
    ]);
  });
});

