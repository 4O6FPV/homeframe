/**
 * The ring — one big level you set by dragging around it.
 *
 * Every detail screen leads with the same control: a thick circular track with
 * the value in the middle. It is the right shape for a wall panel for a reason
 * a straight slider is not — a circle has no ends to miss. Reaching for a 60px
 * horizontal track from an arm's length away means landing near it and
 * correcting; reaching for a 400px ring means landing *on* it, because the
 * target is the whole rim.
 *
 * Two behaviours make it feel like a physical dial rather than a graphic:
 *
 * **It follows the angle, not the delta.** Wherever your finger is relative to
 * the centre *is* the value. Dragging in from outside the ring still works,
 * which matters because fingers arrive from outside.
 *
 * **It refuses to wrap.** A dial that crosses its own 0/100 boundary jumps from
 * full to off under a thumb travelling smoothly. So the track has a gap at the
 * bottom — a 270-degree sweep — and movement across the gap is ignored rather
 * than snapped to whichever end is nearer.
 */

import { el } from '../core/dom.js';
import { DRAG_THRESHOLD_PX } from '../core/dragcontrol.js';
import { rateLimited } from '../core/rate.js';
import { cancelTween, tweenNumber } from '../core/tween.js';

/** Degrees of travel. The remaining 90 sit at the bottom as the dead zone. */
const SWEEP = 270;

/* Where on the dial a press has to land to grab it, as a fraction of the
 * radius. The centre holds the readout and the on/off tap; a press there is not
 * a dial grab, and excluding it is what lets a swipe through the middle scroll
 * the detail body (RUNTIME-FIX #1) instead of dimming the room. The outer bound
 * lets a finger that lands a thumb's width past the rim still count — fingers
 * arrive from outside — without treating a press on the header above the dial
 * as one. Moves are not radius-checked: once a drag is under way it follows the
 * angle at any distance (see `fromEvent`). */
const BAND_INNER = 0.4;
const BAND_OUTER = 1.15;
/* Clockwise from twelve o'clock. 225 is the lower left; sweeping 270 from there
 * ends at 135, the lower right — so the 90-degree gap is centred on six. */
const START = 225;

const COMMIT_INTERVAL_MS = 120;

/* After a drag lifts, the value the finger left stands for this long even
 * against an incoming state update. Home Assistant echoes a light's own command
 * back as a batch or two — sometimes carrying the pre-command brightness before
 * the new one settles — and without the hold the handle snapped off where the
 * finger left it and back, the "jumps around" report. The tile holds its dimmed
 * value the same way and for the same span (widgets/light.js). */
const HOLD_AFTER_DRAG_MS = 1200;

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/**
 * Where a point sits on the dial, or null if it is in the dead zone.
 *
 * Exported because the angle maths is the part that is easy to get subtly
 * wrong — mirrored, or rotated a quarter turn — and it is far cheaper to test
 * directly than through a synthesised drag.
 */
export function angleToFraction(dx, dy) {
  // Screen coordinates put +y downwards, so this is atan2(x, -y) to measure
  // clockwise from 12 o'clock rather than anticlockwise from 3.
  let degrees = (Math.atan2(dx, -dy) * 180) / Math.PI;
  if (degrees < 0) degrees += 360;

  const travelled = (degrees - START + 360) % 360;
  if (travelled > SWEEP) return null;
  return travelled / SWEEP;
}

