/**
 * The ring.
 *
 * Almost all of this is the angle maths, which is the part that is easy to get
 * subtly wrong — mirrored, or rotated a quarter turn — and which nothing else
 * would catch, because a mirrored dial still moves when you drag it.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { angleToFraction, createRing } from './ring.js';

describe('where a point sits on the dial', () => {
  it('starts at the lower left and runs clockwise', () => {
    // 225° from twelve o'clock — down and to the left — is zero.
    expect(angleToFraction(-1, 1)).toBeCloseTo(0, 5);
    // Twelve o'clock is halfway round a 270° sweep that began at 225°.
    expect(angleToFraction(0, -1)).toBeCloseTo(0.5, 5);
    // Down and to the right is the far end.
    expect(angleToFraction(1, 1)).toBeCloseTo(1, 5);
  });

  it('is symmetric about twelve o’clock', () => {
    // A 270-degree sweep with a 90-degree gap at the bottom puts nine o'clock
    // a sixth of the way round and three o'clock five sixths — equidistant
    // from the top. A dial that is not symmetric here is rotated.
    expect(angleToFraction(-1, 0)).toBeCloseTo(1 / 6, 5);
    expect(angleToFraction(1, 0)).toBeCloseTo(5 / 6, 5);
  });

  it('reports nothing in the gap at the bottom', () => {
    // A dial that wraps here jumps from full to off under a thumb moving
    // smoothly, which is how a room goes dark by accident.
    expect(angleToFraction(0, 1)).toBeNull();
    expect(angleToFraction(-0.2, 1)).toBeNull();
    expect(angleToFraction(0.2, 1)).toBeNull();
  });

  it('is not mirrored', () => {
    // The specific bug this exists for: a dial where dragging right lowers the
    // value. Left of centre must be less than right of centre.
    expect(angleToFraction(-1, 0)).toBeLessThan(angleToFraction(1, 0));
  });
});

describe('the control', () => {
  function ring(options = {}) {
    const control = createRing({ value: 40, ...options });
    document.body.append(control.root);
    // jsdom gives every element a zero-sized box, so the centre has to be
    // stubbed for pointer maths to mean anything.
    control.root.getBoundingClientRect = () => ({
      left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
    });
    control.root.setPointerCapture = () => {};
    control.root.releasePointerCapture = () => {};
    return control;
  }

  function drag(root, x, y, type = 'pointerdown') {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clientX', { value: x });
    Object.defineProperty(event, 'clientY', { value: y });
    Object.defineProperty(event, 'pointerId', { value: 1 });
    root.dispatchEvent(event);
    return event;
  }

  it('shows the value it was given', () => {
    const control = ring({ value: 40 });
    expect(control.root.querySelector('.hd-ring__value').textContent).toBe('40%');
    expect(control.root.getAttribute('aria-valuenow')).toBe('40');
  });

  it('sets the value from where the finger landed', () => {
    const onCommit = vi.fn();
    const control = ring({ onCommit });
    // Straight up from the centre of a 200x200 box is the halfway point.
    drag(control.root, 100, 10);
    expect(control.value).toBeCloseTo(50, 0);
  });

  it('ignores a touch in the dead zone rather than snapping', () => {
    const control = ring({ value: 40 });
    drag(control.root, 100, 190);
    expect(control.value).toBe(40);
  });

  it('never fights a finger that is already down', () => {
    const control = ring({ value: 40 });
    drag(control.root, 100, 10);
    // A state update arriving mid-drag must not yank the dial back.
    control.setValue(5);
    expect(control.value).toBeGreaterThan(40);
  });

  it('accepts a state update once the finger is up', () => {
    const control = ring({ value: 40 });
    drag(control.root, 100, 10);
    drag(control.root, 100, 10, 'pointerup');
    control.setValue(12);
    expect(control.value).toBe(12);
  });

  it('keeps its last good value when told something that is not a number', () => {
    // A light that is off has no brightness, and clamping null gives NaN —
    // which paints a NaN-wide arc and announces "NaN" to a screen reader.
    const control = ring({ value: 40 });
    control.setValue(null);
    control.setValue(undefined);
    expect(control.value).toBe(40);
  });

  it('is operable from a keyboard', () => {
    const onCommit = vi.fn();
    const control = ring({ value: 40, onCommit });
    control.root.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }),
    );
    expect(control.value).toBe(41);
    control.root.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowLeft', shiftKey: true, bubbles: true }),
    );
    expect(control.value).toBe(31);
    expect(onCommit).toHaveBeenCalledTimes(2);
  });

  it('announces itself as a slider with a range', () => {
    const control = ring({ value: 40, label: 'Kitchen lights level' });
    expect(control.root.getAttribute('role')).toBe('slider');
    expect(control.root.getAttribute('aria-label')).toBe('Kitchen lights level');
    expect(control.root.getAttribute('aria-valuemin')).toBe('0');
    expect(control.root.getAttribute('aria-valuemax')).toBe('100');
  });

  it('formats with whatever the caller asked for', () => {
    const control = ring({ value: 68, min: 50, max: 90, format: (v) => `${Math.round(v)}°` });
    expect(control.root.querySelector('.hd-ring__value').textContent).toBe('68°');
  });
});

describe('a host without pointer capture', () => {
  it('still sets the value from the touch', () => {
    // The helper above stubs `setPointerCapture` in, which is exactly why this
    // never showed up here: the unguarded call threw in the detail-screen
    // tests, which build a ring without the stub, and the throw landed outside
    // any assertion. The drag was armed and the first touch set nothing.
    const onCommit = vi.fn();
    const control = createRing({ value: 0, onCommit });
    control.root.getBoundingClientRect = () => ({
      left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
    });
    expect(control.root.setPointerCapture).toBeUndefined();

    const event = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clientX', { value: 100 });
    Object.defineProperty(event, 'clientY', { value: 10 });
    Object.defineProperty(event, 'pointerId', { value: 1 });
    control.root.dispatchEvent(event);

    expect(control.value).toBeCloseTo(50, 0);
  });
});

describe('a dial that only sends on release', () => {
  /**
   * The kitchen blinds, reported as "the slider doesn't work... up down works but
   * not like a global % across them all".
   *
   * `stream: false` exists because streaming positions to a motor cancels the
   * travel already under way. It was implemented by skipping `commit` for the
   * whole drag — and then release called `commit.flush()`, which only emits a
   * value the rate limiter is *holding*. Nothing had been handed to it, so the
   * flush emitted nothing and the gesture sent no command at all. The dial moved,
   * painted, and did nothing.
   *
   * `dragcontrol.js` had already hit this and fixed it; its comment describes the
   * bug exactly. The ring never got the same fix, so the group sheet's master dial
   * was the one cover control on the panel that was inert.
   */
  // jsdom has no PointerEvent, and the ring reads only clientX/clientY/pointerId
  // — so a MouseEvent with those defined is the same thing as far as it can tell.
  const at = (root, type, { clientX, clientY }) => {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clientX', { value: clientX });
    Object.defineProperty(event, 'clientY', { value: clientY });
    Object.defineProperty(event, 'pointerId', { value: 1 });
    root.dispatchEvent(event);
  };

  const drag = (root, points) => {
    at(root, 'pointerdown', points[0]);
    for (const point of points.slice(1)) at(root, 'pointermove', point);
    at(root, 'pointerup', points.at(-1));
  };

  /** A dial with a real box, since the angle is computed from the centre. */
  const mount = (options) => {
    const control = createRing({ value: 0, label: 'Blinds level', ...options });
    document.body.append(control.root);
    vi.spyOn(control.root, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, right: 200, bottom: 200,
      width: 200, height: 200, toJSON: () => ({}),
    });
    return control;
  };

  it('sends exactly one command when the finger lifts', () => {
    const onCommit = vi.fn();
    const control = mount({ stream: false, onCommit });

    // Straight up from the centre is the top of the dial.
    drag(control.root, [{ clientX: 100, clientY: 40 }, { clientX: 160, clientY: 100 }]);

    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onCommit.mock.calls[0][0]).toBeGreaterThan(0);
  });

  it('sends nothing while the finger is still down', () => {
    // The reason `stream: false` exists: a motor given three positions in a
    // second cancels its own travel twice and takes seconds to answer.
    const onCommit = vi.fn();
    const control = mount({ stream: false, onCommit });

    at(control.root, 'pointerdown', { clientX: 100, clientY: 40 });
    at(control.root, 'pointermove', { clientX: 160, clientY: 100 });
    expect(onCommit).not.toHaveBeenCalled();

    at(control.root, 'pointerup', { clientX: 160, clientY: 100 });
    expect(onCommit).toHaveBeenCalledTimes(1);
  });

  it('still follows the finger, so it does not look inert either', () => {
    const onInput = vi.fn();
    const control = mount({ stream: false, onCommit: vi.fn(), onInput });
    drag(control.root, [{ clientX: 100, clientY: 40 }, { clientX: 160, clientY: 100 }]);
    expect(onInput.mock.calls.length).toBeGreaterThan(1);
  });

  it('does not send the final position twice when it streams', () => {
    // The guard the original comment was protecting, which is still right for a
    // dimmer: the last move already went out, and release must not repeat it.
    const onCommit = vi.fn();
    const control = mount({ stream: true, onCommit });
    drag(control.root, [{ clientX: 100, clientY: 40 }]);
    expect(onCommit).toHaveBeenCalledTimes(1);
  });
});

