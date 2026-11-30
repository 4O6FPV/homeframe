import { describe, expect, it, vi } from 'vitest';

import { createAlarmSound, LOAD_TIMEOUT_MS, PATTERNS, RAMP_SECONDS, soundUrl, START_LEVEL } from './alarm-sound.js';

/** A Web Audio stand-in that records what was scheduled. */
function fakeAudio({ state = 'running', decodes = true } = {}) {
  const param = () => ({ calls: [], value: 0,
    setValueAtTime(v, t) { this.calls.push(['set', v, t]); },
    linearRampToValueAtTime(v, t) { this.calls.push(['linear', v, t]); },
    exponentialRampToValueAtTime(v, t) { this.calls.push(['exp', v, t]); },
    cancelScheduledValues(t) { this.calls.push(['cancel', t]); } });
  const ctx = {
    state,
    currentTime: 0,
    destination: {},
    oscillators: [],
    gains: [],
    sources: [],
    decoded: [],
    resume: vi.fn(async () => {}),
    createGain() {
      const node = { gain: param(), connect: vi.fn((to) => to), disconnect: vi.fn() };
      ctx.gains.push(node);
      return node;
    },
    createBufferSource() {
      const node = { buffer: null, loop: false, connect: vi.fn((to) => to), start: vi.fn(), stop: vi.fn() };
      ctx.sources.push(node);
      return node;
    },
    decodeAudioData: vi.fn(async (bytes) => {
      ctx.decoded.push(bytes);
      if (!decodes) throw new Error('codec');
      return { duration: 30, bytes };
    }),
    createOscillator() {
      const node = { type: '', frequency: { value: 0 }, connect: vi.fn((to) => to), start: vi.fn(), stop: vi.fn() };
      ctx.oscillators.push(node);
      return node;
    },
  };
  return ctx;
}

const noFile = async () => { throw new Error('offline'); };
const bytes = (n = 8) => new Uint8Array(n).buffer;

function timers() {
  const live = new Map();
  let next = 1;
  return {
    every: (fn) => { live.set(next, fn); return next++; },
    cancel: (id) => live.delete(id),
    tick: () => { for (const fn of [...live.values()]) fn(); },
    size: () => live.size,
  };
}

describe('the alarm sound', () => {
  it('rises from quiet to full over a minute', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    expect(await sound.start('gentle')).toBe(true);
    const master = ctx.gains[0];
    // Exponential: equal steps in loudness, not a jump to loud and a long plateau.
    expect(master.gain.calls[0]).toEqual(['set', START_LEVEL, 0.05]);
    expect(master.gain.calls[1]).toEqual(['exp', 1, 0.05 + RAMP_SECONDS]);
    expect(sound.playing()).toBe('gentle');
    expect(sound.source()).toBe('pattern');
  });

  it('gentle is rising sine notes; classic is square beeps', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    await sound.start('gentle');
    const gentle = ctx.oscillators.slice(0, PATTERNS.gentle.notes.length);
    expect(gentle.every((o) => o.type === 'sine')).toBe(true);
    const pitches = gentle.map((o) => o.frequency.value);
    expect(pitches).toEqual([...pitches].sort((a, b) => a - b));
    ctx.oscillators.length = 0;
    await sound.start('classic');
    expect(ctx.oscillators.length).toBeGreaterThan(0);
    expect(ctx.oscillators.every((o) => o.type === 'square')).toBe(true);
  });

  it('loops: notes keep being queued as the audio clock runs', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    await sound.start('classic');
    const first = ctx.oscillators.length;
    ctx.currentTime = 30;
    t.tick();
    expect(ctx.oscillators.length).toBeGreaterThan(first + 100);
    const lastStart = Math.max(...ctx.oscillators.map((o) => o.start.mock.calls[0][0]));
    expect(lastStart).toBeGreaterThan(30);
  });

  it('stops at once, queued notes too, and stays stopped', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    await sound.start('gentle');
    ctx.currentTime = 3;
    sound.stop();
    expect(sound.playing()).toBeNull();
    expect(t.size()).toBe(0);
    expect(ctx.oscillators.every((o) => o.stop.mock.calls.some(([at]) => at === 0))).toBe(true);
    expect(ctx.gains[0].gain.calls.at(-1)).toEqual(['set', 0, 3]);
    expect(ctx.gains[0].disconnect).toHaveBeenCalled();
  });

  it('a preview never cuts in over a ringing alarm, and its stop leaves the alarm alone', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    await sound.start('classic');
    expect(await sound.start('gentle', { tag: 'preview', rise: 0 })).toBe(false);
    sound.stop('preview');
    expect(sound.playing()).toBe('classic');
  });

  it('says so when the browser has not allowed sound', async () => {
    const ctx = fakeAudio({ state: 'suspended' });
    const sound = createAlarmSound({ makeContext: () => ctx, every: () => 1, cancel: () => {}, fetchBytes: noFile });
    expect(await sound.start('gentle')).toBe(false);
    const none = createAlarmSound({ makeContext: () => null });
    expect(await none.start('gentle')).toBe(false);
  });

  it('rises to the alarm\'s volume over its rise time, or is there at once with no rise', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes: noFile });
    await sound.start('gentle', { volume: 0.5, rise: 300 });
    expect(ctx.gains[0].gain.calls.slice(0, 2)).toEqual([['set', START_LEVEL, 0.05], ['exp', 0.5, 300.05]]);
    ctx.gains.length = 0;
    await sound.start('gentle', { volume: 0.7, rise: 0 });
    expect(ctx.gains[0].gain.calls).toEqual([['set', 0.7, 0.05]]);
  });
});

