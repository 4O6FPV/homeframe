/**
 * Fit-or-shed — a card shows less rather than showing it clipped.
 *
 * Every widget on this dashboard is placed into a box it did not choose. The
 * packer decides how tall a card is; the profile decides how big the type is;
 * Home Assistant decides how many members a group has and how many events the
 * week holds. Nothing in that chain asks the widget whether its content fits,
 * and the answer, measured across three panels, was that twenty of them did
 * not — a half-cut calendar row, a forecast sliced through the middle, a
 * thermostat whose mode chips ran off the bottom edge.
 *
 * Clipping is the worst possible response to that. A half-visible row is a
 * half-tappable button; a truncated list is a list that lies about its length.
 * The honest response is to *show less*: drop the decoration, then the
 * nice-to-have, and keep what the card exists to say. That decision needs
 * measurement, so it cannot live in the stylesheet — CSS can hide overflow but
 * it cannot choose what to sacrifice.
 *
 * ## The model
 *
 * A widget declares its content as an ordered list of **steps**, each in one of
 * three tiers:
 *
 * - `essential`   — what the card exists to say. Never shed. If the essential
 *                   tier alone does not fit, the widget is asked for its
 *                   smallest honest form (`onMinimal`) rather than clipped.
 * - `preferred`   — real content that earns its space when there is space.
 * - `decorative`  — the arc, the glyph, the range bar. First to go.
 *
 * Shedding runs bottom tier up: every decorative step, then every preferred
 * step, re-measuring after each, stopping the moment the content fits. Within
 * a tier the steps give way **in the order the widget listed them**, so a
 * widget keeps control of its own priorities without inventing a rank number.
 *
 * A step is either a node to hide (`node`) or a callback (`apply`) — which is
 * what lets a step *shrink* rather than disappear (the avatar that gets
 * smaller before a row is dropped, the arc that thins before it goes).
 *
 * ## Honesty about what was hidden
 *
 * A list that drops rows has to say so, or it is a lie of omission: "you have
 * three things today" when there were nine. Steps marked `counts: true` are
 * tallied, and a `counter` node is shown with that tally — measured *inside*
 * the loop, because the counter takes room of its own and a fit computed
 * without it is a fit that does not hold.
 *
 * ## Measurement
 *
 * The default measure is `scrollHeight - clientHeight` on the box. That is zero
 * in jsdom, which lays nothing out — so a widget under test simply never sheds
 * unless the test supplies its own `overflow`, which is exactly how the
 * per-widget tests feed constrained heights (see `fixedOverflow`).
 */

/** Tiers, weakest first — the order they give way in. */
export const SHED_ORDER = ['decorative', 'preferred'];

/** Sub-pixel slop. A box whose content is 0.4px over is not overflowing. */
const TOLERANCE = 1;

/**
 * @typedef {object} FitStep
 * @property {'essential'|'preferred'|'decorative'} [tier] defaults to `preferred`
 * @property {HTMLElement} [node]   hidden when the step is shed
 * @property {(shed: boolean) => void} [apply] arbitrary shed/restore; use for
 *   a step that *shrinks* rather than disappears
 * @property {boolean} [counts]     tally this step into the "+N more" counter
 */

/**
 * How many pixels of content sit past the bottom of a box.
 *
 * Zero for a box nothing has laid out — jsdom, `display: none`, a container
 * query that is hiding the region. "I cannot measure" must read as "leave it
 * alone", never as "it overflows": a widget that sheds on an unmeasured box
 * would arrive on a panel with its content already thrown away.
 */
