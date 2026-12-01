/**
 * Cook mode, as a kitchen uses it: tick a step and the next one lights; Start
 * over goes back to step 1; every step ticked is a finished dinner; the
 * recipe's times are timer buttons that start, pause and stop the server's
 * timers; and what another screen did arrives as a push and repaints this one.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { resetCook, setCook } from '../core/cook.js';
import { cookMethod, progressText, timerFor, timerWhere } from './cook.js';

const RECIPE = {
  slug: 'chili',
  name: 'Chili',
  steps: [
    { title: '', text: 'Brown the beef.' },
    { title: 'Simmer', text: 'Simmer for 25-30 minutes, stirring.' },
    { title: '', text: 'Rest 5 min, then serve.' },
  ],
};

let clock = 1000;
const body = (over = {}) => ({ now: (clock += 1), progress: {}, timers: [], stale_hours: 12, ...over });

function mount(recipe = RECIPE, api = {}) {
  const ctx = {
    notify: vi.fn(),
    api: {
      cookState: vi.fn().mockResolvedValue(body()),
      cookStep: vi.fn((slug, step, done) => Promise.resolve(body({
        progress: { [slug]: { done: done ? [step] : [] } },
      }))),
      // Answers made when asked: a body stamped at mount would be older than a
      // push the test sends, and rightly dropped.
      cookReset: vi.fn(() => Promise.resolve(body())),
      cookTimerStart: vi.fn((t) => Promise.resolve(body({
        timers: [{ id: 't1', state: 'running', ends_at: clock + t.seconds, remaining: t.seconds, ...t }],
      }))),
      cookTimer: vi.fn(() => Promise.resolve(body())),
      ...api,
    },
  };
  const view = cookMethod(ctx, recipe);
  document.body.append(view.root);
  return { view, ctx, root: view.root };
}

const steps = (root) => [...root.querySelectorAll('.hd-cook__step')];
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  resetCook();
  document.body.replaceChildren();
});
afterEach(() => vi.useRealTimers());

describe('steps', () => {
  it('starts on step 1, lit', () => {
    const { root, view } = mount();
    expect(steps(root)[0].classList.contains('is-now')).toBe(true);
    expect(root.querySelector('.hd-cook__status').textContent).toBe('3 steps');
    view.destroy();
  });

  it('a tap ticks a step, on the server, and lights the next', async () => {
    const { root, ctx, view } = mount();
    steps(root)[0].querySelector('.hd-recipe__steptext').click();
    // Painted at once, before the server answers.
    expect(steps(root)[0].classList.contains('is-done')).toBe(true);
    expect(steps(root)[1].classList.contains('is-now')).toBe(true);
    await flush();
    expect(ctx.api.cookStep).toHaveBeenCalledWith('chili', 0, true);
    expect(steps(root)[0].querySelector('.hd-cook__check').getAttribute('aria-pressed')).toBe('true');
    expect(root.querySelector('.hd-cook__status').textContent).toBe('Step 2 of 3');
    view.destroy();
  });

  it('a tap on a ticked step unticks it', async () => {
    const { root, ctx, view } = mount();
    setCook(body({ progress: { chili: { done: [0] } } }));
    steps(root)[0].querySelector('.hd-cook__check').click();
    await flush();
    expect(ctx.api.cookStep).toHaveBeenCalledWith('chili', 0, false);
    view.destroy();
  });

  it('a step ticked on another screen arrives as a push', () => {
    const { root, view } = mount();
    setCook(body({ progress: { chili: { done: [0, 1] } } }));
    expect(steps(root)[2].classList.contains('is-now')).toBe(true);
    view.destroy();
  });

  it('every step ticked is finished, with Start over', async () => {
    const { root, ctx, view } = mount();
    setCook(body({ progress: { chili: { done: [0, 1, 2] } } }));
    const finished = root.querySelector('.hd-cook__finished');
    expect(finished.hidden).toBe(false);
    expect(root.querySelector('.hd-cook__status').textContent).toBe('All done');
    finished.querySelector('.hd-cook__startover').click();
    await flush();
    expect(ctx.api.cookReset).toHaveBeenCalledWith('chili');
    expect(finished.hidden).toBe(true);
    expect(steps(root)[0].classList.contains('is-now')).toBe(true);
    view.destroy();
  });

  it('a save that fails puts the step back and says so', async () => {
    const { root, ctx, view } = mount(RECIPE, { cookStep: vi.fn().mockRejectedValue(new Error('Not answering right now')) });
    steps(root)[0].click();
    await flush();
    expect(steps(root)[0].classList.contains('is-done')).toBe(false);
    expect(ctx.notify).toHaveBeenCalledWith('Not answering right now', 'error');
    view.destroy();
  });
});

describe('timers in the method', () => {
  it('turns the recipe\'s times into buttons, the range as written', () => {
    const { root, view } = mount();
    const buttons = [...root.querySelectorAll('.hd-cook__timer')];
    expect(buttons.map((b) => b.textContent)).toEqual(['25–30 min', '5 min']);
    expect(steps(root)[1].textContent).toContain('Simmer for 25–30 min, stirring.');
    view.destroy();
  });

  it('starts the upper bound on the server, labelled with the step', async () => {
    const { root, ctx, view } = mount();
    root.querySelector('.hd-cook__timer').click();
    await flush();
    expect(ctx.api.cookTimerStart).toHaveBeenCalledWith({
      slug: 'chili', recipe: 'Chili', step: 1, key: '1:0', label: '25–30 min', seconds: 1800,
    });
    const button = root.querySelector('.hd-cook__timer');
    expect(button.classList.contains('is-running')).toBe(true);
    expect(button.nextElementSibling.hidden).toBe(false);
    view.destroy();
  });

  it('does not tick the step when its timer is pressed', async () => {
    const { root, ctx, view } = mount();
    root.querySelector('.hd-cook__timer').click();
    await flush();
    expect(ctx.api.cookStep).not.toHaveBeenCalled();
    view.destroy();
  });

  it('a running timer pauses on a tap, and its stop cancels it', async () => {
    const { root, ctx, view } = mount();
    setCook(body({ timers: [{ id: 't9', slug: 'chili', key: '1:0', recipe: 'Chili', step: 1, label: '25–30 min',
      state: 'running', ends_at: clock + 600 }] }));
    root.querySelector('.hd-cook__timer').click();
    await flush();
    expect(ctx.api.cookTimer).toHaveBeenCalledWith('t9', 'pause');
    setCook(body({ timers: [{ id: 't9', slug: 'chili', key: '1:0', state: 'paused', remaining: 300, step: 1 }] }));
    root.querySelector('.hd-cook__timerstop').click();
    await flush();
    expect(ctx.api.cookTimer).toHaveBeenLastCalledWith('t9', 'cancel');
    view.destroy();
  });

  it('shows every running timer in the strip, with its recipe and step', () => {
    const { root, view } = mount();
    setCook(body({ timers: [
      { id: 'a', slug: 'chili', key: '1:0', recipe: 'Chili', step: 1, label: '25–30 min', state: 'paused', remaining: 125 },
      { id: 'b', slug: 'rice', key: '0:0', recipe: 'Rice', step: 0, label: '18 min', state: 'done' },
    ] }));
    const rows = [...root.querySelectorAll('.hd-cook__run')];
    expect(rows).toHaveLength(2);
    expect(rows[0].querySelector('.hd-cook__runwhat').textContent).toBe('Chili · step 2 · 25–30 min');
    expect(rows[0].querySelector('.hd-cook__runclock').textContent).toBe('2:05');
    expect(rows[1].querySelector('.hd-cook__runclock').textContent).toBe('Done');
    expect(rows[1].textContent).toContain('Dismiss');
    expect(root.querySelector('.hd-cook__timers').hidden).toBe(false);
    view.destroy();
  });

  it('a finished timer on its step dismisses on a tap', async () => {
    const { root, ctx, view } = mount();
    setCook(body({ timers: [{ id: 'd', slug: 'chili', key: '2:0', state: 'done', step: 2 }] }));
    const done = root.querySelectorAll('.hd-cook__timer')[1];
    expect(done.textContent).toBe('Done');
    done.click();
    await flush();
    expect(ctx.api.cookTimer).toHaveBeenCalledWith('d', 'cancel');
    view.destroy();
  });
});

describe('the small pieces', () => {
  it('progressText', () => {
    expect(progressText(new Set(), 0)).toBe('');
    expect(progressText(new Set(), 1)).toBe('1 step');
    expect(progressText(new Set([0]), 4)).toBe('Step 2 of 4');
    expect(progressText(new Set([0, 1]), 2)).toBe('All done');
  });

  it('timerWhere and timerFor', () => {
    expect(timerWhere({ recipe: 'Rice', step: 0, label: '18 min' })).toBe('Rice · step 1 · 18 min');
    // The menu's Timers have no recipe, so no step either.
    expect(timerWhere({ recipe: '', step: 0, label: '5 min' })).toBe('5 min');
    const cook = { timers: [{ id: 'x', slug: 's', key: '0:0' }, { id: 'y', slug: 's', key: '0:0' }] };
    expect(timerFor(cook, 's', '0:0').id).toBe('y');
    expect(timerFor(cook, 's', '1:0')).toBeNull();
  });
});