describe('the alarm sound from the library', () => {
  it('plays the alarm\'s file, looped, through the rising gain', async () => {
    const ctx = fakeAudio();
    const t = timers();
    const fetchBytes = vi.fn(async () => bytes());
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes });
    expect(await sound.start('birdsong', { volume: 0.8, rise: 120 })).toBe(true);
    expect(fetchBytes).toHaveBeenCalledWith('/api/alarms/sounds/birdsong/file');
    expect(ctx.sources).toHaveLength(1);
    expect(ctx.sources[0].loop).toBe(true);
    expect(ctx.sources[0].buffer.duration).toBe(30);
    expect(ctx.sources[0].connect).toHaveBeenCalledWith(ctx.gains[0]);
    expect(ctx.gains[0].gain.calls.slice(0, 2)).toEqual([['set', START_LEVEL, 0.05], ['exp', 0.8, 120.05]]);
    expect(ctx.oscillators).toHaveLength(0);
    expect(t.size()).toBe(0);
    expect(sound.source()).toBe('file');
    sound.stop();
    expect(ctx.sources[0].stop).toHaveBeenCalledWith(0);
  });

  it('falls back to the pattern when the file cannot be fetched or decoded, so it is never silent', async () => {
    for (const [ctx, fetchBytes, pattern] of [
      [fakeAudio(), noFile, 'classic'],
      [fakeAudio({ decodes: false }), async () => bytes(), 'gentle'],
    ]) {
      const t = timers();
      const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes });
      // A library id with no pattern of its own falls back to gentle.
      expect(await sound.start(pattern === 'classic' ? 'classic' : 'u-abc123')).toBe(true);
      expect(ctx.sources).toHaveLength(0);
      expect(ctx.oscillators.every((o) => o.type === PATTERNS[pattern].type)).toBe(true);
      expect(ctx.oscillators.length).toBeGreaterThan(0);
      expect(sound.source()).toBe('pattern');
    }
  });

  it('falls back when the file has not come within the timeout', async () => {
    const ctx = fakeAudio();
    const t = timers();
    let fire = null;
    const wait = vi.fn((fn, ms) => { fire = fn; return ms; });
    const sound = createAlarmSound({
      makeContext: () => ctx, every: t.every, cancel: t.cancel, wait, unwait: () => {},
      fetchBytes: () => new Promise(() => {}),
    });
    const started = sound.start('birdsong');
    await Promise.resolve();
    expect(wait).toHaveBeenCalledWith(expect.any(Function), LOAD_TIMEOUT_MS);
    expect(sound.source()).toBe('loading');
    fire();
    expect(await started).toBe(true);
    expect(sound.source()).toBe('pattern');
  });

  it('a prefetched file is not fetched again at the ring, and a failed one is tried again', async () => {
    const ctx = fakeAudio();
    const t = timers();
    let fail = true;
    const fetchBytes = vi.fn(async () => {
      if (fail) throw new Error('blip');
      return bytes();
    });
    const sound = createAlarmSound({ makeContext: () => ctx, every: t.every, cancel: t.cancel, fetchBytes });
    sound.prefetch('robin');
    await new Promise((resolve) => setTimeout(resolve, 0));
    fail = false;
    sound.prefetch('robin');
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetchBytes).toHaveBeenCalledTimes(2);
    fail = true;
    expect(await sound.start('robin')).toBe(true);
    expect(sound.source()).toBe('file');
    expect(fetchBytes).toHaveBeenCalledTimes(2);
    // Decoded from a copy, so the held bytes are there for the next ring.
    await sound.start('robin');
    expect(ctx.decoded[0]).not.toBe(ctx.decoded[1]);
    expect(sound.source()).toBe('file');
  });

  it('stopped while the file was on its way: nothing starts', async () => {
    const ctx = fakeAudio();
    const t = timers();
    let arrive;
    const sound = createAlarmSound({
      makeContext: () => ctx, every: t.every, cancel: t.cancel,
      fetchBytes: () => new Promise((resolve) => { arrive = resolve; }),
    });
    const started = sound.start('birdsong');
    await Promise.resolve();
    sound.stop();
    arrive(bytes());
    expect(await started).toBe(false);
    expect(ctx.sources).toHaveLength(0);
    expect(sound.playing()).toBeNull();
  });

  it('asks the library by id', () => {
    expect(soundUrl('u-1a2b')).toBe('/api/alarms/sounds/u-1a2b/file');
  });
});