export function overflowOf(box) {
  if (!box || typeof box.clientHeight !== 'number') return 0;
  // A box with no height and no content is one nothing has laid out. A box
  // with no height and content *in* it is a flex child that has been squeezed
  // to nothing — which is not "fits", it is the most overflowing a box can be.
  // Reading those two as the same thing is what let a weather card measure as
  // honest while its forecast strip sat entirely below the card edge, at zero
  // height, with five days inside it.
  if (!box.clientHeight && !box.scrollHeight) return 0;
  const below = Math.max(0, box.scrollHeight - box.clientHeight);

  /* Content that overflows *upward* is invisible to `scrollHeight`.
   *
   * `scrollHeight` measures the scrollable extent, which starts at the box's
   * own top edge — anything laid out above it simply is not counted. A box
   * that centres its children and is shorter than they are overflows equally
   * in both directions, so it spills at the top, spills at the bottom, and
   * reports zero.
   *
   * That is not hypothetical. The desk's Office TV card rendered with "Turn
   * on" sliced through the middle at the top edge and "Find music" sliced at
   * the bottom, while `scrollHeight - clientHeight` was 0, the fit ladder
   * declined to shed anything because nothing was overflowing, and the grid
   * probe printed "clipped text 0 · overflowing 0 · escaped 0" for the tab. A
   * measurement that cannot see the failure is worse than no measurement,
   * because it is believed.
   *
   * So the top edge is measured too, from the children's own boxes. Only the
   * element children — text nodes have no rect, and a card whose *text* rises
   * out of its line box is a different fault with a different fix. */
  let above = 0;
  const children = box.children;
  if (children && children.length && typeof box.getBoundingClientRect === 'function') {
    const top = box.getBoundingClientRect().top + (box.clientTop ?? 0);
    for (let i = 0; i < children.length; i += 1) {
      const child = children[i];
      if (child.hidden || typeof child.getBoundingClientRect !== 'function') continue;
      const rect = child.getBoundingClientRect();
      // A zero box is one nothing laid out; it cannot be above anything.
      if (!rect.width && !rect.height) continue;
      above = Math.max(above, top - rect.top);
    }
  }
  return Math.max(0, below, above);
}

/**
 * A measure that answers from a budget instead of from layout.
 *
 * The per-widget tests run in jsdom, where every box measures zero and nothing
 * would ever shed. They describe the card the way the census did — "this much
 * room, this much content per row" — and this turns that into the same answer
 * a browser would give.
 *
 * @param {() => number} used      pixels the *visible* steps currently take
 * @param {number} available       pixels the box has
 */
export function fixedOverflow(available, used) {
  return () => Math.max(0, used() - available);
}

function tierOf(step) {
  const tier = step?.tier ?? 'preferred';
  return tier === 'essential' || tier === 'decorative' ? tier : 'preferred';
}

/**
 * The class a shed node wears.
 *
 * A class rather than the `hidden` property, which is what this used first and
 * got wrong: the sparkline is hidden by its own widget until there is
 * something to draw, and a restore pass that writes `hidden = false` put an
 * empty box back on every sensor card. Shedding is a *second*, independent
 * reason for a node to be absent, so it needs a channel of its own — one that
 * composes with `hidden`, with `:empty`, and with whatever a widget decides
 * next.
 */
export const SHED_CLASS = 'hd-shed';

function setShed(step, shed) {
  if (typeof step.apply === 'function') {
    step.apply(shed);
    return;
  }
  step.node?.classList?.toggle(SHED_CLASS, shed);
}

function paintCounter(counter, shed) {
  if (!counter?.node) return;
  const hidden = shed.filter((step) => step.counts).length;
  counter.node.hidden = hidden === 0;
  if (hidden > 0) {
    const text = counter.text ? counter.text(hidden) : `+${hidden} more`;
    if (counter.node.textContent !== text) counter.node.textContent = text;
  }
}

/**
 * Shed until the content fits, and report what it cost.
 *
 * @param {HTMLElement} box                 the element whose height is the budget
 * @param {FitStep[]} steps                 in the order they give way, within a tier
 * @param {object} [options]
 * @param {(box: HTMLElement) => number} [options.overflow] px past the bottom
 * @param {{node: HTMLElement, text?: (n: number) => string}} [options.counter]
 * @param {() => void} [options.onMinimal]  essential alone does not fit
 * @returns {{shed: FitStep[], hidden: number, minimal: boolean, overflow: number}}
 */
