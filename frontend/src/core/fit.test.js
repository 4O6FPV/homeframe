import { describe, expect, it, vi } from 'vitest';
import {
  SHED_CLASS,
  contentBoxOf,
  fixedOverflow,
  foldToFit,
  keepFitted,
  overflowOf,
  shedToFit,
  wholeItemsThatFit,
} from './fit.js';

/** Did the pass shed this step's node? */
const isShed = (step) => step.node.classList.contains(SHED_CLASS);

/** A box that reports whatever the visible steps currently cost. */
function budget(available, steps) {
  return () => Math.max(
    0,
    steps.reduce((total, step) => total + (isShed(step) ? 0 : step.cost), 0) - available,
  );
}

function step(tier, cost, extra = {}) {
  const node = document.createElement('div');
  return { tier, cost, node, ...extra };
}

describe('overflowOf', () => {
  it('reads a box that has never been laid out as fitting', () => {
    // jsdom measures everything at zero. "I cannot measure" must never be
    // reported as "it overflows", or a widget sheds its content on arrival.
    expect(overflowOf(document.createElement('div'))).toBe(0);
    expect(overflowOf(null)).toBe(0);
  });

  it('reads a box squeezed to nothing as overflowing, not as fitting', () => {
    // A flex child with `min-height: 0` that lost the fight for room measures
    // zero tall with its content still inside it. That is the *most* a box can
    // overflow, and reading it as "nothing to measure" is what let a weather
    // card report itself honest with its whole forecast below the card edge.
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: 0 });
    Object.defineProperty(box, 'scrollHeight', { value: 90 });
    expect(overflowOf(box)).toBe(90);
  });

  it('reports the pixels past the bottom of a measured box', () => {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: 100 });
    Object.defineProperty(box, 'scrollHeight', { value: 160 });
    expect(overflowOf(box)).toBe(60);
  });
});

describe('shedToFit', () => {
  it('leaves everything standing when the content already fits', () => {
    const steps = [step('decorative', 10), step('preferred', 10)];
    const result = shedToFit(null, steps, { overflow: budget(100, steps) });
    expect(result.shed).toEqual([]);
    expect(result.minimal).toBe(false);
    expect(steps.every((s) => !isShed(s))).toBe(true);
  });

  it('sheds the decorative tier before the preferred one', () => {
    const decor = step('decorative', 30);
    const pref = step('preferred', 30);
    const steps = [pref, decor];
    const result = shedToFit(null, steps, { overflow: budget(40, steps) });

    expect(isShed(decor)).toBe(true);
    expect(isShed(pref)).toBe(false);
    expect(result.shed).toEqual([decor]);
  });

  it('sheds within a tier in the order the widget listed them', () => {
    const first = step('preferred', 20);
    const second = step('preferred', 20);
    const steps = [first, second];
    shedToFit(null, steps, { overflow: budget(20, steps) });

    expect(isShed(first)).toBe(true);
    expect(isShed(second)).toBe(false);
  });

  it('stops the moment the content fits', () => {
    const a = step('decorative', 40);
    const b = step('decorative', 40);
    const steps = [a, b];
    shedToFit(null, steps, { overflow: budget(50, steps) });

    expect(isShed(a)).toBe(true);
    expect(isShed(b)).toBe(false);
  });

  it('never sheds an essential step, and reports the minimal form instead', () => {
    const essential = step('essential', 100);
    const decor = step('decorative', 20);
    const steps = [essential, decor];
    const onMinimal = vi.fn();
    const result = shedToFit(null, steps, { overflow: budget(30, steps), onMinimal });

    expect(isShed(essential)).toBe(false);
    expect(isShed(decor)).toBe(true);
    expect(result.minimal).toBe(true);
    expect(onMinimal).toHaveBeenCalledOnce();
  });

  it('restores everything before re-measuring, so a card that grows takes its content back', () => {
    const decor = step('decorative', 30);
    const steps = [decor];
    shedToFit(null, steps, { overflow: budget(10, steps) });
    expect(isShed(decor)).toBe(true);

    shedToFit(null, steps, { overflow: budget(100, steps) });
    expect(isShed(decor)).toBe(false);
  });

  it('drives a shrink step through apply(), not by hiding a node', () => {
    const shrunk = [];
    const shrink = { tier: 'decorative', apply: (shed) => shrunk.push(shed) };
    shedToFit(null, [shrink], { overflow: () => (shrunk.at(-1) ? 0 : 50) });
    expect(shrunk).toEqual([false, true]);
  });

  it('counts what a list hid, and pays for the counter inside the loop', () => {
    const rows = [0, 1, 2, 3].map(() => step('preferred', 20, { counts: true }));
    const counter = { node: document.createElement('div'), text: (n) => `+${n} more` };
    // The counter itself costs 20px, so a naive fit that ignored it would
    // leave the card one row over.
    const overflow = () => {
      const used = rows.reduce((t, r) => t + (isShed(r) ? 0 : 20), 0)
        + (counter.node.hidden ? 0 : 20);
      return Math.max(0, used - 60);
    };
    const result = shedToFit(null, rows, { overflow, counter });

    expect(result.hidden).toBe(2);
    expect(counter.node.hidden).toBe(false);
    expect(counter.node.textContent).toBe('+2 more');
  });

  it('hides the counter again when nothing was shed', () => {
    const counter = { node: document.createElement('div') };
    counter.node.hidden = false;
    const rows = [step('preferred', 10, { counts: true })];
    shedToFit(null, rows, { overflow: budget(100, rows), counter });
    expect(counter.node.hidden).toBe(true);
  });
});

