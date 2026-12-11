// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { PICTURES, TICK_MS, createOkWakeFace } from './okwake.js';
import { wireOkWake } from './okwake-boot.js';

const SCHOOL = { weekday: '07:00', weekend: '08:00', start: '19:00', almost_minutes: 15, ok_minutes: 30 };
const at = (...parts) => new Date(...parts).getTime();
const settle = () => new Promise((resolve) => { setTimeout(resolve, 0); });

/** A face on a clock the test moves, with the interval's tick in hand. */
async function face(now) {
  const state = { now, tick: null, cancelled: 0 };
  const made = createOkWakeFace({
    sheet: () => Promise.resolve(),
    clock: () => state.now,
    every: (fn, ms) => { state.tick = fn; state.every = ms; return 7; },
    cancel: () => { state.cancelled += 1; state.tick = null; },
  });
  await settle();
  return { made, state };
}
const shown = () => document.querySelector('.hd-okwake');

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe('the ok-to-wake face', () => {
  it('draws nothing until it is told the clock has the screen', async () => {
    const { made } = await face(at(2026, 6, 27, 22, 0));
    expect(shown()).toBe(null);
    expect(made.stage).toBe(null);
  });

  it('shows the moon at night, with a name and no words on the glass', async () => {
    const { made, state } = await face(at(2026, 6, 27, 22, 0));
    made.show(SCHOOL);
    expect(made.stage).toBe('night');
    expect(shown().getAttribute('role')).toBe('img');
    expect(shown().getAttribute('aria-label')).toBe('Still night');
    expect(shown().textContent).toBe('');
    expect(state.every).toBe(TICK_MS);
    // One picture per stage, all there for the fade; each its own shapes.
    expect(shown().querySelectorAll('.hd-okwake__scene svg')).toHaveLength(3);
    const shapes = Object.values(PICTURES).map((parts) => parts.map(([tag]) => tag).join(' '));
    expect(new Set(shapes).size).toBe(3);
  });

  it('turns the picture by itself, with no word from the server', async () => {
    const { made, state } = await face(at(2026, 6, 27, 22, 0));
    made.show(SCHOOL);
    const node = shown();
    state.now = at(2026, 6, 28, 6, 45);
    state.tick();
    expect(made.stage).toBe('almost');
    expect(shown().getAttribute('aria-label')).toBe('Almost time');
    state.now = at(2026, 6, 28, 7, 0);
    state.tick();
    expect(made.stage).toBe('ok');
    expect(shown().getAttribute('aria-label')).toBe('OK to get up');
    // The same element throughout: a stage is a fade, not a rebuild.
    expect(shown()).toBe(node);
    // Past the OK time with the server silent, the sun stays.
    state.now = at(2026, 6, 28, 7, 40);
    state.tick();
    expect(made.stage).toBe('ok');
  });

  it('goes by the server\'s clock when this screen\'s is out', async () => {
    // This screen thinks it is 06:50; the server says 07:00.
    const { made } = await face(at(2026, 6, 28, 6, 50));
    made.show({ ...SCHOOL, now: at(2026, 6, 28, 7, 0) });
    expect(made.stage).toBe('ok');
  });

  it('comes down when hidden, and stops its clock', async () => {
    const { made, state } = await face(at(2026, 6, 27, 22, 0));
    made.show(SCHOOL);
    made.hide();
    expect(shown()).toBe(null);
    expect(state.cancelled).toBe(1);
    made.show({ start: '19:00' });
    expect(shown()).toBe(null);
  });

  it('lets a touch through to the rest underneath', async () => {
    const { made } = await face(at(2026, 6, 27, 22, 0));
    made.show(SCHOOL);
    expect(shown().querySelector('button, a, [tabindex]')).toBe(null);
  });
});

describe('the boot side', () => {
  function part({ fail = 0 } = {}) {
    const made = [];
    let left = fail;
    const load = vi.fn(() => {
      if (left > 0) {
        left -= 1;
        return Promise.reject(new Error('offline'));
      }
      return Promise.resolve({
        createOkWakeFace: () => {
          const one = { show: vi.fn(), hide: vi.fn(), destroy: vi.fn() };
          made.push(one);
          return one;
        },
      });
    });
    return { load, made };
  }
  const rest = (extra = {}) => ({ type: 'screensaver', state: 'on', mode: 'black', ...extra });

  it('fetches nothing on a screen that is never told of a clock', async () => {
    const face = part();
    const wired = wireOkWake({ part: face, woke: () => () => {} });
    wired.onDirective(rest());
    wired.onDirective({ type: 'screensaver', state: 'off' });
    await settle();
    expect(face.load).not.toHaveBeenCalled();
  });

  it('shows the face for a rest with the clock, and takes it down for one without', async () => {
    const face = part();
    const wired = wireOkWake({ part: face, woke: () => () => {} });
    wired.onDirective(rest({ okwake: SCHOOL }));
    await settle();
    expect(face.load).toHaveBeenCalledTimes(1);
    expect(face.made[0].show).toHaveBeenCalledWith(SCHOOL);
    wired.onDirective(rest({ mode: 'ambient' }));
    expect(face.made[0].hide).toHaveBeenCalledTimes(1);
    wired.onDirective(rest({ okwake: { ...SCHOOL, weekday: '06:30' } }));
    expect(face.made[0].show).toHaveBeenLastCalledWith({ ...SCHOOL, weekday: '06:30' });
    wired.onDirective({ type: 'screensaver', state: 'off' });
    expect(face.made[0].hide).toHaveBeenCalledTimes(2);
    expect(face.load).toHaveBeenCalledTimes(1);
  });

  it('comes down when a touch ends the rest', async () => {
    const face = part();
    let wake = null;
    const wired = wireOkWake({ part: face, woke: (listener) => { wake = listener; return () => {}; } });
    wired.onDirective(rest({ okwake: SCHOOL }));
    await settle();
    wake();
    expect(face.made[0].hide).toHaveBeenCalledTimes(1);
  });

  it('shows the latest word when the face lands late, and none if woken meanwhile', async () => {
    const face = part();
    let wake = null;
    const wired = wireOkWake({ part: face, woke: (listener) => { wake = listener; return () => {}; } });
    wired.onDirective(rest({ okwake: SCHOOL }));
    wake();
    await settle();
    expect(face.made[0].show).not.toHaveBeenCalled();
    expect(face.made[0].hide).toHaveBeenCalled();
  });

  it('logs a face that cannot be fetched, and asks again at the next rest', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const face = part({ fail: 1 });
    const wired = wireOkWake({ part: face, woke: () => () => {} });
    wired.onDirective(rest({ okwake: SCHOOL }));
    await settle();
    expect(warn).toHaveBeenCalled();
    wired.onDirective(rest({ okwake: SCHOOL }));
    await settle();
    expect(face.made[0].show).toHaveBeenCalledWith(SCHOOL);
  });
});