export function shedToFit(box, steps, options = {}) {
  const { overflow = overflowOf, counter = null, onMinimal = null } = options;
  const list = (steps ?? []).filter(Boolean);

  // Restore first, always. A fit is computed from the widget's full form; from
  // whatever the last pass happened to leave standing, a card that grew would
  // never take its content back.
  for (const step of list) setShed(step, false);
  if (counter?.node) counter.node.hidden = true;

  const shed = [];
  const done = (minimal) => ({
    shed, hidden: shed.filter((step) => step.counts).length, minimal,
    overflow: overflow(box),
  });

  if (overflow(box) <= TOLERANCE) return done(false);

  for (const tier of SHED_ORDER) {
    for (const step of list) {
      if (tierOf(step) !== tier) continue;
      setShed(step, true);
      shed.push(step);
      paintCounter(counter, shed);
      if (overflow(box) <= TOLERANCE) return done(false);
    }
  }

  // Essential alone still does not fit. Nothing further can be given up, so
  // the widget is told to render the smallest form it can stand behind —
  // never the full form with its bottom sliced off.
  onMinimal?.();
  return done(true);
}

/**
 * Keep a box fitted for as long as it is mounted.
 *
 * The fit is a property of the *box*, not of the state: a card that was honest
 * at one profile has to stay honest when a resize, a rotation or a scale change
 * gives it different room. So the pass re-runs on resize, and the plan is a
 * function rather than a fixed array — a widget that re-renders its rows gets
 * the new rows measured without re-installing anything.
 *
 * jsdom has no ResizeObserver; there, this is a manual `reflow()` and nothing
 * else, which is what the tests drive.
 *
 * The plan is handed the pass's ONE measurement of the box (`contentBoxOf`,
 * or `null` when nothing can be measured). That is the "one measurement, one
 * stamp" of the tile contract: the rung the tile stamps and the fit the ladder
 * computes describe the same box, read once, in both the observer path and a
 * hand-called `reflow()`. Every plan written before this ignores its argument.
 *
 * @param {HTMLElement} box
 * @param {(box: ReturnType<typeof contentBoxOf>) =>
 *          {steps: FitStep[], counter?: object, onMinimal?: () => void,
 *           overflow?: (box: HTMLElement) => number}} plan
 * @param {{observe?: HTMLElement}} [options]
 * @returns {{reflow: (o?: object) => object|null, destroy: () => void, last: object|null}}
 */
