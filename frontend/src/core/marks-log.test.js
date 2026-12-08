import { describe, expect, it, vi } from 'vitest';

import { createMarks } from './marks-log.js';

function clock() {
  let at = 1000;
  return { now: () => at, tick: (ms) => { at += ms; } };
}

describe('the camera open stopwatch', () => {
  it('is off, loading nothing, unless the screen turned it on', async () => {
    const { marks } = await import('./marks.js');
    expect(() => { marks.open('door'); marks.mark('door', 'poster'); }).not.toThrow();
  });

  it('says how long each step took from the open, per camera', () => {
    const time = clock();
    const log = vi.fn();
    const mark = vi.fn();
    const marks = createMarks({ now: time.now, log, perf: { mark } });
    marks.open('door');
    time.tick(40);
    marks.mark('door', 'poster');
    time.tick(260);
    marks.mark('door', 'transport', 'webrtc');
    expect(log.mock.calls.map(([line]) => line)).toEqual([
      'homeframe: camera timing door open +0ms',
      'homeframe: camera timing door poster +40ms',
      'homeframe: camera timing door transport (webrtc) +300ms',
    ]);
    expect(mark).toHaveBeenCalledWith('hf-camera:door:poster', { detail: { ms: 40, detail: '' } });
  });

  it('counts from the moment the tile was asked for, not from when the player began', () => {
    const time = clock();
    const log = vi.fn();
    const marks = createMarks({ now: time.now, log });
    marks.open('door', 900);
    marks.mark('door', 'start');
    expect(log.mock.calls.at(-1)[0]).toBe('homeframe: camera timing door start +100ms');
  });

  it('starts a camera that was never opened from its first step, and opens again from zero', () => {
    const time = clock();
    const log = vi.fn();
    const marks = createMarks({ now: time.now, log });
    marks.mark('yard', 'resolved');
    time.tick(50);
    marks.open('yard');
    time.tick(5);
    marks.mark('yard', 'poster');
    expect(log.mock.calls.at(-1)[0]).toBe('homeframe: camera timing yard poster +5ms');
  });
});