describe('holds the released value through the echo window', () => {
  /**
   * The "jumps around": after a drag lifts, Home Assistant echoes the light's
   * own command back — sometimes carrying the pre-command brightness before the
   * new one settles — and a state update landing in that gap snapped the handle
   * back off where the finger left it. The released value now stands for a
   * moment, the same hold the tile uses (widgets/light.js).
   */
  function mount(options = {}) {
    const control = createRing({ value: 40, ...options });
    document.body.append(control.root);
    control.root.getBoundingClientRect = () => ({
      left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
    });
    control.root.setPointerCapture = () => {};
    control.root.releasePointerCapture = () => {};
    return control;
  }
  const at = (root, type, x, y) => {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clientX', { value: x });
    Object.defineProperty(event, 'clientY', { value: y });
    Object.defineProperty(event, 'pointerId', { value: 1 });
    root.dispatchEvent(event);
  };

  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('ignores an incoming value for a moment after a drag, then accepts again', () => {
    const control = mount();
    // A real drag — down at the top, travel to the right, lift. The travel is
    // what arms the hold.
    at(control.root, 'pointerdown', 100, 10);
    at(control.root, 'pointermove', 190, 100);
    at(control.root, 'pointerup', 190, 100);
    const released = control.value;
    expect(released).toBeGreaterThan(50);

    // The light's own stale echo lands inside the window: the handle must not
    // move off where the finger left it.
    control.setValue(5);
    expect(control.value).toBe(released);

    // Once the window passes (1200ms), authoritative state takes over again.
    vi.advanceTimersByTime(1300);
    control.setValue(5);
    expect(control.value).toBe(5);
  });

  it('does not arm the hold for a tap on the rim — a state update still lands', () => {
    const control = mount();
    // Down and up at the same point, no travel: this is a tap, not a drag.
    at(control.root, 'pointerdown', 100, 10);
    at(control.root, 'pointerup', 100, 10);
    control.setValue(12);
    expect(control.value).toBe(12);
  });
});

