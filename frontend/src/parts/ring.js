/**
 * A gauge arc — drawing only.
 *
 * Geometry lifted from the thermostat's `buildArc` (`tier1.js:1126-1185`):
 * a 100×100 viewBox, two circles, round caps, `stroke-dasharray` for the
 * fill, and the start expressed as a distance along the path rather than a
 * rotation. That last part matters and was learnt twice: rotating the `<svg>`
 * grew its layout box by root-two and pushed the dial out of the tile, and
 * rotating the circles inside still reported a rotated bounding box — a 335px
 * dial measuring 397px tall, which is 16px of spill to anything auditing the
 * card and 16px of stolen pointer events. A dash offset says the same thing
 * with no transform anywhere.
 *
 * An SVG stroke rather than the sheet's conic gradient: the gradient
 * transitions only with a registered custom property, it is more expensive on
 * the Pi 5s, and `design-rules.test.js` already pins the stroke treatment.
 *
 * **No drag, and `detail/ring.js` is not touched.** The two live rings
 * disagree on policy — the tile commits once on release past an 8px threshold
 * (`tier1.js:581-624`), the sheet streams rate-limited commits every 120ms
 * with a 1200ms post-drag hold (`detail/ring.js:129,:262-309`) — and a part
 * that picked one would change the other. That is a behaviour decision, it
 * belongs to batch 3, and a dual-policy drag no consumer exercises is a day's
 * work guaranteed to be rewritten at first adoption. `angleToFraction` stays
 * where it is.
 */

import { el } from '../core/dom.js';

const NS = 'http://www.w3.org/2000/svg';

/**
 * The rim an unstyled render falls back to.
 *
 * `parts/ring.css` declares `stroke-width: var(--hd-dial-rim)`, and author
 * CSS beats a presentation attribute — so the attribute this part writes
 * decides nothing in a browser that has the sheet. It is written anyway,
 * because an SVG without it strokes at 1, and jsdom has no cascade at all.
 */
const DEFAULT_RIM = 6;

/**
 * `stroke` defaults to `null`, meaning "the token decides": the rim is
 * `--hd-dial-rim`, which a tier or a theme may redefine. A number overrides
 * it, and overrides it through the cascade rather than through the
 * attribute — writing the attribute alone made the option inert in a browser
 * while jsdom, which has no cascade, reported it working.
 *
 * @param {{sweep?: number, start?: number, radius?: number,
 *   stroke?: number|null, caption?: string}} [options]
 * @returns {{root: HTMLElement, set: Function, setCaption: Function}}
 */
export function Ring({ sweep = 270, start = 225, radius = 42, stroke = null, caption = '' } = {}) {
  const rim = stroke ?? DEFAULT_RIM;
  const CIRCUMFERENCE = 2 * Math.PI * radius;
  const LENGTH = CIRCUMFERENCE * (sweep / 360);
  // 225 degrees clockwise from the top is 135 degrees back along the path —
  // the thermostat's `-C × 135/360`, written so another sweep still lands.
  const START = -CIRCUMFERENCE * ((360 - start) / 360);

  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 100 100');
  svg.setAttribute('class', 'hd-dial__arc');
  svg.setAttribute('aria-hidden', 'true');

  const make = (className) => {
    const circle = document.createElementNS(NS, 'circle');
    circle.setAttribute('cx', '50');
    circle.setAttribute('cy', '50');
    circle.setAttribute('r', String(radius));
    circle.setAttribute('class', className);
    circle.setAttribute('fill', 'none');
    circle.setAttribute('stroke-width', String(rim));
    circle.setAttribute('stroke-linecap', 'round');
    // Dash plus gap sums to exactly one circumference, so the pattern tiles
    // the path and the offset reads as a rotation. A longer total does not
    // wrap: the offset walks the dash off the end and a 270-degree arc
    // renders as 225.
    circle.setAttribute('stroke-dasharray', `${LENGTH} ${CIRCUMFERENCE - LENGTH}`);
    circle.setAttribute('stroke-dashoffset', String(START));
    return circle;
  };

  const track = make('hd-dial__track');
  const fill = make('hd-dial__fill');
  svg.append(track, fill);

  const text = el('span', { class: 'hd-dial__caption', text: caption });
  const root = el('div', {
    class: ['hd-dial'],
    attrs: { 'data-part': 'ring' },
  });
  root.append(svg, text);
  // The only channel that reaches the rule above. Written only when a caller
  // asked, so the token stays the authority everywhere else.
  if (stroke !== null && stroke !== undefined) {
    root.style.setProperty('--hd-dial-rim', String(stroke));
  }

  return {
    root,
    /**
     * `null` means there is no reading. An off thermostat draws its track and
     * nothing else, rather than a full or an empty gauge — both of which look
     * like a measurement.
     */
    set(fraction) {
      const known = fraction !== null && fraction !== undefined && Number.isFinite(fraction);
      fill.style.opacity = known ? '1' : '0';
      const drawn = LENGTH * (known ? Math.min(1, Math.max(0, fraction)) : 0);
      fill.style.strokeDasharray = `${drawn} ${CIRCUMFERENCE - drawn}`;
    },
    setCaption(next) { text.textContent = String(next ?? ''); },
  };
}