describe('keepFitted', () => {
  /* jsdom lays nothing out, so a box is whatever size it is told it is.
   *
   * These need a box with *some* layout: a box reporting 0/0 is refused
   * outright now, because that is what an unmounted card looks like and a
   * verdict reached about it is worthless (#153). Everything below is about
   * the controller's mechanics, not about layout, so it just needs a box that
   * exists as far as the guard is concerned. */
  const laidOut = (height = 100) => {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: height, configurable: true });
    Object.defineProperty(box, 'scrollHeight', { value: height, configurable: true });
    return box;
  };

  it('re-derives the plan on every pass, so re-rendered rows are measured', () => {
    const plan = vi.fn(() => ({ steps: [] }));
    const fit = keepFitted(laidOut(), plan);
    fit.reflow();
    fit.reflow();
    expect(plan).toHaveBeenCalledTimes(2);
    fit.destroy();
  });

  it('re-measures on resize where a ResizeObserver exists', () => {
    const callbacks = [];
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
      constructor(cb) { callbacks.push(cb); }
      observe() {}
      disconnect = disconnect;
    });

    const plan = vi.fn(() => ({ steps: [] }));
    const fit = keepFitted(laidOut(), plan);
    expect(plan).not.toHaveBeenCalled();

    callbacks[0]();
    expect(plan).toHaveBeenCalledOnce();

    fit.destroy();
    expect(disconnect).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it('does not re-enter when shedding resizes the box under the observer', () => {
    const callbacks = [];
    vi.stubGlobal('ResizeObserver', class {
      constructor(cb) { callbacks.push(cb); }
      observe() {}
      disconnect() {}
    });

    let depth = 0;
    let maxDepth = 0;
    const plan = () => {
      depth += 1;
      maxDepth = Math.max(maxDepth, depth);
      // Shedding fires the observer synchronously, the way a real resize does.
      if (depth < 3) callbacks[0]();
      depth -= 1;
      return { steps: [] };
    };
    keepFitted(laidOut(), plan).reflow();

    expect(maxDepth).toBe(1);
    vi.unstubAllGlobals();
  });

  it('survives an environment with no ResizeObserver at all', () => {
    vi.stubGlobal('ResizeObserver', undefined);
    const fit = keepFitted(laidOut(), () => ({ steps: [] }));
    expect(() => fit.reflow()).not.toThrow();
    expect(() => fit.destroy()).not.toThrow();
    vi.unstubAllGlobals();
  });
});

describe('wholeItemsThatFit', () => {
  it('counts whole items at a pitch, never a fraction of one', () => {
    // 52px rows with a 4px gap: 3 rows need 164px, 4 need 220px.
    expect(wholeItemsThatFit(164, 52, 4)).toBe(3);
    expect(wholeItemsThatFit(219, 52, 4)).toBe(3);
    expect(wholeItemsThatFit(220, 52, 4)).toBe(4);
  });

  it('answers null when there is nothing to measure', () => {
    expect(wholeItemsThatFit(0, 52, 4)).toBeNull();
    expect(wholeItemsThatFit(200, 0, 4)).toBeNull();
  });
});

describe('fixedOverflow', () => {
  it('turns a budget and a cost into the answer a browser would give', () => {
    const overflow = fixedOverflow(100, () => 130);
    expect(overflow()).toBe(30);
    expect(fixedOverflow(100, () => 40)()).toBe(0);
  });
});

