import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  MIN_ACCEPTABLE_FPS,
  TierController,
  TIERS,
  measureFps,
  normaliseTier,
  stepDown,
} from './tier.js';

afterEach(() => {
  document.documentElement.removeAttribute('data-tier');
  vi.restoreAllMocks();
});

/** A requestAnimationFrame that runs at a chosen frame rate. */
function fakeRaf(fps) {
  let time = 0;
  const step = 1000 / fps;
  return {
    raf: (callback) => {
      time += step;
      queueMicrotask(callback);
    },
    now: () => time,
  };
}

describe('tier values', () => {
  it('orders low to high', () => {
    expect(TIERS).toEqual(['low', 'standard', 'high']);
  });

  it('falls back to standard for anything unrecognised', () => {
    // An unknown tier must not disable styling entirely — a device with a
    // typo'd profile should still look like something.
    expect(normaliseTier('turbo')).toBe('standard');
    expect(normaliseTier(undefined)).toBe('standard');
    expect(normaliseTier(null)).toBe('standard');
  });

  it('steps down one level and stops at low', () => {
    expect(stepDown('high')).toBe('standard');
    expect(stepDown('standard')).toBe('low');
    expect(stepDown('low')).toBe('low');
  });
});

describe('applying a tier', () => {
  it('stamps the document so CSS can gate on it', () => {
    new TierController().apply('high');
    expect(document.documentElement.dataset.tier).toBe('high');
  });

  it('notifies on change', () => {
    const onChange = vi.fn();
    new TierController({ onChange }).apply('low');
    expect(onChange).toHaveBeenCalledWith('low');
  });
});

describe('measuring', () => {
  it('reports the frame rate it observed', async () => {
    const { raf, now } = fakeRaf(60);
    await expect(measureFps({ raf, now, sampleMs: 500 })).resolves.toBeGreaterThan(55);
  });

  it('reports a low frame rate as low', async () => {
    const { raf, now } = fakeRaf(20);
    await expect(measureFps({ raf, now, sampleMs: 500 })).resolves.toBeLessThan(30);
  });
});

describe('verification', () => {
  it('keeps the tier when the hardware keeps up', async () => {
    const controller = new TierController();
    controller.apply('high');
    const { raf, now } = fakeRaf(60);
    await expect(controller.verify({ raf, now, sampleMs: 500 })).resolves.toBe('high');
    expect(document.documentElement.dataset.tier).toBe('high');
  });

  it('steps down when the device cannot keep up', async () => {
    // The point of measuring: a profile labelled `high` on a device that is
    // not should degrade rather than stutter.
    const controller = new TierController();
    controller.apply('high');
    const { raf, now } = fakeRaf(22);
    await expect(controller.verify({ raf, now, sampleMs: 500 })).resolves.toBe('standard');
    expect(document.documentElement.dataset.tier).toBe('standard');
  });

  it('says so loudly when it downgrades', async () => {
    // A panel that silently downgrades looks like a panel that was always
    // plain, and nobody investigates a device that never reported a problem.
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const controller = new TierController();
    controller.apply('high');
    const { raf, now } = fakeRaf(20);
    await controller.verify({ raf, now, sampleMs: 500 });
    expect(warn).toHaveBeenCalled();
    expect(String(warn.mock.calls[0][0])).toMatch(/stepping down/i);
  });

  it('only steps down once, never up', async () => {
    // Re-enabling effects on a device that just proved it cannot render them
    // would make the controller oscillate.
    const controller = new TierController();
    controller.apply('standard');
    const slow = fakeRaf(20);
    await controller.verify({ raf: slow.raf, now: slow.now, sampleMs: 400 });
    expect(controller.tier).toBe('low');
    const fast = fakeRaf(60);
    await controller.verify({ raf: fast.raf, now: fast.now, sampleMs: 400 });
    expect(controller.tier).toBe('low');
  });

  it('does not measure at all when already at the lowest tier', async () => {
    const raf = vi.fn();
    const controller = new TierController();
    controller.apply('low');
    await expect(controller.verify({ raf })).resolves.toBe('low');
    expect(raf).not.toHaveBeenCalled();
  });

  it('uses a threshold where judder becomes visible', () => {
    expect(MIN_ACCEPTABLE_FPS).toBeGreaterThan(30);
    expect(MIN_ACCEPTABLE_FPS).toBeLessThan(60);
  });
});

describe('a measured step down', () => {
  it('outlives the profile tier applied again on every reconnect', async () => {
    const controller = new TierController();
    controller.apply('standard');
    const { raf, now } = fakeRaf(22);
    await expect(controller.verify({ raf, now, sampleMs: 500 })).resolves.toBe('low');
    expect(controller.apply('standard')).toBe('low');
    expect(document.documentElement.dataset.tier).toBe('low');
  });
});
