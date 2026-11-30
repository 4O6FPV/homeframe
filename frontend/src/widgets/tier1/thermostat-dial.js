/**
 * The thermostat dial's instruments — the setpoint step, hold-to-repeat, the
 * ring drag and the gauge arc. Split out of `widgets/tier1.js`; the widget
 * that assembles them is `thermostat.js`.
 */

import { el } from '../../core/dom.js';
import { angleToFraction } from '../../detail/ring.js';
import { iconButtonChildren } from '../../parts/icon-button.js';

/**
 * The setpoint step for a climate entity.
 *
 * The entity's own `target_temp_step` always wins. Absent one, the default
 * has to know the unit: half a degree is a real increment in Celsius and a
 * homeopathic one in Fahrenheit — "three degrees warmer" at the bedside cost
 * six taps because a °F thermostat inherited the °C default of 0.5. A climate
 * entity never names its unit, but its own scale does: Home Assistant reports
 * `min_temp`/`max_temp` in the house's unit, and no Celsius climate range
 * reaches past 50.
 */
export function climateStep(attributes = {}) {
  const declared = Number(attributes?.target_temp_step);
  if (Number.isFinite(declared) && declared > 0) return declared;
  const scale = Number(
    attributes?.max_temp ?? attributes?.temperature ?? attributes?.current_temperature,
  );
  return Number.isFinite(scale) && scale > 50 ? 1 : 0.5;
}

/* Hold-to-repeat timing, from the artifact's §05 demo: a beat before the
 * repeat starts, so a tap stays a tap, then about three steps a second — fast
 * enough that "three degrees warmer" is one gesture, slow enough to release
 * on the number you meant. The repeat is unconditional: prefers-reduced-motion
 * governs *animation*, not how many times a held button fires. */
export const REPEAT_DELAY_MS = 400;
export const REPEAT_INTERVAL_MS = 320;

/**
 * An icon button that steps while held.
 *
 * Pointer events, not click: press steps once, holding past the delay repeats,
 * and *release* is what commits — so a six-degree hold accumulates locally and
 * sends one service call. Leaving and cancellation settle the same way a
 * release does: the dial already showed the accumulated number, and a finger
 * sliding off must not abandon what the readout promised.
 */
export function repeatButton(label, path, { onStep, onCommit }) {
  const button = el('button', {
    class: ['hd-iconbtn'],
    attrs: { type: 'button', 'aria-label': label, title: label },
    children: iconButtonChildren(label, path),
  });

  let delayTimer = null;
  let repeatTimer = null;
  let engaged = false;

  const settle = () => {
    if (!engaged) return;
    engaged = false;
    clearTimeout(delayTimer);
    clearInterval(repeatTimer);
    delayTimer = null;
    repeatTimer = null;
    onCommit();
  };

  button.addEventListener('pointerdown', (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    // The tile underneath has tap/hold/drag gestures of its own; a press that
    // began on the button belongs to the button.
    event.stopPropagation();
    event.preventDefault();
    engaged = true;
    onStep();
    delayTimer = setTimeout(() => {
      repeatTimer = setInterval(onStep, REPEAT_INTERVAL_MS);
    }, REPEAT_DELAY_MS);
  });
  for (const type of ['pointerup', 'pointerleave', 'pointercancel']) {
    button.addEventListener(type, settle);
  }
  button.addEventListener('click', (event) => {
    event.stopPropagation();
    // Keyboard activation (Enter/Space) arrives as a click with no pointer
    // gesture before it — `detail` is 0. A pointer's trailing click is not
    // re-handled; the pointer path above already stepped and committed.
    if (event.detail === 0) {
      onStep();
      onCommit();
    }
  });
  return button;
}

/**
 * Drag-the-ring for the thermostat face.
 *
 * The dial's arc was decorative; the D grammar makes it the instrument's own
 * control ("ring sets the target, −/+ step"). The angle→fraction mapping is
 * the detail ring's (270° sweep, dead zone at six o'clock, never wraps); the
 * engagement rules are too — nothing happens until the press starts on the
 * band and travels 8px, so a tap is still a tap and a hold still opens the
 * modes. Preview is local (the readout and the arc follow the finger);
 * release commits exactly one `set_temperature`, like a −/+ hold does.
 */