export function keepFitted(box, plan, { observe = box } = {}) {
  let observer = null;
  let running = false;
  let pending = false;
  /* Whether a pass has ever run against a box that actually had a layout.
     Not derived from `last`: a plan with nothing to shed returns a perfectly
     valid "nothing shed", which is indistinguishable from never having run. */
  let measured = false;
  /* The box as the running pass found it — see the re-entrancy guard. */
  let heightAtPass = null;
  let widthAtPass = null;

  /* Three passes, then stop.
   *
   * A pass that sheds changes the box, which fires the observer, which asks
   * for another pass — so a plain re-entrant call is an infinite loop. The
   * guard against that used to *drop* the request, and dropping is not the
   * same as not needing it: a resize that arrives while a pass is running is
   * exactly the one that says the pass measured the old box.
   *
   * That is not theoretical. Reserving a band at the bottom of the desk for
   * the cold-start music chip resized every tile at once; each tile's own
   * shedding re-entered its observer, the request was dropped, and the Office
   * TV card kept the layout it had computed for a taller card — rendering
   * with "Turn on" sliced through the middle at the top edge and "Find music"
   * sliced at the bottom, for as long as the tab stayed open. Calling
   * `reflow()` by hand fixed it instantly, which is what pointed here.
   *
   * So a request during a pass is remembered and honoured once the pass ends.
   * It converges because `shedToFit` restores everything first and re-derives
   * from the same box: the second pass reaches the same answer, the box does
   * not change, and nothing asks for a third. The cap is a backstop against a
   * plan whose own `apply` steps resize the box, not the expected path.
   */
  const MAX_PASSES = 3;

  const controller = {
    last: null,
    reflow(overrides = {}) {
      if (running) {
        /* Only if the box actually moved.
         *
         * A pass sheds, the shed changes the layout, the observer fires, and
         * the observer's request lands back here mid-pass. Honouring every one
         * of those is an oscillation, not a correction: restore (overflows) →
         * shed (fits) → observer → restore (overflows) → …, and each cycle
         * paints the restored, overflowing state for a frame. On a wall that
         * reads as the card pulsing — reported from the kitchen as the lights
         * sheet "pulsing/shaking… trying to fit the screen and adjust".
         *
         * The re-run exists for a genuinely different box: the band that
         * appears under a card mid-pass, a rotation, a profile change. So the
         * test is the box's own size, not the fact that something asked. */
        if (box?.clientHeight !== heightAtPass || box?.clientWidth !== widthAtPass) {
          pending = true;
        }
        return controller.last;
      }
      /* An unlaid box is not a small box, it is an unanswerable question.
       *
       * Widgets call `update()` from inside `render()`, and `update()` ends by
       * asking for a fit — so the first pass every card runs happens before the
       * renderer has appended it. An element that has not been laid out reports
       * `clientHeight` 0 *and* `scrollHeight` 0, which `overflowOf` correctly
       * reads as "nothing has been laid out"… and `shedToFit` then reads as
       * "it fits". The card caches that verdict as though it meant something.
       *
       * From there it is entirely at the mercy of something asking again. A
       * card whose entity ticks gets a free re-fit on the next state batch; a
       * card whose entity never changes — a calendar, a scenes rail, a sensor
       * sitting at one value all day — has nothing coming, and lives with a
       * verdict reached about a box that did not exist. That is #153, and the
       * renderer's 400ms backstop pass was covering for it.
       *
       * The predicate is the layout, not the parent: being detached is one way
       * to have none, and a card on a tab that is not showing (`display: none`)
       * is another — that one is not hypothetical either, since every board
       * builds all its pages and shows one.
       *
       * So no pass runs and no verdict is cached. The request is remembered,
       * and the first reflow once the box has a layout — the renderer's own
       * post-append pass, or the resize observer — does the real measure.
       */
      if (box && !box.clientHeight && !box.scrollHeight) return controller.last;
      running = true;
      try {
        let passes = 0;
        do {
          pending = false;
          passes += 1;
          heightAtPass = box?.clientHeight;
          widthAtPass = box?.clientWidth;
          measured = true;
          const { steps, counter, onMinimal, overflow } = plan(contentBoxOf(box)) ?? {};
          controller.last = shedToFit(box, steps ?? [], {
            counter, onMinimal, ...(overflow ? { overflow } : null), ...overrides,
          });
        } while (pending && passes < MAX_PASSES);
      } finally {
        running = false;
        pending = false;
      }
      return controller.last;
    },
    /** False until a pass has run against a box that had a layout. A card
     *  answering false here has never been honestly measured, whatever `last`
     *  says — which is the difference the renderer needs in order to know it
     *  still owes this card a pass. */
    wasMeasured() {
      return measured;
    },
    destroy() {
      observer?.disconnect();
      observer = null;
    },
  };

  if (typeof ResizeObserver === 'function' && observe) {
    observer = new ResizeObserver(() => controller.reflow());
    observer.observe(observe);
  }
  return controller;
}

/**
 * How many whole items of a given pitch fit in a box — the roster/list case.
 *
 * Split out because three widgets were each doing this arithmetic slightly
 * differently, and the off-by-one is what produces a half-row: the last gap
 * does not exist, so it has to be added back before dividing.
 *
 * Returns `null` when nothing can be measured, which callers must read as
 * "leave every item alone" rather than "fit zero".
 */
export function wholeItemsThatFit(available, pitch, gap = 0) {
  if (!available || !pitch || pitch <= 0) return null;
  // Half a pixel of slop, not a whole one: a row is `pitch` tall and the gaps
  // between n rows number n-1, so the last gap has to be added back before
  // dividing. A full pixel of slop is enough to let one more row "fit" at
  // exactly the pitch boundary, which is the half-row this exists to prevent.
  return Math.max(0, Math.floor((available + gap + 0.5) / (pitch + gap)));
}

/**
 * The one measurement a fit pass takes of its box.
 *
 * Content box, not border box: padding is not composition, and a tile's
 * padding is `--hd-scale`-multiplied, so a border-box em figure would move
 * with the profile for no reason the layout can see. The font is the tile's
 * own, which is what makes the rung partition (`core/rung.js`) answer the same
 * question on a 15px wall and a 33px desk.
 *
 * One `getComputedStyle` per pass, read here, shared by everything the pass
 * does: the rung `base.js` stamps and the ladder `shedToFit` runs describe the
 * same box. A `ResizeObserverEntry.contentRect` would be free on the observer
 * path, but a hand-called `reflow()` has no entry, and the two disagree by
 * sub-pixel rounding — which is exactly how a stamp and a measurement end up
 * naming different rungs for the same tile.
 *
 * `fixed` rides along because a tile that has left the grid (the expanded
 * camera) is measured against the viewport, not its cell: its rung means
 * nothing and the caller must keep the last honest one.
 *
 * @param {HTMLElement} box
 * @returns {{contentHeightPx: number, contentWidthPx: number, fontPx: number,
 *            fixed: boolean} | null}
 */
