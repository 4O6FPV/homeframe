import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { createSlider } from './slider.js';

function mount(options = {}) {
  const slider = createSlider(options);
  document.body.append(slider.root);
  // jsdom has no layout, so the geometry a pointer drag depends on has to be
  // supplied. Without this every drag computes against a 0×0 box.
  slider.root.getBoundingClientRect = () => ({
    left: 0, top: 0, width: 200, height: 40, right: 200, bottom: 40,
  });
  return slider;
}

function fire(slider, type, clientX) {
  slider.root.dispatchEvent(
    new PointerEvent(type, { clientX, clientY: 20, bubbles: true, pointerId: 1 }),
  );
}

function drag(slider, clientX, { up = true } = {}) {
  slider.root.dispatchEvent(
    new PointerEvent('pointerdown', { clientX, clientY: 20, bubbles: true, pointerId: 1 }),
  );
  slider.root.dispatchEvent(
    new PointerEvent('pointermove', { clientX, clientY: 20, bubbles: true, pointerId: 1 }),
  );
  if (up) {
    slider.root.dispatchEvent(
      new PointerEvent('pointerup', { clientX, clientY: 20, bubbles: true, pointerId: 1 }),
    );
  }
}

beforeEach(() => {
  // jsdom implements neither pointer capture nor PointerEvent. Both are
  // shimmed rather than avoided, because a slider driven by mouse events is a
  // different code path from the one a finger takes.
  Element.prototype.setPointerCapture = vi.fn();
  Element.prototype.releasePointerCapture = vi.fn();
  if (typeof globalThis.PointerEvent === 'undefined') {
    globalThis.PointerEvent = class PointerEvent extends MouseEvent {
      constructor(type, init = {}) {
        super(type, init);
        this.pointerId = init.pointerId ?? 1;
        this.pointerType = init.pointerType ?? 'touch';
      }
    };
  }
});

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

// --- accessibility ----------------------------------------------------------

describe('semantics', () => {
  it('announces itself as a slider with its range', () => {
    const { root } = mount({ value: 40, min: 0, max: 100, label: 'Brightness' });
    expect(root.getAttribute('role')).toBe('slider');
    expect(root.getAttribute('aria-label')).toBe('Brightness');
    expect(root.getAttribute('aria-valuemin')).toBe('0');
    expect(root.getAttribute('aria-valuemax')).toBe('100');
    expect(root.getAttribute('aria-valuenow')).toBe('40');
  });

  it('is keyboard focusable', () => {
    expect(mount().root.getAttribute('tabindex')).toBe('0');
  });

  it('a disabled slider is not focusable and says so', () => {
    const { root } = mount({ disabled: true });
    expect(root.getAttribute('tabindex')).toBe('-1');
    expect(root.getAttribute('aria-disabled')).toBe('true');
  });

  it('updates aria-valuenow as the value changes', () => {
    const slider = mount({ value: 10 });
    slider.setValue(75);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('75');
  });
});

describe('the fill at low levels (crawl SLIDER-LENS, living room tablet 2026-11-28)', () => {
  it('is marked empty only at zero, so above zero the stylesheet keeps it a full circle', () => {
    const slider = mount({ value: 0 });
    const fill = slider.root.querySelector('.hd-slider__fill');
    expect(fill.classList.contains('is-zero')).toBe(true);
    slider.setValue(1);
    expect(fill.classList.contains('is-zero')).toBe(false);
    expect(fill.style.width).toBe('1%');
    slider.setValue(0);
    expect(fill.classList.contains('is-zero')).toBe(true);
  });

  it('the stylesheet: a horizontal track is a size container, and a fill above zero is at least as wide as it is tall', async () => {
    const { readRuntimeCss } = await import('../../tools/runtime-css.mjs');
    const css = readRuntimeCss();
    expect(css).toMatch(/\.hd-slider--horizontal \{[^}]*container-type: size/);
    expect(css).toContain('.hd-slider--horizontal .hd-slider__fill:not(.is-zero) { min-width: 100cqh; }');
  });
});

// --- keyboard ---------------------------------------------------------------

describe('keyboard control', () => {
  it.each([
    ['ArrowRight', 51],
    ['ArrowUp', 51],
    ['ArrowLeft', 49],
    ['ArrowDown', 49],
    ['Home', 0],
    ['End', 100],
  ])('%s moves to %s', (key, expected) => {
    const onCommit = vi.fn();
    const slider = mount({ value: 50, onCommit });
    slider.root.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
    expect(onCommit).toHaveBeenCalledWith(expected);
  });

  it('respects the step', () => {
    const onCommit = vi.fn();
    const slider = mount({ value: 50, step: 10, onCommit });
    slider.root.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    expect(onCommit).toHaveBeenCalledWith(60);
  });

  it('ignores keys it does not handle', () => {
    const onCommit = vi.fn();
    const slider = mount({ value: 50, onCommit });
    slider.root.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }));
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('a disabled slider ignores the keyboard too', () => {
    const onCommit = vi.fn();
    const slider = mount({ value: 50, disabled: true, onCommit });
    slider.root.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    expect(onCommit).not.toHaveBeenCalled();
  });
});

