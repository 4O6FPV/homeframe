/**
 * The timer card (FR-W-13). Its sheet and its text live in `timer-sheet.js`.
 * Split out of `tier2.js`.
 */

import { el, icon as iconEl, setText } from '../../core/dom.js';
import { foldToFit } from '../../core/fit.js';
import { ICONS } from '../../core/icons.js';
import { restingInterval } from '../../core/rest.js';
import { createTile, instCaption, trackPress, updateTile } from '../base.js';
import { QUICK_TIMERS, openTimerSheet, remainingText, timerValueText } from './timer-sheet.js';
import { Measure } from '../../parts/viz.js';

/** How much of a running timer is left, 0..1, or null (parts/viz.js). */
export function timerFraction(state) {
  const total = seconds(state?.attributes?.duration);
  if (!total || !['active', 'paused'].includes(state?.state)) return null;
  const finishes = state.attributes?.finishes_at;
  const left = finishes ? (new Date(finishes).getTime() - Date.now()) / 1000 : seconds(state.attributes?.remaining);
  return Number.isFinite(left) ? Math.min(1, Math.max(0, left / total)) : null;
}
function seconds(text) {
  const m = /^(\d{1,2}):(\d{2}):(\d{2})$/.exec(String(text ?? ''));
  return m ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : null;
}

/**
 * The widest of a row's candidates, in px.
 *
 * An inline fold needs a pitch, and the conservative pitch for a row of
 * unequal chips is the widest one: a fold computed from the narrowest would
 * stamp a count the row cannot actually stand. Zero when nothing is laid out
 * (jsdom, a hidden tab), which `foldToFit` reads as unmeasurable and answers
 * by leaving every item alone.
 *
 * The candidates are RESTORED before they are measured, exactly as
 * `foldToFit` restores them one line later (`core/fit.js`): a hidden element
 * measures 0, so a pitch read off the standing chips alone is a pitch read
 * off whatever the LAST pass left, and the count becomes a function of its
 * own history rather than of the list. It is harmless only while the widest
 * chip happens to be the one the fold never hides; a longer duration, a
 * wider font or a translation turns it into an oscillation, which is the one
 * thing V19's fold equality exists to prevent. Every caller here hides the
 * ROW and never an individual chip, so nothing restored is widget intent.
 *
 * @param {HTMLElement[]} items
 * @returns {number}
 */
function widestOf(items) {
  let widest = 0;
  for (const item of items ?? []) {
    if (item?.hidden) item.hidden = false;
    const width = item?.getBoundingClientRect?.().width ?? 0;
    if (width > widest) widest = width;
  }
  return widest;
}

/**
 * A flex row's own gap in px, read from the computed style once per pass.
 *
 * `--hd-tile-gap` is scale-multiplied, so the number is the profile's and
 * cannot be assumed.
 *
 * @param {HTMLElement} row
 * @returns {number}
 */
function gapPxOf(row) {
  if (!row || typeof getComputedStyle !== 'function') return 0;
  const gap = Number.parseFloat(getComputedStyle(row).columnGap);
  return Number.isFinite(gap) ? gap : 0;
}

