import { describe, expect, it, vi } from 'vitest';

import { createMessageChime } from './message-chime.js';

/** A Web Audio stand-in: counts tones, never makes a sound. */
function fakeAudio(state = 'running') {
  const tones = [];
  const ctx = {
    state,
    currentTime: 0,
    destination: {},
    resume: vi.fn(async () => {}),
    createOscillator: () => {
      const tone = { frequency: {}, connect: (g) => g, start: vi.fn(), stop: vi.fn() };
      tones.push(tone);
      return tone;
    },
    createGain: () => {
      const gain = {
        gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
        connect: () => ctx.destination,
      };
      return gain;
    },
  };
  return { ctx, tones };
}

const chimeFor = (id, extra = {}) => ({ type: 'message_chime', id, urgent: false, repeat: false, level: 0.15, ...extra });

describe('the message chime', () => {
  it('plays two soft notes when a message arrives', () => {
    const { ctx, tones } = fakeAudio();
    const chime = createMessageChime({ context: () => ctx });
    expect(chime.play(chimeFor('aaaaaaaaaaaa'))).toBe('played');
    expect(tones).toHaveLength(2);
    expect(ctx.resume).toHaveBeenCalled();
  });

  it('plays once per message, and once more only for an urgent repeat', () => {
    const { ctx, tones } = fakeAudio();
    const chime = createMessageChime({ context: () => ctx });
    chime.play(chimeFor('aaaaaaaaaaaa', { urgent: true }));
    expect(chime.play(chimeFor('aaaaaaaaaaaa', { urgent: true }))).toBe('skipped');
    expect(chime.play(chimeFor('aaaaaaaaaaaa', { urgent: true, repeat: true }))).toBe('played');
    expect(chime.play(chimeFor('aaaaaaaaaaaa', { urgent: true, repeat: true }))).toBe('skipped');
    expect(tones).toHaveLength(4);
  });

  it('keeps the level soft whatever it is told', () => {
    const { ctx } = fakeAudio();
    const gains = [];
    const make = ctx.createGain;
    ctx.createGain = () => {
      const gain = make();
      gains.push(gain);
      return gain;
    };
    createMessageChime({ context: () => ctx }).play(chimeFor('bbbbbbbbbbbb', { level: 5 }));
    const peaks = gains.map((g) => g.gain.exponentialRampToValueAtTime.mock.calls[0][0]);
    expect(Math.max(...peaks)).toBeLessThanOrEqual(0.5);
  });

  it('waits for a touch when the browser has not unlocked sound, then plays', async () => {
    const { ctx, tones } = fakeAudio('suspended');
    const chime = createMessageChime({ context: () => ctx, now: () => 1000 });
    expect(chime.play(chimeFor('cccccccccccc'))).toBe('pending');
    expect(tones).toHaveLength(0);
    // The first touch: the browser lets the page sound.
    ctx.resume = vi.fn(async () => { ctx.state = 'running'; });
    const target = new EventTarget();
    chime.unlockOnGesture(target);
    target.dispatchEvent(new Event('pointerdown'));
    await vi.waitFor(() => expect(tones).toHaveLength(2));
    expect(chime.pending).toBeNull();
  });

  it('drops a locked chime that is stale by the time of the touch', async () => {
    const { ctx, tones } = fakeAudio('suspended');
    let clock = 1000;
    const chime = createMessageChime({ context: () => ctx, now: () => clock });
    chime.play(chimeFor('dddddddddddd'));
    clock += 5 * 60_000;
    ctx.resume = vi.fn(async () => { ctx.state = 'running'; });
    expect(await chime.unlock()).toBe(true);
    expect(tones).toHaveLength(0);
  });

  it('is quiet, not broken, without Web Audio', () => {
    const chime = createMessageChime({ context: () => null });
    expect(chime.play(chimeFor('eeeeeeeeeeee'))).toBe('skipped');
    expect(chime.play({ type: 'message_chime' })).toBe('skipped');
  });
});