describe('overflowOf sees content that rises out of the top', () => {
  /* The desk's Office TV card: a body that centres its children and is shorter
   * than they are spills at the top *and* the bottom, and `scrollHeight`
   * counts only the bottom — the scrollable extent begins at the box's own top
   * edge, so anything laid out above it is not measured at all.
   *
   * On glass that card rendered with "Turn on" sliced through the middle at
   * the top and "Find music" sliced at the bottom, while the fit ladder was
   * told there was nothing to shed and the grid probe printed the whole tab
   * clean. jsdom lays nothing out, so the boxes are described here rather than
   * measured — what is under test is that the *arithmetic* reads both edges.
   */
  const boxWith = ({ clientHeight, scrollHeight, top, children }) => ({
    clientHeight,
    scrollHeight,
    clientTop: 0,
    getBoundingClientRect: () => ({ top, height: clientHeight, width: 100 }),
    children: children.map((childTop) => ({
      hidden: false,
      getBoundingClientRect: () => ({ top: childTop, height: 20, width: 100 }),
    })),
  });

  it('reports the overhang above the box, not just below it', () => {
    // The box runs 100..200; a child starts at 80. Nothing hangs below, so
    // scrollHeight matches clientHeight and the old measure said "fits".
    const box = boxWith({ clientHeight: 100, scrollHeight: 100, top: 100, children: [80, 150] });
    expect(overflowOf(box)).toBe(20);
  });

  it('takes the worse of the two edges', () => {
    const box = boxWith({ clientHeight: 100, scrollHeight: 130, top: 100, children: [90] });
    expect(overflowOf(box)).toBe(30);
  });

  it('still says nothing overflows when everything is inside', () => {
    const box = boxWith({ clientHeight: 100, scrollHeight: 100, top: 100, children: [110, 140] });
    expect(overflowOf(box)).toBe(0);
  });

  it('ignores a child nothing has laid out', () => {
    // A zero box reports top 0, which would otherwise read as a 100px overhang
    // — "I cannot measure" must never become "it overflows".
    const box = {
      clientHeight: 100,
      scrollHeight: 100,
      clientTop: 0,
      getBoundingClientRect: () => ({ top: 100, height: 100, width: 100 }),
      children: [{ hidden: false, getBoundingClientRect: () => ({ top: 0, height: 0, width: 0 }) }],
    };
    expect(overflowOf(box)).toBe(0);
  });
});

describe('keepFitted honours a reflow requested mid-pass', () => {
  /* Shedding resizes the box, which fires the observer, which asks for another
   * pass — so re-entrant calls have to be held off. They used to be *dropped*,
   * and that is a different thing: the request that arrives during a pass is
   * precisely the one saying the pass measured the wrong box.
   *
   * On the desk, reserving a band for the cold-start music chip resized every
   * tile at once, every tile's own shedding re-entered its observer, and the
   * Office TV card kept a layout computed for a card 30px taller — "Turn on"
   * sliced at the top edge, "Find music" sliced at the bottom, indefinitely.
   */
  it('runs again when the box changed underneath it', () => {
    const box = document.createElement('div');
    let height = 200;
    Object.defineProperty(box, 'clientHeight', { get: () => height });
    Object.defineProperty(box, 'scrollHeight', { get: () => 260 });

    const passes = [];
    const controller = keepFitted(box, () => ({
      steps: [{
        tier: 'preferred',
        apply: (shed) => {
          passes.push(height);
          // The first pass is what shrinks the box, the way the dock band did.
          if (shed && height === 200) {
            height = 120;
            controller.reflow();
          }
        },
      }],
    }), { observe: null });

    controller.reflow();
    expect(passes.length).toBeGreaterThan(1);
    expect(passes.at(-1)).toBe(120);
  });

  it('stops rather than looping when every pass invalidates the last', () => {
    const box = document.createElement('div');
    let height = 200;
    Object.defineProperty(box, 'clientHeight', { get: () => height });
    Object.defineProperty(box, 'scrollHeight', { get: () => height + 60 });

    let count = 0;
    const controller = keepFitted(box, () => ({
      steps: [{
        tier: 'preferred',
        apply: () => { count += 1; height -= 1; controller.reflow(); },
      }],
    }), { observe: null });

    controller.reflow();
    // Three passes, each restoring and re-applying the single step: bounded.
    expect(count).toBeLessThanOrEqual(6);
  });
});