// --- pointer ----------------------------------------------------------------

describe('dragging', () => {
  it('sets the value from where you touched', () => {
    const onCommit = vi.fn();
    const slider = mount({ min: 0, max: 100, onCommit });
    drag(slider, 100); // half of a 200px track
    expect(onCommit).toHaveBeenCalledWith(50);
  });

  it('clamps a drag past either end', () => {
    const onCommit = vi.fn();
    const slider = mount({ min: 0, max: 100, onCommit });
    drag(slider, -50);
    expect(onCommit).toHaveBeenCalledWith(0);
    drag(slider, 999);
    expect(onCommit).toHaveBeenCalledWith(100);
  });

  it('reports live movement separately from the committed value', () => {
    // FR-W-2: the tile should track your finger while only the settled value
    // reaches Home Assistant.
    const onInput = vi.fn();
    const onCommit = vi.fn();
    const slider = mount({ onInput, onCommit });
    drag(slider, 60, { up: false });
    expect(onInput).toHaveBeenCalled();
  });

  it('a disabled slider ignores pointers', () => {
    const onCommit = vi.fn();
    const slider = mount({ disabled: true, onCommit });
    drag(slider, 100);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('does not keep tracking after the pointer is released', () => {
    const onInput = vi.fn();
    const slider = mount({ onInput });
    drag(slider, 100);
    onInput.mockClear();
    slider.root.dispatchEvent(
      new PointerEvent('pointermove', { clientX: 20, bubbles: true, pointerId: 1 }),
    );
    expect(onInput).not.toHaveBeenCalled();
  });
});

// --- rate limiting (FR-W-2) -------------------------------------------------

describe('commit rate', () => {
  it('does not fire a service call per pixel', () => {
    vi.useFakeTimers();
    const onCommit = vi.fn();
    const slider = mount({ onCommit, intervalMs: 150 });

    slider.root.dispatchEvent(
      new PointerEvent('pointerdown', { clientX: 10, bubbles: true, pointerId: 1 }),
    );
    for (let x = 10; x < 190; x += 2) {
      slider.root.dispatchEvent(
        new PointerEvent('pointermove', { clientX: x, bubbles: true, pointerId: 1 }),
      );
    }
    // 90 moves, well under one interval.
    expect(onCommit.mock.calls.length).toBeLessThanOrEqual(2);
  });

  it('still delivers the final value after the drag settles', () => {
    vi.useFakeTimers();
    const onCommit = vi.fn();
    const slider = mount({ onCommit, intervalMs: 150 });
    drag(slider, 40, { up: false });
    drag(slider, 180);
    vi.advanceTimersByTime(500);
    // The last thing Home Assistant hears must be where the finger stopped,
    // not wherever the rate limiter happened to sample.
    expect(onCommit.mock.calls.at(-1)[0]).toBe(90);
  });
});

// --- external updates -------------------------------------------------------

describe('setValue', () => {
  it('moves the slider without calling back', () => {
    const onCommit = vi.fn();
    const slider = mount({ value: 10, onCommit });
    slider.setValue(80);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('80');
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('clamps an out-of-range value from the entity', () => {
    const slider = mount({ min: 0, max: 100 });
    slider.setValue(5000);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('100');
  });

  it('ignores a nonsense value rather than rendering NaN', () => {
    const slider = mount({ value: 30 });
    slider.setValue(Number.NaN);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('30');
  });

  it('does not fight the user mid-drag', () => {
    // A state echo arriving while a finger is down would yank the handle back
    // to where the light *was*.
    const slider = mount({ value: 10 });
    slider.root.dispatchEvent(
      new PointerEvent('pointerdown', { clientX: 180, bubbles: true, pointerId: 1 }),
    );
    slider.setValue(5);
    expect(slider.root.getAttribute('aria-valuenow')).not.toBe('5');
  });

  it('holds the released value against a stale echo, then follows the house', () => {
    /* Every slider snapped back on the batch after a release: the commit is on
     * the wire, the house has not answered, and the next batch still says the
     * old level. Measured on the dock's volume pill and the player screen's
     * room rows. The release holds for SETTLE_MS, the card drag's own clock. */
    vi.useFakeTimers();
    const slider = mount({ value: 10 });
    drag(slider, 160); // 80%
    expect(slider.root.getAttribute('aria-valuenow')).toBe('80');

    vi.advanceTimersByTime(100);
    slider.setValue(20); // the stale batch
    expect(slider.root.getAttribute('aria-valuenow')).toBe('80');

    vi.advanceTimersByTime(1200);
    slider.setValue(20); // the house really is at 20 now
    expect(slider.root.getAttribute('aria-valuenow')).toBe('20');
  });

  it('an echo that matches the release passes through', () => {
    vi.useFakeTimers();
    const slider = mount({ value: 10 });
    drag(slider, 160);
    slider.setValue(80);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('80');
  });

  it('a matching echo ends the hold, so a house that pushes back is followed at once', () => {
    /* The echo is the house answering; the window had nothing left to guard.
     * Without this a volume the house refused, or a light clamping to its own
     * range, showed the released value for the rest of the 1200 ms and then
     * corrected only on the batch after — for a light with no periodic
     * batches, never. */
    vi.useFakeTimers();
    const slider = mount({ value: 10 });
    drag(slider, 160); // 80%
    slider.setValue(80); // the echo
    slider.setValue(75); // the house clamps it, well inside the window
    expect(slider.root.getAttribute('aria-valuenow')).toBe('75');
  });

  it('an echo of a streamed mid-drag value inside the window is still stale after the release echo', () => {
    /* The finger drags to 80, overshoots to 60 and lifts back at 80. The
     * send cadence caught 80 on the way past, so the house answers 80, 60,
     * 80 in order, a beat behind. The first 80 ends the hold — and the 60
     * behind it must not paint, or the pill bounces exactly the way the
     * window exists to prevent. A level the finger never sent is still
     * followed at once, and once the window has passed so is anything. */
    vi.useFakeTimers();
    const sent = [];
    const slider = mount({ value: 10, onCommit: (value) => sent.push(value) });
    fire(slider, 'pointerdown', 160); // 80%, the leading send
    vi.advanceTimersByTime(150);
    fire(slider, 'pointermove', 120); // 60%, the next send
    vi.advanceTimersByTime(150);
    fire(slider, 'pointerup', 160); // back at 80: the landing
    expect(sent).toEqual([80, 60, 80]);

    slider.setValue(80); // the echo of the mid-drag 80 ends the hold
    slider.setValue(60); // the echo of the overshoot, still on its way out
    expect(slider.root.getAttribute('aria-valuenow')).toBe('80');
    slider.setValue(80); // the echo of the landing
    slider.setValue(75); // the house pushes back to a level the finger never sent
    expect(slider.root.getAttribute('aria-valuenow')).toBe('75');

    vi.advanceTimersByTime(1200);
    slider.setValue(60); // the window has passed: the house's word is the word
    expect(slider.root.getAttribute('aria-valuenow')).toBe('60');
  });

  it('writes nothing when the value has not moved', () => {
    /* The dock's volume and the music face's track are set from every state
     * batch; under the saver that was a style and an aria write per batch
     * into a canvas nobody could see. */
    const slider = mount({ value: 40 });
    const fill = slider.root.querySelector('.hd-slider__fill');
    let styleWrites = 0;
    Object.defineProperty(fill.style, 'width', {
      configurable: true,
      get: () => '40%',
      set: () => { styleWrites += 1; },
    });
    const setAttribute = vi.spyOn(slider.root, 'setAttribute');
    slider.setValue(40);
    slider.setValue('40');
    expect(styleWrites).toBe(0);
    expect(setAttribute).not.toHaveBeenCalled();
    slider.setValue(41);
    expect(styleWrites).toBe(1);
    expect(setAttribute).toHaveBeenCalledWith('aria-valuenow', '41');
  });

  it('a cancelled gesture holds nothing — nothing was sent', () => {
    vi.useFakeTimers();
    const slider = mount({ value: 10 });
    drag(slider, 160);
    slider.root.dispatchEvent(
      new PointerEvent('pointerdown', { clientX: 100, bubbles: true, pointerId: 1 }),
    );
    slider.root.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true, pointerId: 1 }));
    slider.setValue(20);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('20');
  });
});

describe('values that are not values', () => {
  it('ignores null rather than treating it as zero', () => {
    // `Number(null)` is 0, not NaN, so a finite check alone lets it through.
    // Home Assistant returns null attributes routinely — a light that is off
    // has `brightness: null` — and the visible result is a dimmer dropping to
    // zero on a state update.
    const slider = createSlider({ value: 60 });
    slider.setValue(null);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('60');
  });

  it('ignores undefined and an empty string too', () => {
    const slider = createSlider({ value: 60 });
    slider.setValue(undefined);
    slider.setValue('');
    expect(slider.root.getAttribute('aria-valuenow')).toBe('60');
  });

  it('still accepts a real zero', () => {
    const slider = createSlider({ value: 60 });
    slider.setValue(0);
    expect(slider.root.getAttribute('aria-valuenow')).toBe('0');
  });
});