export function contentBoxOf(box) {
  if (!box || typeof getComputedStyle !== 'function') return null;
  const cs = getComputedStyle(box);
  if (!cs) return null;
  const px = (value) => Number.parseFloat(value) || 0;
  return {
    contentHeightPx: (box.clientHeight ?? 0) - px(cs.paddingTop) - px(cs.paddingBottom),
    contentWidthPx: (box.clientWidth ?? 0) - px(cs.paddingLeft) - px(cs.paddingRight),
    fontPx: Number.parseFloat(cs.fontSize),
    fixed: cs.position === 'fixed',
  };
}

/**
 * Show the whole items that fit and hide the rest — the count vocabulary.
 *
 * Contract §5: two vocabularies, kept apart on purpose. `.hd-shed` is LOSS —
 * the fit ladder giving something up because the card overflowed, which the
 * matrix counts and which must reach zero on a live board. `data-fold=N` is a
 * COUNT: this many whole items fit, that is the expected answer, and the
 * matrix asserts it is the SAME number with the bar up and gone (V19). A
 * glance that shows four rows instead of five is not a card that lost
 * something; a glance that shows four with the bar up and three with it gone
 * is the board reshaping itself for the chrome.
 *
 * Hiding is `[hidden]`, never `.hd-shed`, for the same reason — and items the
 * widget itself hid before the call are not candidates at all: they are the
 * widget's own intent, and restoring them here would be this function
 * overruling it.
 *
 * Nothing uses this yet; the batches that migrate the glance, the weather
 * columns, the strip chips and the music favourites adopt it one at a time.
 *
 * @param {HTMLElement} container   the box whose height is the budget
 * @param {HTMLElement[]} items     the candidates, in the order they give way
 * @param {{available?: number|null, pitch?: number|null, gap?: number,
 *          stamp?: HTMLElement}} [options]
 * @returns {{fits: number|null, total: number}}
 */
/* The items THIS function hid, so a later pass can tell its own fold from the
 * widget's intent. Both are `[hidden]` in the DOM — one vocabulary, as the
 * contract asks — and they have to be told apart somewhere: a fold that
 * restored everything would undo a widget's own decision, and a fold that
 * restored nothing could never grow back when the room came back. A WeakSet
 * rather than a second attribute, because the DOM already says the only thing
 * a reader needs (`[hidden]`, and `data-fold=N` on the stamp). */
const FOLDED = new WeakSet();

export function foldToFit(container, items, { available = null, pitch = null, gap = 0, stamp = container } = {}) {
  const candidates = (items ?? []).filter((item) => item && (!item.hidden || FOLDED.has(item)));
  const total = candidates.length;
  // Restore first, as `shedToFit` does: the count is derived from the full
  // list, never from whatever the last pass happened to leave standing.
  for (const item of candidates) { item.hidden = false; FOLDED.delete(item); }

  const room = available ?? container?.clientHeight ?? 0;
  const step = pitch ?? candidates[0]?.getBoundingClientRect?.().height ?? 0;
  const counted = wholeItemsThatFit(room, step, gap);
  // Capped at the list, so the stamp says how many STAND rather than how many
  // a taller list could have shown. Uncapped, a five-row glance with room for
  // nine would stamp 9 with the bar gone and 8 with it up while showing the
  // same five rows — and V19, which compares the stamp across dock states,
  // would read that as the board reshaping itself.
  const n = counted === null ? null : Math.min(counted, candidates.length);
  if (n === null) {
    // Unmeasurable: leave every item alone and say nothing. A stamp here
    // would be a number nobody measured.
    if (stamp?.dataset) delete stamp.dataset.fold;
    return { fits: null, total };
  }
  for (let i = n; i < candidates.length; i += 1) { candidates[i].hidden = true; FOLDED.add(candidates[i]); }
  if (stamp?.dataset) stamp.dataset.fold = String(n);
  return { fits: n, total };
}