describe('a card is never measured before it is on the page (#153)', () => {
  /* Every widget calls `update()` from inside `render()`, and `update()` ends
   * by asking for a fit — so the first pass a card ever runs happens before the
   * renderer has appended it.
   *
   * A detached element reports `clientHeight` 0 and `scrollHeight` 0, which
   * `overflowOf` correctly reads as "nothing has been laid out" and `shedToFit`
   * then reads as "it fits". The verdict is wrong and it is cached.
   *
   * A card whose entity ticks gets a free re-measure on the next state batch
   * and nobody notices. A card whose entity never changes — a calendar, a
   * scenes rail, a sensor sitting at one value all day — has nothing coming,
   * and keeps a verdict reached about a box that did not exist. */
  const planFor = (calls) => () => {
    calls.count += 1;
    return { steps: [] };
  };

  /** jsdom lays nothing out, so a box's size is whatever it is told it is —
   *  which is exactly the knob this needs. `null` means "no layout". */
  const sized = (height) => {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: height ?? 0 });
    Object.defineProperty(box, 'scrollHeight', { value: height ?? 0 });
    return box;
  };

  it('runs no pass at all against a box with no layout', () => {
    const calls = { count: 0 };
    const fit = keepFitted(sized(null), planFor(calls));
    fit.reflow();
    expect(calls.count).toBe(0);
    // And nothing is cached, so nothing downstream can believe it.
    expect(fit.wasMeasured()).toBe(false);
  });

  it('measures on the first request once the box has one', () => {
    const calls = { count: 0 };
    const unlaid = sized(null);
    const fit = keepFitted(unlaid, planFor(calls));
    fit.reflow();                                  // render-time, correctly skipped
    const laid = keepFitted(sized(120), planFor(calls));
    laid.reflow();                                 // post-append
    expect(calls.count).toBe(1);
    expect(fit.wasMeasured()).toBe(false);
    expect(laid.wasMeasured()).toBe(true);
  });

  it('tells "not asked yet" apart from "asked, and refused"', () => {
    // The renderer needs the difference: the second means it still owes this
    // card a pass, and `last === null` alone cannot say so.
    const fit = keepFitted(sized(null), () => ({ steps: [] }));
    expect(fit.wasMeasured()).toBe(false);
    fit.reflow();
    expect(fit.wasMeasured()).toBe(false);
  });

  it('does not un-measure a card that later loses its layout', () => {
    // A tile whose tab is switched away is still a tile that knows its own
    // answer; the next real pass corrects it if the box changed.
    let height = 120;
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { get: () => height });
    Object.defineProperty(box, 'scrollHeight', { get: () => height });
    const fit = keepFitted(box, () => ({ steps: [] }));
    fit.reflow();
    expect(fit.wasMeasured()).toBe(true);
    height = 0;
    fit.reflow();
    expect(fit.wasMeasured()).toBe(true);
  });
});

describe('contentBoxOf', () => {
  /** A box with a layout and a stubbed computed style. */
  const measured = ({ clientHeight = 200, clientWidth = 400, style = {} } = {}) => {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: clientHeight, configurable: true });
    Object.defineProperty(box, 'clientWidth', { value: clientWidth, configurable: true });
    vi.spyOn(window, 'getComputedStyle').mockReturnValue({
      paddingTop: '14px', paddingBottom: '14px', paddingLeft: '12px', paddingRight: '12px',
      fontSize: '16px', position: 'relative', ...style,
    });
    return box;
  };

  it('takes the padding off both axes and reads the box own font', () => {
    const r = contentBoxOf(measured());
    expect(r).toEqual({ contentHeightPx: 172, contentWidthPx: 376, fontPx: 16, fixed: false });
    vi.restoreAllMocks();
  });

  it('flags a tile that has left the grid, so its rung is not re-read', () => {
    expect(contentBoxOf(measured({ style: { position: 'fixed' } })).fixed).toBe(true);
    vi.restoreAllMocks();
  });

  it('answers null for no box at all', () => {
    expect(contentBoxOf(null)).toBeNull();
    expect(contentBoxOf(undefined)).toBeNull();
  });

  it('reads an unlaid box as an unmeasurable font rather than a size', () => {
    // jsdom's own getComputedStyle reports an empty fontSize for a detached
    // element: NaN, which `rungOf` refuses.
    const r = contentBoxOf(document.createElement('div'));
    expect(Number.isNaN(r.fontPx)).toBe(true);
  });
});

