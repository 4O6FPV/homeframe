/**
 * History graph — FR-W-4.
 *
 * Hand-drawn SVG rather than a charting library. NFR-2 gives the whole runtime
 * 300 KB gzip; Chart.js alone is ~70 KB and ApexCharts far more, for a
 * sparkline. This is ~2 KB and renders identically on a Pi.
 *
 * Two shapes, because HA state is two different things:
 *   - numeric entities  → a line plot
 *   - on/off entities   → a state timeline (bands of active/inactive), which is
 *                         what actually communicates "the door was open from
 *                         2pm to 3pm"; a line plot of 0/1 does not.
 */

import { el } from '../core/dom.js';
import { formatState, formatTime } from '../core/format.js';

const WIDTH = 320;
const HEIGHT = 96;
const PADDING = { top: 8, right: 4, bottom: 16, left: 4 };

const ACTIVE_STATES = new Set(['on', 'open', 'opening', 'home', 'playing', 'unlocked',
  'heat', 'cool', 'cleaning', 'active']);

function svgNode(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  }
  return node;
}

/* A band narrower than this share of the plot gets no word on it — the word
 * would not fit, and a clipped "Clo…" over a sliver says less than the colour
 * already does. The legend names every state regardless. */
const LABEL_MIN_FRACTION = 0.09;

/**
 * @param {Array<{s: string, lu: number}>} points HA minimal_response history
 * @param {object} [options]
 * @param {string} [options.domain]
 * @param {string} [options.entityId] so a band can be worded the entity's own
 *   way — a door's "Closed", not a bare "off"
 * @param {string} [options.deviceClass]
 * @returns {HTMLElement}
 */
export function renderHistoryGraph(
  points,
  { domain = '', entityId = '', deviceClass = undefined } = {},
) {
  const cleaned = (points ?? []).filter((point) => point && point.s !== undefined);
  if (cleaned.length < 2) {
    return el('p', { class: 'hd-detail__empty', text: 'Not enough history to plot' });
  }

  const numeric = cleaned.every(
    (point) => point.s !== '' && point.s !== null && !Number.isNaN(Number(point.s)),
  );

  const svg = svgNode('svg', {
    viewBox: `0 0 ${WIDTH} ${HEIGHT}`,
    class: 'hd-history',
    role: 'img',
    'aria-label': numeric ? 'History graph' : 'State timeline',
    preserveAspectRatio: 'none',
  });

  const body = numeric ? buildLine(cleaned) : buildTimeline(cleaned, domain);
  for (const node of body) svg.appendChild(node);

  // The state words ride the entity's own vocabulary, the same call the
  // logbook makes: a door's history reads Open/Closed, a lock's Locked.
  const word = (raw) => formatState({
    state: String(raw),
    entity_id: entityId,
    attributes: { device_class: deviceClass },
  });

  const wrapper = el('div', { class: 'hd-history__wrap' });
  const plot = el('div', { class: 'hd-history__plot' });
  plot.appendChild(svg);
  if (!numeric) plot.appendChild(buildBandLabels(cleaned, word));
  else plot.appendChild(buildValueLabels(cleaned));
  wrapper.appendChild(plot);
  wrapper.appendChild(buildAxisLabels(cleaned, numeric));
  if (!numeric) wrapper.appendChild(buildLegend(cleaned, word));
  return wrapper;
}

/** Which of the three band voices a raw state speaks. */
function toneOf(raw) {
  const state = String(raw);
  if (state === 'unavailable' || state === 'unknown') return 'unavailable';
  return ACTIVE_STATES.has(state) ? 'active' : 'inactive';
}

/* The words on the bands, as HTML over the stretched SVG — text inside a
 * `preserveAspectRatio: none` drawing would stretch with it. Each label sits
 * over its own band's span and is clipped to it; bands too thin for a word
 * carry none and lean on the legend. Decorative to a reader — the SVG's
 * label and the legend carry the meaning. */
function buildBandLabels(points, word) {
  const { min: tMin, max: tMax } = timeExtent(points);
  const span = tMax - tMin;
  const layer = el('div', { class: 'hd-history__labels', attrs: { 'aria-hidden': 'true' } });
  for (let index = 0; index < points.length; index += 1) {
    const point = points[index];
    const next = points[index + 1];
    const start = (Number(point.lu) - tMin) / span;
    const end = next ? (Number(next.lu) - tMin) / span : 1;
    const width = Math.max(0, end - start);
    if (width < LABEL_MIN_FRACTION) continue;
    const label = el('span', {
      class: ['hd-history__label', `hd-history__label--${toneOf(point.s)}`],
      children: [el('span', { class: 'hd-history__word', text: word(point.s) })],
    });
    label.style.left = `${(start * 100).toFixed(2)}%`;
    label.style.width = `${(width * 100).toFixed(2)}%`;
    layer.appendChild(label);
  }
  return layer;
}

/* The line's own scale: the top and bottom of the plot named at its left
 * edge, so a curve has numbers to be read against rather than only a range
 * line under it. */
