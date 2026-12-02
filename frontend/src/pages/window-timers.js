/**
 * Timers (the house menu): a kitchen timer on any screen, with no recipe and
 * no Home Assistant. The server's cook service keeps them (backend
 * cook/service.py), so every screen counts the same one down, and one going
 * off interrupts every window (window-attention.js) as a recipe's timer does.
 *
 * The list holds every timer in the house, a recipe's too: the pasta's timer
 * can be stopped from the hall.
 */

import { el } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { getCook, onCook, setCook, timerLeft } from '../core/cook.js';
import { countdownText, formatDuration } from './cook-time.js';
import { chip, chips, label, row, rowLevel, rowName, rows } from './window-parts.js';

/** What a timer with no recipe is filed under on the server (its "recipe slug"). */
export const TIMER_SLUG = 'timer';

/** The minutes offered, one tap each. */
export const PRESETS = [1, 3, 5, 10, 15, 20, 30, 45, 60];

/** A timer's name in the list: "10 min", or "10 min · Chili" for a recipe's. */
export function timerName(timer) {
  const what = timer.label || formatDuration(timer.seconds);
  return timer.recipe ? `${what} · ${timer.recipe}` : what;
}

/** Running and paused first by what ends soonest, then what has gone off. */
export function timerOrder(timers = [], nowMs = Date.now()) {
  const rank = (t) => (t.state === 'done' ? 1 : 0);
  return [...timers].sort((a, b) => (rank(a) - rank(b)) || (timerLeft(a, nowMs) - timerLeft(b, nowMs)));
}

/** The sheet. `api` is the screen's (runtime/api.js): cookState, cookTimerStart, cookTimer. */
export function timersSheet(api, { say = () => {} } = {}) {
  const list = el('div', { class: 'hd-timers__list' });
  let tick = null;
  let unsubscribe = null;
  let gone = false;
  /** Each shown timer's countdown, by id: the second's tick sets only these, so a
   *  button is never swapped from under a finger (UI-STANDARDS RESP-6). */
  const levels = new Map();

  const take = (body) => { if (body) setCook(body); };

  async function act(call, failText) {
    try {
      take(await call());
    } catch (error) {
      if (!gone) say(error?.message && error.status < 500 ? error.message : failText);
    }
  }

  const start = (minutes) => act(() => api.cookTimerStart({
    slug: TIMER_SLUG, recipe: '', step: 0, key: `${minutes}m`, label: t('timers.minutes', { count: minutes }), seconds: minutes * 60,
  }), t('timers.notStarted'));

  const levelText = (timer) => {
    if (timer.state === 'done') return t('timers.done');
    const left = countdownText(timerLeft(timer));
    return timer.state === 'paused' ? t('timers.paused', { left }) : left;
  };

  function timerRow(timer) {
    const level = rowLevel();
    level.textContent = levelText(timer);
    levels.set(timer.id, { level, timer });
    const control = (action) => () => act(() => api.cookTimer(timer.id, action), t('timers.failed'));
    const node = row([
      rowName(timerName(timer)),
      level,
      timer.state === 'done' ? null
        : chip('', control(timer.state === 'paused' ? 'resume' : 'pause'), {
          iconName: timer.state === 'paused' ? 'play' : 'pause',
          label: t(timer.state === 'paused' ? 'timers.resume' : 'timers.pause', { name: timerName(timer) }),
        }),
      chip('', control('cancel'), { iconName: 'close', label: t('timers.stop', { name: timerName(timer) }) }),
    ].filter(Boolean), ['hd-timers__row', timer.state === 'done' ? 'is-attention' : null].filter(Boolean));
    node.dataset.timer = timer.id;
    return node;
  }

  function draw(cook = getCook()) {
    if (gone) return;
    const timers = timerOrder(cook.timers ?? []);
    levels.clear();
    // A timer counting down here holds off going home (runtime/home-return.js).
    list.toggleAttribute('data-hd-timer-active', timers.some((timer) => timer.state !== 'done'));
    list.replaceChildren(timers.length
      ? rows(timers.map(timerRow))
      : el('p', { class: 'hd-timers__empty', text: t('timers.none') }));
  }

  const root = el('div', {
    class: 'hd-timers',
    children: [
      label(t('timers.start')),
      chips(PRESETS.map((minutes) => {
        const node = chip(t('timers.minutes', { count: minutes }), () => void start(minutes), { iconName: 'timer' });
        node.dataset.minutes = String(minutes);
        return node;
      }), 'hd-timers__presets'),
      label(t('timers.title')),
      list,
    ],
  });

  return {
    title: t('timers.title'),
    icon: 'timer',
    sections: [root],
    start: () => {
      draw();
      unsubscribe = onCook((cook) => draw(cook));
      // The push keeps it current; this catches a screen that missed one.
      api.cookState?.().then(take, () => {});
      // The countdowns, each second; the rows themselves only when the timers change.
      tick = setInterval(() => {
        for (const { level, timer } of levels.values()) {
          if (timer.state === 'running') level.textContent = levelText(timer);
        }
      }, 1000);
    },
    paint: () => {},
    destroy: () => {
      gone = true;
      clearInterval(tick);
      unsubscribe?.();
    },
  };
}