describe('the dial does not swallow a vertical pan (RUNTIME-FIX #1)', () => {
  /**
   * "the big % wheel takes up all the space and you cant scroll past it." The
   * dial used to preventDefault + capture + set the value on the first touch,
   * so any swipe that began on it was eaten. Now a press on the rim is
   * provisional: it previews but sends nothing and stops nothing until the
   * finger has travelled the tiles' 8px, at which point a rotational drag
   * engages and a vertical pan the browser has already claimed cancels.
   */
  function mount(options = {}) {
    const control = createRing({ value: 40, ...options });
    document.body.append(control.root);
    control.root.getBoundingClientRect = () => ({
      left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
    });
    return control;
  }
  const fire = (root, type, x, y) => {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'clientX', { value: x });
    Object.defineProperty(event, 'clientY', { value: y });
    Object.defineProperty(event, 'pointerId', { value: 1 });
    root.dispatchEvent(event);
    return event;
  };

  it('does not preventDefault or capture on the press itself', () => {
    const control = mount();
    const capture = vi.fn();
    control.root.setPointerCapture = capture;
    // Straight up from centre is on the band.
    const down = fire(control.root, 'pointerdown', 100, 10);
    expect(down.defaultPrevented).toBe(false);
    expect(capture).not.toHaveBeenCalled();
  });

  it('a press in the centre is not a dial grab — it leaves the value alone', () => {
    // The centre holds the readout and the on/off tap; a swipe that starts
    // there must be free to scroll, so the dial never engages from it.
    const onCommit = vi.fn();
    const control = mount({ onCommit });
    const down = fire(control.root, 'pointerdown', 100, 100);
    fire(control.root, 'pointermove', 100, 40);
    fire(control.root, 'pointerup', 100, 40);
    expect(control.value).toBe(40);
    expect(onCommit).not.toHaveBeenCalled();
    expect(down.defaultPrevented).toBe(false);
  });

  it('a vertical pan the browser claims sends nothing and rolls the preview back', () => {
    const onCommit = vi.fn();
    const control = mount({ onCommit });
    fire(control.root, 'pointerdown', 100, 10); // on the band, previews ~50
    expect(control.value).toBeCloseTo(50, 0);
    // The browser recognises the vertical pan and cancels the pointer before
    // the 8px dial-intent is reached.
    fire(control.root, 'pointercancel', 100, 16);
    expect(onCommit).not.toHaveBeenCalled();
    // Back to where the finger arrived, not left where it passed through.
    expect(control.value).toBe(40);
  });

  it('a rotational drag past the slop engages, captures, stops the page and dims', () => {
    const onCommit = vi.fn();
    const control = mount({ onCommit });
    const capture = vi.fn();
    control.root.setPointerCapture = capture;
    control.root.releasePointerCapture = () => {};

    fire(control.root, 'pointerdown', 100, 10);
    // A move dominated by horizontal travel — a dial rotation, not a scroll.
    const move = fire(control.root, 'pointermove', 150, 12);
    expect(capture).toHaveBeenCalledWith(1);
    // Once engaged the page is stopped so the rotation does not also scroll.
    expect(move.defaultPrevented).toBe(true);
    fire(control.root, 'pointerup', 150, 12);
    expect(onCommit).toHaveBeenCalled();
    // The value moved off 40 toward where the finger went.
    expect(control.value).not.toBe(40);
  });

  it('a sub-slop wobble that lifts is a tap, and still sets the value', () => {
    // Tap-to-set survived the change; it just moved from press to release, so a
    // scroll-start no longer sets brightness.
    const onCommit = vi.fn();
    const control = mount({ onCommit });
    fire(control.root, 'pointerdown', 100, 10);
    fire(control.root, 'pointermove', 102, 11); // under 8px
    fire(control.root, 'pointerup', 102, 11);
    expect(control.value).toBeCloseTo(50, 0);
    expect(onCommit).toHaveBeenCalledTimes(1);
  });
});