describe('keepFitted hands the plan its one measurement', () => {
  const laidOut = (height = 100) => {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', { value: height, configurable: true });
    Object.defineProperty(box, 'scrollHeight', { value: height, configurable: true });
    return box;
  };

  it('passes the content box, read once per pass', () => {
    const box = laidOut(200);
    Object.defineProperty(box, 'clientWidth', { value: 400, configurable: true });
    vi.spyOn(window, 'getComputedStyle').mockReturnValue({
      paddingTop: '14px', paddingBottom: '14px', paddingLeft: '12px', paddingRight: '12px',
      fontSize: '16px', position: 'relative',
    });
    const plan = vi.fn(() => ({ steps: [] }));
    keepFitted(box, plan).reflow();
    expect(plan).toHaveBeenCalledWith({ contentHeightPx: 172, contentWidthPx: 376, fontPx: 16, fixed: false });
    vi.restoreAllMocks();
  });

  it('still passes a measurement under jsdom, where the font is not resolved', () => {
    const plan = vi.fn(() => ({ steps: [] }));
    keepFitted(laidOut(), plan).reflow();
    const [box] = plan.mock.calls[0];
    expect(Object.keys(box).sort()).toEqual(['contentHeightPx', 'contentWidthPx', 'fixed', 'fontPx']);
    expect(Number.isNaN(box.fontPx)).toBe(true);
  });
});

describe('foldToFit', () => {
  const list = (count) => {
    const container = document.createElement('div');
    const items = Array.from({ length: count }, () => {
      const item = document.createElement('div');
      container.append(item);
      return item;
    });
    return { container, items };
  };

  it('shows the whole items that fit, hides the rest and stamps the count', () => {
    const { container, items } = list(5);
    const r = foldToFit(container, items, { available: 164, pitch: 52, gap: 4 });
    expect(r).toEqual({ fits: 3, total: 5 });
    expect(items.map((i) => i.hidden)).toEqual([false, false, false, true, true]);
    expect(container.dataset.fold).toBe('3');
    // The count vocabulary, never the loss one.
    expect(container.querySelectorAll(`.${SHED_CLASS}`).length).toBe(0);
  });

  it('restores and restamps when the room grows', () => {
    const { container, items } = list(5);
    foldToFit(container, items, { available: 164, pitch: 52, gap: 4 });
    const r = foldToFit(container, items, { available: 500, pitch: 52, gap: 4 });
    expect(r.fits).toBe(5);
    expect(items.some((i) => i.hidden)).toBe(false);
    expect(container.dataset.fold).toBe('5');
  });

  it('leaves the widget own hidden items alone: they are intent, not overflow', () => {
    const { container, items } = list(5);
    items[1].hidden = true;
    const r = foldToFit(container, items, { available: 164, pitch: 52, gap: 4 });
    expect(r).toEqual({ fits: 3, total: 4 });
    expect(items[1].hidden).toBe(true);
    // Three of the four candidates stand; the widget hidden one is not one.
    expect(items.map((i) => i.hidden)).toEqual([false, true, false, false, true]);
  });

  it('stamps nothing and hides nothing when the box cannot be measured', () => {
    const { container, items } = list(5);
    const r = foldToFit(container, items, { available: 0, pitch: 0 });
    expect(r).toEqual({ fits: null, total: 5 });
    expect(items.some((i) => i.hidden)).toBe(false);
    expect(container.dataset.fold).toBeUndefined();
  });

  it('clears a stale stamp when the box stops being measurable', () => {
    const { container, items } = list(5);
    foldToFit(container, items, { available: 164, pitch: 52, gap: 4 });
    foldToFit(container, items, { available: null, pitch: null });
    expect(container.dataset.fold).toBeUndefined();
  });

  it('counts an INLINE fold the same way it counts a block one', () => {
    /* The timer's duration chips: the budget is the row's WIDTH and the
     * pitch is the widest candidate's width. Nothing in the function is
     * axis-aware — `available` and `pitch` are the whole of it — so an
     * inline fold is the same arithmetic, and the timer needs no new option
     * to ask for one. Three 100px chips with a 10px gap need 320px. */
    const { container, items } = list(4);
    const r = foldToFit(container, items, { available: 320, pitch: 100, gap: 10 });
    expect(r).toEqual({ fits: 3, total: 4 });
    expect(items.map((i) => i.hidden)).toEqual([false, false, false, true]);
    expect(container.dataset.fold).toBe('3');
    expect(container.querySelectorAll(`.${SHED_CLASS}`).length).toBe(0);
    // Ten pixels narrower and the third chip does not stand.
    expect(foldToFit(container, items, { available: 319, pitch: 100, gap: 10 }).fits).toBe(2);
  });

  it('stamps a node of the caller choosing', () => {
    const { container, items } = list(5);
    const stamp = document.createElement('div');
    foldToFit(container, items, { available: 164, pitch: 52, gap: 4, stamp });
    expect(stamp.dataset.fold).toBe('3');
    expect(container.dataset.fold).toBeUndefined();
  });
});