export const timerWidget = {
  type: 'timer',
  displayName: 'Timer',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['timer'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Timer', required: true, domains: ['timer'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const countdown = el('div', { class: 'hd-timer__countdown' });
    // The run as the theme draws it (parts/viz.js): hidden with no theme.
    const measure = Measure({ min: '0', max: 'end' });
    /* An idle timer is a card with something to offer, not a dash.
     *
     * It rendered a bare em-dash floating in the middle of an empty card,
     * which is a card that has understood the question and refused to answer:
     * a kitchen timer is *only* ever touched to start one, and the card had no
     * way to start one on its face. The artifact has no idle timer to copy —
     * its prototype timer is always mid-boil — so this follows the grammar the
     * artifact uses everywhere else instead. The group card offers one-tap
     * scenes; the music card offers one-tap playlists; a timer offers one-tap
     * durations.
     *
     * Three, and then the sheet. Three covers the eggs, the pasta and the
     * laundry; the ninth preset is somebody scrolling a list, and the list is
     * already one hold away with an exact-minutes field on it. */
    const quick = el('div', {
      class: 'hd-timer__quick',
      attrs: { role: 'group', 'aria-label': 'Start a timer' },
    });
    /* The running face's manual and its two primaries (the D instrument):
     * +5 buys time without opening anything — the one thing a boiling pot
     * asks for — and ⏸/▶ says which of pause and resume the tap will do.
     * The card's own tap keeps doing the same thing (timer-face below), so
     * the buttons are the affordance, not a second behavior. */
    const cap = instCaption('left · +5 adds five · hold for more');
    const timerCall = (service, data = {}, control = null) => {
      const live = root._ctx ?? ctx;
      return trackPress(control, live.callService('timer', service, {
        target: { entity_id: live.config?.entity_id },
        serviceData: data,
      })).catch((error) => live.notify?.(error?.message ?? 'Timer command failed', 'error'));
    };
    const prisButton = (label, content, onPress) =>
      el('button', {
        class: 'hd-iconbtn hd-timer__pri',
        attrs: { type: 'button', 'aria-label': label, title: label },
        children: [content],
        on: {
          pointerdown: (event) => event.stopPropagation(),
          click: (event) => { event.stopPropagation(); onPress(event.currentTarget); },
        },
      });
    const plusFive = prisButton('Add five minutes', el('span', { class: 'hd-timer__pritext', text: '+5' }),
      (control) => timerCall('change', { duration: '00:05:00' }, control));
    const pauseGlyph = el('span', { class: 'hd-timer__priicon' });
    const pauseResume = prisButton('Pause', pauseGlyph, (control) => {
      const live = root._ctx ?? ctx;
      if (live.state?.state === 'active') return timerCall('pause', {}, control);
      return timerCall('start', {}, control);
    });
    const pris = el('div', { class: 'hd-inst__pris hd-timer__pris', children: [plusFive, pauseResume] });
    pris.hidden = true;

    /* The body holds the count; the chip row and the transport take the
     * tile's own foot slot (`base.js:193-203`). The timer is the first widget
     * to ask for it, and it asks because its foot content is a CONTROL row in
     * both faces — the chips when idle, +5 and pause/resume when running —
     * whose height is the touch floor and therefore a token, which is exactly
     * what a fixed-height slot can hold. */
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--timer',
      body: el('div', { class: 'hd-timer', children: [countdown, cap] }),
    });
    // The tile's child, outside the measured body (see entity-group.js).
    root.append(measure.root);
    measure.root.classList.add('hd-viz--top');
    refs.foot.append(quick, pris);
    root._openControls = () => openTimerSheet(root._ctx ?? ctx);

    const startFor = (minutes, control = null) => {
      const live = root._ctx ?? ctx;
      trackPress(control, live.callService('timer', 'start', {
        target: { entity_id: live.config?.entity_id },
        serviceData: { duration: `00:${String(minutes).padStart(2, '0')}:00` },
      })).catch((error) => live.notify?.(error?.message ?? 'Could not start the timer', 'error'));
    };
    const presets = QUICK_TIMERS.map((minutes) =>
      el('button', {
        class: 'hd-timer__preset',
        attrs: { type: 'button', 'aria-label': `Start a ${minutes} minute timer` },
        text: `${minutes} min`,
        on: {
          // The tile behind this has its own tap (open the sheet); a press
          // that began on a preset belongs to the preset.
          pointerdown: (event) => event.stopPropagation(),
          click: (event) => { event.stopPropagation(); startFor(minutes, event.currentTarget); },
        },
      }),
    );
    const more = el('button', {
      class: 'hd-timer__preset hd-timer__preset--more',
      attrs: { type: 'button', 'aria-label': 'Choose another duration' },
      text: 'More…',
      on: {
        pointerdown: (event) => event.stopPropagation(),
        click: (event) => { event.stopPropagation(); openTimerSheet(root._ctx ?? ctx); },
      },
    });
    quick.replaceChildren(...presets, more);

    root._fitPlan = () => {
      /* Contract §5. "How many duration chips fit" is an expected answer, not
       * a loss — and it is computed from the tile's WIDTH, which V19's
       * uniform mode holds identical across the dock edge, and from the
       * chips' own pitch, which is a font metric. So the count is equal by
       * construction, not by margin: the band moves height and height alone.
       * It used to be a shed ladder over a wrapping row, whose height moved
       * with the band, which is the same defect one level down.
       *
       * "More…" is FIRST in the candidate list because `foldToFit` hides the
       * tail: a card that keeps one chip keeps a way into the sheet where
       * every duration lives. The presets follow shortest-first, so the
       * longest is the first preset to go — the order the shed ladder took. */
      const candidates = [more, ...presets];
      foldToFit(quick, candidates, {
        available: quick.clientWidth,
        pitch: widestOf(candidates),   // the widest candidate: conservative
        gap: gapPxOf(quick),           // --hd-tile-gap, read once
        stamp: quick,
      });
      /* `regions` is mandatory here: `installFit` defaults it to
       * `[refs.body]`, and a foot outside the measure reopens the hole the
       * quick row's clip used to hide. */
      return { regions: [refs.body, refs.foot], steps: [] };
    };

    // A timer's remaining time is not pushed as state changes — it has to be
    // counted down locally or the tile shows a frozen number.
    const tick = () => {
      const live = root._ctx ?? ctx;
      setText(countdown, remainingText(live.state));
      const left = timerFraction(live.state);
      measure.set(left, left === null ? '' : String(Math.round(left * 100)));
    };
    // Skipped while the panel rests and repaid once on wake, like every other
    // loader (core/rest.js): under the opaque saver this was a DOM write a
    // second for a number nobody could see (the kitchen, 2026-09-15).
    const stopTick = restingInterval(tick, 1000);
    root._destroy = () => stopTick();

    root._refs = { ...refs, countdown, cap, quick, pris, pauseGlyph, tick, measure, ownsValue: true };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    /* The face is written BEFORE the fit pass, and this order is the whole
     * of it: `updateTile` ends in `root._fit?.reflow()` (`base.js`), and the
     * fold measures `quick.clientWidth`. A row that is still `[hidden]`
     * measures 0, `wholeItemsThatFit` answers `null`, and `foldToFit` reads
     * that as "leave everything alone" — so a timer that stopped running
     * unhid four chips into a row the fold had just given up on, and on a
     * one-unit card the last chip ended 178px outside the tile. A fresh load
     * of the same board folded to 1. Same card, same state, two faces,
     * decided by which of the two the panel arrived through.
     *
     * The spill is invisible to the ladder as well: the chip row is one row
     * with no clip, and `overflowOf` reads `scrollHeight - clientHeight` —
     * height only. The fold is the only thing between this row and a chip
     * sliced by the tile's own `overflow: hidden`, so the fold has to run on
     * the face the card is about to show, not the one it is leaving. */
    const idle = !['active', 'paused'].includes(ctx.state?.state);
    // The presets are for a timer with nothing to say; a running one has a
    // number and a transport, and a row of durations beside them reads as an
    // offer to throw away the four minutes still on the clock.
    refs.quick.hidden = !idle;
    refs.pris.hidden = idle;
    refs.cap.hidden = idle;
    // An idle timer has no number: an em-dash above three durations is the
    // card saying "nothing" twice, and the header already says Idle. The CSS
    // that promised this could never match (see `widgets/timer-idle.css`), so
    // every idle timer in the house was drawing it.
    refs.countdown.hidden = idle;
    refs.measure.root.hidden = idle;
    refs.pauseGlyph.replaceChildren(
      iconEl(ctx.state?.state === 'active' ? ICONS.pause : ICONS.play, { size: 24 }));
    const pauseButton = refs.pris.querySelector('[aria-label="Pause"], [aria-label="Resume"]');
    if (pauseButton) {
      pauseButton.setAttribute('aria-label', ctx.state?.state === 'active' ? 'Pause' : 'Resume');
    }
    // "running · ends 8:04" — the fact a glance wants after "how long":
    // whether it lands before or after the guests arrive.
    setText(refs.valueNode, timerValueText(ctx.state));
    root.classList.toggle('is-idle', idle);
    root.classList.toggle('is-on', ctx.state?.state === 'active');
    // A running timer on the glass holds off going home (runtime/home-return.js).
    root.toggleAttribute('data-hd-timer-active', !idle);

    /* A timer's tap depends on what it is doing, which is the one place the
     * grammar's "face offers the control you reach for blind" needs a verb
     * rather than a toggle: running pauses, paused resumes, and idle has
     * nothing to start *until somebody says how long* — so it opens the sheet
     * where the durations are. Hold always opens the sheet, from every state.
     *
     * The default `toggle` would have called `homeassistant.toggle` at a timer,
     * which restarts it from the beginning: the one outcome nobody wants from
     * a glance at a kitchen timer with four minutes left. */
    updateTile(root, refs, {
      ...ctx,
      openControlsSheet: root._openControls,
      onTimerTap: () => {
        const live = root._ctx ?? ctx;
        const status = live.state?.state;
        if (status === 'active') {
          live.callService('timer', 'pause', { target: { entity_id: live.config?.entity_id } })
            .catch((error) => live.notify?.(error?.message ?? 'Could not pause', 'error'));
          return;
        }
        if (status === 'paused') {
          live.callService('timer', 'start', { target: { entity_id: live.config?.entity_id } })
            .catch((error) => live.notify?.(error?.message ?? 'Could not resume', 'error'));
          return;
        }
        // Idle: there is nothing to start until somebody says how long.
        openTimerSheet(live);
      },
      actions: {
        tap: { action: 'timer-face' },
        hold: { action: 'control-sheet' },
        ...Object.fromEntries(
          Object.entries(ctx.actions ?? {}).filter(([, action]) => action != null),
        ),
      },
    });
    // After `updateTile`, which is what refreshes `root._ctx`: the tick reads
    // the live context off the element, and reading it first would print the
    // previous state's number. The text is one tabular line either way, so
    // it cannot move the box the pass above just measured.
    refs.tick();
  },
};