describe('a state update that travels (#113)', () => {
  /** Drive rAF by hand so the tween is deterministic — the tween.test driver. */
  function installFrames() {
    let frames = [];
    let now = 0;
    vi.stubGlobal('requestAnimationFrame', (fn) => {
      frames.push(fn);
      return frames.length;
    });
    vi.stubGlobal('cancelAnimationFrame', (id) => {
      frames[id - 1] = null;
    });
    vi.stubGlobal('performance', { now: () => now });
    return {
      advance(ms) {
        now += ms;
        const pending = frames.slice();
        frames = [];
        for (const fn of pending) fn?.(now);
      },
      get pending() {
        return frames.filter(Boolean).length;
      },
    };
  }

  function mountRing(options = {}) {
    const control = createRing({ value: 20, ...options });
    document.body.append(control.root);
    control.root.getBoundingClientRect = () => ({
      left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
    });
    control.root.setPointerCapture = () => {};
    control.root.releasePointerCapture = () => {};
    return control;
  }

  const fractionOf = (control) =>
    Number(control.root.style.getPropertyValue('--ring-fraction'));
  const readoutOf = (control) =>
    control.root.querySelector('.hd-ring__value').textContent;

  afterEach(() => {
    vi.unstubAllGlobals();
    delete document.documentElement.dataset.tier;
  });

  it('moves the arc and the readout together, and announces only the answer', () => {
    document.documentElement.dataset.tier = 'high';
    const clock = installFrames();
    const control = mountRing();

    control.setValue(60);
    // A screen reader gets the destination at once; only the pixels travel.
    expect(control.root.getAttribute('aria-valuenow')).toBe('60');

    clock.advance(0);
    clock.advance(120);
    const midFraction = fractionOf(control);
    expect(midFraction).toBeGreaterThan(0.2);
    expect(midFraction).toBeLessThan(0.6);
    // The arc *is* the number: they never disagree mid-flight.
    expect(parseInt(readoutOf(control), 10)).toBe(Math.round(midFraction * 100));

    clock.advance(600);
    expect(fractionOf(control)).toBe(0.6);
    expect(readoutOf(control)).toBe('60%');
  });

  it('snaps on the low tier — instant state, as promised', () => {
    // Adversarial pin: route the low tier through the travelling path and
    // this fails on the pending-frames assertion.
    document.documentElement.dataset.tier = 'low';
    const clock = installFrames();
    const control = mountRing();

    control.setValue(60);
    expect(readoutOf(control)).toBe('60%');
    expect(fractionOf(control)).toBe(0.6);
    expect(clock.pending).toBe(0);
  });

  it('a finger down stops a glide mid-flight', () => {
    document.documentElement.dataset.tier = 'high';
    const clock = installFrames();
    const control = mountRing();

    control.setValue(90);
    clock.advance(0);
    clock.advance(60);
    expect(clock.pending).toBe(1);

    // Touch the dead zone: the value must not change, but the glide must die
    // — a tween still running under a finger fights every move of the drag.
    const press = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
    Object.defineProperty(press, 'clientX', { value: 100 });
    Object.defineProperty(press, 'clientY', { value: 190 });
    Object.defineProperty(press, 'pointerId', { value: 1 });
    control.root.dispatchEvent(press);
    expect(clock.pending).toBe(0);
  });
});
