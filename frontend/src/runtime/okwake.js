/**
 * The ok-to-wake clock's face (#136): a moon while it is still night, a sun
 * coming up when it is almost time, a whole smiling sun when it is OK to get
 * up. A picture and a color for each, large, with no words: made for a child
 * who cannot read yet, and one who cannot tell the colors apart.
 *
 * The server rests the screen on a black page and says the clock has it
 * (the `okwake` body on the screensaver directive, backend rules/screen.py);
 * this is drawn over that page for as long. Which picture is worked out here
 * (core/okwake.js), from the numbers in that body and this screen's clock
 * corrected to the server's, every few seconds: the sun comes up on time on a
 * screen that has lost the server.
 *
 * Nothing moves but one slow fade between pictures, and reduced motion takes
 * that out (okwake.css). No sound. Touches fall through: a tap wakes the rest
 * underneath, as it always does, and the wake takes this down
 * (okwake-boot.js).
 *
 * On demand (okwake-boot.js fetches it the first time a screen is told the
 * clock has it): not in the start-up bundle, and neither are its styles.
 */

import cssUrl from './okwake.css?url';
import { el } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { lazySheet } from '../core/lazy.js';
import { okWakeFace, validSchedule } from '../core/okwake.js';

/** How often the stage is worked out again. */
export const TICK_MS = 5000;

const SVG = 'http://www.w3.org/2000/svg';

/* Each picture on a 200 x 200 field: [tag, class, attributes]. */
const RAYS = [0, 45, 90, 135, 180, 225, 270, 315];
const ray = (cx, cy, from, to, degrees) => {
  const turn = (degrees * Math.PI) / 180;
  const point = (radius) => [cx + radius * Math.cos(turn), cy - radius * Math.sin(turn)].map((n) => n.toFixed(1));
  const [x1, y1] = point(from);
  const [x2, y2] = point(to);
  return ['line', 'hd-okwake__line', { x1, y1, x2, y2 }];
};
const star = (cx, cy, r) => {
  const s = r * 0.28;
  return ['path', 'hd-okwake__ink', {
    d: `M${cx} ${cy - r}L${cx + s} ${cy - s}L${cx + r} ${cy}L${cx + s} ${cy + s}L${cx} ${cy + r}L${cx - s} ${cy + s}L${cx - r} ${cy}L${cx - s} ${cy - s}Z`,
  }];
};

export const PICTURES = {
  // A crescent moon and three stars.
  night: [
    ['path', 'hd-okwake__ink', { d: 'M118 38a62 62 0 1 0 44 106a50 50 0 1 1 -44 -106z' }],
    star(52, 58, 11),
    star(140, 88, 8),
    star(40, 128, 9),
  ],
  // Half a sun over the horizon.
  almost: [
    ['path', 'hd-okwake__ink', { d: 'M56 132a44 44 0 0 1 88 0z' }],
    ...[20, 55, 90, 125, 160].map((degrees) => ray(100, 132, 56, 74, degrees)),
    ['line', 'hd-okwake__line', { x1: 22, y1: 146, x2: 178, y2: 146 }],
  ],
  // A whole sun, smiling.
  ok: [
    ['circle', 'hd-okwake__ink', { cx: 100, cy: 100, r: 46 }],
    ...RAYS.map((degrees) => ray(100, 100, 60, 82, degrees)),
    ['circle', 'hd-okwake__eye', { cx: 84, cy: 90, r: 5 }],
    ['circle', 'hd-okwake__eye', { cx: 116, cy: 90, r: 5 }],
    ['path', 'hd-okwake__face', { d: 'M80 108a22 22 0 0 0 40 0' }],
  ],
};

function picture(stage, doc) {
  const svg = doc.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 200 200');
  svg.setAttribute('aria-hidden', 'true');
  for (const [tag, className, attrs] of PICTURES[stage]) {
    const node = doc.createElementNS(SVG, tag);
    node.setAttribute('class', className);
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, String(value));
    svg.appendChild(node);
  }
  return svg;
}

/**
 * The clock's face on a page. `show(body)` puts it up with the directive's
 * `okwake` body (`{ weekday, weekend, start, almost_minutes, ok_minutes,
 * now }`); `hide()` takes it down.
 */
export function createOkWakeFace({
  host = globalThis.document?.body,
  doc = globalThis.document,
  sheet = () => lazySheet(cssUrl),
  every = setInterval,
  cancel = clearInterval,
  clock = () => Date.now(),
} = {}) {
  let view = null;
  let schedule = null;
  /* Server clock minus this screen's, as the last body said. */
  let skew = 0;
  let timer = null;
  /* Not drawn before its own sheet applies (or has had its chance):
   * unstyled, it would be three pictures in a column under the board. */
  let styled = false;

  function build() {
    return el('div', {
      class: 'hd-okwake',
      attrs: { role: 'img' },
      children: Object.keys(PICTURES).map((stage) => {
        const scene = el('div', { class: ['hd-okwake__scene', `hd-okwake__scene--${stage}`] });
        scene.appendChild(picture(stage, doc));
        return scene;
      }),
    });
  }

  function remove() {
    view?.remove();
    view = null;
  }

  function draw() {
    if (!styled || !schedule) return;
    const stage = okWakeFace(schedule, clock() + skew);
    if (!stage) {
      remove();
      return;
    }
    if (!view) view = build();
    if (view.dataset.stage !== stage) {
      view.dataset.stage = stage;
      view.setAttribute('aria-label', t(`okwake.${stage}`));
    }
    if (!view.isConnected) host?.appendChild(view);
  }

  function update() {
    try {
      draw();
    } catch (error) {
      // A picture that cannot be drawn is no picture; the rest stays dark.
      console.warn('homeframe: ok-to-wake face failed', error);
      remove();
    }
  }

  Promise.resolve().then(sheet).catch(() => {}).then(() => {
    styled = true;
    update();
  });

  return {
    show(body) {
      if (!validSchedule(body)) {
        this.hide();
        return;
      }
      schedule = body;
      const now = Number(body.now);
      skew = Number.isFinite(now) && now > 0 ? now - clock() : 0;
      if (timer === null) timer = every(update, TICK_MS);
      update();
    },
    hide() {
      schedule = null;
      if (timer !== null) cancel(timer);
      timer = null;
      remove();
    },
    update,
    /** The stage on the glass now, or null. */
    get stage() {
      return view?.isConnected ? view.dataset.stage ?? null : null;
    },
    destroy() {
      this.hide();
    },
  };
}
