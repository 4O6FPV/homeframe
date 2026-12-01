// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetCook, setCook } from '../core/cook.js';
import { PRESETS, TIMER_SLUG, timerName, timerOrder, timersSheet } from './window-timers.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function cookBody(timers, now = Date.now() / 1000) {
  return { progress: {}, timers, now, stale_hours: 12 };
}

function mount(api) {
  const say = vi.fn();
  const built = timersSheet(api, { say });
  document.body.replaceChildren(...built.sections);
  built.start();
  return { built, say, root: document.body };
}

afterEach(() => {
  document.body.replaceChildren();
  resetCook();
  vi.useRealTimers();
});

describe('timers without a recipe', () => {
  it('names a timer, a recipe’s too, and puts what ends soonest first', () => {
    expect(timerName({ label: '10 min', recipe: '' })).toBe('10 min');
    expect(timerName({ label: '', seconds: 90, recipe: 'Chili' })).toBe('1 min 30 sec · Chili');
    const now = 1_000_000;
    const order = timerOrder([
      { id: 'done', state: 'done' },
      { id: 'late', state: 'running', ends_at: now / 1000 + 600 },
      { id: 'soon', state: 'running', ends_at: now / 1000 + 60 },
    ], now);
    expect(order.map((t) => t.id)).toEqual(['soon', 'late', 'done']);
  });

  it('starts one with a tap on its minutes, filed under no recipe', async () => {
    // Each answer stamped when it is given: an older one is a reply that crossed a push (core/cook.js).
    const started = () => cookBody([{ id: 'a1', slug: TIMER_SLUG, recipe: '', label: '5 min', seconds: 300, state: 'running', ends_at: Date.now() / 1000 + 300 }]);
    const api = { cookState: vi.fn(async () => cookBody([])), cookTimerStart: vi.fn(async () => started()), cookTimer: vi.fn() };
    const { root, built } = mount(api);
    await flush();
    expect(root.querySelector('.hd-timers__empty')).not.toBeNull();
    expect([...root.querySelectorAll('[data-minutes]')].map((n) => Number(n.dataset.minutes))).toEqual(PRESETS);
    root.querySelector('[data-minutes="5"]').click();
    await flush();
    expect(api.cookTimerStart).toHaveBeenCalledWith({ slug: TIMER_SLUG, recipe: '', step: 0, key: '5m', label: '5 min', seconds: 300 });
    const row = root.querySelector('[data-timer="a1"]');
    expect(row.textContent).toContain('5 min');
    expect(row.querySelector('.hd-win__row-level').textContent).toMatch(/^[45]:\d\d$/);
    built.destroy();
  });

  it('counts down in place each second, and pauses and stops', async () => {
    vi.useFakeTimers();
    const ends = Date.now() / 1000 + 125;
    setCook(cookBody([{ id: 'b2', slug: TIMER_SLUG, recipe: '', label: '3 min', seconds: 180, state: 'running', ends_at: ends }]));
    const api = { cookTimer: vi.fn(async () => cookBody([])) };
    const { root, built } = mount(api);
    const row = root.querySelector('[data-timer="b2"]');
    const level = row.querySelector('.hd-win__row-level');
    expect(level.textContent).toBe('2:05');
    vi.advanceTimersByTime(5000);
    // The same row, its countdown moved on: nothing swapped under a finger.
    expect(root.querySelector('[data-timer="b2"]')).toBe(row);
    expect(level.textContent).toBe('2:00');
    row.querySelector('[aria-label="Pause 3 min"]').click();
    expect(api.cookTimer).toHaveBeenCalledWith('b2', 'pause');
    row.querySelector('[aria-label="Stop 3 min"]').click();
    expect(api.cookTimer).toHaveBeenCalledWith('b2', 'cancel');
    built.destroy();
  });

  it('says when the server refuses', async () => {
    const refusal = Object.assign(new Error('12 timers are already running'), { status: 409 });
    const api = { cookTimerStart: vi.fn(async () => { throw refusal; }) };
    const { root, say, built } = mount(api);
    root.querySelector('[data-minutes="1"]').click();
    await flush();
    expect(say).toHaveBeenCalledWith('12 timers are already running');
    built.destroy();
  });
});
