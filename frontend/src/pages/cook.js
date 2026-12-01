/**
 * Cook mode: the method of an open recipe, to cook from.
 *
 * The recipe view (pages/recipes.js `fillRecipe`) was for reading. Cooking is
 * different: your hands are wet, you look away for five minutes, and the
 * question when you look back is "where was I". So each step is ticked off as
 * it is finished — tapped anywhere, the number badge the size of a fingertip —
 * and the first step not ticked is lit as the one you are on. Every time the
 * recipe gives ("simmer 20-25 minutes") is a button that starts a timer for it
 * (pages/cook-time.js finds them), and the timers that are running, from any
 * recipe, sit in a strip above the method with their countdowns.
 *
 * None of it lives on this screen. Ticks and timers are the server's (backend
 * cook/service.py), so the wall and the tablet by the stove are one cook: a
 * step ticked on one is ticked on the other, a reload loses nothing, and a
 * timer that goes off rings every screen as a house alert. Progress nobody
 * touched for the house's "start fresh after" hours is forgotten by the
 * server, so the next time this dinner is cooked it opens at step 1; Start
 * over does the same at once.
 */

import { NAME, el, icon as iconEl, setText } from '../core/dom.js';
import { doneSteps, getCook, nextStep, onCook, setCook, timerLeft } from '../core/cook.js';
import { isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { countdownText, splitDurations } from './cook-time.js';

/** How often an open recipe re-reads the cook state, beside the pushes (a socket can miss one). */
const REFRESH_TICKS = 60;
/** How long a recipe can sit detached (a page kept for later) before it stops listening. */
const DETACHED_TICKS = 600;

/** "Step 3 of 8", "8 steps", "All done" — the method's one-line answer to "where was I". */
export function progressText(done, count) {
  if (!count) return '';
  const next = nextStep(done, count);
  if (next === -1) return 'All done';
  return done.size ? `Step ${next + 1} of ${count}` : `${count} step${count === 1 ? '' : 's'}`;
}

/** Where a timer was started from, for the strip: "Chili · step 3 · 25–30 min". */
export function timerWhere(timer) {
  // A timer with no recipe (the menu's Timers, window-timers.js) has no step to name.
  return [isolate(timer.recipe), timer.recipe && Number.isInteger(timer.step) ? `step ${timer.step + 1}` : '', isolate(timer.label)]
    .filter(Boolean).join(' · ');
}

/** The newest timer a step's phrase started, if it is still about. */
export function timerFor(cook, slug, key) {
  const mine = (cook.timers ?? []).filter((t) => t.slug === slug && t.key === key);
  return mine[mine.length - 1] ?? null;
}

/**
 * The method section of an open recipe, cookable. `recipe` is the whole
 * recipe (`slug`, `name`, `steps`); `alive` false ends it. Returns `{root,
 * destroy}`; `root` takes the place of the read-only method section.
 */
export function cookMethod(ctx, recipe, { alive = () => true } = {}) {
  const slug = recipe.slug;
  const steps = recipe.steps ?? [];
  const fail = (error, fallback) => ctx.notify?.(error?.message || fallback, 'error');

  const status = el('span', { class: 'hd-cook__status' });
  const startOverButton = () => el('button', {
    class: 'hd-btn hd-cook__startover',
    attrs: { type: 'button' },
    children: [iconEl(ICONS.autorenew, { size: 18 }), el('span', { text: 'Start over' })],
    on: { click: () => startOver() },
  });
  const startOverHead = startOverButton();
  const head = el('div', {
    class: 'hd-cook__head',
    children: [el('h3', { class: 'hd-cook__label', text: 'Method' }), status, startOverHead],
  });
  const finished = el('div', {
    class: 'hd-cook__finished',
    attrs: { role: 'status' },
    children: [
      el('b', { text: 'All done' }),
      el('span', { text: 'Every step is checked off. Start over to cook it again from step 1.' }),
      startOverButton(),
    ],
  });
  finished.hidden = true;
  const strip = el('div', { class: 'hd-cook__timers', attrs: { 'aria-label': 'Running timers' } });
  strip.hidden = true;

  /** Inline timer buttons, by phrase key ("2:0" is step 3's first time). */
  const inline = new Map();

  const timerButton = (index, phrase, duration) => {
    const key = `${index}:${phrase}`;
    const label = el('span', { class: 'hd-cook__timerlabel', text: duration.label });
    const button = el('button', {
      class: 'hd-cook__timer',
      attrs: { type: 'button', 'data-key': key, 'aria-label': `Start a ${duration.label} timer` },
      children: [iconEl(ICONS.timer, { size: 18 }), label],
      on: { click: () => pressTimer(index, key, duration) },
    });
    const stop = el('button', {
      class: 'hd-cook__timerstop',
      attrs: { type: 'button', 'aria-label': `Stop the ${duration.label} timer` },
      children: [iconEl(ICONS.close, { size: 16 })],
      on: { click: () => { const t = timerFor(getCook(), slug, key); if (t) control(t.id, 'cancel'); } },
    });
    stop.hidden = true;
    inline.set(key, { button, label, stop, duration });
    return el('span', { class: 'hd-cook__timerwrap', children: [button, stop] });
  };

  const stepText = (step, index) => {
    let phrase = 0;
    const pieces = splitDurations(step.text).map((piece) => (typeof piece === 'string'
      ? document.createTextNode(piece)
      : timerButton(index, phrase++, piece.duration)));
    return el('span', {
      class: 'hd-recipe__steptext',
      children: [
        step.title ? el('b', { class: 'hd-recipe__step-title', text: step.title, attrs: { ...NAME } }) : null,
        el('span', { children: pieces, attrs: { ...NAME } }),
      ],
    });
  };

  const rows = steps.map((step, index) => {
    const check = el('button', {
      class: 'hd-cook__check',
      attrs: { type: 'button', 'aria-pressed': 'false', 'aria-label': `Step ${index + 1} done` },
      text: String(index + 1),
    });
    const li = el('li', {
      class: ['hd-recipe__step', 'hd-cook__step'],
      attrs: { 'data-step': String(index) },
      children: [check, stepText(step, index)],
      // The whole step is the target, not only the badge: a wet hand aims at
      // the words it was reading. A timer inside it is its own button.
      on: {
        click: (event) => {
          if (event.target.closest?.('.hd-cook__timerwrap')) return;
          toggle(index);
        },
      },
    });
    return { li, check };
  });

  const list = el('ol', {
    class: 'hd-recipe__list hd-recipe__list--steps hd-cook__steps',
    children: rows.map((row) => row.li),
  });
  const root = el('section', {
    class: ['hd-recipe__steps', 'hd-cook'],
    children: [
      head,
      finished,
      strip,
      steps.length ? list : el('span', { class: 'hd-cook__none', text: 'No method given' }),
    ],
  });

  /* --- painting ------------------------------------------------------------ */

  let drawnStrip = '';
  const stripClocks = new Map();

  const paintStrip = (cook) => {
    const timers = cook.timers ?? [];
    const sig = timers.map((t) => `${t.id}:${t.state}`).join('|');
    if (sig !== drawnStrip) {
      drawnStrip = sig;
      stripClocks.clear();
      strip.replaceChildren(...timers.map((timer) => {
        const clock = el('b', { class: 'hd-cook__runclock' });
        stripClocks.set(timer.id, clock);
        const done = timer.state === 'done';
        return el('div', {
          class: ['hd-cook__run', `is-${timer.state}`],
          attrs: { 'data-timer': timer.id },
          children: [
            iconEl(ICONS.timer, { size: 20 }),
            el('span', { class: 'hd-cook__runwhat', text: timerWhere(timer) }),
            clock,
            done ? null : el('button', {
              class: 'hd-iconbtn hd-cook__runbtn',
              attrs: { type: 'button', 'aria-label': timer.state === 'paused' ? 'Resume' : 'Pause' },
              children: [iconEl(timer.state === 'paused' ? ICONS.play : ICONS.pause, { size: 20 })],
              on: { click: () => control(timer.id, timer.state === 'paused' ? 'resume' : 'pause') },
            }),
            done
              ? el('button', {
                class: 'hd-btn hd-cook__runbtn', attrs: { type: 'button' }, text: 'Dismiss',
                on: { click: () => control(timer.id, 'cancel') },
              })
              : el('button', {
                class: 'hd-iconbtn hd-cook__runbtn',
                attrs: { type: 'button', 'aria-label': 'Stop' },
                children: [iconEl(ICONS.close, { size: 20 })],
                on: { click: () => control(timer.id, 'cancel') },
              }),
          ],
        });
      }));
      strip.hidden = !timers.length;
    }
    for (const timer of timers) {
      const clock = stripClocks.get(timer.id);
      if (clock) setText(clock, timer.state === 'done' ? 'Done' : countdownText(timerLeft(timer)));
    }
  };

  const paintInline = (cook) => {
    for (const [key, { button, label, stop, duration }] of inline) {
      const timer = timerFor(cook, slug, key);
      const phase = timer?.state ?? 'idle';
      button.classList.toggle('is-running', phase === 'running');
      button.classList.toggle('is-paused', phase === 'paused');
      button.classList.toggle('is-done', phase === 'done');
      setText(label, phase === 'idle' ? duration.label
        : phase === 'done' ? 'Done'
          : countdownText(timerLeft(timer)));
      button.setAttribute('aria-label', {
        idle: `Start a ${duration.label} timer`,
        running: 'Pause the timer',
        paused: 'Resume the timer',
        done: 'Dismiss the finished timer',
      }[phase]);
      stop.hidden = phase === 'idle' || phase === 'done';
    }
  };

  function paint(cook = getCook()) {
    const done = doneSteps(slug, cook);
    const next = nextStep(done, steps.length);
    rows.forEach(({ li, check }, index) => {
      const isDone = done.has(index);
      li.classList.toggle('is-done', isDone);
      li.classList.toggle('is-now', index === next);
      check.setAttribute('aria-pressed', isDone ? 'true' : 'false');
      setText(check, isDone ? '✓' : String(index + 1));
    });
    setText(status, progressText(done, steps.length));
    startOverHead.hidden = !done.size || next === -1;
    finished.hidden = !steps.length || next !== -1;
    paintStrip(cook);
    paintInline(cook);
  }

  /* --- doing ----------------------------------------------------------------- */

  // The reply is the whole state, like a push. Painted here as well as by the
  // listener, which a recipe that has stopped listening no longer has; a reply
  // older than a push already taken is dropped by setCook and this paints the push.
  const take = (body) => {
    setCook(body);
    paint();
  };

  async function toggle(index) {
    const cook = getCook();
    const done = doneSteps(slug, cook);
    const marking = !done.has(index);
    // Painted at once; the server's answer follows a moment later and wins.
    if (marking) done.add(index); else done.delete(index);
    paint({ ...cook, progress: { ...cook.progress, [slug]: { done: [...done] } } });
    try {
      take(await ctx.api.cookStep(slug, index, marking));
    } catch (error) {
      paint();
      fail(error, 'Could not save that step');
    }
  }

  async function startOver() {
    paint({ ...getCook(), progress: { ...getCook().progress, [slug]: { done: [] } } });
    try {
      take(await ctx.api.cookReset(slug));
    } catch (error) {
      paint();
      fail(error, 'Could not start over');
    }
  }

  async function pressTimer(index, key, duration) {
    const timer = timerFor(getCook(), slug, key);
    if (timer?.state === 'running') return control(timer.id, 'pause');
    if (timer?.state === 'paused') return control(timer.id, 'resume');
    if (timer?.state === 'done') return control(timer.id, 'cancel');
    try {
      take(await ctx.api.cookTimerStart({
        slug, recipe: recipe.name ?? '', step: index, key, label: duration.label, seconds: duration.seconds,
      }));
    } catch (error) {
      fail(error, 'Could not start the timer');
    }
    return undefined;
  }

  async function control(id, action) {
    try {
      take(await ctx.api.cookTimer(id, action));
    } catch (error) {
      fail(error, 'Could not change the timer');
      refresh();
    }
  }

  async function refresh() {
    try {
      take(await ctx.api.cookState());
    } catch {
      // The pushes still come; the next tick asks again.
    }
  }

  /* --- living ---------------------------------------------------------------- */

  /* Listening, and the one-second clock for the countdowns, last while the
   * recipe is on screen. A page the board keeps for later is detached, not
   * destroyed, and it may come back: after a while detached it stops
   * listening, and the first touch when it is back starts again. */
  let unsubscribe = null;
  let ticker = null;
  let ticks = 0;
  let detached = 0;
  let destroyed = false;

  const sleep = () => {
    unsubscribe?.();
    unsubscribe = null;
    clearInterval(ticker);
    ticker = null;
  };
  const destroy = () => {
    destroyed = true;
    sleep();
  };
  const wake = () => {
    if (unsubscribe || destroyed) return;
    unsubscribe = onCook((cook) => paint(cook));
    ticker = setInterval(tick, 1000);
    refresh();
  };
  function tick() {
    if (!alive()) {
      destroy();
      return;
    }
    if (!root.isConnected) {
      detached += 1;
      if (detached > DETACHED_TICKS) sleep();
      return;
    }
    detached = 0;
    ticks += 1;
    if (ticks % REFRESH_TICKS === 0) refresh();
    else if ((getCook().timers ?? []).some((t) => t.state === 'running')) paint();
  }
  root.addEventListener('pointerdown', wake, true);

  paint();
  wake();
  return { root, destroy, paint, _refresh: refresh };
}