function buildValueLabels(points) {
  const values = points.map((point) => Number(point.s));
  let vMin = Math.min(...values);
  let vMax = Math.max(...values);
  if (vMax === vMin) {
    vMin -= 1;
    vMax += 1;
  }
  return el('div', {
    class: 'hd-history__scale',
    attrs: { 'aria-hidden': 'true' },
    children: [
      el('span', { text: String(vMax) }),
      el('span', { text: String(vMin) }),
    ],
  });
}

/* One swatch per distinct state, in the order first seen, so the bands can be
 * read even where they are too thin to carry their word. */
function buildLegend(points, word) {
  const seen = [];
  for (const point of points) {
    const key = String(point.s);
    if (!seen.includes(key)) seen.push(key);
  }
  return el('div', {
    class: 'hd-history__legend',
    children: seen.map((raw) =>
      el('span', {
        class: 'hd-history__key',
        children: [
          el('i', {
            class: ['hd-history__swatch', `hd-history__swatch--${toneOf(raw)}`],
            attrs: { 'aria-hidden': 'true' },
          }),
          el('span', { text: word(raw) }),
        ],
      }),
    ),
  });
}

function timeExtent(points) {
  const times = points.map((point) => Number(point.lu) || 0);
  const min = Math.min(...times);
  const max = Math.max(...times);
  // A zero-width span would divide by zero below.
  return { min, max: max === min ? min + 1 : max };
}

function buildLine(points) {
  const values = points.map((point) => Number(point.s));
  const { min: tMin, max: tMax } = timeExtent(points);

  let vMin = Math.min(...values);
  let vMax = Math.max(...values);
  if (vMax === vMin) {
    // A flat series still deserves a visible line through the middle.
    vMin -= 1;
    vMax += 1;
  }

  const plotWidth = WIDTH - PADDING.left - PADDING.right;
  const plotHeight = HEIGHT - PADDING.top - PADDING.bottom;
  const x = (time) => PADDING.left + ((Number(time) - tMin) / (tMax - tMin)) * plotWidth;
  const y = (value) => PADDING.top + (1 - (value - vMin) / (vMax - vMin)) * plotHeight;

  const coordinates = points.map((point, index) => [x(point.lu), y(values[index])]);
  const linePath = coordinates
    .map(([px, py], index) => `${index === 0 ? 'M' : 'L'}${px.toFixed(1)},${py.toFixed(1)}`)
    .join(' ');

  const areaPath =
    `${linePath} L${coordinates.at(-1)[0].toFixed(1)},${HEIGHT - PADDING.bottom}` +
    ` L${coordinates[0][0].toFixed(1)},${HEIGHT - PADDING.bottom} Z`;

  return [
    svgNode('path', { d: areaPath, class: 'hd-history__area' }),
    svgNode('path', { d: linePath, class: 'hd-history__line', fill: 'none' }),
  ];
}

function buildTimeline(points, domain) {
  const { min: tMin, max: tMax } = timeExtent(points);
  const plotWidth = WIDTH - PADDING.left - PADDING.right;
  const x = (time) => PADDING.left + ((Number(time) - tMin) / (tMax - tMin)) * plotWidth;

  const bands = [];
  for (let index = 0; index < points.length; index += 1) {
    const point = points[index];
    const next = points[index + 1];
    const start = x(point.lu);
    const end = next ? x(next.lu) : WIDTH - PADDING.right;
    const active = ACTIVE_STATES.has(String(point.s));
    const unavailable = point.s === 'unavailable' || point.s === 'unknown';

    bands.push(
      svgNode('rect', {
        x: start.toFixed(1),
        y: PADDING.top,
        width: Math.max(1, end - start).toFixed(1),
        height: HEIGHT - PADDING.top - PADDING.bottom,
        class: unavailable
          ? 'hd-history__band hd-history__band--unavailable'
          : active
            ? 'hd-history__band hd-history__band--active'
            : 'hd-history__band hd-history__band--inactive',
        'data-state': String(point.s),
        'data-domain': domain,
      }),
    );
  }
  return bands;
}

/* Time ticks along the foot: the ends, and evenly spaced marks between, so a
 * band can be placed in the day rather than only between "then" and "now". */
const AXIS_TICKS = 4;

function buildAxisLabels(points, numeric) {
  const { min, max } = timeExtent(points);
  const format = (seconds) =>
    formatTime(seconds);

  const ticks = [];
  for (let index = 0; index <= AXIS_TICKS; index += 1) {
    ticks.push(el('span', {
      class: 'hd-history__tick',
      text: format(min + ((max - min) * index) / AXIS_TICKS),
    }));
  }
  // The numeric range used to ride this row as "min – max"; it is the scale
  // beside the plot now (`buildValueLabels`), where the numbers sit against
  // the heights they describe.
  return el('div', {
    class: 'hd-history__axis',
    attrs: { 'data-kind': numeric ? 'line' : 'timeline' },
    children: ticks,
  });
}
