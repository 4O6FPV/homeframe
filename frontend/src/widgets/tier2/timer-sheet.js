/**
 * The timer's sheet, its presets, and the words its header says. Split out of
 * `tier2.js` with the timer card.
 */

import { el } from '../../core/dom.js';
import { formatState, formatTime, friendlyName } from '../../core/format.js';
import { openKeyboardFor } from '../../core/keyboard.js';
import { closeControlSheet, openControlSheet } from '../../core/sheet.js';

/**
 * Set a timer, and change your mind about one that is running.
 *
 * USER-REPORTED, twice: "I like the timer on kitchen, can we set timer pause /
 * start / stop / set the timer etc from the UI?" and then "can you set an exact
 * number or only the predefined?" The card counted down and offered nothing —
 * the kitchen's Timer tile read "—" and did not respond to anything.
 *
 * Presets first because they are what a kitchen actually uses, and an exact
 * field under them because "only the predefined" was the specific complaint.
 * The transport row says what the timer is doing rather than offering every
 * verb at once: a running timer can be paused or cancelled, a paused one
 * resumed or cancelled, an idle one only started.
 */
export function openTimerSheet(ctx) {
  const entityId = ctx.config?.entity_id;
  if (!entityId) return;
  const state = ctx.states?.[entityId] ?? ctx.state;
  const status = state?.state ?? 'idle';

  const call = (service, data = {}, { close = false } = {}) => {
    /* The sheet leaves when the errand is done.
     *
     * Caught driving the real kitchen timer: the sheet is built from the state
     * it opened with, so setting a timer from an idle sheet left you looking
     * at nine preset buttons and no way to stop the thing you had just
     * started. Reopening showed Pause and Cancel — but nobody thinks to close
     * and reopen a panel they are standing in front of.
     *
     * Closing is the honest answer rather than live-rebuilding the sheet: you
     * came here to set a timer, the timer is set, and the face behind now
     * counts down and pauses on a tap. Cancel is one hold away when you want
     * it. A sheet that rearranged itself under your finger mid-press would be
     * the worse cure. */
    const done = ctx.callService('timer', service, {
      target: { entity_id: entityId },
      serviceData: data,
    }).catch((error) => ctx.notify?.(error?.message ?? 'Timer command failed', 'error'));
    if (close) closeControlSheet();
    return done;
  };

  // `HH:MM:SS`, which is the only duration format `timer.start` accepts.
  const asDuration = (seconds) => {
    const whole = Math.max(1, Math.round(seconds));
    const h = Math.floor(whole / 3600);
    const m = Math.floor((whole % 3600) / 60);
    const s = whole % 60;
    return [h, m, s].map((part) => String(part).padStart(2, '0')).join(':');
  };

  const presets = el('div', {
    class: 'hd-timerset__presets',
    children: TIMER_PRESETS.map((minutes) =>
      el('button', {
        class: ['hd-btn', 'hd-btn--sm'],
        attrs: { type: 'button' },
        text: minutes < 60 ? `${minutes} min` : `${minutes / 60} hr`,
        on: { click: () => call('start', { duration: asDuration(minutes * 60) }, { close: true }) },
      }),
    ),
  });

  const field = el('input', {
    class: 'hd-timerset__field',
    attrs: { type: 'text', inputmode: 'numeric', placeholder: 'e.g. 7', 'aria-label': 'Minutes' },
  });
  // A wall panel has no hardware keyboard and kiosk Chromium will not raise
  // one, so the runtime's own keyboard is the only way to type a number.
  field.addEventListener('focus', () => openKeyboardFor(field, { label: 'Minutes' }));

  const exact = el('form', {
    class: 'hd-timerset__exact',
    children: [
      field,
      el('button', { class: ['hd-btn', 'hd-btn--primary'], attrs: { type: 'submit' }, text: 'Start' }),
    ],
    on: {
      submit: (event) => {
        event.preventDefault();
        // Minutes, because that is what the placeholder asks for and what a
        // kitchen thinks in. Fractions are honoured — "1.5" is ninety seconds
        // — and anything that is not a positive number is refused rather than
        // silently started at zero.
        const minutes = Number(field.value.trim());
        if (!Number.isFinite(minutes) || minutes <= 0) {
          ctx.notify?.('Enter a number of minutes', 'error');
          return;
        }
        field.value = '';
        call('start', { duration: asDuration(minutes * 60) }, { close: true });
      },
    },
  });

  const transport = el('div', { class: 'hd-timerset__transport' });
  const verb = (label, service, primary = false) =>
    el('button', {
      class: ['hd-btn', primary ? 'hd-btn--primary' : null],
      attrs: { type: 'button' },
      text: label,
      on: { click: () => call(service, {}, { close: true }) },
    });
  if (status === 'active') {
    transport.append(verb('Pause', 'pause', true), verb('Cancel', 'cancel'));
  } else if (status === 'paused') {
    // `timer.start` with no duration resumes from where it was paused, which
    // is why Resume is a start and not a separate service.
    transport.append(verb('Resume', 'start', true), verb('Cancel', 'cancel'));
  }

  return openControlSheet({
    title: friendlyName(state, ctx.config, entityId),
    children: [
      el('div', {
        class: 'hd-timerset',
        children: [
          transport.children.length ? transport : null,
          el('div', { class: 'hd-timerset__label', text: 'Set a timer' }),
          presets,
          exact,
        ],
      }),
    ],
  });
}

/** What a kitchen actually reaches for, in minutes. */
const TIMER_PRESETS = [1, 3, 5, 10, 15, 20, 30, 45, 60];

/** The three on the card's face. The other six are one hold away. */
export const QUICK_TIMERS = [5, 10, 20];

/** The header line: what it is doing, and when it lands. */
export function timerValueText(state) {
  const status = state?.state;
  if (status === 'active') {
    const finishes = state.attributes?.finishes_at;
    const at = finishes ? new Date(finishes) : null;
    if (at && !Number.isNaN(at.getTime())) {
      const time = formatTime(at);
      return `running · ends ${time.toLowerCase()}`;
    }
    return 'running';
  }
  if (status === 'paused') return 'paused';
  return 'ready';
}

export function remainingText(state) {
  if (!state || state.state === 'idle') return '—';
  const finishes = state.attributes?.finishes_at;
  if (!finishes) {
    /* A paused timer has no `finishes_at` — there is no future moment it ends
     * at — but it does carry `remaining`, and that is the only thing anybody
     * wants from it. Falling through to `formatState` printed the word
     * "Paused" where the countdown had been, so pausing a three-minute timer
     * lost the answer to "how long is left" at exactly the moment you asked.
     *
     * Caught driving the real kitchen timer, not in a test: the face read
     * "Paused" and I had written the pause myself an hour earlier.
     *
     * HA sends `remaining` as HH:MM:SS. Trimming a leading zero hour keeps it
     * the same shape as the running countdown beside it. */
    const remaining = String(state.attributes?.remaining ?? '');
    if (/^\d{1,2}:\d{2}:\d{2}$/.test(remaining)) {
      return remaining.replace(/^0+:0?/, '').replace(/^:/, '') || remaining;
    }
    return formatState(state);
  }

  const remaining = Math.max(0, (new Date(finishes).getTime() - Date.now()) / 1000);
  if (Number.isNaN(remaining)) return formatState(state);

  const hours = Math.floor(remaining / 3600);
  const minutes = Math.floor((remaining % 3600) / 60);
  const seconds = Math.floor(remaining % 60);
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    : `${minutes}:${String(seconds).padStart(2, '0')}`;
}