export function createRing({
  value = 0,
  min = 0,
  max = 100,
  hue = 'var(--hd-accent)',
  label = 'Level',
  format = (v) => `${Math.round(v)}%`,
  caption = '',
  onCommit,
  onInput,
  // Send while dragging, or only when the finger lifts. False for anything
  // mechanical: a blind's position command interrupts the travel in progress
  // and takes seconds to return, so a stream of them is a stream of cancelled
  // journeys. See `core/dragcontrol.js` for the full account.
  stream = true,
} = {}) {
  const track = el('div', { class: 'hd-ring__track' });
  const hole = el('div', { class: 'hd-ring__hole' });
  const readout = el('div', { class: 'hd-ring__value' });
  const sub = el('div', { class: 'hd-ring__caption', text: caption });

  const root = el('div', {
    class: 'hd-ring',
    attrs: {
      role: 'slider',
      tabindex: '0',
      'aria-label': label,
      'aria-valuemin': String(min),
      'aria-valuemax': String(max),
    },
    children: [track, hole, el('div', { class: 'hd-ring__centre', children: [readout, sub] })],
  });
  root.style.setProperty('--ring-hue', hue);

  let current = clamp(Number(value) || 0, min, max);
  let dragging = false;
  // A press on the rim is provisional until the finger has travelled the tiles'
  // own 8px slop: below that it could still be the start of a vertical scroll,
  // and `touch-action: pan-y` needs the browser free to claim it. `engaged` is
  // the moment it becomes a dial move — the point at which the pointer is
  // captured, the page is stopped, and commits begin (RUNTIME-FIX #1).
  let engaged = false;
  let startX = 0;
  let startY = 0;
  // The value the finger arrived on, so a press the browser then claims for a
  // scroll can be rolled back rather than left where the finger only passed.
  let startValue = current;
  // A gesture that actually travelled arms the post-release hold; a tap on the
  // rim does not, so authoritative state still lands the instant a tap lifts.
  let moved = false;
  let holdTimer = null;

  const commit = rateLimited((next) => onCommit?.(next), COMMIT_INTERVAL_MS);

  function paint(next) {
    const fraction = (next - min) / (max - min || 1);
    root.style.setProperty('--ring-fraction', String(fraction));
    root.setAttribute('aria-valuenow', String(Math.round(next)));
    readout.textContent = format(next);
  }

  /**
   * The same paint, but travelled: arc and readout move *together* from where
   * they are to where the state says. Only for updates that arrive from
   * outside — under a finger the dial must track exactly (`paint`), and
   * `tweenNumber` itself declines on the low tier, under reduced motion, and
   * for arrivals, in which case its settling call is a single plain paint.
   * The group tile's percentage already travels (entity-group.js); a state
   * change reaching the board and the detail screen at once should move both
   * the same way.
   */
  function glide(next) {
    tweenNumber(readout, next, {
      format,
      range: max - min || 100,
      onFrame: (inFlight) => {
        const fraction = (inFlight - min) / (max - min || 1);
        root.style.setProperty('--ring-fraction', String(fraction));
      },
    });
    // Announced once, at the destination: a screen reader wants the answer,
    // not the journey.
    root.setAttribute('aria-valuenow', String(Math.round(next)));
  }

  function fromEvent(event) {
    const box = root.getBoundingClientRect();
    const fraction = angleToFraction(
      event.clientX - (box.left + box.width / 2),
      event.clientY - (box.top + box.height / 2),
    );
    if (fraction === null) return null;
    return min + fraction * (max - min);
  }

  /**
   * Whether a press landed on the rim rather than in the centre or off the dial.
   *
   * Reuses the same centre-offset the angle maths does, but tests the *radius*:
   * a dial grab starts on the band, and only there does the gesture engage
   * (RUNTIME-FIX #1). The dead zone at six o'clock is left to `apply`, which
   * returns null for it — a press there is on the band but sets nothing.
   */
  function onBand(event) {
    const box = root.getBoundingClientRect();
    const dx = event.clientX - (box.left + box.width / 2);
    const dy = event.clientY - (box.top + box.height / 2);
    const radius = Math.min(box.width, box.height) / 2 || 1;
    const distance = Math.hypot(dx, dy);
    return distance >= radius * BAND_INNER && distance <= radius * BAND_OUTER;
  }

  function apply(event) {
    const next = fromEvent(event);
    // Null is the dead zone at the bottom. Ignored rather than clamped: a dial
    // that snaps to 0 or 100 when a finger crosses the gap turns a small
    // overshoot into the lights going out.
    if (next === null) return;
    current = clamp(next, min, max);
    paint(current);
    onInput?.(current);
    // Stream only once the gesture is a recognised dial move. A bare touch, or a
    // scroll-start the browser is about to claim, previews the value but must
    // not fire a command — that stream-on-touch is exactly how "scrolling dims
    // the room" happened (RUNTIME-FIX #1). A non-streaming dial never sends
    // here at all; its one command goes on release.
    if (stream && engaged) commit(current);
  }

  root.addEventListener('pointerdown', (event) => {
    // Only the rim engages, and only provisionally. A press in the centre (the
    // readout and the on/off tap) or off the dial falls through untouched, so a
    // swipe through the middle scrolls the detail body rather than being eaten.
    if (!onBand(event)) return;
    // Deliberately no preventDefault or capture yet: until the finger has
    // travelled the 8px slop this could be the start of a vertical scroll, and
    // the browser needs to stay free to claim it (`touch-action: pan-y`).
    event.stopPropagation();
    dragging = true;
    engaged = false;
    moved = false;
    startX = event.clientX;
    startY = event.clientY;
    startValue = current;
    // A fresh touch supersedes any hold the previous release armed.
    if (holdTimer) {
      clearTimeout(holdTimer);
      holdTimer = null;
    }
    // A state update may still be gliding in; the finger outranks it, and a
    // tween left running would fight every move of the drag.
    cancelTween(readout);
    // Preview the value the finger is over, but hold the command — `apply`
    // does not commit until `engaged`.
    apply(event);
  });
  root.addEventListener('pointermove', (event) => {
    if (!dragging) return;
    if (!engaged) {
      const dx = event.clientX - startX;
      const dy = event.clientY - startY;
      if (Math.abs(dx) < DRAG_THRESHOLD_PX && Math.abs(dy) < DRAG_THRESHOLD_PX) {
        // Still under the slop: keep previewing, but leave the gesture open to
        // becoming a scroll instead of a dial move.
        apply(event);
        return;
      }
      // Past the slop and still ours — a vertical pan would already have been
      // claimed by the browser and cancelled. This is a dial move: take the
      // pointer and stop the page, the same 8px boundary the tiles use.
      engaged = true;
      // Optional, like every other capture call in the runtime — a host without
      // pointer capture still drags, it just does not get the events after the
      // finger leaves the element.
      root.setPointerCapture?.(event.pointerId);
    }
    moved = true;
    event.preventDefault();
    apply(event);
  });
  /**
   * @param {PointerEvent} event
   * @param {boolean} cancelled true for pointercancel — the browser took the
   *   gesture for a scroll, so send nothing and undo the preview.
   */
  const release = (event, cancelled) => {
    if (!dragging) return;
    dragging = false;
    if (engaged) {
      try {
        root.releasePointerCapture?.(event.pointerId);
      } catch {
        // Capture is already gone — nothing to release, and nothing to report.
      }
      // Belt-and-braces to the caller's own change guard: the value the finger
      // left holds against the light's own in-flight echo, so a stale batch
      // cannot snap the handle back before the real one settles.
      if (moved) {
        if (holdTimer) clearTimeout(holdTimer);
        holdTimer = setTimeout(() => {
          holdTimer = null;
        }, HOLD_AFTER_DRAG_MS);
      }
      if (stream) {
        // `flush` sends the pending value if the rate limiter is holding one,
        // and does nothing if the last move already went out. Calling
        // `onCommit` again here would send the final position twice.
        commit.flush();
      } else {
        // A non-streaming dial never handed the limiter anything — `apply`
        // skips `commit` for the whole drag — so `flush` does nothing at all.
        // Which is what happened: dragging the master dial on the kitchen
        // blinds moved the dial, painted the value, and sent no command.
        // Reported as "the slider doesn't work", and it did not. Release is
        // the only send for these, so it is unconditional here.
        onCommit?.(current);
      }
    } else if (cancelled) {
      // The browser claimed the press for a scroll. Roll the readout back off
      // the value the finger only passed through, and send nothing.
      current = startValue;
      paint(current);
    } else {
      // A tap on the rim (engaged never, cancelled never): set the value where
      // the finger lifted. This is the tap-to-set the dial has always offered,
      // moved off `pointerdown` so a scroll-start no longer sets brightness. No
      // hold armed — a tap is not a drag — so authoritative state lands at once.
      apply(event);
      if (stream) commit(current);
      else onCommit?.(current);
    }
    engaged = false;
  };
  root.addEventListener('pointerup', (event) => release(event, false));
  root.addEventListener('pointercancel', (event) => release(event, true));

  root.addEventListener('keydown', (event) => {
    const step = event.shiftKey ? 10 : 1;
    if (event.key === 'ArrowRight' || event.key === 'ArrowUp') current = clamp(current + step, min, max);
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') current = clamp(current - step, min, max);
    else if (event.key === 'Home') current = min;
    else if (event.key === 'End') current = max;
    else return;
    event.preventDefault();
    paint(current);
    onCommit?.(current);
  });

  paint(current);

  return {
    root,
    /** Update from authoritative state, never while a finger is down. */
    setValue(next) {
      if (dragging) return;
      // The just-released value stands through the echo window (HOLD_AFTER_DRAG_MS).
      if (holdTimer) return;
      // `Number(null)` is 0, not NaN, so a finite check alone lets a null
      // through and silently sets the dial to zero. Home Assistant returns
      // null attributes routinely — a light that is off has `brightness: null`
      // — and the visible result is a room going dark on a state update.
      if (next === null || next === undefined || next === '') return;
      const parsed = Number(next);
      if (!Number.isFinite(parsed)) return;
      current = clamp(parsed, min, max);
      glide(current);
    },
    setCaption(text) {
      sub.textContent = text ?? '';
    },
    get value() {
      return current;
    },
  };
}
