import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, serverSkew, sessionTimeline, setMusicMode } from './music-mode.js';
import { _resetProgressLoop, acceptTimeline, CORRECT_S, createProgressDriver, positionAt } from './progress.js';

const tl = (position, atMs, extra = {}) => ({ key: 'a', position, atMs, playing: true, duration: 200, ...extra });

describe('one timeline per track (2026-11-26, "it jumps around")', () => {
  it('moves at one second a second from its anchor, clamped to the track', () => {
    expect(positionAt(tl(10, 1000), 4000)).toBe(13);
    expect(positionAt(tl(10, 1000, { playing: false }), 4000)).toBe(10);
    expect(positionAt(tl(199, 1000), 9000)).toBe(200);
  });

  it('ignores a report that is only the speakers re-read (under the threshold)', () => {
    const current = tl(10, 0);
    // 5 s on, a push says 15.9 (0.9 s ahead) and then 14.2 (0.8 s behind)
    expect(acceptTimeline(current, tl(15.9, 5000))).toBe(current);
    expect(acceptTimeline(current, tl(14.2, 5000))).toBe(current);
  });

  it('takes a seek, a stall, another track, a pause, a forced report', () => {
    const current = tl(10, 0);
    expect(acceptTimeline(current, tl(15 + CORRECT_S + 0.1, 5000)).position).toBeCloseTo(16.6);
    expect(acceptTimeline(current, tl(12, 5000)).position, 'stalled 3 s').toBe(12);
    expect(acceptTimeline(current, tl(0.2, 5000, { key: 'b' })).key).toBe('b');
    expect(acceptTimeline(current, tl(15, 5000, { playing: false })).playing).toBe(false);
    expect(acceptTimeline(current, tl(15.4, 5000), { force: true }).position).toBe(15.4);
  });
});

describe('the server clock', () => {
  afterEach(() => _resetMusicMode());

  it('is the fastest trip of the last few `now` stamps, either direction', () => {
    // this screen 3 s ahead of the server; trips of 200, 40 and 90 ms
    setMusicMode({ active: true, now: 997.0, updated_at: 997 }, 1_000_200);
    setMusicMode({ active: true, now: 998.0, updated_at: 998 }, 1_001_040);
    setMusicMode({ active: true, now: 999.0, updated_at: 999 }, 1_002_090);
    expect(serverSkew()).toBeCloseTo(-3.04, 2);
  });

  it('puts the session anchor on this screen\'s clock', () => {
    setMusicMode({ active: true, now: 1000, updated_at: 1000 }, 1_002_000);
    const timeline = sessionTimeline({ state: 'playing', uri: 'u', title: 't', duration: 100, position: 5, position_at: 999 });
    expect(timeline.atMs).toBe(1_001_000);
    expect(positionAt(timeline, 1_003_000)).toBe(7);
  });
});

describe('the driver', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'requestAnimationFrame', 'cancelAnimationFrame'] });
    _resetProgressLoop();
  });
  afterEach(() => vi.useRealTimers());

  const scale = (node) => Number(node.style.transform.match(/scaleX\(([\d.]+)\)/)[1]);

  it('animates the fill on the compositor where it can, once per timeline', () => {
    const fill = document.createElement('i');
    const made = [];
    fill.animate = (frames, options) => {
      made.push({ frames, options });
      return { cancel() {} };
    };
    const driver = createProgressDriver({ fill });
    const now = Date.now();
    driver.set(tl(50, now));
    expect(made).toHaveLength(1);
    expect(made[0].frames).toEqual([{ transform: 'scaleX(0.25)' }, { transform: 'scaleX(1)' }]);
    expect(made[0].options).toMatchObject({ duration: 150_000, easing: 'linear' });
    // a push 0.6 s off: nothing new to draw
    expect(driver.set(tl(50.6, now))).toBe(false);
    expect(made).toHaveLength(1);
    driver.destroy();
  });

  it('draws by one frame loop where there is no Web Animations, and says each second', () => {
    const fill = document.createElement('i');
    const seconds = [];
    const driver = createProgressDriver({ fill, onSecond: (p) => seconds.push(Math.floor(p)) });
    driver.set(tl(20, Date.now()));
    vi.advanceTimersByTime(2500);
    expect(scale(fill)).toBeCloseTo(22.5 / 200, 3);
    expect(seconds).toEqual([20, 21, 22]);
    driver.hold(100);
    expect(scale(fill)).toBe(0.5);
    vi.advanceTimersByTime(1000);
    expect(scale(fill)).toBe(0.5);
    driver.destroy();
  });
});
