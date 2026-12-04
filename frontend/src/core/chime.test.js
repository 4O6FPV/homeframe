import { describe, expect, it, vi } from 'vitest';

import { createDoorbellChime, createTimerChime } from './chime.js';

const timer = (key, seconds = 0) => ({ key, kind: 'timer', seconds, rule_id: `house:${key}` });

describe('the timer chime', () => {
  it('rings once for a timer that has just gone off', () => {
    const play = vi.fn();
    const chime = createTimerChime(play);
    expect(chime([timer('cook-timer-a')])).toBe(true);
    expect(chime([timer('cook-timer-a', 5)])).toBe(false);
    expect(play).toHaveBeenCalledTimes(1);
  });

  it('rings again for the next one, and not for other alerts', () => {
    const play = vi.fn();
    const chime = createTimerChime(play);
    chime([timer('cook-timer-a')]);
    chime([timer('cook-timer-a'), { key: 'washer', kind: 'laundry', seconds: 0 }]);
    expect(play).toHaveBeenCalledTimes(1);
    chime([timer('cook-timer-a'), timer('cook-timer-b')]);
    expect(play).toHaveBeenCalledTimes(2);
  });

  it('does not ring on a reload for a timer that went off a while ago', () => {
    const play = vi.fn();
    createTimerChime(play)([timer('cook-timer-a', 600)]);
    expect(play).not.toHaveBeenCalled();
  });
});

describe('the doorbell chime', () => {
  const bell = (key, seconds = 0) => ({ key, kind: 'doorbell', seconds, camera: 'front_door', rule_id: `house:${key}` });

  it('rings once for a press, and not for a timer', () => {
    const play = vi.fn();
    const chime = createDoorbellChime(play);
    expect(chime([timer('cook-timer-a')])).toBe(false);
    expect(chime([bell('doorbell-front_door')])).toBe(true);
    expect(chime([bell('doorbell-front_door', 4)])).toBe(false);
    expect(play).toHaveBeenCalledTimes(1);
  });

  it('rings for the next press once the last one was cleared', () => {
    const play = vi.fn();
    const chime = createDoorbellChime(play);
    chime([bell('doorbell-front_door')]);
    chime([]);
    chime([bell('doorbell-front_door')]);
    expect(play).toHaveBeenCalledTimes(2);
  });
});