export function attachRingDrag(readout, { band, preview, commit }) {
  const DRAG_PX = 8;
  let session = null;

  const fractionAt = (event) => {
    const rect = readout.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    const dx = event.clientX - cx;
    const dy = event.clientY - cy;
    const radius = Math.hypot(dx, dy) / (Math.min(rect.width, rect.height) / 2);
    return { fraction: angleToFraction(dx, dy), radius };
  };

  readout.addEventListener('pointerdown', (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    const { radius } = fractionAt(event);
    if (radius < band[0] || radius > band[1]) return;
    session = { id: event.pointerId, x: event.clientX, y: event.clientY, engaged: false };
  });
  readout.addEventListener('pointermove', (event) => {
    if (!session || event.pointerId !== session.id) return;
    if (!session.engaged) {
      if (Math.hypot(event.clientX - session.x, event.clientY - session.y) < DRAG_PX) return;
      session.engaged = true;
      readout.setPointerCapture?.(event.pointerId);
    }
    event.preventDefault();
    event.stopPropagation();
    const { fraction } = fractionAt(event);
    if (fraction !== null) preview(fraction);
  });
  const settle = (event) => {
    if (!session || event.pointerId !== session.id) return;
    const was = session.engaged;
    session = null;
    if (was) {
      event.stopPropagation();
      commit();
    }
  };
  readout.addEventListener('pointerup', settle);
  readout.addEventListener('pointercancel', settle);
}

/**
 * A 270-degree gauge arc. SVG rather than a conic-gradient because the stroke
 * has round caps and a track behind it, which a gradient cannot express, and
 * because `stroke-dashoffset` animates on the compositor rather than forcing a
 * repaint every state change — on a Pi that difference is frames.
 */
export function buildArc() {
  const NS = 'http://www.w3.org/2000/svg';
  const RADIUS = 42;
  // 270 of 360 degrees, leaving the gap at the bottom where the readout sits.
  const LENGTH = 2 * Math.PI * RADIUS * 0.75;

  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 100 100');
  svg.setAttribute('class', 'hd-thermostat__arc');
  svg.setAttribute('aria-hidden', 'true');

  const CIRCUMFERENCE = 2 * Math.PI * RADIUS;
  // Where the arc starts, expressed as a distance along the circle rather than
  // as a rotation.
  //
  // It used to be `transform="rotate(135 50 50)"` on each circle, which is
  // already the second attempt: rotating the `<svg>` itself grew its *layout*
  // box by root-two and pushed the dial out of the tile. Moving the rotation
  // inside fixed the layout, but a rotated element still reports a rotated
  // bounding box — a 335px dial measuring 397px tall, which reads as 16px of
  // spill to anything auditing the card and, since the arc is a live element
  // over the readout, is 16px of stolen pointer events as well.
  //
  // A dash offset says the same thing with no transform anywhere: start the
  // stroke 135 degrees along the path instead of turning the path 135 degrees.
  const START = -CIRCUMFERENCE * (135 / 360);

  const make = (className) => {
    const circle = document.createElementNS(NS, 'circle');
    circle.setAttribute('cx', '50');
    circle.setAttribute('cy', '50');
    circle.setAttribute('r', String(RADIUS));
    circle.setAttribute('class', className);
    circle.setAttribute('fill', 'none');
    circle.setAttribute('stroke-linecap', 'round');
    // Dash plus gap sums to exactly one circumference, so the pattern tiles
    // the path and the offset below reads as a rotation. A longer total (the
    // old `${LENGTH} ${CIRCUMFERENCE}`) does not wrap: the offset walks the
    // dash off the end of the path and the 270-degree arc renders as 225.
    circle.setAttribute('stroke-dasharray', `${LENGTH} ${CIRCUMFERENCE - LENGTH}`);
    circle.setAttribute('stroke-dashoffset', String(START));
    return circle;
  };

  const track = make('hd-thermostat__track');
  const fill = make('hd-thermostat__fill');
  svg.append(track, fill);

  return {
    svg,
    set(fraction) {
      // `null` means there is no setpoint — an off thermostat draws its track
      // and nothing else, rather than a full or empty gauge that both look
      // like a reading.
      fill.style.opacity = fraction === null ? '0' : '1';
      const drawn = LENGTH * (fraction ?? 0);
      fill.style.strokeDasharray = `${drawn} ${CIRCUMFERENCE - drawn}`;
    },
  };
}
