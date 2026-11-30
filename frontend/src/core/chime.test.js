import { describe, expect, it, vi } from 'vitest';

import { createTimerChime } from './chime.js';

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
